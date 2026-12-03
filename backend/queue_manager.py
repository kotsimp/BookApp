"""
queue_manager.py - Smart Serial Batch Queue Engine for BookApp.
Allows queuing multiple mixed documents (novels, technical PDFs, EPUBs, Graphic Novels, Manga)
and translating them serially (1 document at a time, each running at full 4-5x internal worker
parallelism to maximize speed without triggering API 429 rate-limit collisions).
Supports both Manual Queue review + Start and Auto-Start Queue modes.

User accounts mode (BOOKAPP_AUTH=1): a document uses the own Gemini keys of the user who queued it. When that user's
quota runs out, only that user's documents wait for the renewal ("waiting_quota"); the other users' documents go on.
With accounts off the whole queue waits, as one shared key pool serves everyone.
"""

import asyncio
import contextvars
import json
import logging
import os
import time
from dataclasses import asdict, dataclass
from typing import Any, Awaitable, Callable, Dict, List, Optional

from backend.job_manager import (
    get_job, job_owner, cancel_job, update_job, clear_job_cancellation, INTERRUPTED_STEP, is_quota_error,
)
from backend.request_context import acting_for_keys, current_user, current_user_id


def _visible(item: "QueueItem") -> bool:
    """User accounts mode: a user sees and changes only the queue items of own jobs (admins and the processor: all)."""
    return current_user() is None or get_job(item.job_id) is not None

logger = logging.getLogger(__name__)


@dataclass
class QueueItem:
    job_id: str
    file_name: str
    file_type: str
    source_lang: str = "english"
    target_lang: str = "greek"
    output_format: str = "pdf"
    layout_mode: str = "standard"
    reading_direction: str = "ltr"
    ai_polish: bool = False
    api_key: Optional[str] = None
    is_comic: bool = False
    is_scanned: bool = False
    status: str = "queued"  # queued | running | done | error | cancelled
    error: Optional[str] = None
    quota_behavior: str = "wait"  # 'wait' or 'fallback'
    queued_by: str = ""  # user accounts: who queued it; their own Gemini keys translate it
    # The AI engine picked when it was queued: 'gemini', or a paid one ('anthropic', 'openai'). It runs on a paid
    # engine only when that engine is still picked as it starts (ai_engines.gemini_only), never by surprise.
    engine: str = "gemini"
    # 🏆 Μέγιστη ποιότητα: the 2nd AI pass, only when it was ticked for this book (as it was queued, or as the queue
    # was started with the form's settings); a book (not a comic) with AI Polish. Older saved queues: off.
    max_quality: bool = False


_queue_items: List[QueueItem] = []
_queue_task: Optional[asyncio.Task] = None
_queue_paused: bool = False
_queue_paused_for_quota: bool = False
_queue_auto_start: bool = False
MAX_QUEUE_ITEMS: int = 20
QUOTA_RETRY_SECONDS = 60.0  # between automatic attempts while the pool claims quota but the models are cooling down
_quota_paused_at: float = 0.0  # 0 after a restart: try at once
_owner_quota_paused_at: Dict[str, float] = {}  # user accounts: when a user's documents last stopped for quota
QUOTA_WAIT_STEP = "⏳ Αναμονή ανανέωσης ορίου Gemini (Αυτόματη συνέχιση μόλις γίνει reset)"
KEYS_REJECTED_STEP = "❌ Η Google απέρριψε το κλειδί Gemini: βάλτε ένα έγκυρο στο 🔑 Μηχανή AI & κλειδιά API (συνεχίζει μόλις αποθηκευτεί)"


def _per_user_keys() -> bool:
    from backend import user_keys
    return user_keys.enabled()


def item_key_owner(item: "QueueItem") -> str:
    """
    Whose own Gemini keys translate a queued document: who queued it, else the book's owner (also when the account
    that queued it was deleted meanwhile: its books went to the administrator who deleted it, or are gone).
    """
    if item.queued_by:
        from backend import auth
        if auth.get_user(item.queued_by) is not None:
            return item.queued_by
    return job_owner(item.job_id) or ""


def _item_engine(item: "QueueItem") -> str:
    from backend import ai_engines
    return getattr(item, "engine", "") or ai_engines.GEMINI


def _runs_on_paid_engine(engine: str) -> bool:
    """A document queued for this engine runs on a paid one: it was picked then and is still picked (the owner's
    context is set by the caller)."""
    from backend import ai_engines
    chosen = ai_engines.chosen_paid_engine()
    return bool(chosen) and chosen == engine


def _owner_has_quota(owner: str, engine: str = "gemini") -> bool:
    """The user has own keys and their quota is not used up, for a document queued for this engine (one that runs on
    a paid engine has no daily allowance)."""
    from backend.ai_polisher import is_gemini_quota_exhausted
    from backend.gemini_key_pool import GeminiKeyPool
    with acting_for_keys(owner):
        if _runs_on_paid_engine(engine):
            return True
        return bool(GeminiKeyPool.get_keys()) and not is_gemini_quota_exhausted()


def _owner_out_of_quota(owner: str, engine: str = "gemini") -> bool:
    """The user has own keys and their quota is used up, for a document queued for this engine (no keys: the free
    engines, nothing to wait for; one that runs on a paid engine: nothing to wait for either, its limits stop the work
    with a message). A document queued for Gemini waits for Gemini even when a paid engine was picked since."""
    from backend.ai_polisher import is_gemini_quota_exhausted
    from backend.gemini_key_pool import GeminiKeyPool
    with acting_for_keys(owner):
        if _runs_on_paid_engine(engine):
            return False
        return bool(GeminiKeyPool.get_keys()) and is_gemini_quota_exhausted()


def quota_retry_due() -> bool:
    return time.time() - _quota_paused_at >= QUOTA_RETRY_SECONDS


def _state_file():
    from backend import database
    return database.DB_DIR / "batch_queue.json"


def save_queue() -> None:
    """Persists the queue across restarts. API keys are never written."""
    try:
        items = []
        for it in _queue_items:
            entry = asdict(it)
            entry.pop("api_key", None)
            items.append(entry)
        state = {"items": items, "paused": _queue_paused, "paused_for_quota": _queue_paused_for_quota,
                 "auto_start": _queue_auto_start}
        path = _state_file()
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        logger.warning(f"[Queue] Could not save the queue: {e}")


def restore_queue() -> None:
    """
    Rebuilds the queue at startup. Items waiting for quota keep waiting (the monitor resumes them); items that were
    queued or running come back paused, so a restart never starts work without the user.
    """
    global _queue_paused, _queue_paused_for_quota, _queue_auto_start
    if _queue_items:
        return
    try:
        state = json.loads(_state_file().read_text(encoding="utf-8"))
        entries = list(state["items"])
    except (OSError, ValueError, KeyError, TypeError):
        state, entries = {}, []
    known = set(QueueItem.__dataclass_fields__) - {"api_key"}
    for entry in entries:
        try:
            item = QueueItem(**{k: v for k, v in entry.items() if k in known})
        except (TypeError, AttributeError):
            continue
        if get_job(item.job_id):
            _queue_items.append(item)

    # jobs left waiting by versions that did not save the queue
    from backend.database import db_list_jobs
    present = {it.job_id for it in _queue_items}
    for row in db_list_jobs(limit=-1):
        if row["status"] == "waiting_quota" and row["job_id"] not in present:
            job = get_job(row["job_id"])
            if job:
                _queue_items.append(QueueItem(
                    job_id=job.job_id, file_name=job.file_name, file_type=job.file_type,
                    source_lang=job.source_lang, target_lang=job.target_lang,
                    output_format=job.output_format or "pdf", layout_mode=job.layout_mode,
                    reading_direction=job.reading_direction, ai_polish=job.ai_polish,
                    is_comic=job.layout_mode == "comic", status="waiting_quota", quota_behavior="wait",
                ))

    unfinished = False
    for item in _queue_items:
        job = get_job(item.job_id)
        if item.status in ("queued", "running"):
            if item.status == "running" and job.status in ("done", "error"):
                item.status = job.status
                item.error = job.error
                continue
            item.status = "queued"
            unfinished = True
            clear_job_cancellation(item.job_id)
            update_job(item.job_id, status="queued", current_step="⏳ Queued in batch (restored after restart)...")
        elif item.status == "waiting_quota":
            update_job(item.job_id, status="waiting_quota")
    _queue_paused_for_quota = any(it.status == "waiting_quota" for it in _queue_items) and (
        bool(state.get("paused_for_quota")) or not state.get("paused"))
    if _per_user_keys():
        # documents waiting for their user's quota do not hold the queue: only a pause by hand (or unfinished work)
        paused_by_hand = bool(state.get("paused")) and not state.get("paused_for_quota")
        _queue_paused = bool(unfinished or (_queue_items and paused_by_hand))
    else:
        _queue_paused = bool(unfinished or _queue_paused_for_quota or (_queue_items and state.get("paused")))
    _queue_auto_start = bool(state.get("auto_start"))
    save_queue()


def is_mixed_queue() -> bool:
    """Returns True when the batch queue contains BOTH comic/graphic novel items and regular book/document items."""
    has_comic = any(it.is_comic for it in _queue_items)
    has_book = any(not it.is_comic for it in _queue_items)
    return has_comic and has_book


def get_queue_state() -> Dict[str, Any]:
    """Returns full live snapshot of the Smart Batch Queue synced with JobManager."""
    global _queue_auto_start
    mixed = is_mixed_queue()
    if mixed and _queue_auto_start:
        _queue_auto_start = False

    serialized = []
    done_count = 0
    queued_count = 0
    running_count = 0

    for item in _queue_items:
        if not _visible(item):
            continue
        job = get_job(item.job_id)
        progress = 0
        current_step = "⏳ Waiting in queue..."
        has_output = False
        err = item.error

        if job:
            if item.status == "running" or job.status in ("running", "done", "error", "cancelled"):
                if item.status != "queued" or job.status in ("running", "done"):
                    item.status = job.status
            progress = job.progress if item.status != "queued" else 0
            current_step = job.current_step if item.status != "queued" else "⏳ Waiting in queue..."
            has_output = bool(job.output_path) and item.status == "done"
            if item.status in ("error", "waiting_quota"):
                err = job.error or item.error
                item.error = err
            else:
                err = None
                item.error = None

        if item.status == "done":
            done_count += 1
        elif item.status == "queued":
            queued_count += 1
        elif item.status == "running":
            running_count += 1

        serialized.append({
            "job_id": item.job_id,
            "file_name": item.file_name,
            "file_type": item.file_type,
            "source_lang": item.source_lang,
            "target_lang": item.target_lang,
            "output_format": item.output_format,
            "layout_mode": item.layout_mode,
            "reading_direction": item.reading_direction,
            "ai_polish": item.ai_polish,
            "is_comic": item.is_comic,
            "is_scanned": item.is_scanned,
            "status": item.status,
            "quota_behavior": getattr(item, "quota_behavior", "wait") or "wait",
            "max_quality": bool(getattr(item, "max_quality", False)),
            "progress": progress,
            "current_step": current_step,
            "has_output": has_output,
            "error": err,
        })

    is_running = bool(_queue_task and not _queue_task.done()) or running_count > 0

    from backend.ai_polisher import get_gemini_quota_info
    q_info = get_gemini_quota_info()
    quota_exhausted = q_info["exhausted"]
    quota_message = q_info["message"]
    per_user = _per_user_keys()
    if quota_exhausted and q_info.get("cooldown_time_str"):
        mine = [it for it in _queue_items if _visible(it)] if per_user else _queue_items
        pending = [it for it in mine if it.status not in ("done", "cancelled")] or mine
        modes = {getattr(it, "quota_behavior", "wait") or "wait" for it in pending}
        if per_user and "wait" in modes:
            behavior_text = (
                "Τα έγγραφά σας με επιλογή «Αναμονή» περιμένουν την ανανέωση του ορίου των δικών σας κλειδιών και "
                "συνεχίζουν αυτόματα· τα έγγραφα των άλλων χρηστών συνεχίζουν με τα δικά τους κλειδιά."
            )
        elif modes == {"wait", "fallback"}:
            behavior_text = (
                "Τα έγγραφα με επιλογή «Αναμονή» περιμένουν την ανανέωση ορίου (και σταματούν την ουρά μέχρι τότε)· "
                "όσα έχουν fallback συνεχίζουν με τη βασική μηχανή μετάφρασης (χωρίς AI polish)."
            )
        elif modes == {"fallback"}:
            behavior_text = "Η ουρά συνεχίζει με τη βασική μηχανή μετάφρασης (χωρίς AI polish) για τα έγγραφα με επιλογή fallback."
        else:
            behavior_text = "Η ουρά βρίσκεται σε αυτόματη αναμονή ανανέωσης ορίου (100% ποιότητα Gemini AI Polish) και θα συνεχίσει αυτόματα μόλις μηδενίσει ο χρόνος."
        quota_message = (
            f"Εξαντλήθηκε το ημερήσιο όριο του Gemini API (Free Tier). "
            f"{behavior_text} "
            f"Ανανέωση ορίου σε ~{q_info['cooldown_time_str']} ή προσθέστε API Key στις Ρυθμίσεις για άμεση συνέχιση."
        )

    paused_for_quota = _queue_paused_for_quota
    if per_user:  # only the viewer's own documents wait for the viewer's own quota
        paused_for_quota = any(entry["status"] == "waiting_quota" for entry in serialized)
    return {
        "items": serialized,
        "is_running": is_running,
        "paused": _queue_paused,
        "paused_for_quota": paused_for_quota,
        "auto_start": _queue_auto_start,
        "is_mixed": mixed,
        "done_count": done_count,
        "queued_count": queued_count,
        "total_count": len(serialized),
        "max_items": MAX_QUEUE_ITEMS,
        "gemini_quota_exhausted": quota_exhausted,
        "gemini_quota_message": quota_message,
        "gemini_quota_reset_timestamp": q_info.get("reset_timestamp", 0.0),
        "gemini_quota_reset_time_str": q_info.get("reset_time_str", ""),
        "gemini_quota_remaining_seconds": q_info.get("remaining_seconds", 0),
    }


def _max_quality_for(requested: Any, ai_polish: Any, is_comic: bool) -> bool:
    """The 2nd AI pass revises a book's AI translation: never a comic's, never without AI Polish."""
    return bool(requested) and bool(ai_polish) and not is_comic


def _picked_engine() -> str:
    """The AI engine the user adding a document has picked: 'gemini' or a paid one."""
    from backend import ai_engines
    return ai_engines.chosen_paid_engine() or ai_engines.GEMINI


def add_to_queue(
    job_id: str,
    source_lang: str = "english",
    target_lang: str = "greek",
    output_format: str = "pdf",
    layout_mode: str = "standard",
    reading_direction: str = "ltr",
    ai_polish: bool = False,
    api_key: Optional[str] = None,
    is_comic: bool = False,
    is_scanned: bool = False,
    quota_behavior: str = "wait",
    max_quality: bool = False,
) -> QueueItem:
    """Adds an uploaded job to the batch queue (or updates/re-queues it if already present)."""
    global _queue_auto_start
    src_norm = (source_lang or "english").strip().lower()
    tgt_norm = (target_lang or "greek").strip().lower()
    if src_norm == tgt_norm:
        raise ValueError("Source and target languages must be different.")
    source_lang = src_norm
    target_lang = tgt_norm

    job = get_job(job_id)
    if not job:
        raise KeyError(f"Job '{job_id}' not found.")

    if job.status == "running":
        raise RuntimeError(f"Job '{job_id}' is already running.")

    # Auto-detect comic vs book compatibility safely for mixed batches
    from backend.gemini_key_pool import resolve_gemini_api_key, GeminiKeyPool
    resolved_key = resolve_gemini_api_key(api_key)
    has_gemini_keys = bool(resolved_key or GeminiKeyPool.get_keys())
    if not has_gemini_keys:
        quota_behavior = "fallback"
    elif not quota_behavior:
        quota_behavior = "wait"
    effective_comic = bool(
        is_comic
        or getattr(job, "layout_mode", "") == "comic"
        or job.file_type in ("cbz", "cbr")
        or (job.file_name or "").lower().endswith((".cbz", ".cbr", ".zip"))
    )
    fmt_clean = (output_format or "pdf").lower().lstrip(".")
    layout_clean = (layout_mode or "standard").lower()

    if effective_comic:
        layout_clean = "comic"
        if fmt_clean in ("txt", "docx", "doc"):
            fmt_clean = "pdf"
        if is_scanned:
            ai_polish = True
    else:
        # Protect non-comic books in mixed batches from inheriting comic-only settings
        if layout_clean == "comic" and not is_comic:
            layout_clean = "literature" if job.file_type == "epub" else "standard"
        if fmt_clean in ("cbz", "cbr"):
            fmt_clean = "pdf"
    max_quality = _max_quality_for(max_quality, ai_polish, effective_comic)

    for existing in _queue_items:
        if existing.job_id == job_id:
            if existing.status == "running":
                raise RuntimeError(f"Job '{job_id}' is already running in the queue.")
            existing.source_lang = source_lang
            existing.target_lang = target_lang
            existing.output_format = fmt_clean
            existing.layout_mode = layout_clean
            existing.reading_direction = reading_direction
            existing.ai_polish = ai_polish
            existing.api_key = api_key
            existing.is_comic = effective_comic
            existing.is_scanned = is_scanned
            existing.status = "queued"
            existing.quota_behavior = quota_behavior or "wait"
            existing.queued_by = current_user_id() or existing.queued_by
            existing.engine = _picked_engine()
            existing.max_quality = max_quality
            existing.error = None
            if is_mixed_queue():
                _queue_auto_start = False
            clear_job_cancellation(job_id)
            update_job(job_id, status="queued", progress=0, error=None, current_step="⏳ Queued in batch...")
            save_queue()
            return existing

    if len(_queue_items) >= MAX_QUEUE_ITEMS:
        raise ValueError(
            f"Το όριο της ουράς είναι {MAX_QUEUE_ITEMS} αρχεία ανά παρτίδα. "
            f"Καθαρίστε ή αφαιρέστε κάποια ολοκληρωμένα αρχεία για να προσθέσετε νέα."
        )

    item = QueueItem(
        job_id=job_id,
        file_name=job.file_name,
        file_type=job.file_type,
        source_lang=source_lang,
        target_lang=target_lang,
        output_format=fmt_clean,
        layout_mode=layout_clean,
        reading_direction=reading_direction,
        ai_polish=ai_polish,
        api_key=api_key,
        is_comic=effective_comic,
        is_scanned=is_scanned,
        status="queued",
        quota_behavior=quota_behavior or "wait",
        queued_by=current_user_id(),
        engine=_picked_engine(),
        max_quality=max_quality,
    )
    _queue_items.append(item)
    if is_mixed_queue():
        if _queue_auto_start:
            logger.info("[Queue] Mixed batch detected (books + comics) — auto-disabling Auto-Start for safe settings review.")
        _queue_auto_start = False
    clear_job_cancellation(job_id)
    update_job(job_id, status="queued", progress=0, error=None, current_step="⏳ Queued in batch...")
    save_queue()
    return item


def retry_queue_item(job_id: str) -> QueueItem:
    """Resets a failed, cancelled, or done queue item back to queued state."""
    for item in _queue_items:
        if item.job_id == job_id:
            if item.status == "running":
                raise RuntimeError(f"Job '{job_id}' is currently running.")
            job = get_job(job_id)
            if not job:
                raise KeyError(f"Job '{job_id}' no longer exists.")
            item.status = "queued"
            item.error = None
            clear_job_cancellation(job_id)
            update_job(job_id, status="queued", progress=0, error=None, current_step="⏳ Queued for retry...")
            save_queue()
            return item
    raise KeyError(f"Job '{job_id}' not found in queue.")


def set_queue_auto_start(enabled: bool) -> bool:
    global _queue_auto_start
    if enabled and is_mixed_queue():
        _queue_auto_start = False
        return False
    _queue_auto_start = bool(enabled)
    save_queue()
    return _queue_auto_start


def pause_queue() -> bool:
    global _queue_paused, _queue_paused_for_quota
    _queue_paused = True
    _queue_paused_for_quota = False
    save_queue()
    return _queue_paused


def remove_from_queue(job_id: str) -> bool:
    """Removes a job from the queue (cancelling it if currently running, or resetting queued status to idle)."""
    global _queue_paused, _queue_paused_for_quota
    for idx, item in enumerate(_queue_items):
        if item.job_id == job_id:
            if item.status == "running":
                cancel_job(job_id)
            elif item.status in ("queued", "waiting_quota"):
                job = get_job(job_id)
                if job and job.status in ("queued", "waiting_quota"):
                    update_job(job_id, status="idle", current_step="Ready")
            _queue_items.pop(idx)
            if not _queue_items:
                _queue_paused = _queue_paused_for_quota = False
            save_queue()
            return True
    return False


def clear_queue() -> int:
    """Clears all non-running items from the queue (returns number removed)."""
    global _queue_items, _queue_paused, _queue_paused_for_quota
    before = len(_queue_items)
    kept = []
    for it in _queue_items:
        if it.status == "running" or not _visible(it):
            kept.append(it)
        elif it.status in ("queued", "waiting_quota"):
            job = get_job(it.job_id)
            if job and job.status in ("queued", "waiting_quota"):
                update_job(it.job_id, status="idle", current_step="Ready")
    _queue_items = kept
    if not _queue_items:
        _queue_paused = _queue_paused_for_quota = False
    save_queue()
    return before - len(_queue_items)


def get_completed_queue_job_ids() -> List[str]:
    """Returns job_ids of all completed queue items."""
    get_queue_state()  # ensure statuses are synced with JobManager
    return [it.job_id for it in _queue_items if it.status == "done" and _visible(it)]


def _quota_wait_step(item: QueueItem) -> str:
    """What a waiting document says: a renewal, or (every key of its keys rejected by Google) a valid key."""
    from backend.gemini_key_pool import GeminiKeyPool
    try:
        if _per_user_keys():
            with acting_for_keys(item_key_owner(item)):
                rejected = GeminiKeyPool.get_pool_status().get("all_invalid")
        else:
            rejected = GeminiKeyPool.get_pool_status().get("all_invalid")
    except Exception:
        rejected = False
    return KEYS_REJECTED_STEP if rejected else QUOTA_WAIT_STEP


def _hold_for_quota(item: QueueItem, log_message: str) -> bool:
    """
    The item waits for its Gemini quota to renew. Shared keys (accounts off): the whole queue waits; returns True
    (stop the loop). User accounts: only that user's documents wait and the others go on; returns False.
    """
    global _queue_paused, _queue_paused_for_quota, _quota_paused_at
    _queue_paused_for_quota = True
    item.status = "waiting_quota"
    update_job(item.job_id, status="waiting_quota", current_step=_quota_wait_step(item))
    if _per_user_keys():
        _owner_quota_paused_at[item_key_owner(item)] = time.time()
        logger.warning(f"[Queue] Job {item.job_id} waits for its user's own Gemini quota; the queue goes on.")
        return False
    _queue_paused = True
    _quota_paused_at = time.time()
    logger.warning(log_message)
    return True


async def _process_queue_loop(
    execute_item: Callable[[QueueItem], Awaitable[None]],
) -> None:
    """Serially processes queued items one by one until queue is empty or paused.
    Each item runs in its own isolated child Task so cancelling a single running item
    never terminates the queue processor loop — it cleanly moves on to the next item.
    """
    global _queue_paused, _queue_task
    logger.info("Smart Batch Queue processor started.")
    try:
        while not _queue_paused:
            next_item = next((it for it in _queue_items if it.status == "queued"), None)
            if not next_item:
                break
            if (_per_user_keys() and (getattr(next_item, "quota_behavior", "wait") or "wait") == "wait"
                    and _owner_out_of_quota(item_key_owner(next_item), _item_engine(next_item))):
                _hold_for_quota(next_item, "")  # its user's quota is used up: no need to start it
                save_queue()
                continue

            next_item.status = "running"
            next_item.error = None
            save_queue()
            logger.info(f"[Queue] Starting job {next_item.job_id} ({next_item.file_name})")
            item_task = asyncio.create_task(execute_item(next_item))
            try:
                await item_task
                job = get_job(next_item.job_id)
                if job and job.status in ("done", "error", "cancelled"):
                    next_item.status = job.status
                    next_item.error = job.error
                    if job.status in ("error", "waiting_quota"):
                        err_str = str(job.error or "").lower()
                        if is_quota_error(err_str) or job.status == "waiting_quota":
                            if getattr(next_item, "quota_behavior", "wait") == "wait":
                                if _hold_for_quota(
                                    next_item,
                                    f"[Queue] Job {next_item.job_id} encountered quota exhaustion with quota_behavior='wait'. "
                                    f"Automatically pausing queue until quota reset.",
                                ):
                                    break
                elif not job:
                    next_item.status = "cancelled"
                elif job.status == "idle" and job.current_step == INTERRUPTED_STEP:
                    next_item.status = "queued"  # server shutdown: continue after the restart
                    _queue_paused = True
                    break
                else:
                    next_item.status = "done"
                save_queue()
            except asyncio.CancelledError:
                cur_task = asyncio.current_task()
                cancelling_fn = getattr(cur_task, "cancelling", None) if cur_task is not None else None
                if cur_task is not None and (cancelling_fn() > 0 if callable(cancelling_fn) else cur_task.cancelled()):
                    # Outer queue loop itself is being cancelled (e.g. server shutdown)
                    if not item_task.done():
                        item_task.cancel()
                    raise
                next_item.status = "cancelled"
                logger.info(f"[Queue] Job {next_item.job_id} cancelled; continuing queue.")
            except Exception as ex:
                next_item.status = "error"
                next_item.error = str(ex)
                logger.error(f"[Queue] Job {next_item.job_id} failed: {ex}")
                err_str = str(ex).lower()
                from backend.ai_polisher import DailyQuotaExhaustedError
                if isinstance(ex, DailyQuotaExhaustedError) or is_quota_error(err_str):
                    if getattr(next_item, "quota_behavior", "wait") == "wait":
                        if _hold_for_quota(
                            next_item,
                            f"[Queue] Job {next_item.job_id} raised quota exception with quota_behavior='wait'. "
                            f"Automatically pausing queue until quota reset.",
                        ):
                            break
    finally:
        save_queue()
        if _queue_task is asyncio.current_task():
            _queue_task = None
        logger.info("Smart Batch Queue processor finished/idle.")


def is_queue_paused_for_quota() -> bool:
    """Returns True if the queue is currently waiting on Gemini daily quota reset (user accounts: any document)."""
    if _per_user_keys():
        return any(_waits_for_quota(it) for it in _queue_items)
    return _queue_paused_for_quota


def resume_queue_after_quota(
    execute_item: Callable[[QueueItem], Awaitable[None]],
) -> bool:
    """
    Automatically called when Gemini API quota resets.
    Resets waiting_quota/paused items to 'queued' and restarts the queue processor.
    User accounts: called for the requester (new keys saved), only the requester's own documents go back in line.
    """
    global _queue_paused, _queue_paused_for_quota
    if _per_user_keys():
        from backend.request_context import key_owner_id
        return resume_quota_waiting_items(execute_item, owner=key_owner_id() or None)
    _queue_paused = False
    _queue_paused_for_quota = False
    resumed_any = False

    for item in _queue_items:
        if item.status in ("waiting_quota", "error"):
            err_str = str(item.error or "").lower()
            if item.status == "waiting_quota" or is_quota_error(err_str):
                if getattr(item, "quota_behavior", "wait") == "wait":
                    item.status = "queued"
                    item.error = None
                    clear_job_cancellation(item.job_id)
                    update_job(
                        item.job_id,
                        status="queued",
                        error=None,
                        current_step="🔄 Συνέχιση από checkpoint μετά από ανανέωση ορίου Gemini API...",
                    )
                    resumed_any = True

    save_queue()
    # also when the waiting file was removed meanwhile: the files behind it must not stay stuck
    if resumed_any or any(it.status == "queued" for it in _queue_items):
        logger.info("[Queue] Auto-resumed queued items after Gemini quota reset. Starting queue processor.")
        start_queue(execute_item)
        return True
    return False


def _waits_for_quota(item: QueueItem) -> bool:
    if (getattr(item, "quota_behavior", "wait") or "wait") != "wait":
        return False
    return item.status == "waiting_quota" or (item.status == "error" and is_quota_error(str(item.error or "").lower()))


def resume_quota_waiting_items(
    execute_item: Callable[[QueueItem], Awaitable[None]],
    owner: Optional[str] = None,
) -> bool:
    """
    User accounts: documents waiting for quota go back in line when the quota of the user whose keys translate them
    is available again (one user's documents, after that user saved keys; or anyone's, from the quota monitor, at
    most every QUOTA_RETRY_SECONDS per user). A queue paused by hand stays paused; one that a restart left paused
    goes on, as with shared keys (resume_queue_after_quota).
    """
    global _queue_paused_for_quota
    if (_queue_paused and not _queue_paused_for_quota) or not any(_waits_for_quota(it) for it in _queue_items):
        return False
    now = time.time()
    checked: Dict[tuple, bool] = {}
    resumed_any = False
    for item in _queue_items:
        if not _waits_for_quota(item):
            continue
        item_owner = item_key_owner(item)
        if owner is not None and item_owner != owner:
            continue
        if owner is None and now - _owner_quota_paused_at.get(item_owner, 0.0) < QUOTA_RETRY_SECONDS:
            continue
        look = (item_owner, _item_engine(item))
        if look not in checked:
            checked[look] = _owner_has_quota(*look)
            if not checked[look]:
                _owner_quota_paused_at[item_owner] = now  # the next look in QUOTA_RETRY_SECONDS
        if not checked[look]:
            continue
        item.status = "queued"
        item.error = None
        clear_job_cancellation(item.job_id)
        update_job(
            item.job_id,
            status="queued",
            error=None,
            current_step="🔄 Συνέχιση από checkpoint μετά από ανανέωση ορίου Gemini API...",
        )
        resumed_any = True
    if resumed_any:
        _queue_paused_for_quota = any(it.status == "waiting_quota" for it in _queue_items)
        logger.info("[Queue] Documents whose user's Gemini quota renewed are back in line.")
        start_queue(execute_item)  # also saves the queue
    return resumed_any


def apply_settings_to_queued_items(
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None,
    output_format: Optional[str] = None,
    layout_mode: Optional[str] = None,
    reading_direction: Optional[str] = None,
    ai_polish: Optional[bool] = None,
    api_key: Optional[str] = None,
    quota_behavior: Optional[str] = None,
    max_quality: Optional[bool] = None,
) -> int:
    """Applies the user's latest Translation Settings to all currently 'queued' items
    while strictly preserving per-item Comic vs Book safety rules (🏆 Μέγιστη ποιότητα: books with AI Polish only).
    """
    src_norm = source_lang.strip().lower() if source_lang else None
    tgt_norm = target_lang.strip().lower() if target_lang else None
    if src_norm and tgt_norm and src_norm == tgt_norm:
        raise ValueError("Source and target languages must be different.")

    # Pre-validate against existing queued items so partial updates can't create source == target
    for item in _queue_items:
        if item.status != "queued" or not _visible(item):
            continue
        eff_src = src_norm or (item.source_lang or "").strip().lower()
        eff_tgt = tgt_norm or (item.target_lang or "").strip().lower()
        if eff_src and eff_tgt and eff_src == eff_tgt:
            raise ValueError("Source and target languages must be different.")

    updated = 0
    for item in _queue_items:
        if item.status != "queued" or not _visible(item):  # another user's documents keep their own settings
            continue
        if src_norm:
            item.source_lang = src_norm
        if tgt_norm:
            item.target_lang = tgt_norm
        if reading_direction:
            item.reading_direction = reading_direction
        if api_key is not None:
            item.api_key = api_key or None
        if quota_behavior:
            item.quota_behavior = quota_behavior
        else:
            from backend.gemini_key_pool import resolve_gemini_api_key
            if _per_user_keys():
                with acting_for_keys(item_key_owner(item)):  # the keys of who queued it, not of who pressed Start
                    resolved_key = resolve_gemini_api_key(item.api_key)
            else:
                resolved_key = resolve_gemini_api_key(item.api_key)
            if not resolved_key:
                item.quota_behavior = "fallback"

        fmt_clean = (output_format or item.output_format or "pdf").lower().lstrip(".")
        layout_clean = (layout_mode or item.layout_mode or "standard").lower()

        if item.is_comic:
            item.layout_mode = "comic"
            item.output_format = "pdf" if fmt_clean in ("txt", "docx", "doc") else fmt_clean
            if item.is_scanned:
                item.ai_polish = True
            elif ai_polish is not None:
                item.ai_polish = bool(ai_polish)
        else:
            if layout_clean == "comic":
                # Preserve existing book layout (e.g. 'literature') instead of clobbering it to 'standard'
                if item.layout_mode in ("literature", "standard"):
                    layout_clean = item.layout_mode
                else:
                    layout_clean = "literature" if item.file_type == "epub" else "standard"
            if fmt_clean in ("cbz", "cbr"):
                fmt_clean = "pdf"
            item.layout_mode = layout_clean
            item.output_format = fmt_clean
            if ai_polish is not None:
                item.ai_polish = bool(ai_polish)
        wanted = item.max_quality if max_quality is None else max_quality
        item.max_quality = _max_quality_for(wanted, item.ai_polish, item.is_comic)
        updated += 1
    if updated:
        save_queue()
    return updated


def start_queue(
    execute_item: Callable[[QueueItem], Awaitable[None]],
) -> Dict[str, Any]:
    """Starts or resumes background serial queue processing."""
    global _queue_task, _queue_paused
    _queue_paused = False
    save_queue()
    has_queued = any(it.status == "queued" for it in _queue_items)
    if has_queued and (_queue_task is None or _queue_task.done()):
        try:
            loop = asyncio.get_running_loop()
            # A fresh context: the processor serves every user's documents, not only those of who pressed Start
            _queue_task = loop.create_task(_process_queue_loop(execute_item), context=contextvars.Context())
        except RuntimeError:
            _queue_task = None
    return get_queue_state()
