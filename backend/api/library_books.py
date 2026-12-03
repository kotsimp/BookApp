"""
backend/api/library_books.py - 🏛️ Βιβλιοθήκη: the endpoints of each user's own e-books (backend/library_books.py),
APIRouter included by backend.main. The e-reader catalogue's Library folder is in backend/api/connections.py.

A user sees, downloads, edits and deletes their own books; an administrator every user's (`?scope=mine` for their own
only). Without accounts the one user is like an administrator: everything, no storage limit. A book's series is one of
its owner's 📚 Σειρές (an administrator editing another user's book chooses, or makes, that user's series).
"""

import asyncio
import logging
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend import library_books as lb

logger = logging.getLogger(__name__)
router = APIRouter()


class BookUpdateRequest(BaseModel):
    title: Optional[str] = None
    author: Optional[str] = None
    series_id: Optional[str] = None      # one of the book owner's series; "" or null (when sent): in none
    series_name: Optional[str] = None    # a new series of that name for the book's owner (or theirs of that name)
    series_number: Optional[float] = None
    dismiss_hint: bool = False           # the suggested series is not the book's


class FromJobRequest(BaseModel):
    job_id: str
    kind: str = "translation"     # translation | original (the document uploaded for the job, as it is)
    format: Optional[str] = None  # epub | pdf | docx | txt (a comic: pdf | cbz | cbr | epub); None: the job's own
    layout: Optional[str] = None  # as the download's (standard, literature, poetry, comic...); None: the job's own


class QuotaRequest(BaseModel):
    quota_mb: int


def _user() -> Dict[str, Any]:
    from backend.request_context import current_user
    return current_user() or {}


def _owner() -> str:
    from backend.request_context import current_user_id
    return current_user_id()


def _is_admin() -> bool:
    """An administrator, or the one user of an app without accounts."""
    from backend import auth
    return not auth.is_enabled() or _user().get("role") == "admin"


def _accounts() -> bool:
    from backend import auth
    return auth.is_enabled()


def _limit_bytes() -> Optional[int]:
    """The signed-in user's storage limit in bytes; None for an administrator (and without accounts)."""
    return None if _is_admin() else lb.get_quota_mb() * 1024 * 1024


def _error(e: lb.LibraryError) -> HTTPException:
    return HTTPException(e.status, str(e))


def _visible(owner: str) -> bool:
    from backend.request_context import can_view_owner
    return can_view_owner(owner)


def _book(book_id: str) -> Dict[str, Any]:
    """The book, when the signed-in user may see it (another user's is "not found", as a wrong id)."""
    book = lb.get_book(book_id)
    if not book or not _visible(book.get("owner") or ""):
        raise HTTPException(404, "Το βιβλίο δεν βρέθηκε.")
    return book


def _owner_names(books) -> Dict[str, str]:
    from backend import auth
    if not auth.is_enabled():
        return {}
    names = {}
    for owner in {b.get("owner") or "" for b in books}:
        user = auth.get_user(owner) if owner else None
        names[owner] = (user or {}).get("username", "")
    return names


def _series_of(owners) -> Dict[str, list]:
    """{owner: [{id, name}]}: the series a book of each owner may be put in (📚 Σειρές: the same names)."""
    from backend import series
    return {o: [{"id": x["id"], "name": x["name"]} for x in series.list_series(o)] for o in owners}


def _summary(scope: str = "all") -> Dict[str, Any]:
    owner = _owner()
    admin = _is_admin()
    if admin and scope == "mine":
        books = lb.list_books(lambda o: o == owner or o == "")
    else:
        books = lb.list_books(_visible)
    names = _owner_names(books)
    limit = _limit_bytes()
    shelves = _series_of({b.get("owner") or "" for b in books} | {owner or ""})
    series_names = {(o, x["id"]): x["name"] for o, xs in shelves.items() for x in xs}

    def row(b):
        pub = lb.public(b) | {"owner_name": names.get(b.get("owner") or "", ""),
                              "mine": (b.get("owner") or "") == (owner or "")}
        name = series_names.get((b.get("owner") or "", b.get("series_id")))
        if not name:  # a series deleted meanwhile: no series
            pub.update(series_id=None, series_number=None)
        pub["series_name"] = name or None
        hint = b.get("series_hint")
        if isinstance(hint, dict) and hint.get("series_id") and (b.get("owner") or "", hint["series_id"]) not in series_names:
            pub["series_hint"] = None
        return pub
    return {
        "books": [row(b) for b in books],
        "series": shelves,
        "used_bytes": lb.used_bytes(owner),
        "quota_bytes": limit,
        "admin": admin,
        "accounts": _accounts(),  # without accounts: no other users, no limit to set
        "quota_mb": lb.get_quota_mb() if admin else None,
        "formats": sorted(lb.FORMATS),
        "max_file_bytes": lb.MAX_FILE_BYTES,
    }


@router.get("/api/library/books")
async def library_list(scope: str = "all"):
    """The books the signed-in user may see, the newest first, with their storage use and limit."""
    return await asyncio.to_thread(_summary, "mine" if scope == "mine" else "all")


@router.post("/api/library/books")
async def library_upload(request: Request, file: UploadFile = File(...)):
    """One book into the signed-in user's Library, kept as it is (no language check: it is not translated)."""
    name = lb.safe_file_name(file.filename or "")
    fmt = lb.extension(name)
    if fmt not in lb.FORMATS:
        raise HTTPException(400, f"Η μορφή «{fmt or 'χωρίς επέκταση'}» δεν μπαίνει στη Βιβλιοθήκη. Μορφές: "
                                 + ", ".join(f.upper() for f in lb.FORMATS) + ".")
    owner = _owner()
    limit = _limit_bytes()
    declared = int(request.headers.get("content-length") or 0)
    if declared > lb.MAX_FILE_BYTES + 1024 * 1024:  # the form's own bytes aside
        raise HTTPException(413, f"Το «{name}» υπερβαίνει το όριο των 250 MB.")
    if limit is not None and lb.used_bytes(owner) + max(0, declared - 1024 * 1024) > limit:
        raise HTTPException(413, f"Δεν χωράει το «{name}»: η Βιβλιοθήκη σας έχει όριο {limit // 2**20} MB.")
    incoming = lb.STORE_DIR / ".incoming"
    incoming.mkdir(parents=True, exist_ok=True)
    tmp = incoming / f"{uuid.uuid4().hex}.{fmt}"
    total = 0
    try:
        with open(tmp, "wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > lb.MAX_FILE_BYTES:
                    raise HTTPException(413, f"Το «{name}» υπερβαίνει το όριο των 250 MB.")
                out.write(chunk)
        try:
            book = await asyncio.to_thread(lb.add_file, owner, tmp, name, limit_bytes=limit, move=True)
        except lb.LibraryError as e:
            raise _error(e)
    finally:
        tmp.unlink(missing_ok=True)
        await file.close()
    return {"book": lb.public(book)}


def _job(job_id: str):
    """A job of Session History the signed-in user may see (another user's is "not found")."""
    from backend.api.common import _validate_job_id
    from backend.job_manager import get_job
    from backend.request_context import can_view_owner
    _validate_job_id(job_id)
    job = get_job(job_id)
    if not job or not can_view_owner(job.owner):
        raise HTTPException(404, "Η εργασία δεν βρέθηκε.")
    return job


def _original(job) -> tuple:
    """(the job's uploaded document, the name it goes into the Library with): a ZIP comic is a CBZ."""
    path = Path(job.file_path or "")
    name = lb.safe_file_name(job.file_name or path.name)
    if lb.extension(name) == "zip":
        name = f"{Path(name).stem}.cbz"
    return path, name


def _is_translated(job) -> bool:
    from backend import main
    out_dir = main.OUTPUT_DIR / job.job_id
    return job.status != "running" and out_dir.is_dir() and bool(main._translated_texts(job, out_dir))


def _is_comic(job) -> bool:
    return (getattr(job, "layout_mode", "") or "") == "comic" or (job.file_type or "") in ("cbz", "cbr", "zip")


@router.get("/api/library/jobs/{job_id}")
async def library_job_info(job_id: str):
    """What a job of Session History can put in the Library (a click on it while the Library is open): its original
    as it is, and its finished translation in the formats its download offers."""
    job = _job(job_id)
    path, name = _original(job)
    translated = await asyncio.to_thread(_is_translated, job)
    return {"job_id": job.job_id, "file_name": job.file_name or path.name,
            "original": path.is_file() and lb.extension(name) in lb.FORMATS, "original_format": lb.extension(name),
            "translated": translated, "target_lang": job.target_lang or "",
            "formats": ["pdf", "cbz", "epub"] if _is_comic(job) else ["epub", "pdf", "docx", "txt"]}


@router.post("/api/library/books/from-job")
async def library_from_job(req: FromJobRequest):
    """A job of Session History into the signed-in user's Library: its finished translation in the format asked
    (made as its download is), or (kind "original") the document uploaded for it, as it is."""
    import types
    from backend import main
    job = _job(req.job_id)
    if req.kind == "original":
        path, name = _original(job)
        if not path.is_file():
            raise HTTPException(404, "Το πρωτότυπο αρχείο δεν βρέθηκε.")
        try:  # its title, author and language as the file states them, as an upload's; its job's series
            book = await asyncio.to_thread(lb.add_file, _owner(), path, name, limit_bytes=_limit_bytes(),
                                           series_from=job.job_id)
        except lb.LibraryError as e:
            raise _error(e)
        return {"book": lb.public(book)}
    if req.kind != "translation":
        raise HTTPException(400, "Διαλέξτε το πρωτότυπο ή τη μετάφραση.")
    fmt = (req.format or "").strip().lower() or None
    if fmt and fmt not in ("epub", "pdf", "docx", "txt", "cbz", "cbr"):
        raise HTTPException(400, "Διαλέξτε EPUB, PDF, DOCX ή TXT.")
    if not await asyncio.to_thread(_is_translated, job):
        raise HTTPException(409, "Το βιβλίο δεν έχει ολοκληρωμένη μετάφραση ακόμη.")
    # made by the download's own code: the same file a download of this format gives
    served = await main.serve_output(types.SimpleNamespace(method="GET", headers={}), job.job_id, format=fmt,
                                     layout=(req.layout or "").strip().lower() or None)
    path = Path(getattr(served, "path", "") or "")
    if not path.is_file():
        raise HTTPException(404, "Το αρχείο της μετάφρασης δεν βρέθηκε.")
    from backend import languages
    stem = Path(job.file_name or "Book").stem
    lang = (job.target_lang or "").lower()
    label = languages.greek_name(lang) if lang else ""  # "The Black Cat (Ελληνικά)": which language this copy is in
    try:
        book = await asyncio.to_thread(
            lb.add_file, _owner(), path, f"{stem}{path.suffix.lower()}", limit_bytes=_limit_bytes(),
            title=f"{stem} ({label})" if label else stem, language=languages.code(lang, "") if lang else "",
            source="translation", job_id=job.job_id)
    except lb.LibraryError as e:
        raise _error(e)
    return {"book": lb.public(book)}


@router.get("/api/library/books/{book_id}/file")
async def library_file(book_id: str):
    """The book's file, as it was put in the Library."""
    book = _book(book_id)
    path = lb.book_path(book)
    if not path.is_file():
        raise HTTPException(404, "Το αρχείο του βιβλίου δεν βρέθηκε.")
    return FileResponse(str(path), media_type=lb.FORMATS.get(book["format"], "application/octet-stream"),
                        filename=book["file_name"], headers={"Cache-Control": "no-cache"})


@router.put("/api/library/books/{book_id}")
async def library_update(book_id: str, req: BookUpdateRequest):
    """A book's title and author (as the e-reader catalogue shows them), its series and number (one of its owner's
    series, or a new one by name for its owner), or its suggested series dismissed."""
    from backend import series
    book = _book(book_id)
    sent = req.model_fields_set
    try:
        if "title" in sent or "author" in sent:
            book = await asyncio.to_thread(lb.update_book, book_id, req.title if "title" in sent else None,
                                           req.author if "author" in sent else None)
        if req.series_name and req.series_name.strip():
            try:
                made = await asyncio.to_thread(series.create, book.get("owner") or "", req.series_name)
            except series.SeriesError as e:
                raise HTTPException(e.status, str(e))
            book = await asyncio.to_thread(lb.set_series, book_id, made["id"], req.series_number)
        elif "series_id" in sent:
            book = await asyncio.to_thread(lb.set_series, book_id, req.series_id or None, req.series_number)
        elif "series_number" in sent and book.get("series_id"):
            book = await asyncio.to_thread(lb.set_series, book_id, book["series_id"], req.series_number)
        if req.dismiss_hint:
            book = await asyncio.to_thread(lb.dismiss_hint, book_id)
    except lb.LibraryError as e:
        raise _error(e)
    return {"book": lb.public(book)}


@router.delete("/api/library/books/{book_id}")
async def library_delete(book_id: str):
    """The book and its file go (an administrator may delete any user's book)."""
    _book(book_id)
    try:
        await asyncio.to_thread(lb.delete_book, book_id)
    except lb.LibraryError as e:
        raise _error(e)
    return {"status": "deleted", "used_bytes": lb.used_bytes(_owner())}


@router.put("/api/library/quota")
async def library_set_quota(req: QuotaRequest):
    """The storage limit of every user's Library, in MB (administrators only; administrators have none)."""
    if not _is_admin():
        raise HTTPException(403, "Μόνο οι διαχειριστές έχουν πρόσβαση σε αυτή τη λειτουργία.")
    try:
        return {"quota_mb": await asyncio.to_thread(lb.set_quota_mb, req.quota_mb)}
    except lb.LibraryError as e:
        raise _error(e)
