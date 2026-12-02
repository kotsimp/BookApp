"""
test_secret_scan.py - scripts/secret_scan.py: keys and secrets kept out of the repository (the user's checklist:
"GitHub contains zero secrets").

Covers, in throwaway git repositories: every kind of key it knows, found with its file and line and never printed whole;
stand-ins of the tests left out; files that must never be committed (BookApp's settings, .env, databases, key files);
the staged files only (a pre-commit hook); every version in the history (a key removed later is still found, with its
commit); exit statuses; annotations for GitHub Actions. Keys are assembled at run time: this file holds no key-shaped
text. Needs git (skipped without it, as inside the Docker image).
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import contextlib
import importlib.util
import io
import random
import shutil
import string
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("secret_scan", ROOT / "scripts" / "secret_scan.py")
scan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scan)

RNG = random.Random(7)
ALNUM = string.ascii_letters + string.digits


def rand(n, chars=ALNUM):
    while True:
        s = "".join(RNG.choice(chars) for _ in range(n))
        if not scan.STAND_IN.search(s):
            return s


def keys():
    """One made-up key of each kind, in the shape of the real ones."""
    return {
        "Google API key (Gemini)": "AI" + "za" + rand(35),
        "Anthropic API key (Claude)": "sk-" + "ant-" + "api03-" + rand(40),
        "OpenAI API key": "sk-" + "proj-" + rand(48),
        "GitHub token": "gh" + "p_" + rand(36),
        "AWS access key": "AK" + "IA" + rand(16, string.ascii_uppercase + string.digits),
        "Slack token": "xo" + "xb-" + rand(24),
        "Hugging Face token": "h" + "f_" + rand(34),
        "Stripe key": "sk" + "_live_" + rand(24),
        "Private key": "-----BEGIN " + "RSA PRIVATE" + " KEY-----",
    }


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class SecretScanTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self.git("init", "-q")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.email=t@example.com", "-c", "user.name=Test",
                               "-c", "commit.gpgsign=false", *args], cwd=self.repo, check=True,
                              capture_output=True, text=True).stdout

    def write(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def commit(self, *names, msg="c"):
        self.git("add", *names)
        self.git("commit", "-q", "-m", msg)

    def run_scan(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = scan.main([*args, "--repo", str(self.repo)])
        return status, out.getvalue()

    def test_every_kind_found_never_shown_whole(self):
        made = keys()
        self.write("app.py", "\n".join(f"VALUE_{i} = '{k}'" for i, k in enumerate(made.values())) + "\n")
        self.commit("app.py")
        status, out = self.run_scan()
        self.assertEqual(status, 1)
        for line, (kind, key) in enumerate(made.items(), 1):
            self.assertIn(f"app.py:{line}: {kind}", out)
            if kind != "Private key":
                self.assertNotIn(key, out, "only its first characters")
                self.assertIn(key[:6] + "…", out)
        self.assertIn("change any real key", out)

    def test_stand_ins_of_the_tests_are_no_secrets(self):
        stand_ins = ["AI" + "za" + "Test" + "x" * 31, "sk-" + "ant-" + "fake-" + rand(30),
                     "AI" + "za" + "Sy" + "Example" + rand(26), "AI" + "za" + "Sy" + "0000" + rand(29)]
        self.write("tests/test_x.py", "\n".join(f"K = '{k}'" for k in stand_ins) + "\nshort = 'AIzaSyShort'\n")
        self.commit("tests/test_x.py")
        self.assertEqual(self.run_scan(), (0, "No keys or secrets in the tracked files.\n"))

    def test_files_that_must_never_be_committed(self):
        for name in ("config/settings.json", ".env", ".env.production", "data/bookapp.db", "certs/server.pem",
                     "config/glossary.json", ".env.example", "docs/data.md"):
            self.write(name, "{}")
        self.git("add", "-f", ".")
        self.git("commit", "-q", "-m", "c")
        status, out = self.run_scan()
        self.assertEqual(status, 1)
        for name in ("config/settings.json", ".env", ".env.production", "data/bookapp.db", "certs/server.pem"):
            self.assertIn(f"{name}: ", out)
        for name in ("config/glossary.json", ".env.example", "docs/data.md"):
            self.assertNotIn(f"{name}: ", out, "allowed")

    def test_staged_only(self):
        self.write("a.py", "x = 1\n")
        self.commit("a.py")
        key = keys()["Google API key (Gemini)"]
        self.write("a.py", f"x = '{key}'\n")  # changed, not staged
        self.assertEqual(self.run_scan("--staged")[0], 0, "what a commit would take: nothing")
        self.git("add", "a.py")
        status, out = self.run_scan("--staged")
        self.assertEqual(status, 1)
        self.assertIn("a.py:1: Google API key (Gemini)", out)

    def test_a_key_removed_later_is_still_in_the_history(self):
        key = keys()["Anthropic API key (Claude)"]
        self.write("notes.txt", f"first line\nmy key {key}\n")
        self.commit("notes.txt", msg="oops")
        commit = self.git("rev-parse", "--short", "HEAD").strip()
        self.write("notes.txt", "first line\n")
        self.commit("notes.txt", msg="removed")
        self.assertEqual(self.run_scan()[0], 0, "not in the files as they are now")
        status, out = self.run_scan("--history")
        self.assertEqual(status, 1)
        self.assertIn(f"notes.txt:2: Anthropic API key (Claude) ({key[:6]}…), in commit {commit}", out)
        self.assertNotIn(key, out)
        status, out = self.run_scan("--history", "--github")
        self.assertIn("::error file=notes.txt,line=2,title=Secret in the repository::Anthropic API key (Claude)", out)

    def test_a_settings_file_once_committed_is_found_in_the_history(self):
        self.write("config/settings.json", "{}")
        self.git("add", "-f", "config/settings.json")
        self.git("commit", "-q", "-m", "c")
        self.git("rm", "-q", "--cached", "config/settings.json")
        self.git("commit", "-q", "-m", "untracked")
        self.assertEqual(self.run_scan()[0], 0)
        status, out = self.run_scan("--history")
        self.assertEqual(status, 1)
        self.assertIn("config/settings.json: BookApp's settings with the keys", out)

    def test_large_and_binary_files_are_not_read(self):
        key = keys()["Google API key (Gemini)"]
        (self.repo / "book.pdf").write_bytes(b"%PDF\0" + key.encode())
        self.commit("book.pdf")
        self.assertEqual(self.run_scan("--history")[0], 0)

    def test_outside_a_repository(self):
        with tempfile.TemporaryDirectory() as plain:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(scan.main(["--repo", plain]), 2)


class ScanRulesTests(unittest.TestCase):
    """Without git: the rules themselves."""

    def test_rules(self):
        made = keys()
        text = "\n".join(made.values())
        self.assertEqual([k for _, k, _ in scan.find_secrets(text)], list(made))
        self.assertEqual(scan.find_secrets("AIzaSy" + "Test" + "q" * 29), [])
        self.assertEqual(scan.forbidden("config\\settings.json"), "BookApp's settings with the keys")
        self.assertIsNone(scan.forbidden("config/glossary.json"))
        self.assertTrue((ROOT / ".github" / "workflows" / "tests.yml").exists() is False
                        or "secret_scan.py --history" in (ROOT / ".github" / "workflows" / "tests.yml").read_text(
                            encoding="utf-8"), "GitHub runs it on every push")


if __name__ == "__main__":
    unittest.main()
