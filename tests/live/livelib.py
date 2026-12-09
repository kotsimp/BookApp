"""
livelib.py - Helpers for BookApp's live checks (tests/live): a real server on an isolated copy of the project, with
the real Gemini keys of config/settings.json (never printed), requests, documents to upload, and the checks' summary.

The copies go to BOOKAPP_LIVE_WORK (default: the system's temp folder)/bookapp-live/<name> and are deleted at the end;
the project's own data, settings and running server are never touched. Not part of run_all_tests.py (it collects only
tests/test_*.py): these use the real services and the user's daily allowance.
"""
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORK_ROOT = Path(os.environ.get("BOOKAPP_LIVE_WORK") or tempfile.gettempdir()) / "bookapp-live"
SESSION_COOKIE = "bookapp_session"
_CHROMES = (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            shutil.which("google-chrome") or "", shutil.which("chromium") or "", shutil.which("chromium-browser") or "")
CHROME = os.environ.get("CHROME") or next((p for p in _CHROMES if p and Path(p).exists()), "")

RESULTS: list = []


def check(name: str, ok, detail="") -> bool:
    """One check; its detail is printed only when it fails (never a key)."""
    RESULTS.append((name, bool(ok)))
    line = f"  {'PASS' if ok else 'FAIL'}  {name}"
    if not ok and detail != "":
        line += f"  [{str(detail)[:400]}]"
    print(line, flush=True)
    return bool(ok)


def summary(t0: float) -> bool:
    passed = sum(1 for _, ok in RESULTS if ok)
    print(f"\n=== {passed}/{len(RESULTS)} checks passed in {time.time() - t0:.0f}s ===", flush=True)
    return passed == len(RESULTS)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def real_keys() -> list:
    data = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
    return [k for k in (data.get("gemini_api_keys") or []) if isinstance(k, str) and k.strip()]


def _writable_then_retry(func, path, _exc):
    """git marks its object files read-only: on Windows they are deleted only once writable."""
    import stat
    try:
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        func(path)
    except OSError:
        pass


def remove(path) -> bool:
    for _ in range(15):
        if Path(path).exists():
            if sys.version_info >= (3, 12):
                shutil.rmtree(path, onexc=_writable_then_retry)
            else:
                shutil.rmtree(path, onerror=_writable_then_retry)
        if not Path(path).exists():
            return True
        time.sleep(1)
    return not Path(path).exists()


def copy_app(name: str, settings: dict = None, extra: dict = None):
    """(work folder, app folder): the project without its data, settings, tests and git, with `settings` as
    config/settings.json and `extra` files ({name in the app: source path}) next to it."""
    work = WORK_ROOT / name
    remove(work)
    app = work / "app"
    shutil.copytree(ROOT, app, ignore=shutil.ignore_patterns(".git", "data", "temp", "__pycache__", "tests", "eval",
                                                            "settings*.json*", "*.log", "venv", ".venv"))
    (app / "config" / "settings.json").write_text(json.dumps(settings or {}), encoding="utf-8")
    for name_in_app, source in (extra or {}).items():
        shutil.copy(source, app / name_in_app)
    return work, app


class Server:
    """uvicorn with the copy's backend.main:app on a free port; `boot` runs first in the same process (an injector)."""

    def __init__(self, app, log_path, auth: bool = False, boot: str = "", env: dict = None):
        self.app = Path(app)
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        e = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        for k in ("GEMINI_API_KEY", "BOOKAPP_AUTH", "BOOKAPP_TEST_MODE"):
            e.pop(k, None)
        if auth:
            e["BOOKAPP_AUTH"] = "1"
        e.update(env or {})
        self.log_path = Path(log_path)
        self.log = open(self.log_path, "w", encoding="utf-8")
        code = (boot + "; " if boot else "") + (
            "import uvicorn; uvicorn.run('backend.main:app', host='127.0.0.1', port=%d, log_level='info', "
            "timeout_graceful_shutdown=5)" % self.port)
        self.proc = subprocess.Popen([sys.executable, "-c", code], cwd=self.app, env=e, stdout=self.log,
                                     stderr=subprocess.STDOUT)
        for _ in range(900):
            if self.proc.poll() is not None:
                raise RuntimeError("the server stopped: " + self.log_text()[-1500:])
            try:
                if self.req("GET", "/api/health", timeout=5)[0] == 200:
                    break
            except Exception:
                time.sleep(0.2)
        time.sleep(0.3)

    def req(self, method: str, path: str, body=None, cookie: str = None, raw: bytes = None, ctype: str = None,
            headers: dict = None, timeout: float = 120):
        """(status, headers, JSON or None, body bytes); an HTTP error is returned, not raised."""
        data = raw if raw is not None else (json.dumps(body).encode("utf-8") if body is not None else None)
        h = dict(headers or {})
        if data is not None:
            h["Content-Type"] = ctype or "application/json"
        if cookie:
            h["Cookie"] = f"{SESSION_COOKIE}={cookie}"
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as r:
                content = r.read()
                return r.status, dict(r.headers), _json(content), content
        except urllib.error.HTTPError as e:
            content = e.read()
            return e.code, dict(e.headers), _json(content), content

    def log_text(self) -> str:
        try:
            self.log.flush()
            return self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.log.close()


def _json(content: bytes):
    try:
        return json.loads(content.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


# ---- documents ----

def docx_bytes(paragraphs) -> bytes:
    import docx
    d = docx.Document()
    for p in paragraphs:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def epub_bytes(title: str, paragraphs, language: str = "en") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" '
                   'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile '
                   'full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("OEBPS/content.opf", f'<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" '
                   f'version="2.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
                   f'<dc:title>{title}</dc:title><dc:language>{language}</dc:language><dc:identifier id="id">'
                   f'{uuid.uuid4()}</dc:identifier></metadata><manifest><item id="c1" href="c1.xhtml" '
                   'media-type="application/xhtml+xml"/></manifest><spine><itemref idref="c1"/></spine></package>')
        body = "".join(f"<p>{p}</p>" for p in paragraphs)
        z.writestr("OEBPS/c1.xhtml", '<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml">'
                   f"<head><title>{title}</title></head><body><h1>Chapter One</h1>{body}</body></html>")
    return buf.getvalue()


def upload_full(srv: Server, name: str, data: bytes, cookie: str = None) -> dict:
    """The upload's whole answer (job_id, detected_language, is_comic, is_scanned, scan_kind...)."""
    boundary = "----live" + uuid.uuid4().hex
    body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n").encode("utf-8") + data + f"\r\n--{boundary}--\r\n".encode()
    st, _, js, content = srv.req("POST", "/api/upload", raw=body, ctype=f"multipart/form-data; boundary={boundary}",
                                 cookie=cookie)
    if st != 200 or not js or "job_id" not in js:
        raise RuntimeError(f"upload of {name} refused: {st} {content[:300]!r}")
    return js


def upload(srv: Server, name: str, data: bytes, cookie: str = None) -> str:
    return upload_full(srv, name, data, cookie)["job_id"]


def wait_until(srv: Server, path: str, done, timeout: float = 900, cookie: str = None, every: float = 1.0):
    """GET `path` until done(answer) is true; returns the last answer (or {} after the timeout)."""
    js, t0 = {}, time.time()
    while time.time() - t0 < timeout:
        st, _, js, _ = srv.req("GET", path, cookie=cookie)
        js = js if isinstance(js, (dict, list)) else {}
        if done(js):
            return js
        time.sleep(every)
    return js


def pdf_text(data: bytes) -> str:
    import fitz
    with fitz.open(stream=data, filetype="pdf") as doc:
        return "\n".join(page.get_text() for page in doc)


def translate(srv: Server, job: str, cookie: str = None, **extra):
    body = {"job_id": job, "source_lang": "english", "target_lang": "greek", "output_format": "pdf",
            "layout_mode": "standard", "ai_polish": True, "quota_behavior": "wait"}
    body.update(extra)
    st, _, js, content = srv.req("POST", "/api/translate", body, cookie=cookie)
    if st != 200:
        raise RuntimeError(f"translate refused: {st} {content[:300]!r}")
    return js


def wait_job(srv: Server, job: str, cookie: str = None, timeout: float = 1200):
    """(final status JSON, the steps seen), polling as the page does."""
    steps, js, t0 = [], {}, time.time()
    while time.time() - t0 < timeout:
        st, _, js, _ = srv.req("GET", f"/api/status/{job}", cookie=cookie)
        js = js or {}
        step = js.get("current_step")
        if step and (not steps or steps[-1] != step):
            steps.append(step)
        if js.get("status") in ("done", "error", "cancelled", "waiting_quota"):
            break
        time.sleep(0.5)
    return js, steps


def login(srv: Server, name: str, password: str) -> str:
    st, h, js, content = srv.req("POST", "/api/auth/login", {"username": name, "password": password, "remember": True})
    if st != 200:
        raise RuntimeError(f"sign-in of {name} refused: {st} {content[:200]!r}")
    cookie = h.get("set-cookie") or h.get("Set-Cookie") or ""
    return cookie.split(";")[0].split("=", 1)[1]


def new_user(srv: Server, admin_cookie: str, name: str, password: str, role: str = "user") -> str:
    """A user made by an administrator, with their own password chosen at the first sign-in; returns their cookie."""
    st, _, js, content = srv.req("POST", "/api/auth/users", {"username": name, "role": role, "password": password},
                                 cookie=admin_cookie)
    if st != 200:
        raise RuntimeError(f"user {name} not made: {st} {content[:200]!r}")
    cookie = login(srv, name, password)
    final = password + " own"
    st, h, _, content = srv.req("POST", "/api/auth/change-password",
                                {"current_password": password, "new_password": final}, cookie=cookie)
    if st != 200:
        raise RuntimeError(f"password of {name} not changed: {st} {content[:200]!r}")
    return login(srv, name, final)


def has_greek(text: str, at_least: int = 20) -> bool:
    return sum(1 for ch in text or "" if "\u0370" <= ch <= "\u03ff") >= at_least
