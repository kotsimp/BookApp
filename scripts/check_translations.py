"""
check_translations.py - Read-only check of finished translations: who translated each book (Gemini, or the free
engine standing in for it), whether the 2nd AI pass ran, and what each job reported. Nothing is written or changed.

On the server (Docker), in the BookApp folder:
    docker compose exec -T bookapp python - Potter < scripts/check_translations.py
Without Docker, in the BookApp folder:
    python scripts/check_translations.py Potter
The word picks the jobs whose file name contains it; without it, the last 10 translations.

For EPUB->EPUB and DOCX->DOCX it splits each book into the texts the app translates (with the app's own code) and
counts those the free engine translated while the job ran: it saves each of its translations in the translation
cache with the time. Books translated before the finished job reported it themselves can be checked this way too.
"""
import asyncio
import json
import logging
import re
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))  # the BookApp folder (also when the script comes in on stdin)
logging.disable(logging.WARNING)  # the app's own import-time log lines are not part of the report
try:
    sys.stdout.reconfigure(encoding="utf-8")  # 🏆 and Greek file names on any console
except (AttributeError, ValueError):
    pass

from backend.database import DB_PATH, compute_cache_key  # noqa: E402
from backend import format_preserver  # noqa: E402
from backend.ai_segment_translator import _batches, MAX_BATCH_CHARS  # noqa: E402

needle = (sys.argv[1] if len(sys.argv) > 1 else "").lower()
db = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)


def when(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if t else "?"


class _Collected(Exception):
    pass


async def units_of(path):
    """The texts the app sends for translation, collected by the app's own code (the output is never written)."""
    got = {}

    async def grab(units):
        got["units"] = list(units)
        raise _Collected()

    try:
        await format_preserver._translate_package(path, "/nonexistent/never-written", "english", "greek", None,
                                                  "literature", grab, "{current}/{total}")
    except _Collected:
        pass
    return got.get("units", [])


def free_engine_rows(units, src, tgt):
    rows = {}
    for u in units:
        r = db.execute("SELECT engine, created_at FROM translation_cache WHERE cache_key = ?",
                       (compute_cache_key(u, src, tgt, engine="google_v2"),)).fetchone()
        if r:
            rows[u] = r
    return rows


def latin_paragraphs(txt):
    """Paragraphs of the translation still mostly in Latin letters (English left in a Greek text)."""
    out = []
    for p in re.split(r"\n\s*\n", txt):
        latin = len(re.findall(r"[A-Za-z]", p))
        greek = len(re.findall(r"[Ͱ-Ͽἀ-῿]", p))
        if latin >= 40 and latin > greek:
            out.append(p.strip())
    return out


rows = db.execute("SELECT job_id, file_path, file_name, file_type, status, created_at, updated_at, output_path, "
                  "output_format, current_step, error, metadata_json, mode FROM jobs ORDER BY created_at").fetchall()
if needle:
    jobs = [r[:12] for r in rows if needle in (r[2] or "").lower()]
else:
    jobs = [r[:12] for r in rows if (r[12] or "") == "translate"][-10:]
print(f"{len(jobs)} job(s){' with ' + repr(needle) if needle else ''}\n")

for job_id, fpath, name, ftype, status, created, updated, out_path, out_fmt, step, error, meta_json in jobs:
    meta = json.loads(meta_json or "{}")
    src, tgt = (meta.get("source_lang") or "english").lower(), (meta.get("target_lang") or "greek").lower()
    print("=" * 100)
    print(f"{name}   [{job_id[:8]}]")
    print(f"  status: {status}   uploaded {when(created)}   last change {when(updated)}")
    print(f"  {ftype} -> {out_fmt}   {src} -> {tgt}   AI polish: {meta.get('ai_polish')}   "
          f"🏆 2nd pass asked: {meta.get('max_quality')}   when the quota ends: {meta.get('quota_behavior')}")
    print(f"  2nd pass report: {meta.get('revision_report')}")
    u = meta.get("gemini_usage") or {}
    print(f"  Gemini, last run: {u.get('requests', 0)} requests, {u.get('cached', 0)} from cache, "
          f"{u.get('output_tokens', 0):,} tokens written")
    print(f"  last step: {step}")
    if error:
        print(f"  error: {error[:300]}")
    if not fpath or not Path(fpath).exists():
        print("  (source file not found: the engine check is skipped)")
        continue
    if not (ftype == "epub" and (out_fmt or "") == "epub" or ftype == "docx" and (out_fmt or "") in ("docx", "doc")):
        print("  (not EPUB->EPUB / DOCX->DOCX: the engine check below covers those only)")
        continue
    units = asyncio.run(units_of(fpath))
    batches = _batches(units, MAX_BATCH_CHARS)
    chars = sum(len(x) for x in units)
    free = free_engine_rows(units, src, tgt)
    during = {k: v for k, v in free.items() if created - 2 <= (v[1] or 0) <= (updated or time.time()) + 2}
    free_chars = sum(len(k) for k in during)
    print(f"  the book: {len(units):,} texts, {chars:,} characters, {len(batches)} Gemini batches")
    if meta.get("ai_polish"):
        print(f"  Gemini answers (requests + cache) for this run: {u.get('requests', 0) + u.get('cached', 0)} "
              f"(about {len(batches)} + a few for the names are expected when Gemini translated all of it)")
    print(f"  translated by the FREE engine during this job: {len(during):,} texts, {free_chars:,} characters "
          f"= {100 * free_chars / max(chars, 1):.1f}% of the book"
          + (f"   (another {len(free) - len(during)} of its texts were in the free engine's cache from before this job)"
             if len(free) > len(during) else ""))
    for k in sorted(during, key=len, reverse=True)[:3]:
        print(f"      e.g. {when(during[k][1])}: {k[:110]!r}")
    txt = next(iter(sorted(Path(out_path or fpath).parent.glob("*_translated_*.txt"))), None) if out_path else None
    if txt:
        left = latin_paragraphs(txt.read_text(encoding="utf-8", errors="replace"))
        print(f"  paragraphs of the translation still in English letters: {len(left)}")
        for p in left[:2]:
            print(f"      e.g. {p[:110]!r}")

q = Path(DB_PATH).parent / "batch_queue.json"
if q.exists():
    data = json.loads(q.read_text(encoding="utf-8"))
    print("\n" + "=" * 100 + f"\nqueue: paused={data.get('paused')} paused_for_quota={data.get('paused_for_quota')}")
    for it in data.get("items", []):
        if not needle or needle in (it.get("file_name") or "").lower():
            print(f"  {it.get('status'):9s} {it.get('file_name', '')[:60]:60s} AI={it.get('ai_polish')} "
                  f"🏆={it.get('max_quality', '(older queue: none)')} quota={it.get('quota_behavior')} "
                  f"-> {it.get('output_format')}")
