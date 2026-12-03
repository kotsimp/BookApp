"""
rate_limit.py - Limits on the requests that start costly work, per user (per address with user accounts off).

Signing in already has its own lockout (auth.py). Here: uploads, translations and audiobooks, Book Insights and the
other AI requests, voice samples. A person never reaches the limits in ordinary use (a batch of 20 books, a sample
after a sample, a question after a question); a script or a page left hammering the server does, and is told how long
to wait (HTTP 429 with Retry-After). The counts live in memory, over the last WINDOW_SECONDS.

BOOKAPP_RATE_LIMIT=0 turns them off (the test suite does, for its own server).
"""

import math
import os
import re
import threading
import time
from collections import deque
from typing import Deque, Dict, Optional, Tuple

WINDOW_SECONDS = 600
LIMITS: Dict[str, int] = {
    "upload": 100,   # uploads, a cover, a backup to restore
    "job": 40,       # translations, audiobooks, AI polish, the batch queue started, a backup made
    "ai": 60,        # Book Insights, questions, exports, the Glossary from a book, key checks, the cost test
    "voice": 120,    # voice samples
}
MAX_KEYS = 10000     # (who, group) pairs kept; the oldest go first

_EXACT: Dict[Tuple[str, str], str] = {
    ("POST", "/api/upload"): "upload",
    ("POST", "/api/backup/restore"): "upload",
    ("POST", "/api/library/books"): "upload",           # 🏛️ a book into the Library
    ("POST", "/api/library/books/from-job"): "upload",  # ...or a finished translation
    ("POST", "/api/translate"): "job",
    ("POST", "/api/audiobook"): "job",
    ("POST", "/api/polish"): "job",
    ("POST", "/api/refine"): "job",
    ("POST", "/api/queue/start"): "job",
    ("POST", "/api/backup"): "job",
    ("POST", "/api/insights/generate"): "ai",
    ("POST", "/api/insights/ask"): "ai",
    ("POST", "/api/insights/glossary"): "ai",
    ("POST", "/api/insights/export"): "ai",
    ("POST", "/api/insights/audio"): "ai",
    ("POST", "/api/insights/series/generate"): "ai",  # a whole series (📚 Series in Book Insights)
    ("POST", "/api/insights/series/ask"): "ai",
    ("POST", "/api/insights/series/glossary"): "ai",
    ("POST", "/api/insights/series/export"): "ai",
    ("POST", "/api/insights/series/audio"): "ai",
    ("POST", "/api/detect-genre"): "ai",
    ("POST", "/api/ai/check-key"): "ai",
    ("POST", "/api/ai/cost-test"): "ai",
    ("POST", "/api/voices/health/check"): "ai",
    ("POST", "/api/catalog/check"): "ai",
    ("GET", "/api/tts/preview"): "voice",
}
_PATTERNS = [
    ("POST", re.compile(r"/api/cover/[^/]+"), "upload"),
    ("POST", re.compile(r"/api/queue/[^/]+/retry"), "job"),
]

_lock = threading.Lock()
_hits: Dict[Tuple[str, str], Deque[float]] = {}


def enabled() -> bool:
    return (os.environ.get("BOOKAPP_RATE_LIMIT", "") or "1").strip().lower() not in ("0", "false", "no", "off")


def group_of(method: str, path: str) -> Optional[str]:
    """The limit a request counts against, or None (everything else: reading, downloads, settings...)."""
    path = path.rstrip("/") or "/"
    group = _EXACT.get((method, path))
    if group:
        return group
    for m, pattern, g in _PATTERNS:
        if m == method and pattern.fullmatch(path):
            return g
    return None


def check(who: str, group: str, now: Optional[float] = None) -> int:
    """0 and the request is counted, or the seconds to wait before the next one of this group is accepted."""
    now = time.time() if now is None else now
    limit = LIMITS[group]
    key = (who, group)
    with _lock:
        hits = _hits.get(key)
        if hits is None:
            if len(_hits) >= MAX_KEYS:
                _forget_idle(now)
            hits = _hits[key] = deque()
        while hits and hits[0] <= now - WINDOW_SECONDS:
            hits.popleft()
        if len(hits) >= limit:
            return max(1, math.ceil(hits[0] + WINDOW_SECONDS - now))
        hits.append(now)
        return 0


def _forget_idle(now: float) -> None:
    for key in [k for k, h in _hits.items() if not h or h[-1] <= now - WINDOW_SECONDS]:
        del _hits[key]
    while len(_hits) >= MAX_KEYS:  # still full: the least recent go
        del _hits[min(_hits, key=lambda k: _hits[k][-1] if _hits[k] else 0)]


def message(wait_seconds: int) -> str:
    return f"Too many requests in a short time: try again in {max(1, math.ceil(wait_seconds / 60))} minute(s)."


def reset() -> None:
    with _lock:
        _hits.clear()
