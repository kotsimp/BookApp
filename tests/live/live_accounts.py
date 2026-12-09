"""
live_accounts.py - BookApp with user accounts (BOOKAPP_AUTH=1), on an isolated copy: an administrator made with the
server's command, two users made in the app (each choosing their own password at the first sign-in), each user's own
Gemini key (a real one, never printed): nobody else sees or uses it; each user's books, catalogue and its choice;
💾 Storage for administrators only; the page for a user and for an administrator in Chrome.
Run: python tests/live/live_accounts.py
"""
import asyncio
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from livelib import (Server, check, copy_app, docx_bytes, has_greek, login, new_user, real_keys, remove,  # noqa: E402
                     summary, translate, upload, wait_job)
from livebrowser import chrome  # noqa: E402

T0 = time.time()
PW = "a long admin password 1"
PARA = ("The keeper of the old lighthouse climbed its narrow stairs every evening before the sun went down, and from "
        "the top he watched the fishing boats come home one by one across the grey water. ")

keys = real_keys()
if not check("a real Gemini key is there (config/settings.json)", len(keys) >= 1, len(keys)):
    sys.exit(1)
KEY = keys[-1]
WORK, APP = copy_app("accounts", {})
r = subprocess.run([sys.executable, "-m", "backend.auth", "create-admin", "admin", "--password-stdin"], cwd=APP,
                   input=PW + "\n", capture_output=True, text=True)
check("an administrator made with the server's command", r.returncode == 0, r.stderr[-300:])
srv = Server(APP, WORK / "server.log", auth=True)
try:
    st, _, js, _ = srv.req("GET", "/api/status/00000000-0000-0000-0000-000000000000")
    check("signed out: refused (401)", st == 401, st)
    admin = login(srv, "admin", PW)
    anna = new_user(srv, admin, "anna", "anna long password 1")
    bob = new_user(srv, admin, "bob", "bob long password 2")
    check("two users made, each with their own password", bool(anna and bob), "")

    print("\n=== Each user's own Gemini key ===", flush=True)
    st, _, js, _ = srv.req("POST", "/api/gemini/pool", {"keys": [KEY]}, cookie=anna)
    check("anna saves her key", st == 200 and js["keys_count"] == 1, (st, js and js.get("keys_count")))
    tail = KEY[-4:]
    for who, cookie in (("bob", bob), ("the administrator", admin)):
        st, _, pool, raw = srv.req("GET", "/api/gemini/pool", cookie=cookie)
        check(f"{who}: no key of anna's, not even masked", st == 200 and pool["total_keys"] == 0
              and tail not in raw.decode("utf-8"), (st, pool and pool.get("total_keys")))
        settings = srv.req("GET", "/api/settings", cookie=cookie)[3].decode("utf-8")
        check(f"{who}: anna's key in no settings answer", tail not in settings, "")
    mine = srv.req("GET", "/api/gemini/pool", cookie=anna)[2]
    check("anna sees her own key, masked", mine["total_keys"] == 1 and "..." in mine["slots"][0]["masked_key"]
          and KEY not in json.dumps(mine), mine.get("total_keys"))

    print("\n=== Each user's books ===", flush=True)
    job = upload(srv, "Anna Keeper.docx", docx_bytes([PARA * 2] * 3), cookie=anna)
    translate(srv, job, cookie=anna)
    js, steps = wait_job(srv, job, cookie=anna)
    check("anna's AI translation (her key): done", js.get("status") == "done" and "free engine" not in (js.get("current_step") or ""),
          (js.get("status"), js.get("current_step"), js.get("error")))
    text = (srv.req("GET", f"/api/jobs/{job}/text", cookie=anna)[2] or {}).get("translated_text") or ""
    check("anna's translation in Greek", has_greek(text), text[:200])
    check("bob cannot open anna's job (404)", srv.req("GET", f"/api/status/{job}", cookie=bob)[0] == 404, "")
    check("bob's Session History without it", job not in [r["job_id"] for r in srv.req("GET", "/api/jobs", cookie=bob)[2]], "")
    rows = srv.req("GET", "/api/jobs?scope=all", cookie=admin)[2]
    check("the administrator sees it, with anna's name", any(r["job_id"] == job and r.get("owner_name") == "anna" for r in rows),
          [(r["job_id"][:8], r.get("owner_name")) for r in rows])
    bjob = upload(srv, "Bob Keeper.docx", docx_bytes([PARA] * 2), cookie=bob)
    translate(srv, bjob, cookie=bob, quota_behavior="fallback")
    js, _ = wait_job(srv, bjob, cookie=bob)
    check("bob without a key: AI Polish ticked, the free engine translates it and says so (anna's key unused)",
          js.get("status") == "done" and "no Gemini key" in (js.get("current_step") or ""), (js.get("status"), js.get("current_step")))

    print("\n=== 💾 Storage: administrators only ===", flush=True)
    for method, path, body in (("GET", "/api/admin/storage", None), ("PUT", "/api/admin/cache", {"max_days": 1, "max_mb": 1}),
                               ("POST", "/api/admin/cache/clean", {"all": True})):
        check(f"a user: {method} {path} refused (403)", srv.req(method, path, body, cookie=anna)[0] == 403, "")
    st, _, o, _ = srv.req("GET", "/api/admin/storage", cookie=admin)
    users = {u["user"]: u for u in (o or {}).get("users", []) if u["kind"] == "user"}
    check("the administrator: a row for anna and for bob", st == 200 and users.get("anna", {}).get("jobs") == 1
          and users.get("bob", {}).get("jobs") == 1, (st, list(users)))

    print("\n=== Each user's catalogue ===", flush=True)
    a_path = srv.req("POST", "/api/connections/opds", {}, cookie=anna)[2]["path"]
    b_path = srv.req("POST", "/api/connections/opds", {}, cookie=bob)[2]["path"]
    ids = lambda p: re.findall(r"<id>urn:uuid:([0-9a-f-]+)</id>", srv.req("GET", p)[3].decode("utf-8"))  # noqa: E731
    check("anna's catalogue: her book only", ids(a_path) == [job], ids(a_path))
    check("bob's catalogue: his book only", ids(b_path) == [bjob], ids(b_path))
    srv.req("PUT", "/api/connections/catalogue", {"source": "library"}, cookie=anna)
    check("anna: the Library only; bob's choice untouched",
          ids(a_path) == [] and ids(b_path) == [bjob]
          and srv.req("GET", "/api/connections", cookie=bob)[2]["opds"]["source"] == "all", "")
    check("the catalogue needs no sign-in, a wrong link 404", srv.req("GET", "/opds/not-a-real-token/")[0] == 404, "")

    print("\n=== The page: a user and an administrator ===", flush=True)

    async def page():
        async with chrome(WORK / "chrome") as b:
            for who, cookie, shown in (("a user", anna, False), ("the administrator", admin, True)):
                await b.cdp("Network.setCookie", name="bookapp_session", value=cookie, url=srv.base + "/")
                await b.go(srv.base + "/")
                disp = await b.js("getComputedStyle(document.getElementById('btn-storage')).display")
                check(f"{who}: the 💾 button {'shown' if shown else 'hidden'}", (disp != "none") == shown, disp)
                users_btn = await b.js("getComputedStyle(document.getElementById('auth-users-btn')).display")
                check(f"{who}: 👥 Users {'shown' if shown else 'hidden'}", (users_btn != "none") == shown, users_btn)
            await b.js("openUsersModal()")
            names = await b.wait("(() => { const t = document.body.innerText; "
                                 "return t.includes('anna') && t.includes('bob') ? 1 : 0; })()", 20)
            check("the administrator's 👥 Users lists anna and bob", names == 1, names)
            check("no script errors on the page", not b.errors, b.errors[:3])
    asyncio.run(page())
    check("no error in the server log", "Traceback (most recent call last)" not in srv.log_text(),
          re.findall(r"Traceback.*\n.*\n.*\n.*", srv.log_text())[:1])
finally:
    srv.stop()
    print("work deleted:", remove(WORK), flush=True)
ok = summary(T0)
sys.exit(0 if ok else 1)
