"""
live_languages.py - The six languages besides English and Greek, on an isolated copy with the real Gemini keys (never
printed): all eight turned on; a story translated by AI from English into French, German, Spanish, Italian, Portuguese
and Russian (each recognised in its language, with its typography: French spaces and « », Russian « »); French and
German books recognised at upload and translated (into Greek, into English); an audiobook in German.
Run: python tests/live/live_languages.py
"""
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from livebooks import STORY_DE, STORY_EN, STORY_FR  # noqa: E402
from livelib import (Server, check, copy_app, docx_bytes, real_keys, remove, summary, translate, upload,  # noqa: E402
                     upload_full, wait_job)

T0 = time.time()
ALL = ["english", "greek", "french", "german", "spanish", "italian", "portuguese", "russian"]
TARGETS = ["french", "german", "spanish", "italian", "portuguese", "russian"]


def text_of(job):
    return srv.req("GET", f"/api/jobs/{job}/text")[2] or {}


keys = real_keys()
if not check("the real Gemini keys are there (config/settings.json)", len(keys) >= 1, len(keys)):
    sys.exit(1)
WORK, APP = copy_app("languages", {"gemini_api_keys": keys})
srv = Server(APP, WORK / "server.log")
try:
    st, _, _, content = srv.req("POST", "/api/settings", {"enabled_languages": ALL})
    check("🌍 all eight languages turned on", st == 200, content[:200])

    print("\n=== English into the six other languages ===", flush=True)
    jobs = {}
    for lang in TARGETS:
        jobs[lang] = upload(srv, f"Keeper {lang}.docx", docx_bytes(STORY_EN))
        translate(srv, jobs[lang], target_lang=lang, output_format="epub")
    for lang, job in jobs.items():
        js, steps = wait_job(srv, job)
        t = text_of(job)
        text = t.get("translated_text") or ""
        check(f"{lang}: done, recognised as {lang}", js.get("status") == "done" and t.get("translated_language") == lang,
              (js.get("status"), js.get("error"), t.get("translated_language"), text[:120]))
        check(f"{lang}: no English left", "lighthouse" not in text.lower() and "fishing boats" not in text.lower(), text[:160])
        if lang == "french":
            check("French: « » quotes and a space before ! ? : ;", "«" in text and re.search(r"[  ][!?:;»]", text),
                  text[:240])
        if lang == "russian":
            check("Russian: « » quotes", "«" in text, text[:240])
        st, _, _, epub = srv.req("GET", f"/api/download/{job}?format=epub")
        check(f"{lang}: its EPUB downloads", st == 200 and epub[:2] == b"PK", st)

    print("\n=== Books in another language ===", flush=True)
    for name, story, src, dst in (("Le phare.docx", STORY_FR, "french", "greek"),
                                  ("Der Leuchtturm.docx", STORY_DE, "german", "english")):
        up = upload_full(srv, name, docx_bytes(story * 3))
        check(f"{name}: recognised as {src} at upload", up.get("detected_language") == src and not up.get("language_disabled"),
              (up.get("detected_language"), up.get("language_disabled")))
        translate(srv, up["job_id"], source_lang=src, target_lang=dst)
        js, _ = wait_job(srv, up["job_id"])
        t = text_of(up["job_id"])
        check(f"{src} -> {dst}: done, in {dst}", js.get("status") == "done" and t.get("translated_language") == dst,
              (js.get("status"), js.get("error"), t.get("translated_language")))

    print("\n=== An audiobook in German ===", flush=True)
    job = upload(srv, "Der Wärter.docx", docx_bytes(STORY_DE * 2))
    st, _, _, content = srv.req("POST", "/api/audiobook", {"job_id": job, "language": "german",
                                                          "voice_name": "Christoph (Male)"})
    check("the German audiobook starts", st == 200, content[:200])
    js, steps = wait_job(srv, job, timeout=900)
    check("the German audiobook: done", js.get("status") == "done" and js.get("has_output") is True,
          (js.get("status"), js.get("error"), steps[-2:]))
    st, _, _, mp3 = srv.req("GET", f"/api/download/{job}?format=mp3")
    check("its MP3 downloads", st == 200 and len(mp3) > 20000, (st, len(mp3)))
    check("no error in the server log", "Traceback (most recent call last)" not in srv.log_text(),
          re.findall(r"Traceback.*\n.*\n.*\n.*", srv.log_text())[:1])
finally:
    srv.stop()
    print("work deleted:", remove(WORK), flush=True)
ok = summary(T0)
sys.exit(0 if ok else 1)
