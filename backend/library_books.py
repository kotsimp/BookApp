"""
library_books.py - 🏛️ Βιβλιοθήκη: each user's own e-books, kept exactly as they are (any language, any e-book format),
to download and to read from the e-reader catalogue (OPDS). Nothing in the Library is read, translated or narrated:
a book goes to translation or to an audiobook only when the user asks, as a new upload of a copy (with that upload's
own checks: format, language). A finished translation goes in only when the user asks too.

Stored in data/library/ (kept by Docker's ./data volume; the cleanup of temp/ never touches it):
  index.json            {"quota_mb": N, "books": {book id: record}}
  <book id>/<file name> the file itself
A record: id, owner ("" with accounts off), title, author, language, format (its extension), file_name, size, sha256,
source ("upload" | "translation"), job_id (a translation's job), added_at, and its series: series_id (one of the
owner's series of 📚 Σειρές, backend/series.py: the same names everywhere; the membership is kept here, so the
translations' series and everything built on them are untouched), series_number, series_hint (a suggestion the user
accepts or dismisses: {"series_id" or None for a new series, "name", "number", "why"}).

A book's series is found when it comes in (recognize_series): exactly from the job it came from or from a job whose
uploaded file has the very same content (that job's series and place), or from the series its EPUB or FB2 names when
the owner has one of that name; a series it names that does not exist yet, or a job of a series with a name much like
the book's, is only suggested (never applied without the user).

Per user: a user sees and deletes their own books; an administrator sees and deletes everyone's. A user's books count
against the per-user storage limit (quota_mb, set by an administrator); administrators, and the one user of an app
without accounts, have none. The same file twice in one user's Library is refused.
"""

import hashlib
import html
import json
import logging
import os
import re
import secrets
import shutil
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

STORE_DIR = Path(__file__).resolve().parent.parent / "data" / "library"
_lock = threading.RLock()

# the formats the Library keeps: {extension: media type}
FORMATS = {
    "epub": "application/epub+zip",
    "pdf": "application/pdf",
    "mobi": "application/x-mobipocket-ebook",
    "azw3": "application/vnd.amazon.ebook",
    "azw": "application/vnd.amazon.ebook",
    "fb2": "application/x-fictionbook+xml",
    "cbz": "application/vnd.comicbook+zip",
    "cbr": "application/vnd.comicbook-rar",
    "djvu": "image/vnd.djvu",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "rtf": "application/rtf",
    "txt": "text/plain; charset=utf-8",
}
TRANSLATABLE = ("pdf", "docx", "epub", "cbz", "cbr")  # what the Translation tab takes
NARRATABLE = ("pdf", "docx", "epub")                  # what the Audiobook tab takes
MAX_FILE_BYTES = 250 * 1024 * 1024                     # as an upload to the app
DEFAULT_QUOTA_MB = 1024
MAX_QUOTA_MB = 10 * 1024 * 1024                        # 10 TB: an administrator's typing slip, not a limit
TITLE_MAX = 300
_ID_RE = re.compile(r"[0-9a-f]{12}")


class LibraryError(ValueError):
    """A request about the Library that cannot be done: `status` is its HTTP status."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def valid_id(book_id: Any) -> bool:
    return isinstance(book_id, str) and bool(_ID_RE.fullmatch(book_id))


def _index_path() -> Path:
    return STORE_DIR / "index.json"


def _load() -> Dict[str, Any]:
    try:
        data = json.loads(_index_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"books": {}}
    except Exception as e:
        logger.warning(f"library index unreadable, starting empty (a copy is kept as index.json.corrupt): {e}")
        try:
            _index_path().with_name("index.json.corrupt").write_bytes(_index_path().read_bytes())
        except OSError:
            pass
        return {"books": {}}
    if not isinstance(data, dict):
        return {"books": {}}
    books = data.get("books")
    data["books"] = {k: v for k, v in (books or {}).items() if valid_id(k) and isinstance(v, dict)} \
        if isinstance(books, dict) else {}
    return data


def _save(data: Dict[str, Any]) -> None:
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = _index_path().with_name(f".index.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, _index_path())
    finally:
        tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Names, formats, limits
# ---------------------------------------------------------------------------

def extension(file_name: str) -> str:
    return Path(file_name or "").suffix.lower().lstrip(".")


def safe_file_name(file_name: str) -> str:
    """The file's own name, without folders or characters a file system or a download refuses."""
    name = Path(str(file_name or "").replace("\\", "/")).name
    name = re.sub(r'[\x00-\x1f<>:"/\\|?*]+', "_", name).strip(" .")
    stem, ext = os.path.splitext(name)
    stem = stem[:150].strip(" .") or "book"
    return f"{stem}{ext.lower()[:10]}"


def clean_text(value: Any, limit: int = TITLE_MAX) -> str:
    return " ".join(str(value or "").split())[:limit]


def title_from_name(file_name: str) -> str:
    stem = Path(file_name or "").stem
    return clean_text(re.sub(r"[_]+", " ", stem)) or "Book"


def get_quota_mb() -> int:
    with _lock:
        value = _load().get("quota_mb")
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return DEFAULT_QUOTA_MB


def set_quota_mb(quota_mb: Any) -> int:
    try:
        value = int(quota_mb)
    except (TypeError, ValueError):
        raise LibraryError("Γράψτε το όριο σε MB (ακέραιος αριθμός).")
    if not 1 <= value <= MAX_QUOTA_MB:
        raise LibraryError(f"Το όριο πρέπει να είναι από 1 έως {MAX_QUOTA_MB} MB.")
    with _lock:
        data = _load()
        data["quota_mb"] = value
        _save(data)
    return value


def used_bytes(owner: str) -> int:
    with _lock:
        books = _load()["books"].values()
        return sum(int(b.get("size") or 0) for b in books if (b.get("owner") or "") == (owner or ""))


def usage_by_owner() -> Dict[str, int]:
    """Every owner's Library in bytes (💾 Storage, backend/housekeeping.py)."""
    out: Dict[str, int] = {}
    with _lock:
        for b in _load()["books"].values():
            owner = b.get("owner") or ""
            out[owner] = out.get(owner, 0) + int(b.get("size") or 0)
    return out


# ---------------------------------------------------------------------------
# What a file says of itself: title, author, language (read from a few KB, never run or rendered)
# ---------------------------------------------------------------------------

_META_BYTES = 512 * 1024
MAX_SERIES_NUMBER = 9999


def _tag(text: str, *names: str) -> str:
    for name in names:
        m = re.search(rf"<(?:[\w-]+:)?{name}\b[^>]*>(.*?)</(?:[\w-]+:)?{name}>", text, re.S | re.I)
        if m:
            value = clean_text(html.unescape(re.sub(r"<[^>]+>", " ", m.group(1))))
            if value:
                return value
    return ""


def _language_code(value: str) -> str:
    m = re.match(r"\s*([a-zA-Z]{2,3})(?:[-_][a-zA-Z0-9]+)?\s*$", value or "")
    return m.group(1).lower() if m else ""


def _zip_text(path: Path, member: str) -> str:
    with zipfile.ZipFile(path) as z:
        info = z.getinfo(member)
        if info.file_size > _META_BYTES * 8:
            return ""
        with z.open(info) as f:
            return f.read(_META_BYTES).decode("utf-8", "replace")


def _attrs(tag: str) -> Dict[str, str]:
    return {k.lower(): html.unescape(v) for k, v in re.findall(r'([\w:-]+)\s*=\s*"([^"]*)"', tag)}


def _epub_series(text: str) -> Dict[str, str]:
    """The series an OPF names: Calibre's <meta name="calibre:series" content=…> (and calibre:series_index), or EPUB
    3's <meta property="belongs-to-collection" id=…>name</meta> with its group-position."""
    found = {"series": "", "series_index": ""}
    metas = [(_attrs(m.group(1)), m.group(2)) for m in
             re.finditer(r"<(?:[\w-]+:)?meta\b([^>]*?)(?:/>|>(.*?)</(?:[\w-]+:)?meta>)", text, re.S | re.I)]
    for attrs, _ in metas:
        if attrs.get("name") == "calibre:series" and attrs.get("content"):
            found["series"] = clean_text(attrs["content"], 80)
        elif attrs.get("name") == "calibre:series_index" and attrs.get("content"):
            found["series_index"] = attrs["content"].strip()
    if not found["series"]:
        for attrs, body in metas:
            if attrs.get("property") == "belongs-to-collection" and (body or "").strip():
                found["series"] = clean_text(html.unescape(re.sub(r"<[^>]+>", " ", body)), 80)
                ref = "#" + attrs.get("id", "")
                for a, b in metas:
                    if a.get("refines") == ref and a.get("property") == "group-position":
                        found["series_index"] = (b or "").strip()
                break
    return found


def read_metadata(path: Path, fmt: str) -> Dict[str, str]:
    """{"title", "author", "language", "series", "series_index"} the file states (EPUB, PDF, DOCX, FB2), empty where
    it states none. Only the tags are looked for in its first bytes: the file is never parsed as XML (no entities
    expanded) nor run."""
    found = {"title": "", "author": "", "language": "", "series": "", "series_index": ""}
    try:
        if fmt == "epub":
            container = _zip_text(path, "META-INF/container.xml")
            opf = re.search(r'full-path\s*=\s*"([^"]+)"', container)
            text = _zip_text(path, html.unescape(opf.group(1))) if opf else ""
            found.update(title=_tag(text, "title"), author=_tag(text, "creator"),
                         language=_language_code(_tag(text, "language")))
            found.update(_epub_series(text))
        elif fmt == "docx":
            text = _zip_text(path, "docProps/core.xml")
            found.update(title=_tag(text, "title"), author=_tag(text, "creator"),
                         language=_language_code(_tag(text, "language")))
        elif fmt == "fb2":
            with open(path, "rb") as f:
                text = f.read(_META_BYTES).decode("utf-8", "replace")
            info = re.search(r"<title-info>(.*?)</title-info>", text, re.S)
            block = info.group(1) if info else text
            author = " ".join(x for x in (_tag(block, "first-name"), _tag(block, "last-name")) if x)
            found.update(title=_tag(block, "book-title"), author=author, language=_language_code(_tag(block, "lang")))
            seq = re.search(r"<sequence\b([^>]*)/?>", block)
            if seq:
                attrs = _attrs(seq.group(1))
                found.update(series=clean_text(attrs.get("name"), 80), series_index=(attrs.get("number") or "").strip())
        elif fmt == "pdf":
            import fitz  # PyMuPDF, already used by the parsers
            with fitz.open(str(path)) as doc:
                meta = doc.metadata or {}
            found.update(title=clean_text(meta.get("title")), author=clean_text(meta.get("author"), 200))
    except Exception as e:  # a damaged or unusual file keeps its file name as its title
        logger.info(f"Library: no metadata read from {path.name}: {e}")
    return found


def series_number(value: Any) -> Optional[float]:
    """A book's number in its series ("3", "2.5", 3): None for none or nonsense."""
    try:
        number = float(str(value).replace(",", ".").strip())
    except (TypeError, ValueError):
        return None
    if number != number or not 0 <= number <= MAX_SERIES_NUMBER:  # NaN, out of range
        return None
    return int(number) if number == int(number) else round(number, 2)


# ---------------------------------------------------------------------------
# Which series a book belongs to, as it comes in
# ---------------------------------------------------------------------------

def _name_words(name: str) -> List[str]:
    stem = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", name or "")
    stem = re.sub(r"_translated_\w+$", "", stem)
    return [w for w in re.split(r"[\W_]+", stem.casefold()) if w]


def similar_names(a: str, b: str) -> bool:
    """Two book names much alike: most of their words the same, and the same numbers ("Harry Potter 3" is never
    "Harry Potter 4")."""
    wa, wb = _name_words(a), _name_words(b)
    if not wa or not wb:
        return False
    if [w for w in wa if w.isdigit()] != [w for w in wb if w.isdigit()]:
        return False
    sa, sb = set(wa), set(wb)
    return len(sa & sb) / len(sa | sb) >= 0.75


def _owner_jobs(owner: str) -> list:
    from backend.job_manager import list_jobs
    return [j for j in list_jobs() if (j.owner or "") == (owner or "")]


def recognize_series(owner: str, path: Path, size: int, digest: str, meta: Dict[str, str], name: str,
                     job_id: Optional[str] = None) -> Dict[str, Any]:
    """{"series_id", "series_number", "series_hint"} for a book coming in (see the module's docstring). Never stops a
    book from coming in: what cannot be read is no series."""
    from backend import series
    out: Dict[str, Any] = {"series_id": None, "series_number": None, "series_hint": None}
    try:
        if job_id:  # from a job: its series, exactly
            found = series.find(job_id, owner)
            if found and (found[0] or "") == (owner or ""):
                return {**out, "series_id": found[1], "series_number": found[3] + 1}
        jobs = _owner_jobs(owner)
        for job in jobs:  # the very file a translation job was uploaded with
            original = Path(job.file_path or "")
            try:
                if original.is_file() and original.stat().st_size == size and _sha256(original) == digest:
                    found = series.find(job.job_id, owner)
                    if found and (found[0] or "") == (owner or ""):
                        return {**out, "series_id": found[1], "series_number": found[3] + 1}
            except OSError:
                continue
        named = clean_text(meta.get("series"), 80)
        number = series_number(meta.get("series_index"))
        mine = series.list_series(owner)
        if named:  # the series the file names
            same = next((x for x in mine if x["name"].casefold() == named.casefold()), None)
            if same:
                return {**out, "series_id": same["id"], "series_number": number}
            return {**out, "series_hint": {"series_id": None, "name": named, "number": number, "why": "metadata"}}
        by_id = {j.job_id: j for j in jobs}
        for x in mine:  # a job of a series with a name much like the book's: only a suggestion
            for position, jid in enumerate(x["books"], 1):
                job = by_id.get(jid)
                if job and similar_names(job.file_name or "", name):
                    return {**out, "series_hint": {"series_id": x["id"], "name": x["name"], "number": position,
                                                   "why": "name"}}
    except Exception as e:
        logger.info(f"Library: no series recognized for {name}: {e}")
    return out


def _mb(size: int) -> str:
    """'12,3': megabytes with the Greek decimal comma, as the page writes them."""
    return f"{size / 2**20:.1f}".replace(".", ",")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# The books
# ---------------------------------------------------------------------------

def book_dir(book_id: str) -> Path:
    if not valid_id(book_id):
        raise LibraryError("Το βιβλίο δεν βρέθηκε.", 404)
    return STORE_DIR / book_id


def book_path(book: Dict[str, Any]) -> Path:
    return book_dir(book["id"]) / book["file_name"]


def list_books(visible: Optional[Callable[[str], bool]] = None) -> List[Dict[str, Any]]:
    """The books whose owner `visible(owner)` accepts (all when None), the newest first."""
    with _lock:
        books = [dict(b) for b in _load()["books"].values()]
    books = [b for b in books if visible is None or visible(b.get("owner") or "")]
    return sorted(books, key=lambda b: float(b.get("added_at") or 0), reverse=True)


def get_book(book_id: str) -> Optional[Dict[str, Any]]:
    if not valid_id(book_id):
        return None
    with _lock:
        book = _load()["books"].get(book_id)
    return dict(book) if book else None


def add_file(owner: str, src: Path, file_name: str, *, limit_bytes: Optional[int] = None, title: str = "",
             author: str = "", language: str = "", source: str = "upload", job_id: Optional[str] = None,
             move: bool = False, series_from: Optional[str] = None,
             series_name: Optional[str] = None, number: Any = None) -> Dict[str, Any]:
    """Puts a file in the owner's Library: refused when its format is not one the Library keeps, when the owner has
    the same file already (409), or when it would take the owner past `limit_bytes` (413; None: no limit). `move`:
    the file is moved (an upload's temporary file), else copied. Title, author and language: as given, else as the
    file states them, else from its name. Its series: recognized (recognize_series; `series_from`: the job it
    came from), or `series_name` (a backup's: found or made by name) with `number`."""
    src = Path(src)
    name = safe_file_name(file_name)
    fmt = extension(name)
    if fmt not in FORMATS:
        raise LibraryError(f"Η μορφή «{fmt or 'χωρίς επέκταση'}» δεν μπαίνει στη Βιβλιοθήκη. Μορφές: "
                           + ", ".join(f.upper() for f in FORMATS) + ".")
    size = src.stat().st_size
    if size <= 0:
        raise LibraryError(f"Το «{name}» είναι κενό.")
    if size > MAX_FILE_BYTES:
        raise LibraryError(f"Το «{name}» ({_mb(size)} MB) υπερβαίνει το όριο των 250 MB.", 413)
    digest = _sha256(src)
    meta = read_metadata(src, fmt)
    if series_name:  # a backup's book: its series by name, made when missing
        from backend import series
        try:
            shelf = {"series_id": series.create(owner, series_name)["id"], "series_number": series_number(number),
                     "series_hint": None}
        except series.SeriesError:
            shelf = {"series_id": None, "series_number": None, "series_hint": None}
    else:
        shelf = recognize_series(owner, src, size, digest, meta, name, job_id=series_from or job_id)
    book_id = secrets.token_hex(6)
    target_dir = STORE_DIR / book_id
    with _lock:
        data = _load()
        mine = [b for b in data["books"].values() if (b.get("owner") or "") == (owner or "")]
        same = next((b for b in mine if b.get("sha256") == digest), None)
        if same:
            raise LibraryError(f"Το «{name}» υπάρχει ήδη στη Βιβλιοθήκη ως «{same.get('title')}».", 409)
        used = sum(int(b.get("size") or 0) for b in mine)
        if limit_bytes is not None and used + size > limit_bytes:
            raise LibraryError(f"Δεν χωράει το «{name}»: η Βιβλιοθήκη σας έχει όριο {limit_bytes // 2**20} MB και "
                               f"χρησιμοποιεί ήδη {_mb(used)} MB. Διαγράψτε κάποιο βιβλίο ή ζητήστε από τον "
                               f"διαχειριστή μεγαλύτερο όριο.", 413)
        while book_id in data["books"] or target_dir.exists():
            book_id = secrets.token_hex(6)
            target_dir = STORE_DIR / book_id
        target_dir.mkdir(parents=True)
        try:
            if move:
                shutil.move(str(src), str(target_dir / name))
            else:
                shutil.copyfile(src, target_dir / name)
            record = {
                "id": book_id, "owner": owner or "",
                "title": clean_text(title) or meta["title"] or title_from_name(name),
                "author": clean_text(author, 200) or meta["author"],
                "language": _language_code(language) or meta["language"],
                "format": fmt, "file_name": name, "size": size, "sha256": digest,
                "source": "translation" if source == "translation" else "upload",
                "job_id": job_id if source == "translation" else None,
                "added_at": time.time(),
                **shelf,
            }
            data["books"][book_id] = record
            _save(data)
        except Exception:
            shutil.rmtree(target_dir, ignore_errors=True)
            raise
    return dict(record)


def update_book(book_id: str, title: Any = None, author: Any = None) -> Dict[str, Any]:
    with _lock:
        data = _load()
        book = data["books"].get(book_id) if valid_id(book_id) else None
        if not book:
            raise LibraryError("Το βιβλίο δεν βρέθηκε.", 404)
        if title is not None:
            value = clean_text(title)
            if not value:
                raise LibraryError("Γράψτε έναν τίτλο.")
            book["title"] = value
        if author is not None:
            book["author"] = clean_text(author, 200)
        _save(data)
        return dict(book)


def set_series(book_id: str, series_id: Optional[str], number: Any = None) -> Dict[str, Any]:
    """The book in one of its owner's series (series_id None: in none), at `number`; a suggestion is then done."""
    from backend import series
    with _lock:
        data = _load()
        book = data["books"].get(book_id) if valid_id(book_id) else None
        if not book:
            raise LibraryError("Το βιβλίο δεν βρέθηκε.", 404)
        if series_id:
            try:
                series.get(book.get("owner") or "", series_id)
            except series.SeriesError:
                raise LibraryError("Η σειρά δεν βρέθηκε.", 404)
        book["series_id"] = series_id or None
        book["series_number"] = series_number(number) if series_id else None
        book["series_hint"] = None
        _save(data)
        return dict(book)


def dismiss_hint(book_id: str) -> Dict[str, Any]:
    with _lock:
        data = _load()
        book = data["books"].get(book_id) if valid_id(book_id) else None
        if not book:
            raise LibraryError("Το βιβλίο δεν βρέθηκε.", 404)
        book["series_hint"] = None
        _save(data)
        return dict(book)


def forget_series(series_id: str) -> int:
    """A deleted series: its books stay, in no series (and no suggestion points at it); how many were in it."""
    with _lock:
        data = _load()
        count = 0
        for book in data["books"].values():
            if book.get("series_id") == series_id:
                book["series_id"], book["series_number"] = None, None
                count += 1
            hint = book.get("series_hint")
            if isinstance(hint, dict) and hint.get("series_id") == series_id:
                book["series_hint"] = None
        _save(data)
    return count


def delete_book(book_id: str) -> Dict[str, Any]:
    with _lock:
        data = _load()
        book = data["books"].pop(book_id, None) if valid_id(book_id) else None
        if not book:
            raise LibraryError("Το βιβλίο δεν βρέθηκε.", 404)
        _save(data)
    shutil.rmtree(STORE_DIR / book_id, ignore_errors=True)
    return book


def public(book: Dict[str, Any]) -> Dict[str, Any]:
    """What the page gets of a book (not its file's path nor its hash)."""
    fmt = book.get("format") or ""
    return {k: book.get(k) for k in ("id", "owner", "title", "author", "language", "format", "file_name", "size",
                                     "source", "job_id", "added_at", "series_id", "series_number",
                                     "series_hint")} | {
        "translatable": fmt in TRANSLATABLE, "narratable": fmt in NARRATABLE,
        "media_type": FORMATS.get(fmt, "application/octet-stream")}
