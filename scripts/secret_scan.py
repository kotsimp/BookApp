#!/usr/bin/env python3
"""
secret_scan.py - Keys and secrets kept out of the repository: in the files git tracks, in what a commit would take,
or in every version of every file the repository ever had. Only Python's standard library and git.

  python scripts/secret_scan.py             # the tracked files as they are now
  python scripts/secret_scan.py --staged    # what `git commit` would take (a pre-commit hook can run this)
  python scripts/secret_scan.py --history   # every version in the history (GitHub Actions does this)
  add --github for annotations on the GitHub Actions run page

It looks for the keys BookApp uses and those a developer may have at hand (Google / Gemini, Anthropic, OpenAI,
GitHub, AWS, Slack, Hugging Face, Stripe, private key files), and for files that must never be committed
(config/settings.json, .env, the databases in data/). It prints where (file, line, the commit for the history) and
what kind, never the secret itself: only its first characters. Exit status 1 when anything is found.

Stand-ins in the tests ("AIzaTest…", "sk-ant-fake…") are not secrets: a match with Test, Fake, Example, Dummy,
Sample, Placeholder, Invalid, "xxxx" or "0000" in it is left out.
"""

import argparse
import re
import subprocess
import sys
from pathlib import Path

MAX_BYTES = 5 * 1024 * 1024  # larger files (books, audio) are not read

RULES = [
    ("Google API key (Gemini)", re.compile(r"AIza[0-9A-Za-z_\-]{35}")),
    ("Anthropic API key (Claude)", re.compile(r"sk-ant-[0-9A-Za-z_\-]{30,}")),
    ("OpenAI API key", re.compile(r"sk-(?:proj|svcacct|admin)-[0-9A-Za-z_\-]{30,}|sk-[0-9A-Za-z]{20}T3BlbkFJ[0-9A-Za-z]{20}")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[0-9A-Za-z]{36,}|github_pat_[0-9A-Za-z_]{40,}")),
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{10,}")),
    ("Hugging Face token", re.compile(r"\bhf_[0-9A-Za-z]{30,}")),
    ("Stripe key", re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z]{20,}")),
    ("Private key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-----")),
]
STAND_IN = re.compile(r"test|fake|example|dummy|sample|placeholder|invalid|xxxx|0000", re.I)
FORBIDDEN_FILES = [
    ("BookApp's settings with the keys", re.compile(r"(^|/)config/settings[^/]*\.json$")),
    ("environment file", re.compile(r"(^|/)\.env(\.(?!example$|sample$)[^/]+)?$")),
    ("database", re.compile(r"(^|/)data/[^/]*\.(db|sqlite3?|db-wal|db-shm)$")),
    ("private key file", re.compile(r"(^|/)(id_(rsa|ed25519|ecdsa|dsa)|[^/]+\.(pem|p12|pfx|key))$")),
]


def _git(args, cwd, binary=False):
    out = subprocess.run(["git", *args], cwd=cwd, capture_output=True, check=True)
    return out.stdout if binary else out.stdout.decode("utf-8", "replace")


def _shown(secret):
    return secret[:6] + "…"


def find_secrets(text):
    """[(line number, kind, the match)] in a text; stand-ins left out."""
    found = []
    for kind, rule in RULES:
        for m in rule.finditer(text):
            if kind != "Private key" and STAND_IN.search(m.group(0)):
                continue
            found.append((text.count("\n", 0, m.start()) + 1, kind, m.group(0)))
    return sorted(found)


def forbidden(path):
    """The kind of file this is when it must never be committed, or None."""
    for kind, rule in FORBIDDEN_FILES:
        if rule.search(path.replace("\\", "/")):
            return kind
    return None


def _text(data):
    if len(data) > MAX_BYTES or b"\0" in data[:8192]:
        return None  # too large, or not text
    return data.decode("utf-8", "replace")


def scan_files(repo, staged=False):
    """[(path, line, kind, shown, commit)] in the tracked files (or the staged ones)."""
    if staged:
        names = _git(["diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR"], repo).split("\0")
    else:
        names = _git(["ls-files", "-z"], repo).split("\0")
    out = []
    for name in filter(None, names):
        kind = forbidden(name)
        if kind:
            out.append((name, 0, kind, "", ""))
        try:
            data = _git(["show", f":{name}"], repo, binary=True) if staged else (Path(repo) / name).read_bytes()
        except (OSError, subprocess.CalledProcessError):
            continue
        text = _text(data)
        if text is not None:
            out += [(name, line, k, _shown(s), "") for line, k, s in find_secrets(text)]
    return out


def scan_history(repo):
    """[(path, line, kind, shown, commit)] in every version of every file of every branch and tag."""
    listing = _git(["rev-list", "--all", "--objects"], repo).splitlines()
    paths = {}
    for row in listing:
        sha, _, path = row.partition(" ")
        if path:
            paths.setdefault(sha, path)
    out = []
    for path in sorted(set(paths.values())):
        kind = forbidden(path)
        if kind:
            out.append((path, 0, kind, "", _first_line(_git(
                ["log", "--all", "--reverse", "--diff-filter=A", "--format=%h", "--", path], repo))))
    if not paths:
        return out
    shas = list(paths)
    check = subprocess.run(["git", "cat-file", "--batch-check"], cwd=repo, input="\n".join(shas).encode(),
                           capture_output=True, check=True).stdout.decode().splitlines()
    blobs = [sha for sha, info in zip(shas, check)
             if info.split()[1:2] == ["blob"] and int(info.split()[2]) <= MAX_BYTES]
    for sha, data in _blob_contents(repo, blobs):
        text = _text(data)
        if text is None:
            continue
        for line, kind, secret in find_secrets(text):
            commit = _first_line(_git(["log", "--all", "--reverse", "--format=%h", f"--find-object={sha}"], repo))
            out.append((paths[sha], line, kind, _shown(secret), commit))  # the commit that brought it
    return out


def _first_line(text):
    lines = text.strip().splitlines()
    return lines[0].strip() if lines else ""


def _blob_contents(repo, shas, per_call=300):
    """(sha, content) of each blob, a few hundred per git process (`git cat-file --batch`)."""
    for start in range(0, len(shas), per_call):
        chunk = shas[start:start + per_call]
        raw = subprocess.run(["git", "cat-file", "--batch"], cwd=repo, input="\n".join(chunk).encode() + b"\n",
                             capture_output=True, check=True).stdout
        pos = 0
        while pos < len(raw):
            end = raw.index(b"\n", pos)
            header = raw[pos:end].split()
            size = int(header[2])
            yield header[0].decode(), raw[end + 1:end + 1 + size]
            pos = end + 1 + size + 1  # the content, then a newline


def main(argv=None):
    ap = argparse.ArgumentParser(description="Keys and secrets kept out of the repository.")
    ap.add_argument("--staged", action="store_true", help="only what `git commit` would take")
    ap.add_argument("--history", action="store_true", help="every version of every file in the history")
    ap.add_argument("--github", action="store_true", help="annotations for the GitHub Actions run page")
    ap.add_argument("--repo", default=".", help="the repository (default: here)")
    args = ap.parse_args(argv)
    try:
        repo = _git(["rev-parse", "--show-toplevel"], args.repo).strip()
    except (OSError, subprocess.CalledProcessError):
        print("Not a git repository (or git is not installed).")
        return 2
    found = scan_history(repo) if args.history else scan_files(repo, staged=args.staged)
    what = "any version in the history" if args.history else ("the staged files" if args.staged else "the tracked files")
    for path, line, kind, shown, commit in found:
        where = f"{path}:{line}" if line else path
        extra = f" ({shown})" if shown else ""
        since = f", in commit {commit}" if commit else ""
        print(f"{where}: {kind}{extra}{since}")
        if args.github:
            print(f"::error file={path},line={line or 1},title=Secret in the repository::{kind}{extra}{since}")
    if found:
        print(f"\n{len(found)} secret(s) or forbidden file(s) in {what}. Remove them, and change any real key "
              f"found: a key that reached GitHub must be treated as known.")
        return 1
    print(f"No keys or secrets in {what}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
