"""
live_core.py - BookApp end to end, without user accounts, on an isolated copy with the real Gemini keys (never
printed), Google's free engine and Microsoft's voices, and the page in headless Chrome:
  translations (the free engine; AI page by page; AI EPUB -> EPUB in place), the second chance (a passage Gemini
  blocks, a paragraph handed back in English: inject.py), an audiobook, Session History and its downloads, 💾 Storage
  and the cache's cleanup, the e-reader catalogue (translations and Library, the Library only, a Library book's
  download), reading-position sync, Cancel, and the page (Greek, English, a phone).
Run: python tests/live/live_core.py   (or tests/live/run_live.py for every live check)
"""
import asyncio
import hashlib
import io
import re
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from livelib import (WORK_ROOT, Server, check, copy_app, docx_bytes, epub_bytes, has_greek, real_keys,  # noqa: E402
                     remove, summary, translate, upload, wait_job)
from livebrowser import chrome  # noqa: E402

T0 = time.time()
SHOTS = WORK_ROOT / "shots"
PARA = ("The keeper of the old lighthouse climbed its narrow stairs every evening before the sun went down, and from "
        "the top he watched the fishing boats come home one by one across the grey water. ")
ODD = ("That winter a stranger named Quillisande came to the village with a sealed letter, and nobody dared to ask him "
       "what it said, because his eyes were as cold as the sea in January. ")
GREEK = ("Ο φύλακας του φάρου ανέβαινε κάθε βράδυ τη στενή σκάλα πριν δύσει ο ήλιος. Από την κορυφή κοίταζε τις "
         "βάρκες να γυρίζουν στο λιμάνι, μία μία, πάνω στο γκρίζο νερό.")


def mode(m):
    MODE.write_text(m, encoding="utf-8")
    COUNTS.write_text("{}", encoding="utf-8")


def counts():
    import json
    return json.loads(COUNTS.read_text(encoding="utf-8")) if COUNTS.exists() else {}


def text_of(job):
    js = srv.req("GET", f"/api/jobs/{job}/text")[2] or {}
    return js.get("translated_text") or ""


def no_free_note(step):
    return "free engine" not in (step or "")


keys = real_keys()
if not check("the real Gemini keys are there (config/settings.json)", len(keys) >= 1, len(keys)):
    sys.exit(summary(T0) and 0 or 1)
SHOTS.mkdir(parents=True, exist_ok=True)
WORK, APP = copy_app("core", {"gemini_api_keys": keys}, {"live_inject.py": HERE / "inject.py"})
MODE, COUNTS = WORK / "inject_mode", WORK / "inject_mode.json"
mode("ok")
srv = Server(APP, WORK / "server.log", boot="import live_inject", env={"INJECT_MODE_FILE": str(MODE)})
jobs = {}
try:
    print("\n=== The page and the free engine ===", flush=True)
    st, _, _, body = srv.req("GET", "/")
    check("the page loads, with 💾 Storage", st == 200 and b'id="btn-storage"' in body, st)
    job = jobs["free"] = upload(srv, "Keeper Free.docx", docx_bytes([PARA * 2] * 3))
    translate(srv, job, ai_polish=False)
    js, steps = wait_job(srv, job)
    check("the free engine: done", js.get("status") == "done", (js.get("status"), js.get("error"), steps[-3:]))
    check("the free engine: Greek", has_greek(text_of(job)), text_of(job)[:200])
    st, _, _, pdf = srv.req("GET", f"/api/download/{job}?format=pdf")
    check("its PDF downloads", st == 200 and pdf[:4] == b"%PDF", (st, pdf[:20]))

    print("\n=== AI translation, page by page (DOCX -> PDF) ===", flush=True)
    job = jobs["ai_pdf"] = upload(srv, "Keeper AI.docx", docx_bytes([PARA * 2] * 4))
    translate(srv, job)
    js, steps = wait_job(srv, job)
    check("AI: done, no free-engine note", js.get("status") == "done" and no_free_note(js.get("current_step")),
          (js.get("status"), js.get("current_step"), js.get("error")))
    t = text_of(job)
    check("AI: Greek, no English left", has_greek(t) and "lighthouse" not in t, t[:200])
    check("AI: ⬇️ Ready", js.get("has_output") is True, js.get("has_output"))

    print("\n=== AI translation in place (EPUB -> EPUB) ===", flush=True)
    job = jobs["ai_epub"] = upload(srv, "Keeper.epub", epub_bytes("Keeper", [PARA * 2] * 4))
    translate(srv, job, output_format="epub")
    js, steps = wait_job(srv, job)
    check("EPUB in place: done, no free-engine note", js.get("status") == "done" and no_free_note(js.get("current_step")),
          (js.get("status"), js.get("current_step"), js.get("error")))
    st, _, _, data = srv.req("GET", f"/api/download/{job}?format=epub")
    html = ""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            html = " ".join(z.read(n).decode("utf-8", "ignore") for n in z.namelist() if n.endswith((".xhtml", ".html")))
    except zipfile.BadZipFile:
        pass
    check("the EPUB: Greek, no English paragraph", has_greek(html) and "narrow stairs" not in html, (st, html[:200]))

    print("\n=== The second chance ===", flush=True)
    job = jobs["second_pdf"] = upload(srv, "Keeper Second.docx", docx_bytes([PARA * 3] * 3 + [ODD * 2] + [PARA * 3] * 3))
    mode("block-first")
    translate(srv, job)
    js, steps = wait_job(srv, job)
    c = counts()
    check("blocked first, asked again", c.get("blocked", 0) >= 1 and c.get("second", 0) >= 1, c)
    check("the job said it asks Gemini again", any(s.startswith("🔁 Asking Gemini again") for s in steps), steps[-4:])
    check("done, no free-engine note (Gemini's now)", js.get("status") == "done" and no_free_note(js.get("current_step")),
          (js.get("status"), js.get("current_step")))
    check("the log: the page translated again", "Second chance: 1 of 1 page(s) translated again by Gemini." in srv.log_text(),
          re.findall(r"Second chance: .*", srv.log_text())[-2:])
    job = jobs["second_epub"] = upload(srv, "Keeper Copied.epub", epub_bytes("Copied", [PARA * 2] * 3 + [ODD * 2] + [PARA * 2] * 3))
    mode("copy-first")
    translate(srv, job, output_format="epub")
    js, steps = wait_job(srv, job)
    c = counts()
    check("a paragraph handed back in English: refused, asked again", c.get("copied", 0) >= 1 and c.get("second", 0) >= 1, c)
    check("done, no free-engine note", js.get("status") == "done" and no_free_note(js.get("current_step")),
          (js.get("status"), js.get("current_step")))
    st, _, _, data = srv.req("GET", f"/api/download/{job}?format=epub")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        html = " ".join(z.read(n).decode("utf-8", "ignore") for n in z.namelist() if n.endswith((".xhtml", ".html")))
    check("the EPUB: the paragraph in Greek", "sealed letter" not in html and has_greek(html), html[:200])
    mode("ok")

    print("\n=== An audiobook (Microsoft's voices) ===", flush=True)
    job = jobs["audio"] = upload(srv, "Ο Φάρος.docx", docx_bytes([GREEK] * 3))
    st, _, _, content = srv.req("POST", "/api/audiobook", {"job_id": job, "language": "greek",
                                                          "voice_name": "Nestoras (Male)"})
    check("the audiobook starts", st == 200, content[:200])
    js, steps = wait_job(srv, job, timeout=900)
    check("the audiobook: done, ⬇️ Ready", js.get("status") == "done" and js.get("has_output") is True,
          (js.get("status"), js.get("error"), steps[-3:]))
    st, _, _, mp3 = srv.req("GET", f"/api/download/{job}?format=mp3")
    check("its MP3 downloads", st == 200 and len(mp3) > 20000, (st, len(mp3)))

    print("\n=== Session History ===", flush=True)
    rows = {r["job_id"]: r for r in (srv.req("GET", "/api/jobs")[2] or [])}
    check("every job listed", set(jobs) and all(j in rows for j in jobs.values()), list(rows)[:3])
    check("each finished job ⬇️ Ready", all(rows[j]["has_output"] for j in jobs.values() if rows[j]["status"] == "done"),
          {k: (rows[j]["status"], rows[j]["has_output"]) for k, j in jobs.items()})

    print("\n=== 💾 Storage and the translation cache ===", flush=True)
    st, _, o, _ = srv.req("GET", "/api/admin/storage")
    check("the overview: one row, every job", st == 200 and len(o["users"]) == 1 and o["users"][0]["kind"] == "everyone"
          and o["users"][0]["jobs"] >= len(jobs), (st, (o or {}).get("users")))
    check("the cache holds the AI's answers", (o or {}).get("cache", {}).get("entries", 0) > 0, (o or {}).get("cache"))
    st, _, r, _ = srv.req("POST", "/api/admin/cache/clean", {})
    check("🧹 Clean now: nothing of today's removed", st == 200 and r["removed_entries"] == 0, (st, r))
    check("the limits saved, a bad one refused", srv.req("PUT", "/api/admin/cache", {"max_days": 180, "max_mb": 500})[0] == 200
          and srv.req("PUT", "/api/admin/cache", {"max_days": -3, "max_mb": 500})[0] == 400, "")

    print("\n=== The e-reader catalogue ===", flush=True)
    path = srv.req("POST", "/api/connections/opds", {})[2]["path"]

    def listed():
        return re.findall(r"<id>urn:uuid:([0-9a-f-]+)</id>", srv.req("GET", path)[3].decode("utf-8"))
    ids = listed()
    check("translations and Library: the AI translations listed",
          all(jobs[k] in ids for k in ("ai_pdf", "ai_epub", "free")), ids)
    check("the choice saved: the Library only", srv.req("PUT", "/api/connections/catalogue", {"source": "library"})[0] == 200
          and srv.req("GET", "/api/connections")[2]["opds"]["source"] == "library", "")
    check("the Library only: no Session History translation", not listed(), listed())
    st, _, lb, content = srv.req("POST", "/api/library/books/from-job", {"job_id": jobs["ai_pdf"], "format": "epub"})
    check("a translation put in the 🏛️ Library", st == 200, content[:200])
    feed = srv.req("GET", path)[3].decode("utf-8")
    hrefs = re.findall(r'href="([^"]*/library/[^"/]+/[^"]+)"', feed)
    check("the Library only: that book listed", len(hrefs) == 1, hrefs)
    if hrefs:
        st, _, _, book = srv.req("GET", hrefs[0].replace("&amp;", "&"))
        check("the Library book downloads", st == 200 and book[:2] == b"PK", (st, book[:10]))
    srv.req("PUT", "/api/connections/catalogue", {"source": "all"})
    check("back to translations and Library", jobs["ai_pdf"] in listed(), "")

    print("\n=== Reading-position sync (KOReader / Readest) ===", flush=True)
    sync = srv.req("POST", "/api/connections/sync", {})[2]
    key = hashlib.md5(sync["password"].encode("utf-8")).hexdigest()
    who = {"x-auth-user": sync.get("username") or "reader", "x-auth-key": key}
    check("sync: signed in", srv.req("GET", "/kosync/users/auth", headers=who)[0] == 200, "")
    check("sync: a wrong password refused", srv.req("GET", "/kosync/users/auth",
                                                    headers={**who, "x-auth-key": "0" * 32})[0] == 401, "")
    doc = hashlib.md5(b"live").hexdigest()
    st, _, _, _ = srv.req("PUT", "/kosync/syncs/progress", {"document": doc, "percentage": 0.37,
                                                          "progress": "/body/DocFragment[3]", "device": "live"},
                          headers=who)
    back = srv.req("GET", f"/kosync/syncs/progress/{doc}", headers=who)[2] or {}
    check("sync: a position saved and read back", st == 200 and abs(float(back.get("percentage") or 0) - 0.37) < 1e-6, back)

    print("\n=== Cancel ===", flush=True)
    job = upload(srv, "Keeper Long.docx", docx_bytes([PARA * 4] * 60))
    translate(srv, job)
    time.sleep(6)
    st, _, r, _ = srv.req("POST", f"/api/jobs/{job}/cancel", {})
    js, _ = wait_job(srv, job, timeout=90)
    check("a running translation cancelled", js.get("status") == "cancelled", (st, r, js.get("status")))
    st, _, r, _ = srv.req("POST", f"/api/jobs/{jobs['ai_pdf']}/cancel", {})
    check("Cancel on a finished book: still done", (r or {}).get("status") == "done"
          and srv.req("GET", f"/api/status/{jobs['ai_pdf']}")[2]["status"] == "done", r)

    print("\n=== The page in Chrome ===", flush=True)

    async def page():
        async with chrome(WORK / "chrome") as b:
            await b.size(1280, 900)
            await b.go(srv.base + "/")
            await b.js("setUiLanguage('el')")
            n = await b.wait("document.querySelectorAll('#history-grid .history-item, .history-item').length", 20)
            check("Session History lists the books", (n or 0) >= len(jobs), n)
            await b.js("document.getElementById('btn-storage').click()")
            rows = await b.wait("document.querySelectorAll('#storage-users tbody tr').length", 20)
            check("💾 Storage opens, its table filled", rows == 1, rows)
            await b.shot(SHOTS / "core_storage_el.png")
            await b.js("closeStorageModal(); openDevicesModal()")
            src = await b.wait("(() => { const s = document.getElementById('opds-source'); "
                               "return s && document.getElementById('devices-modal').style.display === 'flex' ? s.value : null; })()", 20)
            check("📲 Devices: the catalogue's choice shown", src == "all", src)
            await b.js("closeDevicesModal(); setUiLanguage('en')")
            await asyncio.sleep(1)
            label = await b.js("document.getElementById('btn-storage').innerText.replace(/\\s+/g, ' ').trim()")
            check("in English: 💾 Storage", label == "💾 Storage", label)
            await b.size(390, 844, mobile=True)
            await asyncio.sleep(1.5)
            geo = await b.js("(() => { const t = [...document.querySelectorAll('.tab-nav .tab-btn:not(.tab-btn-tool)')]"
                             ".map(x => Math.round(x.getBoundingClientRect().top)); "
                             "return [document.documentElement.scrollWidth, [...new Set(t)].length]; })()")
            check("a phone: nothing wider than the screen, the four tabs in one row", geo[0] <= 392 and geo[1] == 1, geo)
            # the UI/UX pass: the top bar's icons in one row (ΕΛ | EN sit a few pixels lower in their pill: the same row),
            # the work on the first screen, the history in the page's language
            lay = await b.js("(() => { const tops = [...document.querySelectorAll('.top-bar button')].filter(x => x.offsetParent)"
                             ".map(x => Math.round(x.getBoundingClientRect().top)); "
                             "const card = document.querySelector('.tab-content.active .card'); "
                             "const hist = document.getElementById('history-grid').innerText; "
                             "const rows = tops.sort((x, y) => x - y).filter((t, i, a) => i === 0 || t - a[i - 1] > 10).length; "
                             "return [rows, Math.round(card.getBoundingClientRect().top), window.innerHeight, "
                             "/Complete/.test(hist) && /Ready/.test(hist) && !/\\bdone\\b/.test(hist)]; })()")
            check("a phone: the top bar in one row, the upload card on the first screen", lay[0] == 1 and lay[1] < lay[2] * 0.8,
                  lay)
            check("Session History in the page's language (Translation · ✅ Complete, ⬇️ Ready)", lay[3], lay)
            await b.shot(SHOTS / "core_phone_en.png")
            check("no script errors on the page", not b.errors, b.errors[:3])
    asyncio.run(page())
    check("no error in the server log", "Traceback (most recent call last)" not in srv.log_text(),
          re.findall(r"Traceback.*\n.*\n.*\n.*", srv.log_text())[:1])
finally:
    srv.stop()
    print("work deleted:", remove(WORK), flush=True)
ok = summary(T0)
sys.exit(0 if ok else 1)
