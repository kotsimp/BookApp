"""
live_features.py - The features the core check leaves out, on an isolated copy with the real Gemini keys (never
printed): the batch queue (three books, one with the 🏆 2nd AI pass) and its ZIP, the bilingual edition, Book Insights
(a summary, a question to the book, an export), the series' Book Insights, backup and restore into another server,
and the Claude / OpenAI window (keys that do not exist: refused by the companies, nothing charged).
Run: python tests/live/live_features.py
"""
import asyncio
import io
import json
import re
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from livebooks import BOOK_ONE, BOOK_TWO, STORY_EN  # noqa: E402
from livelib import (Server, check, copy_app, docx_bytes, has_greek, real_keys, remove, summary, upload,  # noqa: E402
                     wait_until)
from livebrowser import chrome  # noqa: E402

T0 = time.time()


def greek_in(obj, at_least=80) -> bool:
    return has_greek(json.dumps(obj, ensure_ascii=False), at_least)


def insight_task(task_id, timeout=900):
    return wait_until(srv, f"/api/insights/tasks/{task_id}", lambda js: js.get("status") in ("done", "error"), timeout)


keys = real_keys()
if not check("the real Gemini keys are there (config/settings.json)", len(keys) >= 1, len(keys)):
    sys.exit(1)
WORK, APP = copy_app("features", {"gemini_api_keys": keys})
srv = Server(APP, WORK / "server.log")
restore_work, restore_srv = None, None
try:
    print("\n=== The batch queue (one book with the 🏆 2nd AI pass) ===", flush=True)
    one = upload(srv, "Kerran Point 1.docx", docx_bytes(BOOK_ONE))
    two = upload(srv, "Kerran Point 2.docx", docx_bytes(BOOK_TWO))
    short = upload(srv, "Keeper.docx", docx_bytes(STORY_EN))
    for job, extra in ((one, {}), (two, {"max_quality": True}), (short, {})):
        st, _, _, content = srv.req("POST", "/api/queue/add", {
            "job_id": job, "source_lang": "english", "target_lang": "greek", "output_format": "pdf",
            "layout_mode": "standard", "ai_polish": True, "quota_behavior": "wait", **extra})
        check(f"queued: {job[:8]}", st == 200, content[:200])
    check("the queue starts", srv.req("POST", "/api/queue/start", {})[0] == 200, "")
    q = wait_until(srv, "/api/queue", lambda js: bool(js.get("items")) and all(
        i.get("status") in ("done", "error") for i in js["items"]), timeout=1800, every=2)
    states = {i["job_id"]: i.get("status") for i in q.get("items", [])}
    check("every queued book done", states and all(s == "done" for s in states.values()), states)
    st, _, _, zipped = srv.req("GET", "/api/queue/download-all")
    names = zipfile.ZipFile(io.BytesIO(zipped)).namelist() if st == 200 and zipped[:2] == b"PK" else []
    check("⬇️ the queue's ZIP holds the three books", len([n for n in names if n.lower().endswith(".pdf")]) == 3, (st, names))
    js = srv.req("GET", f"/api/status/{two}")[2] or {}
    rep = js.get("revision_report") or {}
    check("🏆 the 2nd AI pass ran and kept a good result", rep.get("status") in ("revised", "verified_clean"), rep)
    check("…and the book says nothing went wrong", not (js.get("current_step") or "").startswith("⚠"), js.get("current_step"))
    text = (srv.req("GET", f"/api/jobs/{two}/text")[2] or {}).get("translated_text") or ""
    check("the revised book: Greek", has_greek(text, 500) and "Marta" not in text, text[:160])

    print("\n=== The bilingual edition ===", flush=True)
    for fmt, magic in (("epub", b"PK"), ("pdf", b"%PDF"), ("docx", b"PK")):
        st, _, _, data = srv.req("GET", f"/api/download/{one}/bilingual?format={fmt}")
        check(f"🔀 bilingual {fmt.upper()}", st == 200 and data[:len(magic)] == magic and len(data) > 3000, (st, data[:12]))

    print("\n=== Book Insights ===", flush=True)
    st, _, a, _ = srv.req("GET", f"/api/insights/{one}/analysis")
    check("the analysis: long enough for a summary", st == 200 and a.get("can_summary") is True, (st, a))
    st, _, stats, _ = srv.req("GET", f"/api/insights/{one}/stats")
    check("📊 the book at a glance (no Gemini request)", st == 200 and isinstance(stats, dict) and stats, st)
    st, _, t, content = srv.req("POST", "/api/insights/generate", {"job_id": one, "insight_type": "summary",
                                                                  "language": "greek"})
    task = insight_task(t["task_id"]) if st == 200 else {}
    check("a summary in Greek", task.get("status") == "done" and greek_in(task.get("result")),
          (st, task.get("status"), task.get("error"), content[:200]))
    st, _, t, content = srv.req("POST", "/api/insights/ask", {"job_id": one,
                                                             "question": "Ποιος βρήκε ότι οι χάρτες είχαν λάθος;"})
    task = insight_task(t["task_id"]) if st == 200 else {}
    answer = json.dumps(task.get("result"), ensure_ascii=False)
    check("a question to the book: answered from it", task.get("status") == "done" and re.search("Μάρτα|Marta", answer),
          (task.get("status"), task.get("error"), answer[:300]))
    st, _, ex, content = srv.req("POST", "/api/insights/export", {"job_id": one, "insight_type": "summary",
                                                                 "language": "greek", "format": "pdf"})
    pdf = srv.req("GET", ex["url"])[3] if st == 200 else b""
    check("the summary exported as PDF", pdf[:4] == b"%PDF", (st, content[:200]))

    print("\n=== The series' Book Insights ===", flush=True)
    st, _, s, content = srv.req("POST", "/api/series", {"name": "Kerran Point"})
    sid = (s or {}).get("id") or ((s or {}).get("series") or {}).get("id")
    check("📚 a series made", st == 200 and sid, content[:200])
    for job, pos in ((one, 1), (two, 2)):
        check(f"book {pos} in the series", srv.req("PUT", f"/api/jobs/{job}/series", {"series_id": sid, "position": pos})[0] == 200, "")
    st, _, t, content = srv.req("POST", "/api/insights/series/generate", {"series_id": sid, "insight_type": "series_summary",
                                                                         "language": "greek"})
    task = insight_task(t["task_id"], timeout=1500) if st == 200 else {}
    check("the series' summary, from both books", task.get("status") == "done" and greek_in(task.get("result"), 200),
          (st, task.get("status"), task.get("error"), content[:200]))

    print("\n=== Backup and restore into another server ===", flush=True)
    st, _, b, content = srv.req("POST", "/api/backup", {"include_audio": False})
    check("a backup starts with every book", st == 200 and b.get("books") == 3, content[:200])
    done = wait_until(srv, f"/api/backup/{b['task_id']}", lambda js: js.get("state") in ("done", "error"), 600)
    check("the backup made", done.get("state") == "done", done)
    st, _, _, backup_zip = srv.req("GET", f"/api/backup/{b['task_id']}/download")
    check("the backup downloads (a ZIP)", st == 200 and backup_zip[:2] == b"PK", st)
    restore_work, restore_app = copy_app("features-restore", {})
    restore_srv = Server(restore_app, restore_work / "server.log")
    st, _, r, content = restore_srv.req("POST", "/api/backup/restore", raw=backup_zip, ctype="application/zip")
    check("the restore starts", st == 200 and r.get("task_id"), content[:200])
    done = wait_until(restore_srv, f"/api/backup/{r['task_id']}", lambda js: js.get("state") in ("done", "error"), 600)
    check("the restore done", done.get("state") == "done", done)
    rows = {row["file_name"]: row for row in restore_srv.req("GET", "/api/jobs")[2] or []}
    check("the three books on the new server", {"Kerran Point 1.docx", "Kerran Point 2.docx", "Keeper.docx"} <= set(rows),
          list(rows))
    moved = rows.get("Kerran Point 1.docx") or {}
    st, _, _, pdf = restore_srv.req("GET", f"/api/download/{moved.get('job_id')}?format=pdf")
    check("a restored translation: ⬇️ Ready and downloads", moved.get("has_output") and st == 200 and pdf[:4] == b"%PDF",
          (moved.get("has_output"), st))

    print("\n=== Claude and OpenAI (keys that do not exist: nothing charged) ===", flush=True)
    for engine, fake in (("anthropic", "sk-ant-api03-" + "Fake" * 20), ("openai", "sk-proj-" + "Fake" * 20)):
        st, _, r, content = srv.req("POST", "/api/ai/check-key", {"engine": engine, "key": fake}, timeout=60)
        # the company's reason, never the key (OpenAI's own words show it masked: sk-proj-****…the last 4)
        check(f"{engine}: the company refuses the key, with its reason", st == 200 and r.get("ok") is False
              and r.get("message") and fake not in r["message"]
              and not re.search(r"sk-(?:ant-api03|proj)-[A-Za-z0-9]{8,}", r["message"]), (st, content[:200]))

    async def page():
        async with chrome(WORK / "chrome") as b:
            await b.size(1280, 900)
            await b.go(srv.base + "/")
            await b.js("setUiLanguage('el'); openApiKeyModal()")
            radios = await b.wait("document.querySelectorAll('input[name=\"ai-engine\"]').length", 20)
            check("🔑 the engine choice: Gemini, Claude, OpenAI", radios == 3, radios)
            await b.js("document.querySelector('input[name=\"ai-engine\"][value=\"anthropic\"]').click()")
            shown = await b.wait("getComputedStyle(document.getElementById('ai-engine-anthropic')).display !== 'none' "
                                 "&& getComputedStyle(document.getElementById('ai-engine-warning')).display !== 'none'", 10)
            check("Claude chosen: its key and model fields, and the cost warning", shown is True, shown)
            check("no script errors on the page", not b.errors, b.errors[:3])
    asyncio.run(page())
    check("no error in the server log", "Traceback (most recent call last)" not in srv.log_text(),
          re.findall(r"Traceback.*\n.*\n.*\n.*", srv.log_text())[:1])
finally:
    srv.stop()
    if restore_srv:
        restore_srv.stop()
    print("work deleted:", remove(WORK), restore_work is None or remove(restore_work), flush=True)
ok = summary(T0)
sys.exit(0 if ok else 1)
