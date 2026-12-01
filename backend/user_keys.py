"""
user_keys.py - Each user's own Gemini API keys (user accounts mode, BOOKAPP_AUTH=1).

With user accounts on, every user (administrators too) adds, sees and uses only their own keys: up to
gemini_key_pool.MAX_KEYS of them, kept in data/auth.db (table user_api_keys; the file is readable only by the server
account) and deleted together with the account. Nobody else sees them, not even masked, and no other user's work
uses them. GeminiKeyPool reads the keys of request_context.key_owner_id(): the signed-in user, or the user who queued
a document in the batch queue.

With user accounts off nothing here is used: the one shared pool stays in config/settings.json.

The shared pool of a server that switches user accounts on (config/settings.json) becomes the first administrator's
own keys, once (migrate_legacy_keys), and leaves config/settings.json. GEMINI_API_KEY from the environment is not
used while user accounts are on: it would be everyone's key.
"""

import logging
import time
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def enabled() -> bool:
    """Per-user keys are on exactly when user accounts are."""
    from backend import auth
    return auth.is_enabled()


def _clean(keys: Any, limit: int) -> List[str]:
    out: List[str] = []
    for k in keys or []:
        if isinstance(k, str) and k.strip() and k.strip() not in out:
            out.append(k.strip())
    return out[:limit]


def _max_keys() -> int:
    from backend.gemini_key_pool import MAX_KEYS
    return MAX_KEYS


def get_keys(user_id: str) -> List[str]:
    """The user's own keys in slot order ([] for no user)."""
    if not user_id:
        return []
    from backend import auth
    with auth._db() as c:
        rows = c.execute("SELECT api_key FROM user_api_keys WHERE user_id = ? ORDER BY position",
                         (user_id,)).fetchall()
    return _clean([r["api_key"] for r in rows], _max_keys())


def set_keys(user_id: str, keys: List[str]) -> List[str]:
    """Replaces the user's keys (cleaned, without duplicates, at most MAX_KEYS) and returns them."""
    if not user_id:
        raise ValueError("API keys belong to a signed-in user.")
    cleaned = _clean(keys, _max_keys())
    from backend import auth
    now = time.time()
    with auth._db() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("DELETE FROM user_api_keys WHERE user_id = ?", (user_id,))
        c.executemany("INSERT INTO user_api_keys (user_id, position, api_key, added_at) VALUES (?, ?, ?, ?)",
                      [(user_id, i, k, now) for i, k in enumerate(cleaned)])
    return cleaned


def delete_keys(user_id: str) -> None:
    if not user_id:
        return
    from backend import auth
    with auth._db() as c:
        c.execute("DELETE FROM user_api_keys WHERE user_id = ?", (user_id,))


def owners_with_keys() -> List[str]:
    """Ids of the users who have keys (for the quota monitor)."""
    from backend import auth
    with auth._db() as c:
        return [r["user_id"] for r in c.execute("SELECT DISTINCT user_id FROM user_api_keys").fetchall()]


def _first_admin() -> Optional[Dict[str, Any]]:
    from backend import auth
    with auth._db() as c:
        row = c.execute("SELECT id, username FROM users WHERE role = 'admin' AND disabled = 0 "
                        "ORDER BY created_at, username LIMIT 1").fetchone()
    return {"id": row["id"], "username": row["username"]} if row else None


def migrate_legacy_keys() -> Optional[str]:
    """
    User accounts on: the keys of the shared pool in config/settings.json (entered before accounts were switched
    on, or while they were off) become the first administrator's own keys and leave config/settings.json. Nothing
    happens before the first administrator exists. Returns that administrator's name when keys were moved.
    """
    if not enabled():
        return None
    from backend.settings_manager import _settings_lock, load_settings, save_settings
    with _settings_lock:
        try:
            settings = load_settings()
        except OSError as e:
            logger.warning(f"[Keys] The shared key pool could not be read: {e}")
            return None
        raw = settings.get("gemini_api_keys")
        legacy = list(raw) if isinstance(raw, list) else []
        single = settings.get("gemini_api_key")
        if isinstance(single, str):
            legacy.append(single)
        legacy = _clean(legacy, 10 ** 6)
        if not legacy and "gemini_api_keys" not in settings and "gemini_api_key" not in settings:
            return None
        admin = _first_admin() if legacy else None
        if legacy and not admin:
            return None  # moved once the first administrator exists
        moved = 0
        if admin:
            own = get_keys(admin["id"])
            merged = _clean(own + legacy, _max_keys())
            moved = len([k for k in merged if k not in own])
            set_keys(admin["id"], merged)
            dropped = len([k for k in legacy if k not in merged])
            if dropped:
                logger.warning(f"[Keys] {dropped} key(s) of the shared pool did not fit into {admin['username']}'s "
                               f"{_max_keys()} slots and were not kept.")
        settings.pop("gemini_api_keys", None)
        settings.pop("gemini_api_key", None)
        save_settings(settings)
    if admin and moved:
        logger.warning(f"[Keys] User accounts are on: the {moved} key(s) of the shared Gemini pool are now "
                       f"{admin['username']}'s own keys. Every user adds their own keys in 🔑 Gemini API Key.")
        try:
            from backend import auth
            auth.audit("system", "gemini_keys_moved", admin["username"], f"{moved} key(s) of the shared pool")
        except Exception:
            pass
        return admin["username"]
    return None
