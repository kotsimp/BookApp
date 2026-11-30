"""
library_search.py - 🔎 Search in every book of the library: a word, a few words or a "phrase in quotes", found in the
originals and the translations, with the page each is on (the reader opens there).

data/search.db holds the index, apart from the app's own database: SQLite full-text search (FTS5) over the text with
accents and case removed, so «Ελένη», «ελενη» and «ΕΛΕΝΗΣ» find each other, and a word also finds its longer forms
(«φάρ» → φάρος, φάρου). The pages themselves are kept compressed next to it, for the lines shown with each result.
Nothing here leaves the server and no Gemini request is made.

A book is indexed when a search (or a look at the index) finds it new or changed: its original (the *_original.txt
the translation kept, else the uploaded file as Book Insights reads it) and its translation. That runs in a thread of
its own, one book after another, while searches go on with what is indexed so far. A deleted book leaves the index on
the next run. Comics are not indexed: their text is part of the pictures. The index can be deleted at any time; it is
made again (it is not part of a backup).
"""

import json
import logging
import re
import sqlite3
import threading
import time
import unicodedata
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "search.db"
SCHEMA = "1"
MAX_TERMS = 8
MAX_RESULTS = 100
SNIPPET_CHARS = 110  # on each side of the first word found

_MARKS_RE = re.compile(r"[̀-ͯ᪰-᫿᷀-᷿⃐-⃿︠-︯]")
_lock = threading.Lock()  # one indexer at a time
_state: Dict[str, Any] = {"active": False, "done": 0, "total": 0, "started": 0.0, "finished": 0.0}


# ---------------------------------------------------------------------------
# Text without accents or case
# ---------------------------------------------------------------------------

def fold(text: str) -> str:
    """The text as it is indexed and searched: without accents and diacritics, in lower case (ς as σ)."""
    return _MARKS_RE.sub("", unicodedata.normalize("NFD", text or "")).casefold()


def fold_map(text: str) -> Tuple[str, List[int]]:
    """fold(text) character by character, with the index in `text` of each folded character."""
    out: List[str] = []
    where: List[int] = []
    for i, ch in enumerate(text):
        f = fold(ch)
        out.append(f)
        where.extend([i] * len(f))
    return "".join(out), where


def parse_query(query: str) -> Tuple[List[str], List[List[str]]]:
    """(words, phrases) of a query: words are matched as the start of a word of the book; "a phrase in quotes" as
    those whole words one after the other (one word in quotes: that word exactly)."""
    quoted = r"\"([^\"]*)\"|«([^»]*)»|“([^”]*)”"
    phrases: List[List[str]] = []
    for groups in re.findall(quoted, query or ""):
        tokens = re.findall(r"\w+", fold(next((g for g in groups if g), "")))
        if tokens and tokens not in phrases:
            phrases.append(tokens)
    rest = re.sub(quoted, " ", query or "")
    words = list(dict.fromkeys(w for w in re.findall(r"\w+", fold(rest)) if len(w) >= 2))
    return words[:MAX_TERMS], phrases[:MAX_TERMS]


def _fts_query(words: List[str], phrases: List[List[str]]) -> str:
    parts = [f'"{w}"*' for w in words] + ['"' + " ".join(p) + '"' for p in phrases]
    return " AND ".join(parts)


def _patterns(words: List[str], phrases: List[List[str]]) -> List["re.Pattern"]:
    """What to mark in a page's folded text: each word as the start of a word, each phrase as a whole."""
    found = [re.compile(rf"(?<!\w){re.escape(w)}\w*") for w in words]
    found += [re.compile(r"(?<!\w)" + r"\W+".join(re.escape(w) for w in p) + r"(?!\w)") for p in phrases]
    return found


def snippet(text: str, words: List[str], phrases: List[List[str]], size: int = SNIPPET_CHARS) -> List[List[Any]]:
    """The lines of a page around the first match, as [[text, marked?], ...] (the page's own text and accents)."""
    folded, where = fold_map(text)
    spans = sorted({(m.start(), m.end()) for rx in _patterns(words, phrases) for m in rx.finditer(folded)
                    if m.end() > m.start()})
    if not spans:
        flat = " ".join(text.split())
        return [[flat[:2 * size] + ("…" if len(flat) > 2 * size else ""), False]]
    first, first_end = where[spans[0][0]], where[spans[0][1] - 1] + 1
    lo, hi = max(0, first - size), min(len(text), max(first + size, first_end))
    if lo:  # whole words at both ends
        space = text.find(" ", lo, first)
        lo = space + 1 if space >= 0 else lo
    if hi < len(text):
        space = text.rfind(" ", first_end, hi)
        hi = space if space >= 0 else hi
    parts: List[List[Any]] = []
    at = lo
    for a, b in spans:
        s, e = where[a], where[b - 1] + 1
        if s < at or e > hi:
            continue
        parts += [[text[at:s], False], [text[s:e], True]]
        at = e
    parts.append([text[at:hi], False])
    out = [[re.sub(r"\s+", " ", t), m] for t, m in parts if t]
    return ([["…", False]] if lo else []) + out + ([["…", False]] if hi < len(text) else [])


# ---------------------------------------------------------------------------
# The index
# ---------------------------------------------------------------------------

def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
    wanted = {"schema": SCHEMA, "unicode": unicodedata.unidata_version}
    have = dict(conn.execute("SELECT key, value FROM meta").fetchall())
    if any(have.get(k) != v for k, v in wanted.items()):  # a new layout, or accents folded another way: anew
        for table in ("fts", "plain", "pages", "books"):
            conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.execute("DELETE FROM meta")
        conn.executemany("INSERT INTO meta(key, value) VALUES(?, ?)", wanted.items())
        conn.commit()
    conn.execute("CREATE TABLE IF NOT EXISTS books(job_id TEXT PRIMARY KEY, signature TEXT NOT NULL, title TEXT, "
                 "indexed_at REAL, pages INTEGER)")
    conn.execute("CREATE TABLE IF NOT EXISTS pages(id INTEGER PRIMARY KEY, job_id TEXT NOT NULL, kind TEXT NOT NULL, "
                 "page INTEGER NOT NULL, body BLOB NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS pages_job ON pages(job_id)")
    if _engine(conn) == "fts5":
        conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(norm, content='', "
                     "tokenize='unicode61 remove_diacritics 0')")
    else:
        conn.execute("CREATE TABLE IF NOT EXISTS plain(id INTEGER PRIMARY KEY, norm TEXT NOT NULL)")
    conn.commit()
    return conn


def _engine(conn: sqlite3.Connection) -> str:
    """'fts5' where SQLite has full-text search (almost everywhere), else 'plain' (a slower search, same results)."""
    row = conn.execute("SELECT value FROM meta WHERE key='engine'").fetchone()
    if row:
        return row[0]
    try:
        conn.execute("CREATE VIRTUAL TABLE temp.fts_probe USING fts5(x)")
        conn.execute("DROP TABLE temp.fts_probe")
        engine = "fts5"
    except sqlite3.OperationalError:
        engine = "plain"
    conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('engine', ?)", (engine,))
    return engine


def _unpack(body: bytes) -> str:
    return zlib.decompress(body).decode("utf-8")


def indexable(job) -> bool:
    return not ((getattr(job, "layout_mode", "") or "") == "comic"
                or (getattr(job, "file_type", "") or "").lower() in ("cbz", "cbr", "zip"))


def _outputs(job) -> Path:
    from backend.api.common import OUTPUT_DIR
    return OUTPUT_DIR / job.job_id


def _files(job) -> List[Tuple[str, Optional[Path]]]:
    """[(kind, file)] a book is indexed from: its original and, unless it is being made now, its translation."""
    out_dir = _outputs(job)
    found: List[Tuple[str, Optional[Path]]] = []
    originals = sorted(out_dir.glob("*_original.txt"), key=lambda f: f.stat().st_mtime, reverse=True) \
        if out_dir.is_dir() else []
    if originals:
        found.append(("original", originals[0]))
    elif job.file_path and Path(job.file_path).is_file():
        found.append(("original", None))  # the uploaded file, as Book Insights reads it
    if out_dir.is_dir() and getattr(job, "status", "") != "running":
        from backend import main
        texts = main._translated_texts(job, out_dir)
        if texts:
            found.append(("translation", texts[0]))
    return found


def signature(job) -> str:
    """What a book's index is made from: when it changes, the book is indexed again."""
    parts: List[Any] = [job.file_name or ""]
    for kind, path in _files(job):
        if path is None:
            from backend.scan_reader import sidecar_path
            path = Path(job.file_path)
            side = sidecar_path(str(path))
            if side.exists():
                parts.append(["scan", side.stat().st_mtime_ns, side.stat().st_size])
        st = path.stat()
        parts.append([kind, path.name, st.st_mtime_ns, st.st_size])
    return json.dumps(parts, ensure_ascii=False)


def _pages_of(job) -> List[Tuple[str, int, str]]:
    from backend.bilingual import split_pages
    pages: List[Tuple[str, int, str]] = []
    for kind, path in _files(job):
        if path is None:
            from backend.insights_more import extract_pages
            ft = (job.file_type or Path(job.file_path).suffix.lstrip(".")).lower()
            if ft in ("pdf", "docx", "epub", "txt"):
                pages += [(kind, n, t) for n, t in extract_pages(job.file_path, ft)[0]]
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        pages += [(kind, n or 0, t.strip()) for n, t in split_pages(text) if t.strip()]
    return pages


def _remove(conn: sqlite3.Connection, job_id: str) -> None:
    engine = _engine(conn)
    for rid, body in conn.execute("SELECT id, body FROM pages WHERE job_id=?", (job_id,)).fetchall():
        if engine == "fts5":  # a contentless index forgets a row when given the text it was made from
            conn.execute("INSERT INTO fts(fts, rowid, norm) VALUES('delete', ?, ?)", (rid, fold(_unpack(body))))
        else:
            conn.execute("DELETE FROM plain WHERE id=?", (rid,))
    conn.execute("DELETE FROM pages WHERE job_id=?", (job_id,))
    conn.execute("DELETE FROM books WHERE job_id=?", (job_id,))


def index_book(conn: sqlite3.Connection, job) -> int:
    """(Re)indexes one book; returns its number of pages (originals and translations)."""
    sig = signature(job)
    try:
        pages = _pages_of(job)
    except Exception as e:  # an unreadable file: indexed empty, tried again when it changes
        logger.warning(f"Library search: {job.job_id} could not be read: {e}")
        pages = []
    engine = _engine(conn)
    with conn:
        _remove(conn, job.job_id)
        for kind, number, text in pages:
            rid = conn.execute("INSERT INTO pages(job_id, kind, page, body) VALUES(?, ?, ?, ?)",
                               (job.job_id, kind, number, zlib.compress(text.encode("utf-8"), 6))).lastrowid
            conn.execute("INSERT INTO fts(rowid, norm) VALUES(?, ?)" if engine == "fts5"
                         else "INSERT INTO plain(id, norm) VALUES(?, ?)", (rid, fold(text)))
        conn.execute("INSERT OR REPLACE INTO books(job_id, signature, title, indexed_at, pages) VALUES(?, ?, ?, ?, ?)",
                      (job.job_id, sig, Path(job.file_name or job.job_id).stem, time.time(), len(pages)))
    return len(pages)


def stale_jobs(jobs) -> List[Any]:
    """The books of `jobs` that are not indexed yet, or changed since."""
    conn = _connect()
    try:
        known = dict(conn.execute("SELECT job_id, signature FROM books").fetchall())
    finally:
        conn.close()
    stale = []
    for job in jobs:
        if not indexable(job):
            continue
        try:
            if known.get(job.job_id) != signature(job):
                stale.append(job)
        except Exception as e:  # a file that went away meanwhile: looked at again next time
            logger.debug(f"Library search: {getattr(job, 'job_id', '?')} skipped: {e}")
            continue
    return stale


def forget_missing(conn: sqlite3.Connection) -> int:
    """Books deleted since they were indexed leave the index."""
    from backend.job_manager import job_owner
    gone = [jid for (jid,) in conn.execute("SELECT job_id FROM books").fetchall() if job_owner(jid) is None]
    with conn:
        for jid in gone:
            _remove(conn, jid)
    return len(gone)


def index_jobs(jobs) -> int:
    """Indexes these books one by one (another run going on: nothing). Returns how many were indexed."""
    if not _lock.acquire(blocking=False):
        return 0
    done = 0
    try:
        _state.update(active=True, done=0, total=len(jobs), started=time.time())
        conn = _connect()
        try:
            forget_missing(conn)
            for job in jobs:
                try:
                    index_book(conn, job)
                    done += 1
                except Exception as e:  # one book never stops the others
                    logger.warning(f"Library search: indexing {getattr(job, 'job_id', '?')} failed: {e}")
                _state["done"] += 1
        finally:
            conn.close()
    finally:
        _state.update(active=False, finished=time.time())
        _lock.release()
    return done


def start_indexing(jobs) -> bool:
    """index_jobs in a thread of its own; False when a run is already going on."""
    if _state["active"] or not jobs:
        return False
    _state.update(active=True, done=0, total=len(jobs))  # seen at once by the next look at the status
    thread = threading.Thread(target=_run_indexing, args=(list(jobs),), name="library-search-index", daemon=True)
    thread.start()
    return True


def _run_indexing(jobs) -> None:
    try:
        index_jobs(jobs)
    finally:
        if not _lock.locked():
            _state["active"] = False


def status() -> Dict[str, Any]:
    return {"active": bool(_state["active"]), "done": int(_state["done"]), "total": int(_state["total"])}


def indexed_count(job_ids: List[str]) -> int:
    if not job_ids:
        return 0
    conn = _connect()
    try:
        marks = ",".join("?" * len(job_ids))
        return conn.execute(f"SELECT count(*) FROM books WHERE job_id IN ({marks})", job_ids).fetchone()[0]
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Searching
# ---------------------------------------------------------------------------

def search(query: str, job_ids: List[str], limit: int = 60) -> Dict[str, Any]:
    """The pages of these books that hold every word (and phrase) of the query, best first:
    {"results": [{job_id, kind, page, snippet}], "books": {job_id: pages found}, "total": pages found}."""
    words, phrases = parse_query(query)
    empty = {"results": [], "books": {}, "total": 0, "words": words, "phrases": phrases}
    if not (words or phrases) or not job_ids:
        return empty
    limit = max(1, min(int(limit or 60), MAX_RESULTS))
    conn = _connect()
    try:
        marks = ",".join("?" * len(job_ids))
        if _engine(conn) == "fts5":
            match = _fts_query(words, phrases)
            base = f"FROM fts JOIN pages p ON p.id = fts.rowid WHERE fts MATCH ? AND p.job_id IN ({marks})"
            try:
                rows = conn.execute(f"SELECT p.job_id, p.kind, p.page, p.body {base} ORDER BY bm25(fts) LIMIT ?",
                                    [match, *job_ids, limit]).fetchall()
                counts = conn.execute(f"SELECT p.job_id, count(*) {base} GROUP BY p.job_id",
                                      [match, *job_ids]).fetchall()
            except sqlite3.OperationalError as e:  # a query FTS5 cannot read: nothing found
                logger.info(f"Library search: query not understood ({e})")
                return empty
        else:
            terms = words + [" ".join(p) for p in phrases]
            likes = " AND ".join("x.norm LIKE ? ESCAPE '\\'" for _ in terms)
            args = ["%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for t in terms]
            base = f"FROM plain x JOIN pages p ON p.id = x.id WHERE {likes} AND p.job_id IN ({marks})"
            rows = conn.execute(f"SELECT p.job_id, p.kind, p.page, p.body {base} ORDER BY p.job_id, p.page LIMIT ?",
                                [*args, *job_ids, limit]).fetchall()
            counts = conn.execute(f"SELECT p.job_id, count(*) {base} GROUP BY p.job_id", [*args, *job_ids]).fetchall()
    finally:
        conn.close()
    results = [{"job_id": jid, "kind": kind, "page": page, "snippet": snippet(_unpack(body), words, phrases)}
               for jid, kind, page, body in rows]
    books = {jid: n for jid, n in counts}
    return {"results": results, "books": books, "total": sum(books.values()), "words": words, "phrases": phrases}
