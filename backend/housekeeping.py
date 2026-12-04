"""
housekeeping.py - The server's disk use kept within bounds, and shown to the administrators.

Once a day (backend.main starts daily_loop; the first time ten minutes after the start), while no translation,
audiobook or queue is at work (else it looks again an hour later):
- the translation cache (data/bookapp.db, table translation_cache, database.db_clean_translation_cache): the entries
  of older versions go, entries not used for CACHE_MAX_DAYS days (default 180) go, and above CACHE_MAX_MB (default
  500) the least recently used ones go, down to 90 %; then the freed room goes back to the disk (VACUUM) when it is
  worth it. A book is never touched: the cache only saves requests (a text asked again is translated again);
- the scratch files of jobs older than a day (storage_cleaner.clean_temp_storage, as at every start).

The limits are server settings (config/settings.json, or CACHE_MAX_DAYS / CACHE_MAX_MB in the environment; 0 = no
limit), set in 💾 Storage (administrators; everyone without user accounts). storage_overview() is that window's
picture: the disk, each user's originals, translations, audiobooks and Library, and what belongs to no one.
"""

import asyncio
import logging
import shutil
import time
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
TEMP_DIR = BASE_DIR / "temp"
DATA_DIR = BASE_DIR / "data"

DEFAULT_CACHE_MAX_DAYS = 180
DEFAULT_CACHE_MAX_MB = 500
MAX_CACHE_DAYS = 3650
MAX_CACHE_MB = 1_000_000
FIRST_RUN_DELAY = 600  # seconds after the start: the start itself is not slowed
EVERY = 24 * 3600
BUSY_RETRY = 3600
AUDIO_SUFFIXES = frozenset({".mp3", ".m4b", ".m4a", ".wav", ".ogg", ".opus", ".aac", ".flac"})

# the last pass, for the window ("ran at", what it removed)
_last: Dict[str, Any] = {}


# ---------------------------------------------------------------------------
# The limits
# ---------------------------------------------------------------------------

def _int_setting(key: str, default: int, top: int) -> int:
    from backend.settings_manager import get_setting
    try:
        value = int(float(get_setting(key, default)))
    except (TypeError, ValueError):
        return default
    return min(max(value, 0), top)


def cache_limits() -> Dict[str, int]:
    """{"max_days", "max_mb"}: 0 = no limit."""
    return {"max_days": _int_setting("cache_max_days", DEFAULT_CACHE_MAX_DAYS, MAX_CACHE_DAYS),
            "max_mb": _int_setting("cache_max_mb", DEFAULT_CACHE_MAX_MB, MAX_CACHE_MB)}


def set_cache_limits(max_days: Any, max_mb: Any) -> Dict[str, int]:
    """Saves the limits (whole numbers, 0 = no limit); ValueError with the reason otherwise."""
    from backend.settings_manager import save_setting
    try:
        days, mb = int(max_days), int(max_mb)
    except (TypeError, ValueError):
        raise ValueError("Τα όρια είναι ακέραιοι αριθμοί (0 = χωρίς όριο).")
    if not (0 <= days <= MAX_CACHE_DAYS) or not (0 <= mb <= MAX_CACHE_MB):
        raise ValueError(f"Οι ημέρες είναι από 0 έως {MAX_CACHE_DAYS} και τα MB από 0 έως {MAX_CACHE_MB}.")
    save_setting("cache_max_days", days)
    save_setting("cache_max_mb", mb)
    return cache_limits()


# ---------------------------------------------------------------------------
# The cleanup
# ---------------------------------------------------------------------------

def busy() -> bool:
    """A translation, an audiobook or the batch queue at work (VACUUM holds the database for seconds)."""
    try:
        from backend.job_manager import _active_tasks
        if any(not t.done() for t in list(_active_tasks.values())):
            return True
    except Exception:
        pass
    try:
        from backend import queue_manager
        task = getattr(queue_manager, "_queue_task", None)
        if task is not None and not task.done():
            return True
    except Exception:
        pass
    return False


def clean_cache(everything: bool = False, reclaim: Optional[bool] = None) -> Dict[str, Any]:
    """The cache within its limits now (everything=True: emptied). The freed room goes back to the disk only while
    no job runs (reclaim=None: decided by busy()). Returns what was removed and the cache before and after."""
    from backend import database
    limits = cache_limits()
    before = database.db_cache_size()
    removed = database.db_clean_translation_cache(
        max_age_days=limits["max_days"] or None,
        max_bytes=(limits["max_mb"] * 1024 * 1024) or None,
        everything=everything)
    after = database.db_cache_size()
    if reclaim is None:
        reclaim = not busy()
    returned = 0
    if reclaim:
        try:  # the entries are gone already; their room goes back to the disk next time if not now
            returned = database.db_reclaim_space()
        except Exception as e:  # e.g. "database is locked": another process holds a read on the file
            logger.warning(f"The database's free room not given back to the disk now: {e}")
            reclaim = False
    report = {"removed": removed, "removed_entries": sum(removed.values()), "before": before, "after": after,
              "disk_returned": returned, "reclaimed": bool(reclaim), "limits": limits, "at": time.time()}
    _last.clear()
    _last.update(report)
    if report["removed_entries"]:
        logger.info(f"Translation cache: {report['removed_entries']} entries removed "
                    f"({', '.join(f'{k} {v}' for k, v in removed.items() if v)}); "
                    f"{before['bytes'] // 1024 // 1024} MB -> {after['bytes'] // 1024 // 1024} MB"
                    + (f", {returned // 1024 // 1024} MB given back to the disk" if returned else "") + ".")
    return report


def last_cleanup() -> Dict[str, Any]:
    return dict(_last)


def run_daily() -> Dict[str, Any]:
    """One pass: the cache, then the scratch files of a day ago. Not while a job is at work."""
    if busy():
        return {"skipped": "busy"}
    report = clean_cache()
    try:
        from backend.storage_cleaner import clean_temp_storage
        report["scratch"] = clean_temp_storage(max_age_hours=24)
    except Exception as e:
        logger.warning(f"Scratch files not cleaned: {e}")
    return report


def daily_enabled() -> bool:
    """Not in the test sandbox; BOOKAPP_HOUSEKEEPING=0 turns it off."""
    import os
    if os.environ.get("BOOKAPP_TEST_MODE") == "1":
        return False
    return os.environ.get("BOOKAPP_HOUSEKEEPING", "1").strip().lower() not in ("0", "false", "no", "off")


async def daily_loop() -> None:
    """Started with the server: the first pass ten minutes after the start, then every day; while a job is at work,
    an hour later."""
    await asyncio.sleep(FIRST_RUN_DELAY)
    while True:
        try:
            done = await asyncio.to_thread(run_daily)
        except Exception as e:  # housekeeping never stops the server
            logger.warning(f"Housekeeping failed: {e}")
            done = {}
        await asyncio.sleep(BUSY_RETRY if done.get("skipped") else EVERY)


# ---------------------------------------------------------------------------
# 💾 Storage: what takes the disk
# ---------------------------------------------------------------------------

def _size(path: Path) -> int:
    try:
        if path.is_file():
            return path.stat().st_size
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    except OSError:
        return 0


def _split_outputs(folder: Path) -> Dict[str, int]:
    """A job's results: its audiobooks (audio files) and the rest (translations, Book Insights, covers)."""
    out = {"translations": 0, "audiobooks": 0}
    try:
        for f in folder.rglob("*"):
            if f.is_file():
                key = "audiobooks" if f.suffix.lower() in AUDIO_SUFFIXES else "translations"
                out[key] += f.stat().st_size
    except OSError:
        pass
    return out


def storage_overview() -> Dict[str, Any]:
    """The disk, BookApp's share of it per user, and what belongs to no one (bytes throughout)."""
    from backend import auth, database, library_books
    accounts = auth.is_enabled()
    owners = database.db_job_owners()
    if not accounts:  # one user: jobs from a time with accounts keep their owner, and are theirs all the same
        owners = {job_id: "" for job_id in owners}
    names: Dict[str, str] = {}
    if accounts:
        try:
            names.update({u["id"]: u["username"] for u in auth.list_users()})
        except Exception:
            pass

    rows: Dict[str, Dict[str, int]] = {}

    def row(owner: str) -> Dict[str, int]:
        return rows.setdefault(owner, {"jobs": 0, "originals": 0, "translations": 0, "audiobooks": 0, "library": 0})

    leftovers = 0
    for job_id, owner in owners.items():
        row(owner)["jobs"] += 1
    for kind in ("uploads", "outputs"):
        base = TEMP_DIR / kind
        if not base.is_dir():
            continue
        for folder in base.iterdir():
            if not folder.is_dir():
                continue
            if folder.name not in owners:  # a job deleted while its files were in use, an interrupted upload
                leftovers += _size(folder)
                continue
            r = row(owners[folder.name])
            if kind == "uploads":
                r["originals"] += _size(folder)
            else:
                for k, v in _split_outputs(folder).items():
                    r[k] += v
    try:
        for owner, used in library_books.usage_by_owner().items():
            row(owner if accounts else "")["library"] += used
    except Exception as e:
        logger.warning(f"Library usage not read: {e}")

    users = []
    for owner, r in rows.items():
        total = r["originals"] + r["translations"] + r["audiobooks"] + r["library"]
        if not total and not r["jobs"]:
            continue
        # who: a user by name; the administrators' jobs (no owner); everyone (no accounts); a user deleted since
        kind = "everyone" if not accounts else ("admins" if not owner else ("user" if owner in names else "deleted"))
        users.append({"user": names.get(owner, ""), "kind": kind, **r, "total": total})
    users.sort(key=lambda u: -u["total"])

    db_files = sum(_size(p) for p in DATA_DIR.glob("*.db*"))
    cache = database.db_cache_size()
    other = {
        "database": db_files,                      # jobs, the cache, accounts, the search index
        "series_insights": _size(DATA_DIR / "series_insights"),
        "backups": _size(TEMP_DIR / "backups"),    # deleted a day after they were made
        "leftovers": leftovers,                    # job folders without a job
        "scratch": sum(_size(p) for p in TEMP_DIR.iterdir()
                       if p.name not in ("uploads", "outputs", "backups")) if TEMP_DIR.is_dir() else 0,
    }
    try:
        disk = shutil.disk_usage(BASE_DIR)
        disk_info = {"total": disk.total, "used": disk.used, "free": disk.free}
    except OSError:
        disk_info = {}
    return {
        "disk": disk_info,
        "users": users,
        "accounts": accounts,
        "other": other,
        "app_total": sum(u["total"] for u in users) + sum(other.values()),
        "cache": {**cache, "limits": cache_limits(), "last_cleanup": last_cleanup()},
    }
