"""
live_upgrade.py - The real upgrade, as on the server: a git checkout of BookApp at an older version (OLD: before the
translation cache's last_used column and its daily cleanup), used for a real AI translation (real Gemini keys, never
printed), then `git pull` to today's version (the working tree, committed in a throw-away clone: the real repository
is not touched) and a restart. The job, its files and the cache come through; the cache gets last_used and is reused.
Run: python tests/live/live_upgrade.py
"""
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from livelib import (ROOT, WORK_ROOT, Server, check, docx_bytes, has_greek, real_keys, remove, summary,  # noqa: E402
                     translate, upload, wait_job)

T0 = time.time()
OLD = "18fb38e"
PARA = ("The keeper of the old lighthouse climbed its narrow stairs every evening before the sun went down, and from "
        "the top he watched the fishing boats come home one by one across the grey water. ")


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def cache_columns(app):
    c = sqlite3.connect(str(app / "data" / "bookapp.db"))
    try:
        cols = [r[1] for r in c.execute("PRAGMA table_info(translation_cache)")]
        n = c.execute("SELECT COUNT(*) FROM translation_cache").fetchone()[0]
        nulls = c.execute("SELECT COUNT(*) FROM translation_cache WHERE last_used IS NULL").fetchone()[0] \
            if "last_used" in cols else None
        return cols, n, nulls
    finally:
        c.close()


keys = real_keys()
WORK = WORK_ROOT / "upgrade"
remove(WORK)
WORK.mkdir(parents=True)
upstream, app = WORK / "upstream", WORK / "app"
try:
    # today's version as the server will pull it
    subprocess.run(["git", "clone", "--quiet", str(ROOT), str(upstream)], check=True)
    changed = git(ROOT, "diff", "--name-only", "HEAD").stdout.split()
    new = git(ROOT, "ls-files", "--others", "--exclude-standard").stdout.split()
    for name in changed + new:
        (upstream / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, upstream / name)
    if new:
        git(upstream, "add", "--", *new)
    if changed or new:
        git(upstream, "-c", "user.name=live", "-c", "user.email=live@test", "commit", "--quiet", "-am", "working tree")
    print(f"  the new version: HEAD + {len(changed)} changed and {len(new)} new file(s) of the working tree", flush=True)
    subprocess.run(["git", "clone", "--quiet", str(upstream), str(app)], check=True)
    check(f"the server's checkout at the older version {OLD}", git(app, "reset", "--quiet", "--hard", OLD).returncode == 0
          and git(app, "rev-parse", "--short", "HEAD").stdout.strip() == OLD, "")
    (app / "config" / "settings.json").write_text('{"gemini_api_keys": %s}' % __import__("json").dumps(keys),
                                                  encoding="utf-8")

    print("\n=== The older version in use ===", flush=True)
    srv = Server(app, WORK / "old.log")
    try:
        job = upload(srv, "Keeper Upgrade.docx", docx_bytes([PARA * 2] * 3))
        translate(srv, job)
        js, _ = wait_job(srv, job)
        check("the older version: an AI translation done", js.get("status") == "done", (js.get("status"), js.get("error")))
        before_text = (srv.req("GET", f"/api/jobs/{job}/text")[2] or {}).get("translated_text") or ""
    finally:
        srv.stop()
    cols, n_before, _ = cache_columns(app)
    check("the older version's cache: entries, no last_used yet", n_before > 0 and "last_used" not in cols, (cols, n_before))

    print("\n=== git pull and a restart ===", flush=True)
    r = git(app, "pull", "--ff-only")
    check("git pull: fast-forward, no conflict", r.returncode == 0
          and git(app, "rev-parse", "HEAD").stdout == git(upstream, "rev-parse", "HEAD").stdout, r.stderr[-300:])
    check("git status clean (data, settings and temp are not tracked)", git(app, "status", "--porcelain").stdout.strip() == "",
          git(app, "status", "--porcelain").stdout[:200])
    srv = Server(app, WORK / "new.log")
    try:
        cols, n_after, nulls = cache_columns(app)
        check("the cache came through, with last_used for every entry", "last_used" in cols and n_after == n_before
              and nulls == 0, (cols, n_before, n_after, nulls))
        st, _, js, _ = srv.req("GET", f"/api/status/{job}")
        check("the job came through, ⬇️ Ready", st == 200 and js.get("status") == "done" and js.get("has_output") is True,
              (st, js and js.get("status")))
        after_text = (srv.req("GET", f"/api/jobs/{job}/text")[2] or {}).get("translated_text") or ""
        check("its translation unchanged", after_text == before_text and has_greek(after_text), after_text[:120])
        st, _, _, pdf = srv.req("GET", f"/api/download/{job}?format=pdf")
        check("its PDF downloads", st == 200 and pdf[:4] == b"%PDF", st)
        st, _, o, _ = srv.req("GET", "/api/admin/storage")
        check("💾 Storage on the upgraded server", st == 200 and o["cache"]["entries"] == n_after, (st, o and o.get("cache")))
        st, _, rep, _ = srv.req("POST", "/api/admin/cache/clean", {})
        check("the cleanup keeps the older version's entries (the same engines)", st == 200 and rep["removed_entries"] == 0,
              rep and rep.get("removed"))
        translate(srv, job)
        js, _ = wait_job(srv, job)
        hits = srv.log_text().count("directly from SQLite cache")
        check("translated again: done, from the cache", js.get("status") == "done" and hits > 0, (js.get("status"), hits))
        check("no error in the server log", "Traceback (most recent call last)" not in srv.log_text(), "")
    finally:
        srv.stop()
finally:
    print("work deleted:", remove(WORK), flush=True)
ok = summary(T0)
sys.exit(0 if ok else 1)
