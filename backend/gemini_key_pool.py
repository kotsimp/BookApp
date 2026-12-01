"""
backend/gemini_key_pool.py - Multi-Key Gemini API Pool, Quota & Rate Limit Manager.
Supports configuring up to 8 Google Gemini API keys with:
- Automatic failover and rotation across keys upon daily quota exhaustion or auth errors.
- Per-model quota isolation (e.g. one model's 20 RPD limit never kills the key for its other models).
- Independent sliding-window Rate Limiter (RPM & TPM) per key and model to prevent burst 429 stampedes.
- Accurate error parsing for Google RPC QuotaFailure, RetryInfo (retryDelay), and Retry-After headers.
- Comprehensive diagnostic routines for live and mocked environments.
- User accounts mode (BOOKAPP_AUTH=1): the pool is the key owner's own keys (backend/user_keys.py,
  request_context.key_owner_id()); with accounts off it is the one shared pool in config/settings.json.
"""

import os
import re
import time
import json
import logging
import datetime
import threading
import asyncio
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

_pool_lock = threading.RLock()
_KEY_COOLDOWNS: Dict[str, float] = {}  # key -> timestamp until which it is exhausted
_MODEL_COOLDOWNS: Dict[Tuple[str, str], float] = {}  # (key, model) -> timestamp until which this model is cooling down
MAX_KEYS = 8  # each from another Google account adds its own daily allowance per model
_RR_INDEX: Dict[str, int] = {}  # pool owner -> where next_key() continues: requests take the pool's keys in turn
_INVALID_KEYS: Dict[str, str] = {}  # key -> why Google rejected it (invalid, expired, no permission); shown while it cools

# Known default quotas for Google Gemini Free Tier
# Google sets and changes them per project and model: the quota in its 429 answer decides, these are only defaults.
DEFAULT_MODEL_RPM: Dict[str, int] = {
    "gemini-3.5-flash-lite": 15,
    "gemini-3.1-flash-lite": 15,
    "gemini-flash-lite-latest": 15,
    "gemini-3.5-flash": 15,
    "gemini-flash-latest": 15,
    "gemini-3-flash-preview": 5,
    "gemini-3.8-flash": 2,
    "gemini-2.5-flash": 15,
    "gemini-2.5-flash-lite": 15,
}
DEFAULT_MODEL_RPD: Dict[str, int] = {
    "gemini-3.5-flash-lite": 1500,
    "gemini-3.1-flash-lite": 1500,
    "gemini-flash-lite-latest": 1500,
    "gemini-3.5-flash": 20,  # GenerateRequestsPerDayPerProjectPerModel-FreeTier, seen live in November 2026
    "gemini-flash-latest": 1500,
    "gemini-3-flash-preview": 50,
    "gemini-3.8-flash": 20,
}


def record_model_daily_limit(model: str, quota_value: Any) -> None:
    """The daily request limit that Google's 429 answer gave for a model: estimates use it from then on."""
    try:
        limit = int(float(quota_value))
    except (TypeError, ValueError):
        return
    if model and limit > 0:
        DEFAULT_MODEL_RPD[model] = limit


def model_daily_limit(model: str) -> Optional[int]:
    """Requests a day one free key may send to `model` (what Google last reported, else the known default)."""
    return DEFAULT_MODEL_RPD.get(model)


def mask_api_key(key: str) -> str:
    """Safely masks an API key for logs and UI display (e.g. AIzaSy...4f2D)."""
    k = (key or "").strip()
    if not k:
        return ""
    if len(k) < 6:
        return "***"
    if len(k) <= 8:
        return f"{k[:2]}...{k[-2:]}"
    return f"{k[:6]}...{k[-4:]}"


def google_error_message(error_text: Any) -> str:
    """Google's own sentence from an error answer ('API key not valid. Please pass a valid API key.'), short."""
    text = str(error_text or "")
    start = text.find("{")
    if start >= 0:
        try:
            err = json.JSONDecoder().raw_decode(text[start:])[0].get("error") or {}  # text may follow the answer
            if isinstance(err, dict) and err.get("message"):
                return " ".join(str(err["message"]).split())[:160]
        except (ValueError, AttributeError):
            pass
        text = text[:start]  # an answer that is not Google's JSON: the words before it
    first = next((line.strip() for line in text.splitlines() if line.strip(" {}:")), "")
    return first[:160]


_REJECTED_MARKERS = ("api_key_invalid", "api key not valid", "api key expired", "authentication error (401",
                     "authentication error (403")


def rejected_key_message(error: Any) -> Optional[str]:
    """
    The message a user reads when a Gemini error means that Google rejected the key itself (not valid, expired, not
    allowed to use the Gemini API), else None. It names Google's reason and what to do.
    """
    from backend.ai_engines import PaidEngineError
    if isinstance(error, PaidEngineError):
        return None  # a paid engine's own message (ai_engines.py), never a Gemini one

    text = str(error or "")
    if not any(marker in text.lower() for marker in _REJECTED_MARKERS):
        return None
    reason = google_error_message(text) or "API key not valid"
    return (f"❌ Η Google απέρριψε το κλειδί Gemini ({reason}). Βάλτε ένα έγκυρο κλειδί στο 🔑 Gemini API Key "
            f"και δοκιμάστε ξανά.")


def is_masked_key(value: str) -> bool:
    """True for display forms produced by mask_api_key (real Gemini keys never contain '...' or '*')."""
    v = (value or "").strip()
    return "..." in v or v == "***"


def unmask_keys(values: List[str], existing: List[str]) -> List[str]:
    """
    Maps masked display values back to the stored keys they represent (so a UI round-trip of masked keys keeps the
    real keys) and drops masked values that match no stored key — a masked string must never be saved as a key.
    """
    out: List[str] = []
    for v in values or []:
        if not isinstance(v, str) or not v.strip():
            continue
        v = v.strip()
        if is_masked_key(v):
            match = next((k for k in existing if mask_api_key(k) == v), None)
            if match:
                out.append(match)
            continue
        out.append(v)
    return out


class GeminiRateLimiter:
    """
    Thread-safe & asyncio-safe sliding-window rate limiter per API key and model.
    Tracks requests per minute (RPM) and tokens per minute (TPM), preventing burst 429
    rate-limit errors by smoothly pacing outgoing requests.
    """

    _lock = threading.Lock()
    _request_windows: Dict[str, List[float]] = {}  # key -> timestamps of calls within last 60s
    _token_windows: Dict[str, List[Tuple[float, int]]] = {}  # key -> (timestamp, token_count)
    _model_retry_after: Dict[Tuple[str, str], float] = {}  # (key, model) -> retry_after timestamp
    _key_retry_after: Dict[str, float] = {}  # key -> retry_after timestamp

    @classmethod
    def reset(cls, key: Optional[str] = None) -> None:
        """Clears rate limiter history for a specific key or all keys."""
        with cls._lock:
            if key:
                k = key.strip()
                cls._request_windows.pop(k, None)
                cls._token_windows.pop(k, None)
                cls._key_retry_after.pop(k, None)
                for mk in list(cls._model_retry_after.keys()):
                    if mk[0] == k:
                        cls._model_retry_after.pop(mk, None)
            else:
                cls._request_windows.clear()
                cls._token_windows.clear()
                cls._key_retry_after.clear()
                cls._model_retry_after.clear()

    @classmethod
    def record_retry_after(cls, key: str, model: str = "", delay_seconds: float = 5.0) -> None:
        """Records an explicit Retry-After or retryDelay from Google API."""
        k = (key or "").strip()
        if not k:
            return
        target = time.time() + max(1.0, float(delay_seconds))
        with cls._lock:
            if model:
                cls._model_retry_after[(k, model.strip())] = max(
                    cls._model_retry_after.get((k, model.strip()), 0.0), target
                )
            else:
                cls._key_retry_after[k] = max(cls._key_retry_after.get(k, 0.0), target)

    @classmethod
    async def acquire(
        cls,
        key: str,
        model: str = "",
        estimated_tokens: int = 1500,
        rpm_limit: Optional[int] = None,
        tpm_limit: int = 1_000_000,
    ) -> float:
        """
        Paces incoming requests to strictly conform to RPM and TPM quotas.
        If current rate exceeds limit, asynchronously sleeps the necessary duration.
        Returns the duration (in seconds) waited.
        """
        k = (key or "").strip()
        if not k:
            return 0.0

        m_name = (model or "").strip()
        eff_rpm = rpm_limit or DEFAULT_MODEL_RPM.get(m_name, 15)
        # Add safety margin: allow slightly fewer than the hard limit to avoid edge-burst 429
        max_rpm_in_window = max(1, eff_rpm)

        total_waited = 0.0
        while True:
            now = time.time()
            wait_time = 0.0

            with cls._lock:
                # 1. Check explicit Retry-After
                key_wait = cls._key_retry_after.get(k, 0.0) - now
                mod_wait = cls._model_retry_after.get((k, m_name), 0.0) - now if m_name else 0.0
                if key_wait > 0:
                    wait_time = max(wait_time, key_wait)
                if mod_wait > 0:
                    wait_time = max(wait_time, mod_wait)

                # 2. Check sliding window RPM (calls in last 60s)
                calls = [t for t in cls._request_windows.get(k, []) if now - t < 60.0]
                cls._request_windows[k] = calls
                if len(calls) >= max_rpm_in_window:
                    oldest = calls[0]
                    rpm_delay = max(0.1, 60.0 - (now - oldest) + 0.15)
                    wait_time = max(wait_time, rpm_delay)

                # 3. Check sliding window TPM (tokens in last 60s)
                tokens = [item for item in cls._token_windows.get(k, []) if now - item[0] < 60.0]
                cls._token_windows[k] = tokens
                current_tpm = sum(t_cnt for _, t_cnt in tokens)
                if current_tpm + estimated_tokens > tpm_limit and tokens:
                    oldest_tok = tokens[0][0]
                    tpm_delay = max(0.1, 60.0 - (now - oldest_tok) + 0.15)
                    wait_time = max(wait_time, tpm_delay)

                if wait_time <= 0.0:
                    # Acquired slot!
                    cls._request_windows.setdefault(k, []).append(now)
                    cls._token_windows.setdefault(k, []).append((now, max(100, estimated_tokens)))
                    return total_waited

            # Sleep outside lock
            sleep_chunk = min(wait_time, 2.5)
            logger.debug(
                f"[RateLimiter] Pacing request for key {mask_api_key(k)} (model={m_name}): "
                f"sleeping {sleep_chunk:.2f}s (total wait: {wait_time:.2f}s)"
            )
            await asyncio.sleep(sleep_chunk)
            total_waited += sleep_chunk

    @classmethod
    def get_stats(cls, key: str) -> Dict[str, Any]:
        """Returns active rate statistics for a given API key."""
        k = (key or "").strip()
        now = time.time()
        with cls._lock:
            calls = [t for t in cls._request_windows.get(k, []) if now - t < 60.0]
            tokens = [item for item in cls._token_windows.get(k, []) if now - item[0] < 60.0]
            tpm_used = sum(t_cnt for _, t_cnt in tokens)
            retry_until = max(cls._key_retry_after.get(k, 0.0), 0.0)
            return {
                "requests_last_minute": len(calls),
                "tokens_last_minute": tpm_used,
                "is_throttled": (retry_until > now),
                "throttle_remaining_sec": max(0.0, retry_until - now),
            }


def parse_gemini_error(status: int, response_text: str) -> Dict[str, Any]:
    """
    Parses Google Gemini API HTTP error payloads with high precision:
    - Distinguishes transient burst rate-limits (RPM / retryDelay <= 60s) from daily quota exhaustion.
    - Extracts model-specific QuotaFailure dimensions (e.g. limit: 20 on gemini-3.8-flash).
    - Extracts RetryInfo retryDelay (in seconds).
    - Identifies authentication/permission errors vs 404 model sunset vs 500/503 service overloads.
    """
    raw = (response_text or "").strip()
    result: Dict[str, Any] = {
        "status": status,
        "category": "UNKNOWN",
        "message": raw[:300],
        "model": None,
        "retry_delay_sec": None,
        "quota_metric": None,
        "quota_id": None,
        "quota_value": None,
        "is_transient": False,
        "is_model_specific": False,
        "is_daily_quota": False,
    }

    parsed: Dict[str, Any] = {}
    if raw.startswith("{") and raw.endswith("}"):
        try:
            parsed = json.loads(raw)
        except Exception:
            pass

    err_obj = parsed.get("error", {}) if isinstance(parsed, dict) else {}
    msg = err_obj.get("message", raw) if isinstance(err_obj, dict) else raw
    err_low = (msg + " " + raw).lower()
    result["message"] = msg

    # 1. Authentication / Permission errors
    if status in (401, 403) or "api_key_invalid" in err_low or "api key not valid" in err_low:
        result["category"] = "AUTH_ERROR"
        return result

    # 2. Model deprecated / not found (404)
    if status == 404 or "is no longer available" in err_low or "not found" in err_low:
        result["category"] = "MODEL_NOT_FOUND"
        return result

    # 3. Server errors / high demand overload (500, 502, 503, 504)
    if status in (500, 502, 503, 504) or "high demand" in err_low or "temporarily unavailable" in err_low:
        result["category"] = "SERVER_ERROR"
        result["is_transient"] = True
        result["retry_delay_sec"] = 4.0
        return result

    # 4. HTTP 429 & Quota Exceeded analysis
    if status == 429 or "quota" in err_low or "rate limit" in err_low or "resource_exhausted" in err_low:
        # Check details array for structured Google RPC objects
        details = err_obj.get("details", []) if isinstance(err_obj, dict) else []
        quota_ids: List[str] = []
        quota_values: List[str] = []
        for d in details:
            if not isinstance(d, dict):
                continue
            # Extract RetryInfo
            if "RetryInfo" in d.get("@type", "") or "retryDelay" in d:
                raw_delay = str(d.get("retryDelay", ""))
                m_sec = re.search(r"(\d+(?:\.\d+)?)s?", raw_delay)
                if m_sec:
                    try:
                        result["retry_delay_sec"] = float(m_sec.group(1))
                    except Exception:
                        pass

            # Extract QuotaFailure
            if "QuotaFailure" in d.get("@type", "") or "violations" in d:
                for v in d.get("violations", []):
                    if not isinstance(v, dict):
                        continue
                    quota_ids.append(str(v.get("quotaId") or "").lower())
                    quota_values.append(str(v.get("quotaValue", "")))
                    # several limits can be reported at once: a daily one decides, wherever it is listed
                    if "perday" not in str(result["quota_id"] or "").lower():
                        result["quota_metric"] = v.get("quotaMetric")
                        result["quota_id"] = v.get("quotaId")
                        result["quota_value"] = v.get("quotaValue")
                    dims = v.get("quotaDimensions", {})
                    if isinstance(dims, dict) and dims.get("model"):
                        result["model"] = dims.get("model")
                        result["is_model_specific"] = True

        # Fallback regex for retryDelay in text
        if result["retry_delay_sec"] is None:
            m_delay = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', raw)
            if m_delay:
                try:
                    result["retry_delay_sec"] = float(m_delay.group(1))
                except Exception:
                    pass

        # Fallback regex for model in text
        if not result["model"]:
            m_mod = re.search(r'model:\s*([a-zA-Z0-9\.\-_]+)', raw)
            if m_mod:
                result["model"] = m_mod.group(1)
                result["is_model_specific"] = True

        # Classify Daily vs Transient:
        delay = result["retry_delay_sec"]
        qid = (result["quota_id"] or "").lower()

        # Explicit daily indicators
        has_daily_qid = any(word in qid for word in ("requestsperday", "daily", "perday"))
        has_daily_text = (
            "per day limit exceeded" in err_low
            or "requests per day" in err_low
            or "daily limit" in err_low
        )
        is_large_delay = delay is not None and delay > 120.0

        if has_daily_qid or has_daily_text or is_large_delay:
            result["is_daily_quota"] = True
            result["is_transient"] = False
            if result["is_model_specific"]:
                result["category"] = "QUOTA_EXCEEDED_DAILY_MODEL"
            else:
                result["category"] = "QUOTA_EXCEEDED_DAILY_KEY"
            return result

        # Model-specific plan/tier check. Google's standard text of *every* 429 says "check your plan and billing
        # details": only a limit of zero, or no sign of a short wait, means the model is not in this plan.
        no_allowance = "0" in quota_values or bool(re.search(r"limit:\s*0(?![\d.])", err_low))
        short_wait = any("perminute" in q for q in quota_ids) or (not quota_ids and delay is not None)
        if no_allowance or (("billing details" in err_low or "plan" in err_low) and not short_wait):
            result["category"] = "MODEL_TIER_RESTRICTED"
            result["is_model_specific"] = True
            result["is_transient"] = False
            return result

        # If delay is <= 60s or per-minute metric, it's transient
        result["category"] = "RATE_LIMIT_TRANSIENT"
        result["is_transient"] = True
        if result["retry_delay_sec"] is None:
            result["retry_delay_sec"] = 4.0
        return result

    return result


def _pool_owner() -> Optional[str]:
    """
    None: the one shared pool (user accounts off). Otherwise the id of the user whose own keys are the pool
    ('' = nobody's: no keys).
    """
    from backend import user_keys
    if not user_keys.enabled():
        return None
    from backend.request_context import key_owner_id
    return key_owner_id()


def _rr_slot() -> str:
    return _pool_owner() or ""


class GeminiKeyPool:
    """
    Thread-safe pool of up to 8 Gemini API keys with:
    - Automatic per-key and per-model cooldowns
    - Seamless failover across keys
    - Circuit breaker coordination
    """

    @staticmethod
    def get_keys() -> List[str]:
        """Returns the list of configured API keys (up to MAX_KEYS), preserving order."""
        from backend.settings_manager import get_setting

        owner = _pool_owner()
        if owner is not None:  # user accounts: only the key owner's own keys
            from backend import user_keys
            return user_keys.get_keys(owner)[:MAX_KEYS]

        with _pool_lock:
            keys_raw = get_setting("gemini_api_keys")
            keys: List[str] = []
            if isinstance(keys_raw, list):
                for item in keys_raw:
                    if isinstance(item, str) and item.strip():
                        cleaned = item.strip()
                        if cleaned not in keys:
                            keys.append(cleaned)
            if not keys:
                single = (get_setting("gemini_api_key", "") or "").strip() or os.environ.get("GEMINI_API_KEY", "").strip()
                if single:
                    keys.append(single)

            return keys[:MAX_KEYS]

    @staticmethod
    def set_keys(keys_input: List[str]) -> List[str]:
        """Validates, deduplicates, and saves up to MAX_KEYS to settings.json (user accounts: the user's own keys)."""
        from backend.settings_manager import save_setting, delete_setting

        if _pool_owner() is not None:
            return GeminiKeyPool._set_own_keys(keys_input)

        with _pool_lock:
            cleaned_keys: List[str] = []
            keys_input = unmask_keys(keys_input or [], GeminiKeyPool.get_keys())
            for k in keys_input:
                if isinstance(k, str) and k.strip():
                    c = k.strip()
                    if c not in cleaned_keys:
                        cleaned_keys.append(c)
            cleaned_keys = cleaned_keys[:MAX_KEYS]

            save_setting("gemini_api_keys", cleaned_keys)
            primary_key = cleaned_keys[0] if cleaned_keys else ""
            if primary_key:
                save_setting("gemini_api_key", primary_key)
            else:
                delete_setting("gemini_api_key")

            _RR_INDEX[""] = 0  # a new pool starts its turns at slot 1

            # Prune cooldown entries for keys no longer in the pool
            for stale_key in list(_KEY_COOLDOWNS.keys()):
                if stale_key not in cleaned_keys:
                    _KEY_COOLDOWNS.pop(stale_key, None)

            for stale_mk in list(_MODEL_COOLDOWNS.keys()):
                if stale_mk[0] not in cleaned_keys:
                    _MODEL_COOLDOWNS.pop(stale_mk, None)

            # If the updated pool contains at least one active (non-exhausted) key, reset global circuit breaker
            now = time.time()
            if any(now >= _KEY_COOLDOWNS.get(k, 0.0) for k in cleaned_keys):
                try:
                    from backend.ai_polisher import reset_gemini_quota_exhaustion
                    reset_gemini_quota_exhaustion()
                except Exception:
                    pass

            return cleaned_keys

    @staticmethod
    def _set_own_keys(keys_input: List[str]) -> List[str]:
        """User accounts: replaces the key owner's own keys. Other users' keys and their cooldowns stay as they are."""
        from backend import user_keys
        owner = _pool_owner() or ""
        if not owner:
            raise ValueError("API keys belong to a signed-in user.")
        with _pool_lock:
            previous = user_keys.get_keys(owner)
            cleaned_keys: List[str] = []
            for k in unmask_keys(keys_input or [], previous):
                if isinstance(k, str) and k.strip() and k.strip() not in cleaned_keys:
                    cleaned_keys.append(k.strip())
            cleaned_keys = user_keys.set_keys(owner, cleaned_keys[:MAX_KEYS])
            _RR_INDEX[owner] = 0
            for stale_key in set(previous) - set(cleaned_keys):
                _KEY_COOLDOWNS.pop(stale_key, None)
                for stale_mk in [mk for mk in _MODEL_COOLDOWNS if mk[0] == stale_key]:
                    _MODEL_COOLDOWNS.pop(stale_mk, None)
            now = time.time()
            if any(now >= _KEY_COOLDOWNS.get(k, 0.0) for k in cleaned_keys):
                try:
                    from backend.ai_polisher import reset_gemini_quota_exhaustion
                    reset_gemini_quota_exhaustion()
                except Exception:
                    pass
            return cleaned_keys

    @staticmethod
    def add_key(key: str) -> List[str]:
        """Appends a new key to the pool if slot is available."""
        with _pool_lock:
            keys = GeminiKeyPool.get_keys()
            k = (key or "").strip()
            if not k or k in keys:
                return keys
            if len(keys) >= MAX_KEYS:
                raise ValueError(f"Maximum limit of {MAX_KEYS} Gemini API keys reached.")
            keys.append(k)
            return GeminiKeyPool.set_keys(keys)

    @staticmethod
    def remove_key(index_or_key: Any) -> List[str]:
        """Removes a key by index (0-based) or by exact key value."""
        with _pool_lock:
            keys = GeminiKeyPool.get_keys()
            if isinstance(index_or_key, int):
                if 0 <= index_or_key < len(keys):
                    keys.pop(index_or_key)
            elif isinstance(index_or_key, str):
                cleaned = index_or_key.strip()
                keys = [k for k in keys if k != cleaned]
            return GeminiKeyPool.set_keys(keys)

    @staticmethod
    def next_key(exclude_keys: Optional[Set[str]] = None) -> Optional[str]:
        """
        The next usable key in turn. Requests are spread over the pool, so every key's per-minute pace and per-model
        daily allowance add up, instead of all requests landing on the first key until it is spent.
        """
        now = time.time()
        exclude = exclude_keys or set()
        slot = _rr_slot()
        with _pool_lock:
            keys = GeminiKeyPool.get_keys()
            for step in range(len(keys)):
                index = (_RR_INDEX.get(slot, 0) + step) % len(keys)
                key = keys[index]
                if key in exclude or now < _KEY_COOLDOWNS.get(key, 0.0):
                    continue
                _RR_INDEX[slot] = (index + 1) % len(keys)
                return key
            return None

    @staticmethod
    def key_for_better_model(ranked_models: List[str], best_here: Optional[str],
                             exclude_keys: Optional[Set[str]] = None) -> Optional[str]:
        """
        Another usable key on which a model ranked above `best_here` (the best model still open on the current key)
        has not reached its limit, or None. The strongest model is used on every key before any key falls back to a
        weaker one (a free key may allow only 20 requests a day of the best model).
        """
        now = time.time()
        exclude = exclude_keys or set()
        with _pool_lock:
            keys = [k for k in GeminiKeyPool.get_keys() if k not in exclude and now >= _KEY_COOLDOWNS.get(k, 0.0)]
            for model in ranked_models:
                if model == best_here:
                    return None
                for key in keys:
                    if now >= _MODEL_COOLDOWNS.get((key, model), 0.0):
                        return key
            return None

    @staticmethod
    def get_active_key(exclude_keys: Optional[Set[str]] = None) -> Optional[str]:
        """Returns the first non-exhausted key from the pool, or None if all are cooling down."""
        now = time.time()
        exclude = exclude_keys or set()
        with _pool_lock:
            keys = GeminiKeyPool.get_keys()
            for key in keys:
                if key in exclude:
                    continue
                cooldown_until = _KEY_COOLDOWNS.get(key, 0.0)
                if now >= cooldown_until:
                    return key
            return None

    @staticmethod
    def mark_key_invalid(key: str, status: int, error_text: str) -> None:
        """
        Google rejected the key itself (HTTP 400 API_KEY_INVALID, 401, 403): it rests like a spent key for a day and
        the keys window says why, so its owner replaces it instead of waiting for a renewal that will not help.
        """
        k = (key or "").strip()
        if not k:
            return
        why = google_error_message(error_text).replace(k, mask_api_key(k)) or f"HTTP {status}"
        GeminiKeyPool.mark_key_exhausted(k, 86400.0, reason=f"Rejected by Google ({status}): {why[:120]}")
        with _pool_lock:
            _INVALID_KEYS[k] = why

    @staticmethod
    def mark_key_exhausted(key: str, cooldown_seconds: float = 3600.0, reason: str = "") -> None:
        """Marks a specific key as exhausted for cooldown_seconds and checks pool status."""
        k = (key or "").strip()
        if not k:
            return
        _INVALID_KEYS.pop(k, None)  # reached a limit: Google accepts it (mark_key_invalid sets it again after this)

        now = time.time()
        target = now + max(0.05, float(cooldown_seconds))
        with _pool_lock:
            _KEY_COOLDOWNS[k] = max(_KEY_COOLDOWNS.get(k, 0.0), target)

            keys = GeminiKeyPool.get_keys()
            available = [cand for cand in keys if now >= _KEY_COOLDOWNS.get(cand, 0.0)]
            masked = mask_api_key(k)
            reset_dt = datetime.datetime.fromtimestamp(target).strftime("%H:%M:%S")

            logger.warning(
                f"[Gemini Key Pool] Key {masked} reached quota/limit (reason: {reason or '429/quota'}). "
                f"Cooldown active until {reset_dt} ({int(cooldown_seconds)}s). "
                f"Remaining active keys in pool: {len(available)}/{len(keys)}."
            )

            # If ALL keys in pool are exhausted, trip global circuit breaker
            if not available and keys:
                earliest_target = min(_KEY_COOLDOWNS.get(cand, target) for cand in keys)
                earliest_cooldown = max(0.05, earliest_target - now)
                try:
                    from backend.ai_polisher import trip_gemini_quota_exhaustion
                    trip_gemini_quota_exhaustion(earliest_cooldown)
                except Exception:
                    pass

    @staticmethod
    def mark_model_exhausted(key: str, model: str, cooldown_seconds: float = 86400.0, reason: str = "") -> None:
        """
        Marks ONLY a specific model as exhausted for a given key.
        Prevents a model-specific quota limit (e.g. 20 RPD on gemini-3.8-flash)
        from disabling the other models on the same key!
        """
        k = (key or "").strip()
        m = (model or "").strip()
        if not k or not m:
            return

        now = time.time()
        target = now + max(0.05, float(cooldown_seconds))
        with _pool_lock:
            _MODEL_COOLDOWNS[(k, m)] = max(_MODEL_COOLDOWNS.get((k, m), 0.0), target)
            reset_dt = datetime.datetime.fromtimestamp(target).strftime("%H:%M:%S")
            logger.warning(
                f"[Gemini Key Pool] Model '{m}' reached quota limit on key {mask_api_key(k)} "
                f"(reason: {reason or 'model daily limit'}). In cooldown until {reset_dt} ({int(cooldown_seconds)}s)."
            )

    @staticmethod
    def is_model_exhausted(key: str, model: str) -> bool:
        """Checks if a specific model on a given key is currently cooling down."""
        k = (key or "").strip()
        m = (model or "").strip()
        if not k or not m:
            return False
        with _pool_lock:
            return time.time() < _MODEL_COOLDOWNS.get((k, m), 0.0)

    @staticmethod
    def earliest_model_reset(key: str, models: List[str]) -> float:
        """When the first of these models is usable again on this key (a timestamp; 0.0 if none is cooling down)."""
        k = (key or "").strip()
        now = time.time()
        with _pool_lock:
            until = [_MODEL_COOLDOWNS.get((k, (m or "").strip()), 0.0) for m in models]
        until = [t for t in until if t > now]
        return min(until) if until else 0.0

    @staticmethod
    def get_active_models_for_key(key: str, candidate_models: List[str]) -> List[str]:
        """Filters candidate models, returning only those not cooling down for this key."""
        k = (key or "").strip()
        now = time.time()
        with _pool_lock:
            return [m for m in candidate_models if now >= _MODEL_COOLDOWNS.get((k, m), 0.0)]

    @staticmethod
    def reset_quota(key: Optional[str] = None) -> None:
        """Resets quota exhaustion for a specific key or for all keys in the pool (user accounts: the user's own)."""
        owner = _pool_owner()
        with _pool_lock:
            if not key and owner is not None:
                for own_key in GeminiKeyPool.get_keys():
                    _KEY_COOLDOWNS.pop(own_key, None)
                    for mk in [mk for mk in _MODEL_COOLDOWNS if mk[0] == own_key]:
                        _MODEL_COOLDOWNS.pop(mk, None)
                    GeminiRateLimiter.reset(own_key)
                _RR_INDEX[owner] = 0
            elif key:
                k = key.strip()
                _KEY_COOLDOWNS.pop(k, None)
                for mk in list(_MODEL_COOLDOWNS.keys()):
                    if mk[0] == k:
                        _MODEL_COOLDOWNS.pop(mk, None)
                GeminiRateLimiter.reset(k)
            else:
                _KEY_COOLDOWNS.clear()
                _MODEL_COOLDOWNS.clear()
                GeminiRateLimiter.reset()
                _RR_INDEX.clear()

            try:
                from backend.ai_polisher import reset_gemini_quota_exhaustion
                reset_gemini_quota_exhaustion()
            except Exception:
                pass

    @staticmethod
    def is_key_exhausted(key: str) -> bool:
        """Checks if a specific key is currently in cooldown."""
        with _pool_lock:
            k = (key or "").strip()
            if not k:
                return False
            return time.time() < _KEY_COOLDOWNS.get(k, 0.0)

    @staticmethod
    def check_cooldowns() -> bool:
        """
        Checks if any exhausted keys in the pool have their cooldown expired.
        If at least one key is now active, resets circuit breaker and returns True.
        User accounts: expired cooldowns of every user's keys are dropped, and each user's circuit breaker is reset
        as soon as one of that user's own keys is usable again.
        """
        now = time.time()
        if _pool_owner() is not None:
            with _pool_lock:
                expired_any = False
                for table in (_KEY_COOLDOWNS, _MODEL_COOLDOWNS):
                    for k in [k for k, until in table.items() if now >= until]:
                        table.pop(k, None)
                        expired_any = True
            try:
                from backend.ai_polisher import release_quota_breakers_with_usable_keys
                return release_quota_breakers_with_usable_keys() or expired_any
            except Exception:
                return expired_any
        with _pool_lock:
            keys = GeminiKeyPool.get_keys()
            if not keys:
                return False

            expired_any = False
            for k in list(_KEY_COOLDOWNS.keys()):
                if now >= _KEY_COOLDOWNS[k]:
                    _KEY_COOLDOWNS.pop(k, None)
                    expired_any = True

            for mk in list(_MODEL_COOLDOWNS.keys()):
                if now >= _MODEL_COOLDOWNS[mk]:
                    _MODEL_COOLDOWNS.pop(mk, None)
                    expired_any = True

            available = [cand for cand in keys if now >= _KEY_COOLDOWNS.get(cand, 0.0)]
            if available:
                try:
                    from backend.ai_polisher import is_gemini_quota_exhausted, release_gemini_quota_breaker
                    if is_gemini_quota_exhausted():
                        logger.info(
                            f"[Gemini Key Pool] Cooldown expired for pool keys ({len(available)}/{len(keys)} active). "
                            f"Resetting quota circuit breaker."
                        )
                        release_gemini_quota_breaker()  # keys still spent or rejected stay so
                        return True
                except Exception:
                    pass
            return expired_any

    @staticmethod
    def get_pool_status() -> Dict[str, Any]:
        """Returns full diagnostics of all pool slots for the UI and monitoring."""
        now = time.time()
        with _pool_lock:
            keys = GeminiKeyPool.get_keys()
            slots: List[Dict[str, Any]] = []
            active_idx = -1
            available_count = 0
            earliest_reset = 0.0

            invalid_count = 0
            for i, key in enumerate(keys):
                cooldown_until = _KEY_COOLDOWNS.get(key, 0.0)
                is_exh = now < cooldown_until
                is_invalid = is_exh and key in _INVALID_KEYS
                invalid_count += int(is_invalid)
                rem_sec = int(max(0, cooldown_until - now)) if is_exh else 0
                reset_str = datetime.datetime.fromtimestamp(cooldown_until).strftime("%H:%M:%S") if is_exh else ""

                if not is_exh:
                    available_count += 1
                    if active_idx == -1:
                        active_idx = i
                else:
                    if earliest_reset == 0.0 or cooldown_until < earliest_reset:
                        earliest_reset = cooldown_until

                rate_stats = GeminiRateLimiter.get_stats(key)

                # Models cooling down for this key
                cooling_models = [
                    mk[1] for mk in _MODEL_COOLDOWNS.keys()
                    if mk[0] == key and now < _MODEL_COOLDOWNS[mk]
                ]

                slots.append({
                    "slot": i + 1,
                    "masked_key": mask_api_key(key),
                    "is_active": (active_idx == i),
                    "is_exhausted": is_exh,
                    "is_invalid": is_invalid,
                    "invalid_reason": _INVALID_KEYS.get(key, "") if is_invalid else "",
                    "cooldown_remaining_sec": rem_sec,
                    "reset_timestamp": cooldown_until if is_exh else 0.0,
                    "reset_time_str": reset_str,
                    "rpm_last_minute": rate_stats["requests_last_minute"],
                    "tpm_last_minute": rate_stats["tokens_last_minute"],
                    "cooling_models": cooling_models,
                })

            earliest_str = (
                datetime.datetime.fromtimestamp(earliest_reset).strftime("%H:%M:%S")
                if earliest_reset > 0
                else ""
            )

            # Models at their limit across the pool: a job that may use only these waits although no key is spent
            models: Dict[str, Dict[str, Any]] = {}
            for (k, m), until in _MODEL_COOLDOWNS.items():
                if k in keys and now < until:
                    entry = models.setdefault(m, {"model": m, "keys": 0, "reset_timestamp": until})
                    entry["keys"] += 1
                    entry["reset_timestamp"] = min(entry["reset_timestamp"], until)
            cooling_models = []
            for entry in sorted(models.values(), key=lambda e: e["model"]):
                entry["remaining_sec"] = int(max(0, entry["reset_timestamp"] - now))
                cooling_models.append(entry)

            return {
                "total_keys": len(keys),
                "max_keys": MAX_KEYS,
                "cooling_models": cooling_models,
                "available_keys": available_count,
                "active_key_index": active_idx,
                "all_exhausted": (len(keys) > 0 and available_count == 0),
                "invalid_keys": invalid_count,
                "all_invalid": (len(keys) > 0 and invalid_count == len(keys)),
                "earliest_reset_timestamp": earliest_reset,
                "earliest_reset_time_str": earliest_str,
                "slots": slots,
            }


def parallel_requests(base: int, cap: int, api_key: Optional[str] = None) -> int:
    """
    How many Gemini requests one task may have in flight: two per usable pool key, never fewer than its usual `base`
    and never more than `cap`. Requests take the pool's keys in turn and each key is paced to its own per-minute
    limits (GeminiRateLimiter), so more keys carry more requests at once. What is sent stays the same (the same
    requests, prompts and order of results); only the waiting between them is shorter. A key from outside the pool
    (it is not rotated) or a task held to one request at a time keeps `base`.
    """
    if base <= 1:
        return max(1, base)
    try:
        now = time.time()
        with _pool_lock:
            keys = GeminiKeyPool.get_keys()
            if (api_key or "").strip() and api_key.strip() not in keys:
                return base
            usable = sum(1 for k in keys if now >= _KEY_COOLDOWNS.get(k, 0.0))
    except Exception:
        return base
    return max(base, min(cap, 2 * usable))


def resolve_gemini_api_key(explicit_key: Optional[str] = None, gemini_only: bool = False) -> str:
    """
    Resolves an active Gemini API key from explicit argument, the key pool,
    legacy setting, or environment variable. Returns empty string if none configured.

    When the user picked a paid AI engine (Claude, OpenAI: ai_engines.py) and has its key, returns that engine's marker
    instead of a key: _call_gemini_api hands such calls to that engine. `gemini_only`: work that always uses Gemini
    (comics, the stand-in for the free engine when Google refuses) gets a Gemini key or "".
    """
    from backend import ai_engines
    k = (explicit_key or "").strip()
    if ai_engines.engine_of_key(k):
        if not gemini_only:
            return k
        k = ""  # a paid engine's marker passed on to Gemini-only work: that work takes the Gemini key
    if not k and not gemini_only:
        paid = ai_engines.chosen_paid_engine()
        if paid:
            return ai_engines.marker(paid)
    if k and is_masked_key(k):
        # A masked display value (e.g. from an older UI) stands for a stored key, never for itself
        k = next(iter(unmask_keys([k], GeminiKeyPool.get_keys())), "")
    if k:
        return k
    active = GeminiKeyPool.get_active_key()
    if active:
        return active
    keys = GeminiKeyPool.get_keys()
    if keys:
        return keys[0]
    if _pool_owner() is not None:
        return ""  # user accounts: only the user's own keys, never a server-wide one
    from backend.settings_manager import get_setting
    return (get_setting("gemini_api_key", "") or "").strip() or os.environ.get("GEMINI_API_KEY", "").strip()
