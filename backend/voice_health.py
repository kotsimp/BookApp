"""
voice_health.py - Whether Microsoft's neural voices (edge-tts, a free online service with no guarantee) still answer.

Once a day the server has one short sentence read aloud (and, when that fails, every hour until it works again), and an
audiobook that got no audio at all for its parts says the same. The administrators (everyone, without user accounts)
see a banner in the page while the voices do not answer: audiobooks cannot be made until the service is back or the
edge-tts library is updated (see docs/ADMIN_MANUAL.md, "Microsoft voices").

The result is kept in data/voice_health.json. BOOKAPP_VOICE_CHECK=0 turns the daily check off; the test sandbox never
runs it.
"""
import asyncio
import json
import logging
import os
import time
import uuid
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

CHECK_EVERY = 24 * 3600          # a working service: once a day
RECHECK_FAILING = 3600           # a failing one: every hour, so that the banner goes as soon as it works again
FIRST_CHECK_DELAY = 120          # after the server starts
CHECK_TIMEOUT = 30.0
CHECK_SENTENCE = "Hello, this is a voice check."
CHECK_VOICES = ("en-US-GuyNeural", "el-GR-NestorasNeural")  # a second voice: one voice may refuse, not the service


def _state_path() -> Path:
    from backend import database
    return Path(database.DB_DIR) / "voice_health.json"


def _edge_tts_version() -> str:
    try:
        from importlib.metadata import version
        return version("edge-tts")
    except Exception:
        return ""


def monitoring_enabled() -> bool:
    if os.environ.get("BOOKAPP_TEST_MODE") == "1":
        return False
    return os.environ.get("BOOKAPP_VOICE_CHECK", "1").strip().lower() not in ("0", "false", "no", "off")


def status() -> dict[str, Any]:
    """{"ok": True / False / None (never checked), "checked_at", "last_ok", "failing_since", "error", "source",
    "edge_tts_version", "monitoring"}"""
    data: dict[str, Any] = {}
    try:
        data = json.loads(_state_path().read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    return {
        "ok": data.get("ok"),
        "checked_at": data.get("checked_at"),
        "last_ok": data.get("last_ok"),
        "failing_since": data.get("failing_since"),
        "error": data.get("error", ""),
        "source": data.get("source", ""),
        "edge_tts_version": _edge_tts_version(),
        "monitoring": monitoring_enabled(),
    }


def record(ok: bool, error: str = "", source: str = "check") -> dict[str, Any]:
    """Keeps the outcome of a check ("check") or of an audiobook that got no audio ("audiobook")."""
    now = time.time()
    before = status()
    data = {
        "ok": bool(ok),
        "checked_at": now,
        "last_ok": now if ok else before.get("last_ok"),
        "failing_since": None if ok else (before.get("failing_since") or now),
        "error": "" if ok else (error or "no audio")[:300],
        "source": source,
    }
    path = _state_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        logger.warning(f"[Voices] Check result not kept: {e}")
    if ok and before.get("ok") is False:
        logger.info("[Voices] Microsoft's voices answer again.")
    elif not ok and before.get("ok") is not False:
        logger.warning(f"[Voices] Microsoft's voices do not answer ({data['error']}): audiobooks cannot be made until "
                       f"the service is back or edge-tts is updated.")
    return status()


async def _audio_bytes(voice: str) -> int:
    import edge_tts
    total = 0
    async for chunk in edge_tts.Communicate(CHECK_SENTENCE, voice).stream():
        if chunk.get("type") == "audio":
            total += len(chunk.get("data") or b"")
    return total


async def check_voices() -> dict[str, Any]:
    """Has a short sentence read aloud (a second voice if the first gives nothing) and keeps the outcome."""
    error = ""
    for voice in CHECK_VOICES:
        try:
            if await asyncio.wait_for(_audio_bytes(voice), CHECK_TIMEOUT) > 0:
                return record(True)
            error = f"{voice}: no audio"
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            error = f"{voice}: no answer in {int(CHECK_TIMEOUT)} s"
        except Exception as e:
            error = f"{voice}: {type(e).__name__}: {str(e)[:200]}"
    return record(False, error)


def next_check_in(now: Optional[float] = None) -> float:
    """Seconds until the next check is due (0: now)."""
    st = status()
    if not st["checked_at"]:
        return 0.0
    every = RECHECK_FAILING if st["ok"] is False else CHECK_EVERY
    return max(0.0, float(st["checked_at"]) + every - (now or time.time()))


async def monitor() -> None:
    """The server's background check (started with the server unless turned off)."""
    await asyncio.sleep(FIRST_CHECK_DELAY)
    while True:
        try:
            wait = next_check_in()
            if wait <= 0:
                await check_voices()
                continue
            await asyncio.sleep(min(wait, 3600.0))
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.debug(f"[Voices] Check loop: {e}")
            await asyncio.sleep(600.0)
