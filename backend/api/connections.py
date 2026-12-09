"""
connections.py - The link to the user's reading devices.

/api/connections...  the 📲 Devices window (signed in): the e-reader catalogue link.
/opds/<token>/...    the e-reader catalogue (OPDS 1.2): finished translations for reading apps (KOReader, Moon+ Reader,
                     Librera, Panels…). The secret token in the path is the pass, since these apps cannot sign in.
                     Its first page lists every book, newest first, as it always has. Above them, folders appear when
                     they hold something: Series (each series' books in their order), Reading now (the books the
                     reading apps synced a position for, last read first) and, in a library of more than 30 books,
                     Recent (the books finished or changed most recently). 🏛️ The user's Library (backend/library_books.py):
                     a folder of all its books, and the books uploaded to it on the first page too, after the
                     translations (a translation put in the Library is on the first page already as a translation).
"""

import asyncio
import datetime
import hashlib
import logging
import re
from pathlib import Path
from typing import Optional
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response

from backend.api.common import OUTPUT_DIR, _validate_job_id

logger = logging.getLogger(__name__)

router = APIRouter()

FEED_TYPE = "application/atom+xml;profile=opds-catalog;kind=acquisition"
NAV_TYPE = "application/atom+xml;profile=opds-catalog;kind=navigation"
MAX_ENTRIES = 300
RECENT_FROM = 30    # the Recent folder shows in a catalogue of more books than this...
RECENT_BOOKS = 30   # ...with this many
FINISHED = 0.98     # a book read this far is no longer "reading now"
# what each kind of book offers: (link name, media type, title)
BOOK_FORMATS = (("epub", "application/epub+zip", "EPUB"), ("pdf", "application/pdf", "PDF"),
                ("bilingual-epub", "application/epub+zip", "Δίγλωσσο EPUB · Bilingual EPUB"))
# EPUB too: some reading apps (several on the iPhone among them) open EPUB only, not CBZ or PDF
COMIC_FORMATS = (("cbz", "application/vnd.comicbook+zip", "CBZ"), ("epub", "application/epub+zip", "EPUB"),
                 ("pdf", "application/pdf", "PDF"))
EXTENSIONS = {"epub": "epub", "pdf": "pdf", "bilingual-epub": "epub", "cbz": "cbz"}


def _owner() -> str:
    from backend.request_context import current_user_id
    return current_user_id()


@router.get("/api/connections")
async def connections_status():
    """The signed-in user's e-reader link and reading-position sync: whether each exists (shown only when made)."""
    from backend.connections import catalogue_source, opds_status
    from backend.reading_sync import status
    return {"opds": {**opds_status(_owner()), "source": catalogue_source(_owner())},
            "sync": await asyncio.to_thread(status, _owner()), "sync_user": _sync_user_name()}


@router.put("/api/connections/catalogue")
async def connections_catalogue_source(payload: dict):
    """What the signed-in user's catalogue lists: {"source": "all"} (translations and Library) or "library"."""
    from backend.connections import set_catalogue_source
    try:
        source = await asyncio.to_thread(set_catalogue_source, _owner(), str((payload or {}).get("source") or ""))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"source": source}


def _sync_user_name() -> str:
    """The user name to sign in to sync with: the BookApp one (any name with accounts off)."""
    from backend.request_context import current_user
    return str((current_user() or {}).get("username") or "")


@router.post("/api/connections/sync")
async def connections_new_sync_password():
    """A new reading-position sync password (KOReader, Readest): shown this once; the previous one stops working."""
    from backend.reading_sync import new_password
    password = await asyncio.to_thread(new_password, _owner())
    return {"path": "/kosync", "username": _sync_user_name(), "password": password}


@router.delete("/api/connections/sync")
async def connections_remove_sync_password():
    from backend.reading_sync import remove_password
    await asyncio.to_thread(remove_password, _owner())
    return {"status": "removed"}


@router.post("/api/connections/opds")
async def connections_new_opds_link():
    """A new secret e-reader link: shown this once; the previous link stops working."""
    from backend.connections import new_opds_token
    token = await asyncio.to_thread(new_opds_token, _owner())
    return {"path": f"/opds/{token}/"}


@router.delete("/api/connections/opds")
async def connections_remove_opds_link():
    from backend.connections import remove_opds_token
    await asyncio.to_thread(remove_opds_token, _owner())
    return {"status": "removed"}


# ---------------------------------------------------------------------------
# The catalogue
# ---------------------------------------------------------------------------

def _catalogue_user(token: str):
    """Opens the catalogue as the token's user for this request; 404 for anything else.
    Returns (context token to reset, the predicate of the books that are this user's own)."""
    from backend import auth
    from backend.connections import owner_for_opds_token
    from backend.request_context import set_current_user
    owner = owner_for_opds_token(token)
    if owner is None:
        raise HTTPException(404, "Not found.")
    if auth.is_enabled():
        user = auth.get_user(owner) if owner else None
        if not user or user.get("disabled"):  # a link made before accounts were on, or of a removed account
            raise HTTPException(404, "Not found.")
        ctx = set_current_user({"id": user["id"], "username": user["username"], "role": user["role"]})
        # the user's own books (an administrator also has the jobs from before accounts), never other users'
        admin = user["role"] == "admin"
        return ctx, (lambda job: (job.owner or "") == owner or (admin and not job.owner))
    return set_current_user(None), (lambda job: True)


def _translated(job) -> bool:
    """A finished translation of this job is on disk (also after an audiobook was made from it on the same job)."""
    from backend import main
    out_dir = OUTPUT_DIR / job.job_id
    return job.status != "running" and out_dir.is_dir() and bool(main._translated_texts(job, out_dir))


def _iso(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts or 0, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_comic(job) -> bool:
    return (job.layout_mode or "") == "comic" or (job.file_type or "") in ("cbz", "cbr", "zip")


def _blurb(job) -> str:
    """The book's back-cover blurb from Book Insights, in the translation's language first, as its description."""
    from backend.book_insights import load_insight
    order = ["greek", "english"] if (job.target_lang or "").lower() in ("greek", "el") else ["english", "greek"]
    for lang in order:
        rec = load_insight(OUTPUT_DIR / job.job_id, "blurb", lang)
        if rec and rec.get("text"):
            return rec["text"]
    return ""


def _file_name(job, kind: str) -> str:
    """The name a link ends in: "USS_Nebraska_Sanctum_Vol_01.cbz". E-reader apps take the format and the saved file's
    name from the link's extension (KOReader looks at it before the media type), so a link ending in ".../cbz"
    could leave a reader with a file it cannot open."""
    stem = re.sub(r"\W+", "_", Path(job.file_name or "Book").stem).strip("_")[:120].rstrip("_") or "Book"
    return f"{stem}{'_bilingual' if kind == 'bilingual-epub' else ''}.{EXTENSIONS[kind]}"


def _entry(job, base: str, prefix: str = "", note: str = "") -> str:
    """A book of the catalogue. `prefix` goes before its title (its number in a series), `note` before its
    description (how far it has been read)."""
    from backend.bilingual import _lang_code
    title = prefix + Path(job.file_name or "Book").stem
    sample = getattr(job, "sample_range", None)
    if sample:
        title += f" · δείγμα / sample {sample[0]}–{sample[1]}"
    langs = f"{(job.source_lang or '').title()} → {(job.target_lang or '').title()}"
    description = _blurb(job) or langs
    parts = [
        "<entry>",
        f"<title>{escape(title)}</title>",
        f"<id>urn:uuid:{job.job_id}</id>",
        f"<updated>{_iso(job.updated_at)}</updated>",
        "<author><name>BookApp</name></author>",
        f"<dc:language>{_lang_code(job.target_lang)}</dc:language>",
        f"<content type=\"text\">{escape(f'{note} · {description}' if note else description)}</content>",
    ]
    cover_known = (OUTPUT_DIR / job.job_id / "cover_image.jpg").is_file() or (job.file_type or "") in ("pdf", "epub")
    if cover_known:
        href = quoteattr(f"{base}cover/{job.job_id}")
        parts.append(f'<link rel="http://opds-spec.org/image" href={href} type="image/jpeg"/>')
        parts.append(f'<link rel="http://opds-spec.org/image/thumbnail" href={href} type="image/jpeg"/>')
    for kind, media, label in (COMIC_FORMATS if _is_comic(job) else BOOK_FORMATS):
        href = quoteattr(f"{base}book/{job.job_id}/{kind}/{quote(_file_name(job, kind))}")
        parts.append(f'<link rel="http://opds-spec.org/acquisition" href={href} type="{media}" title={quoteattr(label)}/>')
    parts.append("</entry>")
    return "".join(parts)


def _catalogue_jobs(own, token: str = "") -> list:
    """The finished translations the catalogue lists: none when its user chose the 🏛️ Library only."""
    from backend.job_manager import list_jobs
    if token and _library_only(token):
        return []
    return [j for j in list_jobs() if own(j) and _translated(j)][:MAX_ENTRIES]


def _library_only(token: str) -> bool:
    from backend.connections import catalogue_source
    return catalogue_source(_token_owner(token)) == "library"


PREPARE_COMICS = 3  # comics whose CBZ is made in advance on each visit of the catalogue (newest first)
_PREPARING: set = set()


def _comics_to_prepare(jobs) -> list:
    """[(job, source PDF, file)] of the catalogue's newest comics whose EPUB or CBZ is missing or older than their
    translation (EPUB first: every KOReader opens it)."""
    from backend import main
    from backend.exporter import comic_file_outdated
    todo = []
    for job in [j for j in jobs if _is_comic(j)][:PREPARE_COMICS]:
        src = main.comic_source_pdf(job, OUTPUT_DIR / job.job_id)
        if src is None:
            continue
        for target in (src.with_suffix(".epub"), src.with_suffix(".cbz")):
            if (not target.is_file() or target.stat().st_mtime < src.stat().st_mtime
                    or (str(target) not in _PREPARING and comic_file_outdated(target))):
                todo.append((job, src, target))
    return todo


async def _prepare_comics(todo) -> None:
    """A comic's EPUB and CBZ are made from every page (seconds to a minute on a small server), more than an
    e-reader waits for a download to start: made now, one at a time, they are ready when the book is tapped."""
    from backend import main
    from backend.comic_build import build_in_child
    for job, src, target in todo:
        if str(target) in _PREPARING:
            continue
        _PREPARING.add(str(target))
        try:  # in a child process: drawing the pages in the server would stall every request, downloads too
            if target.suffix == ".epub":
                await main.build_once(target, build_in_child, "epub", src, target, title=job.file_name or "Graphic Novel",
                                      reading_direction=getattr(job, "reading_direction", None) or "ltr")
            else:
                await main.build_once(target, build_in_child, "cbz", src, target)
        except Exception as e:
            logger.warning(f"E-reader catalogue: {target.name} could not be made in advance: {e}")
        finally:
            _PREPARING.discard(str(target))


# ---- 🏛️ the Library's books (backend/library_books.py): kept as they are, each in its own format ----

def _library_books(own) -> list:
    """The Library's books of the catalogue's user (an administrator's also those from before accounts), the newest
    first. Never stops the catalogue: an unreadable Library is an empty one here."""
    import types
    from backend import library_books
    try:
        return library_books.list_books(lambda owner: own(types.SimpleNamespace(owner=owner)))[:MAX_ENTRIES]
    except Exception as e:
        logger.warning(f"E-reader catalogue: the Library left out: {e}")
        return []


def _library_entry(book: dict, base: str, prefix: str = "") -> str:
    from backend import library_books
    fmt = book.get("format") or ""
    media = library_books.FORMATS.get(fmt, "application/octet-stream")
    size = f"{(book.get('size') or 0) / 2**20:.1f} MB"
    parts = [
        "<entry>",
        f"<title>{escape(prefix + (book.get('title') or 'Book'))}</title>",
        f"<id>urn:bookapp:library:{book['id']}</id>",
        f"<updated>{_iso(book.get('added_at') or 0)}</updated>",
        f"<author><name>{escape(book.get('author') or 'BookApp')}</name></author>",
    ]
    if book.get("language"):
        parts.append(f"<dc:language>{escape(book['language'])}</dc:language>")
    parts.append(f"<content type=\"text\">{escape(f'{fmt.upper()} · {size}')}</content>")
    href = quoteattr(f"{base}library/{book['id']}/{quote(book.get('file_name') or 'book')}")
    parts.append(f'<link rel="http://opds-spec.org/acquisition" href={href} type="{media}" title={quoteattr(fmt.upper())}/>')
    parts.append("</entry>")
    return "".join(parts)


def _library_series(token: str, books: list) -> list:
    """[(series id, name, [its Library books by number])] of the catalogue's user (📚 Σειρές: the same names)."""
    from backend import series
    by_series = {}
    for b in books:
        if b.get("series_id"):
            by_series.setdefault(b["series_id"], []).append(b)
    found = []
    for x in series.list_series(_token_owner(token)):
        if x["id"] in by_series:
            ordered = sorted(by_series[x["id"]], key=lambda b: (b.get("series_number") is None,
                                                                 float(b.get("series_number") or 0),
                                                                 (b.get("title") or "").casefold()))
            found.append((x["id"], x["name"], ordered))
    return found


def _number(value) -> str:
    return "" if value is None else (f"{int(value)}" if float(value) == int(float(value)) else f"{value}")


def _library_body(token: str, books: list) -> tuple:
    """(entries, updated) of the Library: a folder for each series its books are in, then every book."""
    base = f"/opds/{token}/"
    feed_id = hashlib.sha256(token.encode("utf-8")).hexdigest()[:24]
    updated = _iso(max((float(b.get("added_at") or 0) for b in books), default=0))
    folders = []
    try:  # a folder for each series the Library's books are in, above every book (as on the first page)
        for sid, name, ordered in _library_series(token, books):
            folders.append(_folder(feed_id, f"library:series:{sid}", name, f"{len(ordered)}",
                                   f"{base}library/series/{sid}/", FEED_TYPE, updated))
    except Exception as e:
        logger.warning(f"E-reader catalogue: the Library's series left out: {e}")
    return "".join(folders) + "".join(_library_entry(b, base) for b in books), updated


def _library_feed(token: str, own) -> str:
    body, updated = _library_body(token, _library_books(own))
    return _sub_feed(token, "library", "Βιβλιοθήκη · Library", body, updated)


def _library_series_feed(token: str, own, series_id: str):
    found = next(((name, ordered) for sid, name, ordered in _library_series(token, _library_books(own))
                  if sid == series_id), None)
    if found is None:
        return None
    name, ordered = found
    body = "".join(_library_entry(b, f"/opds/{token}/", prefix=(f"{_number(b.get('series_number'))}. "
                                                                 if b.get("series_number") is not None else ""))
                   for b in ordered)
    return _sub_feed(token, f"library/series/{series_id}", name, body,
                     _iso(max((float(b.get("added_at") or 0) for b in ordered), default=0)))


def _feed(token: str, own) -> str:
    base = f"/opds/{token}/"
    jobs = _catalogue_jobs(own, token)
    feed_id = hashlib.sha256(token.encode("utf-8")).hexdigest()[:24]
    library_only = _library_only(token)
    library_body, library_updated = _library_body(token, _library_books(own)) if library_only else ("", "")
    updated = library_updated if library_only else _iso(max((j.updated_at for j in jobs), default=0))
    head = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:dc="http://purl.org/dc/terms/" '
        'xmlns:opds="http://opds-spec.org/2010/catalog">'
        f"<id>urn:bookapp:{feed_id}</id><title>BookApp</title><updated>{updated}</updated>"
        "<author><name>BookApp</name></author>"
        f'<link rel="self" href={quoteattr(base)} type="{FEED_TYPE}"/>'
        f'<link rel="start" href={quoteattr(base)} type="{FEED_TYPE}"/>'
    )
    if library_only:  # 🏛️ the Library only (the user's choice in 📲 Devices): its series, then every book in it
        return head + library_body + "</feed>"
    folders = _folders(token, jobs, feed_id, updated)
    library = _library_books(own)
    if library:  # 🏛️ the Library's folder first, then its uploaded books after the translations
        folders.insert(0, _folder(feed_id, "library", "Βιβλιοθήκη · Library", f"{len(library)}", f"{base}library/",
                                  FEED_TYPE, updated))
    uploaded = "".join(_library_entry(b, base) for b in library if b.get("source") != "translation")
    return head + "".join(folders) + "".join(_entry(j, base) for j in jobs) + uploaded + "</feed>"


# ---- the folders above the books: series, reading now, recent ----

def _token_owner(token: str) -> str:
    from backend.connections import owner_for_opds_token
    return owner_for_opds_token(token) or ""


def _series_of(token: str, jobs) -> list:
    """[(series id, name, [its catalogue books in their order])] of the token's user, series with no book left out."""
    from backend import series
    by_id = {j.job_id: j for j in jobs}
    found = []
    for s in series.list_series(_token_owner(token)):
        books = [by_id[b] for b in s["books"] if b in by_id]
        if books:
            found.append((s["id"], s["name"], books))
    return found


def _reading_now(token: str, jobs) -> list:
    """[(job, percentage)] of the books the reading apps synced a position for (not finished), last read first."""
    from backend.reading_sync import book_positions
    positions = book_positions(_token_owner(token))
    found = []
    for job in jobs:
        pos = positions.get(job.job_id)
        try:
            pct = float((pos or {}).get("percentage") or 0)
        except (TypeError, ValueError):
            continue
        if pos and 0 < pct < FINISHED:
            found.append((job, pct, pos.get("timestamp") or 0))
    found.sort(key=lambda x: x[2], reverse=True)
    return [(job, pct) for job, pct, _ in found]


def _folder(feed_id: str, key: str, title: str, note: str, href: str, kind: str, updated: str) -> str:
    return ("<entry>"
            f"<title>{escape(title)}</title><id>urn:bookapp:{feed_id}:{key}</id><updated>{updated}</updated>"
            f"<content type=\"text\">{escape(note)}</content>"
            f'<link rel="subsection" href={quoteattr(href)} type="{kind}"/>'
            "</entry>")


def _folders(token: str, jobs, feed_id: str, updated: str) -> list:
    """The folders of the first page, each only when it holds something (without them it is as it always was)."""
    base = f"/opds/{token}/"
    out = []
    try:
        found = _series_of(token, jobs)
        if found:
            out.append(_folder(feed_id, "series", "Σειρές · Series", f"{len(found)}", f"{base}series/", NAV_TYPE,
                               updated))
        reading = _reading_now(token, jobs)
        if reading:
            out.append(_folder(feed_id, "reading", "Διαβάζω τώρα · Reading now", f"{len(reading)}",
                               f"{base}reading/", FEED_TYPE, updated))
    except Exception as e:  # the books are listed whatever happens to the folders
        logger.warning(f"E-reader catalogue: folders left out: {e}")
    if len(jobs) > RECENT_FROM:
        out.append(_folder(feed_id, "recent", "Πρόσφατα · Recent", f"{RECENT_BOOKS}", f"{base}recent/", FEED_TYPE,
                           updated))
    return out


def _sub_feed(token: str, key: str, title: str, body: str, updated: str, kind: str = FEED_TYPE) -> str:
    base = f"/opds/{token}/"
    feed_id = hashlib.sha256(token.encode("utf-8")).hexdigest()[:24]
    here = f"{base}{key}/"
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:dc="http://purl.org/dc/terms/" '
            'xmlns:opds="http://opds-spec.org/2010/catalog">'
            f"<id>urn:bookapp:{feed_id}:{escape(key)}</id><title>{escape(title)}</title><updated>{updated}</updated>"
            "<author><name>BookApp</name></author>"
            f'<link rel="self" href={quoteattr(here)} type="{kind}"/>'
            f'<link rel="start" href={quoteattr(base)} type="{FEED_TYPE}"/>'
            f'<link rel="up" href={quoteattr(base)} type="{FEED_TYPE}"/>'
            + body + "</feed>")


def _series_feed(token: str, own) -> str:
    jobs = _catalogue_jobs(own, token)
    feed_id = hashlib.sha256(token.encode("utf-8")).hexdigest()[:24]
    found = _series_of(token, jobs)
    entries = []
    for sid, name, books in found:
        updated = _iso(max(b.updated_at for b in books))
        entries.append(_folder(feed_id, f"series:{sid}", name, f"{len(books)}", f"/opds/{token}/series/{sid}/",
                               FEED_TYPE, updated))
    updated = _iso(max((b.updated_at for _, _, books in found for b in books), default=0))
    return _sub_feed(token, "series", "Σειρές · Series", "".join(entries), updated, NAV_TYPE)


def _one_series_feed(token: str, own, series_id: str) -> Optional[str]:
    jobs = _catalogue_jobs(own, token)
    match = next(((name, books) for sid, name, books in _series_of(token, jobs) if sid == series_id), None)
    if match is None:
        return None
    name, books = match
    body = "".join(_entry(b, f"/opds/{token}/", prefix=f"{i}. ") for i, b in enumerate(books, 1))
    return _sub_feed(token, f"series/{series_id}", name, body, _iso(max(b.updated_at for b in books)))


def _reading_feed(token: str, own) -> str:
    reading = _reading_now(token, _catalogue_jobs(own, token))
    body = "".join(_entry(job, f"/opds/{token}/", note=f"{round(pct * 100)}%") for job, pct in reading)
    return _sub_feed(token, "reading", "Διαβάζω τώρα · Reading now", body,
                     _iso(max((j.updated_at for j, _ in reading), default=0)))


def _recent_feed(token: str, own) -> str:
    jobs = sorted(_catalogue_jobs(own, token), key=lambda j: j.updated_at or 0, reverse=True)[:RECENT_BOOKS]
    body = "".join(_entry(job, f"/opds/{token}/") for job in jobs)
    return _sub_feed(token, "recent", "Πρόσφατα · Recent", body, _iso(max((j.updated_at for j in jobs), default=0)))


# Every catalogue path answers HEAD as well: a reading app may check a link before it downloads it, and a refused HEAD
# (405) left an iPhone app on "Downloading…" while Readest, which only GETs, downloaded the same book (live).
_GET_HEAD = ["GET", "HEAD"]


@router.api_route("/opds/{token}", methods=_GET_HEAD)
@router.api_route("/opds/{token}/", methods=_GET_HEAD)
async def opds_catalogue(token: str):
    from backend.request_context import reset_current_user
    ctx, own = _catalogue_user(token)
    try:
        body = await asyncio.to_thread(_feed, token, own)
        todo = await asyncio.to_thread(lambda: _comics_to_prepare(_catalogue_jobs(own, token)))
    finally:
        reset_current_user(ctx)
    if todo:
        asyncio.ensure_future(_prepare_comics(todo))
    return Response(content=body, media_type=FEED_TYPE)


async def _catalogue_page(token: str, make, media: str = FEED_TYPE) -> Response:
    """A page of the catalogue below the first one (404 for a wrong token, or for a series that is not there)."""
    from backend.request_context import reset_current_user
    ctx, own = _catalogue_user(token)
    try:
        body = await asyncio.to_thread(make, own)
    finally:
        reset_current_user(ctx)
    if body is None:
        raise HTTPException(404, "Not found.")
    return Response(content=body, media_type=media)


@router.api_route("/opds/{token}/series", methods=_GET_HEAD)
@router.api_route("/opds/{token}/series/", methods=_GET_HEAD)
async def opds_series(token: str):
    return await _catalogue_page(token, lambda own: _series_feed(token, own), NAV_TYPE)


@router.api_route("/opds/{token}/series/{series_id}", methods=_GET_HEAD)
@router.api_route("/opds/{token}/series/{series_id}/", methods=_GET_HEAD)
async def opds_one_series(token: str, series_id: str):
    from backend.series import valid_id
    if not valid_id(series_id):
        raise HTTPException(404, "Not found.")
    return await _catalogue_page(token, lambda own: _one_series_feed(token, own, series_id))


@router.api_route("/opds/{token}/reading", methods=_GET_HEAD)
@router.api_route("/opds/{token}/reading/", methods=_GET_HEAD)
async def opds_reading(token: str):
    return await _catalogue_page(token, lambda own: _reading_feed(token, own))


@router.api_route("/opds/{token}/recent", methods=_GET_HEAD)
@router.api_route("/opds/{token}/recent/", methods=_GET_HEAD)
async def opds_recent(token: str):
    return await _catalogue_page(token, lambda own: _recent_feed(token, own))


@router.api_route("/opds/{token}/library", methods=_GET_HEAD)
@router.api_route("/opds/{token}/library/", methods=_GET_HEAD)
async def opds_library(token: str):
    return await _catalogue_page(token, lambda own: _library_feed(token, own))


@router.api_route("/opds/{token}/library/series/{series_id}", methods=_GET_HEAD)
@router.api_route("/opds/{token}/library/series/{series_id}/", methods=_GET_HEAD)
async def opds_library_series(token: str, series_id: str):
    """A series' books of the Library, in their order (before the book route: "series" is no book id)."""
    from backend.series import valid_id
    if not valid_id(series_id):
        raise HTTPException(404, "Not found.")
    return await _catalogue_page(token, lambda own: _library_series_feed(token, own, series_id))


@router.api_route("/opds/{token}/library/{book_id}/{filename}", methods=_GET_HEAD)
async def opds_library_book(token: str, book_id: str, filename: str):
    """A book of the Library, its file as it was put there (the file name at the end is for the reader app)."""
    import types
    from fastapi.responses import FileResponse
    from backend import library_books
    from backend.request_context import reset_current_user
    if not library_books.valid_id(book_id):
        raise HTTPException(404, "Not found.")
    ctx, own = _catalogue_user(token)
    try:
        book = library_books.get_book(book_id)
        if not book or not own(types.SimpleNamespace(owner=book.get("owner") or "")):
            raise HTTPException(404, "Not found.")
        path = library_books.book_path(book)
        if not path.is_file():
            raise HTTPException(404, "Not found.")
        return FileResponse(str(path), media_type=library_books.FORMATS.get(book.get("format"), "application/octet-stream"),
                            filename=book.get("file_name") or path.name)
    finally:
        reset_current_user(ctx)


@router.api_route("/opds/{token}/book/{job_id}/{kind}/{filename}", methods=_GET_HEAD)
@router.api_route("/opds/{token}/book/{job_id}/{kind}", methods=_GET_HEAD)  # earlier versions' links, no file name
async def opds_book(request: Request, token: str, job_id: str, kind: str, filename: Optional[str] = None):
    """A book of the catalogue, made in the asked format on demand (as the app's own downloads are). The file name
    at the end of the link is for the reader app only. A HEAD gets what the download would (the file is made if
    needed), only without its body: the app's own HEAD would answer 404 for a file not made yet."""
    from backend import main
    from backend.job_manager import get_job
    from backend.request_context import can_view_owner, reset_current_user
    _validate_job_id(job_id)
    ctx, own = _catalogue_user(token)
    try:
        job = get_job(job_id)
        if not job or not can_view_owner(job.owner) or not own(job) or not _translated(job):
            raise HTTPException(404, "Not found.")
        allowed = {k for k, _, _ in (COMIC_FORMATS if _is_comic(job) else BOOK_FORMATS)}
        if kind not in allowed:
            raise HTTPException(404, "Not found.")
        if kind == "bilingual-epub":
            return await main.serve_bilingual(job_id, format="epub", served_name=_file_name(job, kind))
        as_download = request if request.method != "HEAD" else Request({**request.scope, "method": "GET"},
                                                                        request.receive)
        return await main.serve_output(as_download, job_id, format=kind, layout=None,
                                       served_name=_file_name(job, kind))
    finally:
        reset_current_user(ctx)


@router.api_route("/opds/{token}/cover/{job_id}", methods=_GET_HEAD)
async def opds_cover(token: str, job_id: str):
    from backend import main
    from backend.job_manager import get_job
    from backend.request_context import can_view_owner, reset_current_user
    _validate_job_id(job_id)
    ctx, own = _catalogue_user(token)
    try:
        job = get_job(job_id)
        if not job or not can_view_owner(job.owner) or not own(job):
            raise HTTPException(404, "Not found.")
        return await main.get_cover_image(job_id)
    finally:
        reset_current_user(ctx)
