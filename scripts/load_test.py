"""
load_test.py - How BookApp copes with several users at once, on the machine it runs on (a Synology, a small server).

Each simulated user uploads a book of its own (made here, about --pages pages), opens its preview, asks for the
translation estimate, lists the history and searches the library; with --translate it also translates the book with
the free engine (Google; no Gemini key used) and downloads it as EPUB and PDF; with --audiobook it also narrates a
short part (Microsoft's voices). Rounds run with more users at once (--users 1,3,5). Every book made is deleted at the
end. The report gives, per round and operation, how long it took (median, 95th percentile, slowest) and what failed,
and the server's memory and CPU while it ran.

Run it inside the container (the server's own memory is measured):
    docker exec -it bookapp python scripts/load_test.py --users 1,3,5
or from any computer (memory with --container when Docker's CLI is on that machine):
    python3 scripts/load_test.py --url http://nas.local:8000 --users 1,3,5 --container bookapp
With user accounts on, sign in as a user made for the test (its books are its own and are deleted at the end):
    ... --user loadtest --password '...'
Only the Python standard library: it runs with the NAS's own Python 3.8 as well. Exit status 1 when anything failed.
"""
import argparse
import http.cookiejar
import io
import json
import os
import random
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from typing import Dict, List, Optional, Tuple

SENTENCES = [
    "The lighthouse keeper climbed the narrow stairs every evening before the sun went down.",
    "From the top he watched the fishing boats come home one by one across the grey water.",
    "His wife kept a small garden behind the house, where nothing grew taller than the wind allowed.",
    "In the winter the storms came from the north, and the whole tower trembled like a struck bell.",
    "He wrote every ship that passed into a thick book, with the hour, the weather and the colour of its sails.",
    "Nobody in the village could remember a night when the light had failed.",
    "The old cat followed him up the stairs and slept by the lamp until morning.",
    "Once a year a boat brought oil, flour and letters, and the keeper read the letters twice.",
]


# ---------------------------------------------------------------------------
# A book of its own for every simulated user (DOCX, made with the standard library)
# ---------------------------------------------------------------------------

def make_docx(pages: int, seed: int) -> bytes:
    rnd = random.Random(seed)
    paras = []
    for p in range(pages):
        paras.append(f"Chapter {p + 1}")
        for _ in range(4):
            paras.append(" ".join(rnd.choice(SENTENCES) for _ in range(5)))
    body = "".join(
        f'<w:p><w:r><w:t xml:space="preserve">{t.replace("&", "&amp;").replace("<", "&lt;")}</w:t></w:r></w:p>'
        for t in paras)
    document = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                f'<w:body>{body}</w:body></w:document>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/'
                   'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
                   'officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", document)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

class Client:
    def __init__(self, base: str, cookies: http.cookiejar.CookieJar, timeout: float):
        self.base = base.rstrip("/")
        self.timeout = timeout
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies))

    def call(self, method: str, path: str, body=None, raw: Optional[bytes] = None, ctype: str = "",
             timeout: Optional[float] = None) -> Tuple[int, bytes]:
        headers = {"User-Agent": "bookapp-load-test"}
        data = raw
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        elif ctype:
            headers["Content-Type"] = ctype
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(req, timeout=timeout or self.timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def json(self, method: str, path: str, body=None, **kw) -> Tuple[int, dict]:
        status, data = self.call(method, path, body, **kw)
        try:
            return status, json.loads(data.decode("utf-8") or "{}")
        except ValueError:
            return status, {"raw": data[:200].decode("utf-8", "replace")}

    def upload(self, name: str, content: bytes) -> Tuple[int, dict]:
        boundary = "----bookapp" + uuid.uuid4().hex
        raw = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
               f"Content-Type: application/octet-stream\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
        status, data = self.call("POST", "/api/upload", raw=raw, ctype=f"multipart/form-data; boundary={boundary}")
        try:
            return status, json.loads(data.decode("utf-8"))
        except ValueError:
            return status, {}


# ---------------------------------------------------------------------------
# The server's memory and CPU while a round runs
# ---------------------------------------------------------------------------

class ServerSampler(threading.Thread):
    """Docker's numbers for --container; else the uvicorn process on this machine (/proc on Linux, psutil if
    installed); else nothing."""

    def __init__(self, container: str = "", every: float = 2.0):
        super().__init__(daemon=True)
        self.container = container
        self.every = every
        self.samples: List[Tuple[float, float]] = []  # (MB, CPU %)
        self.stop_flag = threading.Event()
        self.how = ""
        self._pid = None if container else self._find_pid()
        self._last_cpu: Optional[Tuple[float, float]] = None

    @staticmethod
    def _find_pid() -> Optional[int]:
        if os.path.isdir("/proc"):
            for name in os.listdir("/proc"):
                if not name.isdigit():
                    continue
                try:
                    with open(f"/proc/{name}/cmdline", "rb") as f:
                        cmd = f.read().replace(b"\0", b" ")
                except OSError:
                    continue
                if b"uvicorn" in cmd and b"backend.main" in cmd:
                    return int(name)
        try:
            import psutil  # noqa: F401
            for proc in psutil.process_iter(["pid", "cmdline"]):
                cmd = " ".join(proc.info.get("cmdline") or [])
                if "uvicorn" in cmd and "backend.main" in cmd:
                    return proc.info["pid"]
        except Exception:
            pass
        return None

    def _docker(self) -> Optional[Tuple[float, float]]:
        out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}|{{.CPUPerc}}",
                              self.container], capture_output=True, text=True, timeout=20).stdout.strip()
        if "|" not in out:
            return None
        mem, cpu = out.split("|", 1)
        used = mem.split("/")[0].strip()
        units = {"KiB": 1 / 1024, "MiB": 1, "GiB": 1024, "kB": 1 / 1000, "MB": 1, "GB": 1000, "B": 1 / 1048576}
        for unit, factor in units.items():
            if used.endswith(unit):
                return float(used[:-len(unit)]) * factor, float(cpu.strip().rstrip("%") or 0)
        return None

    def _proc(self) -> Optional[Tuple[float, float]]:
        pid = self._pid
        if pid is None:
            return None
        if os.path.isdir(f"/proc/{pid}"):
            with open(f"/proc/{pid}/status") as f:
                rss = next((int(line.split()[1]) for line in f if line.startswith("VmRSS:")), 0) / 1024
            with open(f"/proc/{pid}/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
            ticks = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
            now = time.monotonic()
            cpu = 0.0
            if self._last_cpu:
                cpu = 100.0 * (ticks - self._last_cpu[1]) / max(now - self._last_cpu[0], 1e-6)
            self._last_cpu = (now, ticks)
            return rss, cpu
        import psutil
        p = psutil.Process(pid)
        return p.memory_info().rss / 1048576, p.cpu_percent(None)

    def run(self) -> None:
        while not self.stop_flag.is_set():
            try:
                got = self._docker() if self.container else self._proc()
                if got:
                    self.how = f"docker stats {self.container}" if self.container else f"process {self._pid}"
                    self.samples.append(got)
            except Exception:
                pass
            self.stop_flag.wait(self.every)

    def stop(self) -> None:
        self.stop_flag.set()
        self.join(timeout=30)


# ---------------------------------------------------------------------------
# One simulated user
# ---------------------------------------------------------------------------

class Results:
    def __init__(self):
        self.lock = threading.Lock()
        self.times: Dict[str, List[float]] = {}
        self.errors: Dict[str, List[str]] = {}
        self.jobs: List[str] = []

    def add(self, op: str, seconds: float, error: str = "") -> None:
        with self.lock:
            self.times.setdefault(op, []).append(seconds)
            if error:
                self.errors.setdefault(op, []).append(error[:160])


def timed(results: Results, op: str, fn):
    t0 = time.monotonic()
    try:
        ok, value, error = fn()
    except Exception as e:  # network, timeout
        ok, value, error = False, None, f"{type(e).__name__}: {e}"
    results.add(op, time.monotonic() - t0, "" if ok else (error or "failed"))
    return value if ok else None


def wait_job(client: Client, job_id: str, timeout: float) -> Tuple[bool, str]:
    end = time.monotonic() + timeout
    status = {}
    while time.monotonic() < end:
        st, status = client.json("GET", f"/api/status/{job_id}")
        if st == 200 and status.get("status") in ("done", "error", "cancelled", "waiting_quota"):
            break
        time.sleep(2)
    done = status.get("status") == "done"
    return done, "" if done else f"{status.get('status') or 'timeout'}: {(status.get('error') or '')[:120]}"


def simulated_user(n: int, round_no: int, args, client: Client, results: Results) -> None:
    book = make_docx(args.pages, seed=round_no * 1000 + n)
    name = f"loadtest_r{round_no}_u{n}.docx"

    def _upload():
        st, js = client.upload(name, book)
        return st == 200 and js.get("job_id"), js.get("job_id"), f"HTTP {st} {js.get('detail', '')}"

    job = timed(results, "upload", _upload)
    if not job:
        return
    with results.lock:
        results.jobs.append(job)

    def _get(path, check=lambda js: True):
        def run():
            st, js = client.json("GET", path)
            return st == 200 and check(js), js, f"HTTP {st}"
        return run

    timed(results, "preview", _get(f"/api/preview/{job}"))
    timed(results, "estimate", _get(f"/api/translate/estimate/{job}"))
    timed(results, "history", _get("/api/jobs"))
    timed(results, "search", _get("/api/library/search?q=lighthouse"))

    if args.translate:
        def _translate():
            st, js = client.json("POST", "/api/translate", {
                "job_id": job, "source_lang": "english", "target_lang": "greek", "ai_polish": False,
                "output_format": "epub", "quota_behavior": "fallback"})
            if st != 200:
                return False, None, f"HTTP {st} {js.get('detail', '')}"
            ok, why = wait_job(client, job, args.job_timeout)
            return ok, ok, why
        if timed(results, "translate (free engine)", _translate):
            for fmt in ("epub", "pdf"):
                def _download(fmt=fmt):
                    st, data = client.call("GET", f"/api/download/{job}?format={fmt}", timeout=args.job_timeout)
                    return st == 200 and len(data) > 500, True, f"HTTP {st}, {len(data)} bytes"
                timed(results, f"download {fmt}", _download)

    if args.audiobook:
        def _audiobook():
            st, js = client.json("POST", "/api/audiobook", {
                "job_id": job, "language": "english", "voice_name": "Guy (Male)", "use_translated": False,
                "narration_style": "literature"})
            if st != 200:
                return False, None, f"HTTP {st} {js.get('detail', '')}"
            ok, why = wait_job(client, job, args.job_timeout)
            return ok, ok, why
        timed(results, "audiobook", _audiobook)


# ---------------------------------------------------------------------------

def pct(values: List[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(q * (len(ordered) - 1))))]


def report(round_users: int, results: Results, sampler: ServerSampler, wall: float) -> None:
    print(f"\n── {round_users} user(s) at once: {wall:.1f} s ──")
    print(f"  {'operation':26s} {'n':>3s} {'failed':>6s} {'median':>8s} {'95%':>8s} {'slowest':>8s}")
    for op, values in results.times.items():
        failed = len(results.errors.get(op, []))
        print(f"  {op:26s} {len(values):3d} {failed:6d} {statistics.median(values):7.2f}s {pct(values, 0.95):7.2f}s "
              f"{max(values):7.2f}s")
    for op, errs in results.errors.items():
        for e in sorted(set(errs))[:3]:
            print(f"    ✗ {op}: {e}")
    if sampler.samples:
        mem = [m for m, _ in sampler.samples]
        cpu = [c for _, c in sampler.samples]
        print(f"  server ({sampler.how}): memory {min(mem):.0f} → {max(mem):.0f} MB (peak), "
              f"CPU median {statistics.median(cpu):.0f} %, peak {max(cpu):.0f} %")
    else:
        print("  server memory/CPU: not measured (run it inside the container, or pass --container NAME)")


def main() -> int:
    ap = argparse.ArgumentParser(description="How BookApp copes with several users at once.")
    ap.add_argument("--url", default="http://127.0.0.1:8000", help="the BookApp address (default: this machine)")
    ap.add_argument("--users", default="1,3,5", help="users at once, one round each (default 1,3,5)")
    ap.add_argument("--pages", type=int, default=20, help="pages of each test book (default 20)")
    ap.add_argument("--translate", action="store_true", help="also translate with the free engine (uses Google)")
    ap.add_argument("--audiobook", action="store_true", help="also narrate (uses Microsoft's voices)")
    ap.add_argument("--user", default="", help="with user accounts: a user made for the test")
    ap.add_argument("--password", default=os.environ.get("BOOKAPP_LOADTEST_PASSWORD", ""),
                    help="its password (or BOOKAPP_LOADTEST_PASSWORD)")
    ap.add_argument("--container", default="", help="the container's name, for Docker's memory/CPU numbers")
    ap.add_argument("--timeout", type=float, default=120.0, help="seconds per request (default 120)")
    ap.add_argument("--job-timeout", type=float, default=1800.0, help="seconds per translation/audiobook")
    ap.add_argument("--keep", action="store_true", help="keep the test books (default: deleted at the end)")
    args = ap.parse_args()
    rounds = [int(x) for x in args.users.split(",") if x.strip()]

    cookies = http.cookiejar.CookieJar()
    client = Client(args.url, cookies, args.timeout)
    try:
        st, health = client.json("GET", "/api/health")
    except Exception as e:
        print(f"BookApp does not answer at {args.url}: {e}")
        return 2
    if st != 200:
        print(f"BookApp at {args.url} answered HTTP {st}.")
        return 2
    _st, auth_status = client.json("GET", "/api/auth/status")
    if args.user:
        st, js = client.json("POST", "/api/auth/login", {"username": args.user, "password": args.password})
        if st != 200:
            print(f"Sign-in as {args.user!r} failed: HTTP {st} {js.get('detail', '')}")
            return 2
    elif auth_status.get("enabled"):
        print("User accounts are on: pass --user and --password of a user made for the test.")
        return 2
    extras = (" + translation (free engine)" if args.translate else "") + (" + audiobook" if args.audiobook else "")
    print(f"BookApp at {args.url}: rounds of {', '.join(map(str, rounds))} user(s), books of {args.pages} pages{extras}")

    all_jobs: List[str] = []
    failed = 0
    try:
        for round_no, users in enumerate(rounds, 1):
            results = Results()
            sampler = ServerSampler(args.container)
            sampler.start()
            t0 = time.monotonic()
            threads = [threading.Thread(target=simulated_user,
                                        args=(n, round_no, args, Client(args.url, cookies, args.timeout), results))
                       for n in range(1, users + 1)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            wall = time.monotonic() - t0
            sampler.stop()
            report(users, results, sampler, wall)
            all_jobs += results.jobs
            failed += sum(len(e) for e in results.errors.values())
    finally:
        if not args.keep:
            gone = sum(1 for job in all_jobs if client.call("DELETE", f"/api/jobs/{job}")[0] in (200, 204, 404))
            print(f"\n{gone} of {len(all_jobs)} test book(s) deleted.")
    print("\nWhat to look for: a median that grows much faster than the number of users, failures, or memory that "
          "comes close to what the NAS (or the container's limit) has.")
    if failed:
        print(f"{failed} operation(s) failed.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
