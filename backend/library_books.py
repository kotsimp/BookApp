"""
library_books.py - 🏛️ Βιβλιοθήκη: each user's own e-books, kept exactly as they are (any language, any e-book format),
to download and to read from the e-reader catalogue (OPDS). Nothing in the Library is read, translated or narrated:
a book goes to translation or to an audiobook only when the user asks, as a new upload of a copy (with that upload's
own checks: format, language). A finished translation goes in only when the user asks too.

Stored in data/library/ (kept by Docker's ./data volume; the cleanup of temp/ never touches it):
  index.json            {"quota_mb": N, "books": {book id: record}}
  <book id>/<file name> the file itself
A record: id, owner ("" with accounts off), title, author, language, format (its extension), file_name, size, sha256,
source ("upload" | "translation"), job_id (a translation's job), added_at.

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


# ---------------------------------------------------------------------------
# What a file says of itself: title, author, language (read from a few KB, never run or rendered)
# ---------------------------------------------------------------------------

_META_BYTES = 512 * 1024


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


def read_metadata(path: Path, fmt: str) -> Dict[str, str]:
    """{"title", "author", "language"} the file states (EPUB, PDF, DOCX, FB2), empty where it states none. Only the
    tags are looked for in its first bytes: the file is never parsed as XML (no entities expanded) nor run."""
    found = {"title": "", "author": "", "language": ""}
    try:
        if fmt == "epub":
            container = _zip_text(path, "META-INF/container.xml")
            opf = re.search(r'full-path\s*=\s*"([^"]+)"', container)
            text = _zip_text(path, html.unescape(opf.group(1))) if opf else ""
            found.update(title=_tag(text, "title"), author=_tag(text, "creator"),
                         language=_language_code(_tag(text, "language")))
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
        elif fmt == "pdf":
            import fitz  # PyMuPDF, already used by the parsers
            with fitz.open(str(path)) as doc:
                meta = doc.metadata or {}
            found.update(title=clean_text(meta.get("title")), author=clean_text(meta.get("author"), 200))
    except Exception as e:  # a damaged or unusual file keeps its file name as its title
        logger.info(f"Library: no metadata read from {path.name}: {e}")
    return found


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
             move: bool = False) -> Dict[str, Any]:
    """Puts a file in the owner's Library: refused when its format is not one the Library keeps, when the owner has
    the same file already (409), or when it would take the owner past `limit_bytes` (413; None: no limit). `move`:
    the file is moved (an upload's temporary file), else copied. Title, author and language: as given, else as the
    file states them, else from its name."""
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
                                     "source", "job_id", "added_at")} | {
        "translatable": fmt in TRANSLATABLE, "narratable": fmt in NARRATABLE,
        "media_type": FORMATS.get(fmt, "application/octet-stream")}
