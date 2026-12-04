"""
database.py - Persistent SQLite Database & Translation Cache for BookApp.
Provides:
1. Persistent job storage across server restarts (data/bookapp.db).
2. Content-hash based Translation & AI Polish semantic cache (SHA256).
3. Thread-safe operations using SQLite WAL (Write-Ahead-Logging) mode and thread-locking.
"""

import json
import time
import hashlib
import sqlite3
import threading
import logging
from pathlib import Path
from typing import Optional, Any, Dict, List, Set

logger = logging.getLogger(__name__)

DB_DIR = Path(__file__).resolve().parent.parent / "data"
DB_PATH = DB_DIR / "bookapp.db"

_db_lock = threading.RLock()


def _get_connection() -> sqlite3.Connection:
    """Returns a SQLite connection configured with WAL mode and row factory."""
    DB_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=20.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    return conn


def init_db() -> None:
    """Initializes database schema if tables do not exist."""
    with _db_lock:
        conn = _get_connection()
        try:
            with conn:
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS jobs (
                        job_id TEXT PRIMARY KEY,
                        file_path TEXT,
                        file_name TEXT,
                        file_type TEXT,
                        status TEXT,
                        mode TEXT,
                        progress INTEGER,
                        current_step TEXT,
                        total_chunks INTEGER,
                        done_chunks INTEGER,
                        created_at REAL,
                        updated_at REAL,
                        output_path TEXT,
                        output_format TEXT,
                        layout_mode TEXT,
                        error TEXT,
                        metadata_json TEXT
                    );
                """)
                conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at DESC);
                """)
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS translation_cache (
                        cache_key TEXT PRIMARY KEY,
                        source_text TEXT,
                        translated_text TEXT,
                        source_lang TEXT,
                        target_lang TEXT,
                        engine TEXT,
                        created_at REAL,
                        hits INTEGER DEFAULT 1,
                        last_used REAL
                    );
                """)
                conn.execute("""
                    CREATE INDEX IF NOT EXISTS idx_cache_key ON translation_cache(cache_key);
                """)
                # when each entry was last used (the cache's cleanup keeps what is used): a database from before
                # starts from when its entries were made
                if "last_used" not in {r[1] for r in conn.execute("PRAGMA table_info(translation_cache)")}:
                    conn.execute("ALTER TABLE translation_cache ADD COLUMN last_used REAL")
                    conn.execute("UPDATE translation_cache SET last_used = created_at WHERE last_used IS NULL")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_cache_last_used ON translation_cache(last_used)")
        finally:
            conn.close()


# Initialize schema on module import
init_db()


# ---------------------------------------------------------------------------
# Job Persistence Operations
# ---------------------------------------------------------------------------

def db_save_job(job_dict: Dict[str, Any]) -> None:
    """Inserts or updates a job record in the database."""
    with _db_lock:
        conn = _get_connection()
        try:
            with conn:
                conn.execute("""
                    INSERT INTO jobs (
                        job_id, file_path, file_name, file_type, status, mode,
                        progress, current_step, total_chunks, done_chunks,
                        created_at, updated_at, output_path, output_format,
                        layout_mode, error, metadata_json
                    ) VALUES (
                        :job_id, :file_path, :file_name, :file_type, :status, :mode,
                        :progress, :current_step, :total_chunks, :done_chunks,
                        :created_at, :updated_at, :output_path, :output_format,
                        :layout_mode, :error, :metadata_json
                    )
                    ON CONFLICT(job_id) DO UPDATE SET
                        file_path=excluded.file_path,
                        file_name=excluded.file_name,
                        file_type=excluded.file_type,
                        status=excluded.status,
                        mode=excluded.mode,
                        progress=excluded.progress,
                        current_step=excluded.current_step,
                        total_chunks=excluded.total_chunks,
                        done_chunks=excluded.done_chunks,
                        updated_at=excluded.updated_at,
                        output_path=excluded.output_path,
                        output_format=excluded.output_format,
                        layout_mode=excluded.layout_mode,
                        error=excluded.error,
                        metadata_json=excluded.metadata_json;
                """, {
                    "job_id": job_dict.get("job_id"),
                    "file_path": job_dict.get("file_path", ""),
                    "file_name": job_dict.get("file_name", ""),
                    "file_type": job_dict.get("file_type", ""),
                    "status": job_dict.get("status", "idle"),
                    "mode": job_dict.get("mode", ""),
                    "progress": int(job_dict.get("progress") or 0),
                    "current_step": job_dict.get("current_step") or "",
                    "total_chunks": int(job_dict.get("total_chunks") or 0),
                    "done_chunks": int(job_dict.get("done_chunks") or 0),
                    "created_at": float(job_dict.get("created_at") or time.time()),
                    "updated_at": float(job_dict.get("updated_at") or time.time()),
                    "output_path": job_dict.get("output_path"),
                    "output_format": job_dict.get("output_format"),
                    "layout_mode": job_dict.get("layout_mode", "standard"),
                    "error": job_dict.get("error"),
                    "metadata_json": json.dumps(job_dict.get("metadata", {}), ensure_ascii=False) if isinstance(job_dict.get("metadata"), dict) else job_dict.get("metadata_json", "{}"),
                })
        except Exception as e:
            logger.warning(f"Error persisting job {job_dict.get('job_id')} to DB: {e}")
        finally:
            conn.close()


def db_get_job(job_id: str) -> Optional[Dict[str, Any]]:
    """Retrieves a single job by job_id from the database."""
    with _db_lock:
        conn = _get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,))
            row = cursor.fetchone()
            if row:
                return dict(row)
            return None
        except Exception as e:
            logger.warning(f"Error fetching job {job_id} from DB: {e}")
            return None
        finally:
            conn.close()


def db_list_jobs(limit: int = 100) -> List[Dict[str, Any]]:
    """Returns most recent jobs from the database."""
    with _db_lock:
        conn = _get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,))
            rows = cursor.fetchall()
            return [dict(r) for r in rows]
        except Exception as e:
            logger.warning(f"Error listing jobs from DB: {e}")
            return []
        finally:
            conn.close()


def db_delete_job(job_id: str) -> bool:
    """Deletes a job from the database."""
    with _db_lock:
        conn = _get_connection()
        try:
            with conn:
                res = conn.execute("DELETE FROM jobs WHERE job_id = ?", (job_id,))
                return res.rowcount > 0
        except Exception as e:
            logger.warning(f"Error deleting job {job_id} from DB: {e}")
            return False
        finally:
            conn.close()


def db_clear_all_jobs() -> int:
    """Deletes all job records from the SQLite jobs table (preserves translation cache)."""
    with _db_lock:
        conn = _get_connection()
        try:
            with conn:
                res = conn.execute("DELETE FROM jobs")
                return res.rowcount
        except Exception as e:
            logger.warning(f"Error clearing all jobs from DB: {e}")
            return 0
        finally:
            conn.close()


def db_delete_test_jobs() -> List[str]:
    """Deletes test-generated jobs (test sandbox only) from the SQLite jobs table and returns their job IDs."""
    from backend.job_manager import is_test_job_identifier
    deleted_ids: List[str] = []

    with _db_lock:
        conn = _get_connection()
        try:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute("SELECT job_id, file_name FROM jobs")
            rows = cursor.fetchall()
            for r in rows:
                if is_test_job_identifier(r["job_id"], r["file_name"]):
                    deleted_ids.append(r["job_id"])

            if deleted_ids:
                with conn:
                    cursor.executemany("DELETE FROM jobs WHERE job_id = ?", [(jid,) for jid in deleted_ids])
            return deleted_ids
        except Exception as e:
            logger.warning(f"Error deleting test jobs from DB: {e}")
            return []
        finally:
            conn.close()



def db_job_owners() -> Dict[str, str]:
    """Every job's owner (job id -> user id; "" for the administrators' jobs and without user accounts)."""
    with _db_lock:
        conn = _get_connection()
        try:
            out = {}
            for row in conn.execute("SELECT job_id, metadata_json FROM jobs"):
                try:
                    out[row["job_id"]] = str((json.loads(row["metadata_json"] or "{}") or {}).get("owner") or "")
                except (ValueError, TypeError, AttributeError):
                    out[row["job_id"]] = ""
            return out
        finally:
            conn.close()


def db_reset_orphaned_running_jobs() -> int:
    """Resets any stale 'running' or 'queued' jobs left over after a server restart to 'idle' so they can resume cleanly."""
    with _db_lock:
        conn = _get_connection()
        try:
            with conn:
                res = conn.execute(
                    "UPDATE jobs SET status = 'idle', current_step = 'Ready to resume (saved checkpoint)' WHERE status IN ('running', 'queued')"
                )
                return res.rowcount
        except Exception as e:
            logger.warning(f"Error resetting orphaned running jobs in DB: {e}")
            return 0
        finally:
            conn.close()


def db_get_all_job_ids() -> Set[str]:
    """All persisted job ids. Raises on database errors, so cleanup never mistakes 'unknown' for 'no jobs'."""
    with _db_lock:
        conn = _get_connection()
        try:
            return {r[0] for r in conn.execute("SELECT job_id FROM jobs").fetchall()}
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Semantic Translation & Polish Cache Operations
# ---------------------------------------------------------------------------

def compute_cache_key(source_text: str, source_lang: str, target_lang: str, engine: str, extra: str = "") -> str:
    """Computes a SHA256 cache key for text and translation/polish parameters."""
    normalized = (source_text or "").strip()
    payload = f"{(source_lang or '').lower()}->{(target_lang or '').lower()}::{(engine or '').lower()}::{extra or ''}::{normalized}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def db_get_cached_translation(cache_key: str) -> Optional[str]:
    """Retrieves cached translation if available and increments hit counter."""
    with _db_lock:
        conn = _get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute(
                "SELECT translated_text FROM translation_cache WHERE cache_key = ?",
                (cache_key,)
            )
            row = cursor.fetchone()
            if row:
                try:
                    with conn:
                        conn.execute(
                            "UPDATE translation_cache SET hits = hits + 1, last_used = ? WHERE cache_key = ?",
                            (time.time(), cache_key)
                        )
                except Exception:
                    pass
                return row[0]
            return None
        except Exception as e:
            logger.warning(f"Error reading translation cache: {e}")
            return None
        finally:
            conn.close()


def db_set_cached_translation(
    cache_key: str,
    source_text: str,
    translated_text: str,
    source_lang: str,
    target_lang: str,
    engine: str,
) -> None:
    """Stores a translation result into the cache."""
    if not source_text or not translated_text or not str(source_text).strip() or not str(translated_text).strip():
        return
    with _db_lock:
        conn = _get_connection()
        try:
            with conn:
                now = time.time()
                conn.execute("""
                    INSERT INTO translation_cache (
                        cache_key, source_text, translated_text, source_lang,
                        target_lang, engine, created_at, hits, last_used
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)
                    ON CONFLICT(cache_key) DO UPDATE SET
                        translated_text = excluded.translated_text,
                        hits = hits + 1,
                        last_used = excluded.last_used;
                """, (
                    cache_key, source_text.strip(), translated_text.strip(),
                    source_lang.lower(), target_lang.lower(), engine.lower(),
                    now, now
                ))
        except Exception as e:
            logger.warning(f"Error writing translation cache: {e}")
        finally:
            conn.close()


def db_get_cache_stats() -> Dict[str, Any]:
    """Returns statistics about the translation cache."""
    with _db_lock:
        conn = _get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*), COALESCE(SUM(hits), 0) FROM translation_cache;")
            count, total_hits = cursor.fetchone()
            return {"cached_entries": count, "total_hits": total_hits}
        except Exception as e:
            from backend.safe_errors import public_text
            return {"cached_entries": 0, "total_hits": 0, "error": public_text(str(e))}
        finally:
            conn.close()


# ---------------------------------------------------------------------------
# Keeping the translation cache within bounds (backend/housekeeping.py runs it once a day)
# ---------------------------------------------------------------------------

# What the current code asks the cache for. Its keys carry the engine's version, so the entries of an older version
# (gemini_polish_v3, _v4, the first comic Vision, the free engine's first keys) are never asked for again. A new
# engine name must be added here, or its entries are cleaned away every day (test_database_and_cache checks the code).
CACHE_ENGINES_IN_USE = frozenset({"gemini_polish_v5", "gemini_comic_vision_v2", "google"})
CACHE_ENGINE_PREFIXES_IN_USE = ("paid_v1:",)  # Claude and OpenAI: paid_v1:<engine>:<model>
GOOGLE_KEY_ENGINE = "google_v2"  # the free engine's entries (engine "google") are keyed with this (translator.py)

# an entry's size: its two texts and about what its key, columns and index take
_ENTRY_BYTES = ("length(CAST(COALESCE(source_text, '') AS BLOB)) + length(CAST(COALESCE(translated_text, '') AS BLOB))"
                " + 160")


def _delete_cache_keys(conn: sqlite3.Connection, keys: List[str]) -> None:
    for i in range(0, len(keys), 500):
        chunk = keys[i:i + 500]
        conn.execute(f"DELETE FROM translation_cache WHERE cache_key IN ({','.join('?' * len(chunk))})", chunk)


def db_cache_size() -> Dict[str, Any]:
    """The translation cache: its entries, their size in bytes and the earliest last use (or None)."""
    with _db_lock:
        conn = _get_connection()
        try:
            count, size, oldest = conn.execute(
                f"SELECT COUNT(*), COALESCE(SUM({_ENTRY_BYTES}), 0), MIN(COALESCE(last_used, created_at)) "
                "FROM translation_cache").fetchone()
            return {"entries": int(count), "bytes": int(size), "oldest_use": oldest}
        finally:
            conn.close()


def db_clean_translation_cache(max_age_days: Optional[float] = None, max_bytes: Optional[int] = None,
                               everything: bool = False, now: Optional[float] = None) -> Dict[str, int]:
    """
    Removes what the cache will never, or hardly ever, be asked for: the entries of older versions; entries not used
    for max_age_days; above max_bytes, the least recently used ones, down to 90 % of it (everything=True: all of
    it). A book is never touched (the cache only saves requests: a text asked again is translated again).
    Returns the entries removed, by reason.
    """
    now = time.time() if now is None else now
    out = {"old_versions": 0, "unused": 0, "over_limit": 0, "all": 0}
    with _db_lock:
        conn = _get_connection()
        try:
            with conn:
                if everything:
                    out["all"] = conn.execute("DELETE FROM translation_cache").rowcount
                    return out
                in_use = sorted(CACHE_ENGINES_IN_USE)
                out["old_versions"] = conn.execute(
                    f"DELETE FROM translation_cache WHERE COALESCE(engine, '') NOT IN ({','.join('?' * len(in_use))})"
                    + "".join(" AND COALESCE(engine, '') NOT LIKE ?" for _ in CACHE_ENGINE_PREFIXES_IN_USE),
                    (*in_use, *(p + "%" for p in CACHE_ENGINE_PREFIXES_IN_USE))).rowcount
                # the free engine's entries under its first keys (those could hold fuzzy matches)
                stale = [r["cache_key"] for r in conn.execute(
                    "SELECT cache_key, source_text, source_lang, target_lang FROM translation_cache "
                    "WHERE engine = 'google'").fetchall()
                    if r["cache_key"] != compute_cache_key(r["source_text"], r["source_lang"], r["target_lang"],
                                                           GOOGLE_KEY_ENGINE)]
                _delete_cache_keys(conn, stale)
                out["old_versions"] += len(stale)
                if max_age_days and max_age_days > 0:
                    out["unused"] = conn.execute(
                        "DELETE FROM translation_cache WHERE COALESCE(last_used, created_at, 0) < ?",
                        (now - float(max_age_days) * 86400,)).rowcount
                if max_bytes and max_bytes > 0:
                    total = conn.execute(f"SELECT COALESCE(SUM({_ENTRY_BYTES}), 0) FROM translation_cache").fetchone()[0]
                    if total > max_bytes:
                        target, doomed = int(max_bytes * 0.9), []
                        for r in conn.execute(f"SELECT cache_key, {_ENTRY_BYTES} AS size FROM translation_cache "
                                              "ORDER BY COALESCE(last_used, created_at, 0) ASC").fetchall():
                            if total <= target:
                                break
                            doomed.append(r["cache_key"])
                            total -= r["size"]
                        _delete_cache_keys(conn, doomed)
                        out["over_limit"] = len(doomed)
            return out
        finally:
            conn.close()


def _db_file_bytes() -> int:
    return sum(p.stat().st_size for p in (DB_PATH, DB_PATH.with_name(DB_PATH.name + "-wal")) if p.exists())


def db_reclaim_space(min_free_bytes: int = 50 * 1024 * 1024, min_share: float = 0.2,
                     min_bytes: int = 5 * 1024 * 1024) -> int:
    """
    SQLite keeps the room of deleted rows inside its file: VACUUM gives it back to the disk, when at least
    min_free_bytes of the file is free, or min_share of it and at least min_bytes, and the disk has room for the copy
    VACUUM writes. It holds the database for its duration (seconds), so housekeeping calls it only while no job runs.
    Returns the bytes the file shrank by (0: not needed or not possible).
    """
    import shutil
    with _db_lock:
        conn = _get_connection()
        try:
            page = conn.execute("PRAGMA page_size").fetchone()[0]
            free = page * conn.execute("PRAGMA freelist_count").fetchone()[0]
            total = page * conn.execute("PRAGMA page_count").fetchone()[0]
            if not (free >= min_free_bytes or (free >= min_share * total and free >= min_bytes)):
                return 0
            before = _db_file_bytes()
            if shutil.disk_usage(DB_DIR).free < 2.5 * before:
                logger.warning("The database's free room was not given back to the disk: too little free disk space "
                               "for VACUUM's copy.")
                return 0
            conn.execute("VACUUM")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()
    return max(0, before - _db_file_bytes())
