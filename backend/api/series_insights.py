"""
backend/api/series_insights.py - Book Insights of a whole series (📚 Series in Book Insights): endpoints under
/api/insights/series/... (APIRouter included by backend.main). The work itself is in backend/series_insights.py.

A series is one of the signed-in user's own (backend/series.py); its books are those of them the user can see, in the
series' order, numbered from 1 as the page lists them. A comic is listed and left out of the work.
"""

import asyncio
import hashlib
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.api.common import MIME_MAP, _job_output_dir, _validate_language
from backend.job_manager import get_job

logger = logging.getLogger(__name__)
router = APIRouter()

TASK_PREFIX = "series-"  # a series' tasks are kept as those of the job "series-<id>" (never a real job's id)


class SeriesGenerateRequest(BaseModel):
    series_id: str
    insight_type: str                     # series_summary | series_synopsis | series_characters | series_timeline |
                                          # series_relations | series_so_far
    language: Optional[str] = None        # greek | english | None/auto (the series' language: its first book's)
    api_key: Optional[str] = None
    until_book: Optional[int] = None      # series_so_far: up to this book (its number in the series)...
    until: Optional[int] = None           # ... and this page (chapter, for an EPUB) of it; None: the whole book


class SeriesAskRequest(BaseModel):
    series_id: str
    question: str
    language: Optional[str] = None        # greek | english | None/auto (the question's language)
    api_key: Optional[str] = None
    until_book: Optional[int] = None      # answered only from the books up to this one...
    until: Optional[int] = None           # ... and up to this page of it (None: the whole book)
    follow_up_of: Optional[str] = None    # a follow-up of this earlier question...
    follow_up_until_book: Optional[int] = None  # ... asked with this limit (None: of the whole series)
    follow_up_until: Optional[int] = None


class SeriesExportRequest(BaseModel):
    series_id: str
    insight_type: str
    language: str
    format: str                           # pdf | docx | doc | txt


class SeriesAudioRequest(BaseModel):
    series_id: str
    insight_type: str
    language: str
    voice_name: Optional[str] = None


class SeriesGlossaryRequest(BaseModel):
    series_id: str
    language: str = "greek"
    sources: Optional[List[str]] = None


def _error(e) -> HTTPException:
    return HTTPException(getattr(e, "http_status", 400), detail=e.user_message)


def _visible(job_id: str) -> bool:
    from backend.api.insights import _hidden_job
    return get_job(job_id) is not None and not _hidden_job(job_id)


def _series(series_id: str) -> Dict[str, Any]:
    """The signed-in user's series (404 for anyone else's, or a wrong id)."""
    from backend import series
    from backend.request_context import current_user_id
    try:
        return series.get(current_user_id(), series_id, alive=_visible)
    except series.SeriesError as e:
        raise HTTPException(e.status, str(e))


def series_dir(series_id: str) -> Path:
    from backend import series
    d = series.insights_dir(series_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def task_dir(job_id: str) -> Path:
    """The folder of a task's results: a series' for 'series-<id>' (not made again for a deleted series), a job's
    otherwise (backend/api/insights.py)."""
    from backend import series
    if job_id.startswith(TASK_PREFIX):
        return series.insights_dir(job_id[len(TASK_PREFIX):])
    return _job_output_dir(job_id)


def hidden_task(job_id: str) -> bool:
    """A series task of another user's series (user accounts mode; administrators see every task, as every job)."""
    from backend import series
    from backend.request_context import current_user, current_user_id
    user = current_user()
    if not job_id.startswith(TASK_PREFIX) or not user or user.get("role") == "admin":
        return False
    try:
        series.get(current_user_id(), job_id[len(TASK_PREFIX):])
        return False
    except series.SeriesError:
        return True


def public_record(series_id: str, rec: Dict[str, Any]) -> Dict[str, Any]:
    pub = {k: v for k, v in rec.items() if k not in ("source_hash", "text_hash", "audio_text_hash")}
    if rec.get("audio_file"):
        pub["audio_url"] = f"/api/insights/series/{series_id}/files/{rec['audio_file']}"
    return pub


def _comic(job) -> bool:
    return (job.file_type or "").lower() in ("cbz", "cbr", "zip") or (getattr(job, "layout_mode", "") or "") == "comic"


def _books(s: Dict[str, Any]) -> List[Dict[str, Any]]:
    """The series' books as series_insights takes them, numbered from 1 in the series' order (comics included:
    `comic` marks them, and the work leaves them out)."""
    books = []
    for jid in s["books"]:
        job = get_job(jid)
        if not job:
            continue
        books.append({"n": len(books) + 1, "job_id": jid, "title": Path(job.file_name or jid).stem,
                      "file_name": job.file_name or "", "file_path": job.file_path or "",
                      "file_type": job.file_type or "", "out_dir": str(_job_output_dir(jid)), "comic": _comic(job)})
    return books


def _workable(s: Dict[str, Any]) -> List[Dict[str, Any]]:
    books = [b for b in _books(s) if not b["comic"]]
    if not books:
        raise HTTPException(422, "Η σειρά δεν έχει βιβλία με κείμενο για Book Insights.")
    return books


def _api_key(raw: Optional[str]) -> str:
    from backend.book_insights import InsightsError
    from backend.gemini_key_pool import resolve_gemini_api_key
    key = resolve_gemini_api_key(raw)
    if not key:
        raise _error(InsightsError("no_api_key", http_status=401))
    return key


def _prepare(api_key: str):
    """A scanned book's pages are read first (Gemini Vision), as when it is asked on its own; in a digital PDF, the
    pages in an unreadable font."""
    async def prepare(book: Dict[str, Any], progress) -> None:
        from backend.api.insights import _scanned_book_read
        job = get_job(book["job_id"])
        if job is not None:
            await _scanned_book_read(job, api_key, progress)
    return prepare


def _check_limit(books: List[Dict[str, Any]], until_book: Optional[int], until: Optional[int]) -> None:
    if until is not None and until_book is None:
        raise HTTPException(400, "Choose the book of the series you are reading.")
    if until_book is not None and not any(b["n"] == until_book for b in books):
        raise HTTPException(400, "Choose a book of the series.")
    if until is not None and until < 1:
        raise HTTPException(400, "Choose the page (or chapter) you have read up to.")


@router.get("/api/insights/series/{series_id}")
async def series_analysis(series_id: str):
    """The series as Book Insights sees it: its books in order (each with its page range, or why it is left out),
    the series' language, whether a key is there and what was made of it already."""
    from backend import series_insights as si
    from backend.book_insights import InsightsError, list_insights, OUTPUT_LANGUAGES
    from backend.gemini_key_pool import resolve_gemini_api_key
    from backend.scan_reader import needs_reading
    s = _series(series_id)
    rows, usable = [], []
    for b in _books(s):
        row = {"n": b["n"], "job_id": b["job_id"], "title": b["title"], "file_type": b["file_type"],
               "comic": b["comic"], "usable": False}
        if b["comic"]:
            row["reason"] = "comic"
            rows.append(row)
            continue
        try:
            pages, unit = await asyncio.to_thread(si.book_pages, b)
            row.update(unit=unit, first_page=pages[0][0] if pages else None, last_page=pages[-1][0] if pages else None,
                       words=sum(len(t.split()) for _, t in pages))
            row["needs_scan_reading"] = await asyncio.to_thread(needs_reading, b["file_path"], b["file_type"],
                                                                b["file_name"])
            row["usable"] = bool(pages) or row["needs_scan_reading"]
            if not row["usable"]:
                row["reason"] = "insufficient_text"
        except InsightsError as e:
            row["reason"] = e.code
        rows.append(row)
        if row["usable"]:
            usable.append(b)
    language = await asyncio.to_thread(si.series_language, usable) if usable else None
    d = series_dir(series_id)
    return {"series": {"id": s["id"], "name": s["name"]}, "books": rows,
            "language": language if language in OUTPUT_LANGUAGES else ("other" if language else None),
            "has_api_key": bool(resolve_gemini_api_key(None)), "can_ask": bool(usable),
            "existing": list_insights(d)}


@router.get("/api/insights/series/{series_id}/stats")
async def series_stats(series_id: str):
    """📊 The series at a glance (counted on the server, no request)."""
    from backend import series_insights as si
    books = [b for b in _books(_series(series_id)) if not b["comic"]]
    return await asyncio.to_thread(si.series_stats, books)


@router.get("/api/insights/series/{series_id}/results")
async def series_results(series_id: str):
    """What was made of the series as a whole (text included), newest first."""
    from backend.book_insights import list_insights, load_insight
    _series(series_id)
    d = series_dir(series_id)
    items = []
    for meta in list_insights(d):
        rec = load_insight(d, meta["insight_type"], meta["language"])
        if rec and rec.get("text"):
            items.append(public_record(series_id, rec))
    items.sort(key=lambda r: float(r.get("created_at") or 0), reverse=True)
    return {"series_id": series_id, "insights": items}


@router.post("/api/insights/series/generate")
async def series_generate(req: SeriesGenerateRequest):
    """Starts one of the series' insights in the background (identical requests in flight are one)."""
    from backend import series_insights as si
    from backend.book_insights import start_task, InsightsError, OUTPUT_LANGUAGES
    s = _series(req.series_id)
    insight_type = (req.insight_type or "").strip().lower()
    if insight_type not in si.SERIES_TYPES:
        raise _error(InsightsError("invalid_request"))
    lang = (req.language or "auto").strip().lower()
    if lang not in OUTPUT_LANGUAGES + ("auto",):
        raise _error(InsightsError("invalid_request"))
    books = _workable(s)
    if insight_type == "series_so_far" and req.until_book is None:
        raise HTTPException(400, "Choose the book of the series you are reading.")
    _check_limit(books, req.until_book, req.until)
    api_key = _api_key(req.api_key)
    out = series_dir(s["id"])

    async def _run(task):
        def _prog(pct, step):
            task.progress, task.step = int(pct), step
        return await si.generate_series(s, books, insight_type, lang, api_key, series_dir=out, progress=_prog,
                                        until_book=req.until_book if insight_type == "series_so_far" else None,
                                        until=req.until if insight_type == "series_so_far" else None,
                                        prepare=_prepare(api_key))

    task_lang = f"{lang}@{req.until_book}:{req.until}" if insight_type == "series_so_far" else lang
    task, duplicate = start_task(TASK_PREFIX + s["id"], "generate", insight_type, task_lang, _run)
    return {"task_id": task.task_id, "status": task.status, "duplicate": duplicate, "insight_type": insight_type}


@router.post("/api/insights/series/ask")
async def series_ask(req: SeriesAskRequest):
    """A question answered from the books of the series, citing the book and its pages (one large request)."""
    from backend import series_insights as si
    from backend.book_insights import start_task
    s = _series(req.series_id)
    question = " ".join((req.question or "").split())
    if not (3 <= len(question) <= 500):
        raise HTTPException(400, "Write a question of 3–500 characters.")
    books = _workable(s)
    _check_limit(books, req.until_book, req.until)
    api_key = _api_key(req.api_key)
    out = series_dir(s["id"])
    follow_up_of = " ".join((req.follow_up_of or "").split()) or None

    async def _run(task):
        def _prog(pct, step):
            task.progress, task.step = int(pct), step
        return await si.ask_series(s, books, question, req.language, api_key, series_dir=out, progress=_prog,
                                   until_book=req.until_book, until=req.until, follow_up_of=follow_up_of,
                                   follow_up_until_book=req.follow_up_until_book,
                                   follow_up_until=req.follow_up_until, prepare=_prepare(api_key))

    key = hashlib.sha256((question.casefold() + "|" + (follow_up_of or "").casefold()
                          + f"|{req.follow_up_until_book}:{req.follow_up_until}").encode("utf-8")).hexdigest()[:16]
    task_lang = (req.language or "auto").lower() + (f"@{req.until_book}:{req.until}" if req.until_book else "")
    task, duplicate = start_task(TASK_PREFIX + s["id"], "ask", key, task_lang, _run)
    return {"task_id": task.task_id, "status": task.status, "duplicate": duplicate}


@router.get("/api/insights/series/{series_id}/questions")
async def series_questions(series_id: str):
    """The questions asked of the series and their answers, newest first."""
    from backend.insights_more import list_questions
    _series(series_id)
    return {"series_id": series_id, "questions": list_questions(series_dir(series_id))}


@router.delete("/api/insights/series/{series_id}/questions")
async def series_delete_questions(series_id: str, question: Optional[str] = None,
                                  every: bool = Query(False, alias="all"), until_book: Optional[int] = None,
                                  until: Optional[int] = None):
    """Deletes one question and its answer (?question=its text: the one asked of the whole series; with
    &until_book=N[&until=P] the one asked up to there) or every one (?all=true); the questions left."""
    from backend import series_insights as si
    from backend.insights_more import list_questions
    _series(series_id)
    if question is None and not every:
        raise HTTPException(400, "Choose a question to delete, or all of them.")
    if question is not None and not question.strip():
        raise HTTPException(400, "Choose a question to delete.")
    d = series_dir(series_id)
    deleted = si.delete_questions(d, None, until_book, until) if every else si.delete_questions(
        d, question, until_book, until)
    return {"series_id": series_id, "deleted": deleted, "questions": list_questions(d)}


def _saved(series_id: str, insight_type: str, language: str) -> Dict[str, Any]:
    from backend import series_insights as si
    from backend.book_insights import load_insight, InsightsError
    _series(series_id)
    if insight_type not in si.SERIES_TYPES:
        raise _error(InsightsError("invalid_request"))
    rec = load_insight(series_dir(series_id), insight_type, _validate_language(language))
    if not rec:
        raise _error(InsightsError("not_generated", http_status=404))
    return rec


@router.post("/api/insights/series/export")
async def series_export(req: SeriesExportRequest):
    """A series result as PDF, DOCX or TXT; its download URL."""
    from backend.book_insights import export_insight, InsightsError
    rec = _saved(req.series_id, (req.insight_type or "").strip().lower(), req.language)
    try:
        path = await asyncio.to_thread(export_insight, rec, series_dir(req.series_id), req.format)
    except InsightsError as e:
        raise _error(e)
    return {"file_name": path.name, "url": f"/api/insights/series/{req.series_id}/files/{path.name}"}


@router.post("/api/insights/series/audio")
async def series_audio(req: SeriesAudioRequest):
    """Starts the narration of a series result with the neural voices, as for a book's."""
    from backend.book_insights import load_insight, synthesize_insight_audio, start_task, InsightsError
    insight_type = (req.insight_type or "").strip().lower()
    rec = _saved(req.series_id, insight_type, req.language)
    lang = rec["language"]
    if lang not in ("greek", "english"):
        raise _error(InsightsError("audio_unsupported_language"))
    out = series_dir(req.series_id)

    async def _run(task):
        def _prog(pct, step):
            task.progress, task.step = int(pct), step
        record = load_insight(out, insight_type, lang) or rec
        await synthesize_insight_audio(record, out, voice_name=req.voice_name, progress=_prog)
        return record

    task, duplicate = start_task(TASK_PREFIX + req.series_id, "audio", insight_type, lang, _run)
    return {"task_id": task.task_id, "status": task.status, "duplicate": duplicate}


@router.post("/api/insights/series/glossary")
async def series_glossary(req: SeriesGlossaryRequest):
    """The names and terms of the series' characters go to the Glossary with their Greek spelling."""
    from backend.glossary import set_term
    from backend.insights_more import glossary_items
    rec = _saved(req.series_id, "series_characters", req.language)
    wanted = {s.casefold() for s in (req.sources or [])}
    pairs = [(src, dst) for src, dst in glossary_items(rec) if not wanted or src.casefold() in wanted]
    if not pairs:
        raise HTTPException(422, "There are no names or terms with a Greek spelling to add.")
    for src, dst in pairs:
        await asyncio.to_thread(set_term, src, dst, "general")
    return {"added": len(pairs), "terms": [{"source": s, "target": t} for s, t in pairs]}


@router.get("/api/insights/series/{series_id}/files/{filename}")
async def series_file(series_id: str, filename: str):
    """An exported series result or its audio (strictly inside the series' insights folder)."""
    _series(series_id)
    if not re.fullmatch(r"[\w\-. ]{1,160}", filename or "", flags=re.UNICODE) or filename.startswith("."):
        raise HTTPException(400, "Invalid file name.")
    base = (series_dir(series_id) / "insights").resolve()
    path = (base / filename).resolve()
    if path.parent != base or not path.is_file() or path.suffix.lower() not in (".pdf", ".docx", ".txt", ".mp3"):
        raise HTTPException(404, "Το αρχείο δεν βρέθηκε.")
    return FileResponse(str(path), media_type=MIME_MAP.get(path.suffix.lower(), "application/octet-stream"),
                        filename=path.name)
