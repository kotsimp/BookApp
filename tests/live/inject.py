"""
inject.py - Loaded before BookApp in a live check's server (copied into the app as live_inject.py): Gemini's answers
for the translation requests that hold the marker word are changed as the file INJECT_MODE_FILE says, the rest go to
the real Gemini:
  ok          nothing changed
  block-first Gemini's own SAFETY block on the first attempts (the second chance's requests, which carry the rule of a
              second attempt, go to the real Gemini)
  copy-first  the passages handed back as they were, in English, on the first attempts (EPUB/DOCX in place)
  block       the SAFETY block every time
Counts go to INJECT_MODE_FILE + '.json' (blocked, copied, second).
"""
import json
import os
from pathlib import Path

import backend.ai_polisher as ap

MARKER = "Quillisande"
_real = ap._call_gemini_api
_MODE = Path(os.environ["INJECT_MODE_FILE"])
_COUNTS = Path(str(_MODE) + ".json")


def _count(key):
    c = json.loads(_COUNTS.read_text(encoding="utf-8")) if _COUNTS.exists() else {}
    c[key] = c.get(key, 0) + 1
    _COUNTS.write_text(json.dumps(c), encoding="utf-8")


async def _changed(content, api_key, system, *a, **k):
    mode = _MODE.read_text(encoding="utf-8").strip() if _MODE.exists() else "ok"
    text = content or ""
    second = "ΔΕΥΤΕΡΗ ΠΡΟΣΠΑΘΕΙΑ" in (system or "") or "SECOND ATTEMPT" in (system or "")
    if second:
        _count("second")
    if MARKER in text and "<TEXT_TO_TRANSLATE>" in text:
        if mode == "copy-first" and not second and "⟦" in text:
            _count("copied")
            return text.split("<TEXT_TO_TRANSLATE>")[-1].split("</TEXT_TO_TRANSLATE>")[0].strip()
        if mode == "block" or (mode == "block-first" and not second):
            _count("blocked")
            raise ap._ContentBlockedError("Gemini returned no text (finishReason: SAFETY)")
    return await _real(content, api_key, system, *a, **k)


ap._call_gemini_api = _changed
