"""
safe_errors.py - What an error message may tell a user: no paths of the server's disk, no keys.

A job's error and progress line come from many places, some of them an exception's own text ("[Errno 2] No such file
or directory: '/app/temp/uploads/3f…/Book.pdf'", a library's message with its request address). Users see them in the
page, the History and the progress stream; with user accounts they are other people than the administrator. The full
text stays in the server's log, for the administrator.

public_text() keeps the message and its meaning: a path becomes its file name ("Book.pdf"), a key its first characters
("AIzaSy…"). Web addresses (http://…, /api/…) and the app's own words are left as they are.
"""

import re

MAX_LENGTH = 1000

# A path of the server's disk: a Windows drive or share, or a POSIX path under a system folder (not an address of the
# app, such as /api/… or /opds/…, and not inside a URL)
_ROOTS = r"(?:app|home|opt|tmp|var|usr|root|mnt|media|srv|data|etc|private|Users|volume\d+)"
_PATH_START = rf"(?:[A-Za-z]:(?:\\\\|\\|/)|\\{{2,4}}[^\\/\s'\"]+[\\/]|/{_ROOTS}/)"
_QUOTED_PATH_RE = re.compile(rf"(['\"])({_PATH_START}[^'\"\n]*)\1")
_BARE_PATH_RE = re.compile(rf"(?<![\w:/.\\-]){_PATH_START}[^\s'\"<>|,;)\]]*")

_KEY_RES = [
    re.compile(r"AIza[0-9A-Za-z_\-]{20,}"),                 # Google (Gemini)
    re.compile(r"AQ\.[0-9A-Za-z_\-]{20,}"),                 # Google (newer form)
    re.compile(r"sk-ant-[0-9A-Za-z_\-]{10,}"),              # Anthropic (Claude)
    re.compile(r"sk-(?:proj|svcacct|admin)-[0-9A-Za-z_\-]{10,}"),  # OpenAI
    re.compile(r"\bsk-[0-9A-Za-z]{20,}"),                   # OpenAI (older form)
    re.compile(r"\bgh[pousr]_[0-9A-Za-z]{20,}"),            # GitHub
]
_KEY_PARAM_RE = re.compile(r"([?&](?:key|api_key|token|access_token)=)[^&\s'\"]+", re.I)


def _file_name(path: str) -> str:
    parts = [p for p in re.split(r"[\\/]+", path.strip()) if p]
    return parts[-1] if parts else path


def public_text(text):
    """The message without the server's paths and without keys; anything that is not a string is returned as it is."""
    if not isinstance(text, str) or not text:
        return text
    out = _QUOTED_PATH_RE.sub(lambda m: m.group(1) + _file_name(m.group(2)) + m.group(1), text)
    out = _BARE_PATH_RE.sub(lambda m: _file_name(m.group(0)), out)
    for key_re in _KEY_RES:
        out = key_re.sub(lambda m: m.group(0)[:6] + "…", out)
    out = _KEY_PARAM_RE.sub(lambda m: m.group(1) + "…", out)
    if len(out) > MAX_LENGTH:
        out = out[:MAX_LENGTH - 1].rstrip() + "…"
    return out
