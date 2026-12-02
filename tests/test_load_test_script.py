"""
test_load_test_script.py - scripts/load_test.py, the administrators' measure of several users at once.

Covers: its books (DOCX made with the standard library, read by BookApp's parser, one per user); a run against a real
server (rounds of 1 and 2 users: upload, preview, estimate, history, search, nothing failed, every book deleted, exit
status 0); with user accounts it asks for a test user instead of failing every request; a failed operation gives exit
status 1; and Docker's memory and CPU numbers read.
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import contextlib
import importlib.util
import io
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_auth  # noqa: E402
from backend import auth, parsers  # noqa: E402
from backend.job_manager import list_jobs  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("load_test", ROOT / "scripts" / "load_test.py")
lt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lt)


def run(*argv):
    out = io.StringIO()
    with mock.patch.object(sys, "argv", ["load_test.py", *argv]), contextlib.redirect_stdout(out):
        code = lt.main()
    return code, out.getvalue()


class TestLoadTest(unittest.TestCase):
    def setUp(self):
        self._env = mock.patch.dict(os.environ)
        self._env.start()
        os.environ.pop("BOOKAPP_AUTH", None)
        test_auth._start()
        self.base = f"http://127.0.0.1:{test_auth._PORT}"

    def tearDown(self):
        self._env.stop()

    def test_its_books(self):
        a, b = lt.make_docx(3, 1), lt.make_docx(3, 2)
        self.assertNotEqual(a, b, "a book of its own for every user")
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "book.docx"
            path.write_bytes(a)
            text = " ".join(p["text"] for p in parsers.parse_document(str(path), "docx"))
        self.assertIn("Chapter 3", text)
        self.assertIn("lighthouse", text.lower())

    def test_a_run(self):
        before = {j.job_id for j in list_jobs()}
        code, out = run("--url", self.base, "--users", "1,2", "--pages", "3")
        self.assertEqual(code, 0, out)
        for needed in ("1 user(s) at once", "2 user(s) at once", "upload", "preview", "estimate", "history", "search",
                       "3 of 3 test book(s) deleted"):
            self.assertIn(needed, out)
        self.assertNotIn("✗", out)
        after = {j.job_id for j in list_jobs()}
        self.assertEqual(after - before, set(), "nothing left behind")

    def test_with_accounts_a_test_user(self):
        os.environ["BOOKAPP_AUTH"] = "1"
        test_auth.fresh_auth_store()
        try:
            code, out = run("--url", self.base, "--users", "1", "--pages", "2")
            self.assertEqual(code, 2)
            self.assertIn("--user and --password", out)
            auth.create_user("loadtest", test_auth.PW, role="user")
            code, out = run("--url", self.base, "--users", "1", "--pages", "2", "--user", "loadtest",
                            "--password", test_auth.PW)
            self.assertEqual(code, 0, out)
            code, out = run("--url", self.base, "--users", "1", "--user", "loadtest", "--password", "wrong one")
            self.assertEqual(code, 2)
            self.assertIn("Sign-in as 'loadtest' failed", out)
        finally:
            test_auth.fresh_auth_store()

    def test_a_failure_gives_exit_status_1(self):
        real = lt.Client.upload

        def broken(self, name, content):
            return 500, {"detail": "disk full"}
        with mock.patch.object(lt.Client, "upload", broken):
            code, out = run("--url", self.base, "--users", "1")
        self.assertEqual(code, 1)
        self.assertIn("✗ upload: HTTP 500 disk full", out)
        self.assertIn("1 operation(s) failed", out)
        self.assertIs(lt.Client.upload, real)

    def test_docker_numbers(self):
        sampler = lt.ServerSampler("bookapp")
        for shown, wanted in (("512.3MiB / 1.94GiB|35.20%", (512.3, 35.2)), ("1.5GiB / 4GiB|180.5%", (1536.0, 180.5)),
                              ("800kB / 2GB|0.00%", (0.8, 0.0))):
            with mock.patch.object(lt.subprocess, "run", return_value=types.SimpleNamespace(stdout=shown)):
                mb, cpu = sampler._docker()
            self.assertAlmostEqual(mb, wanted[0], places=1, msg=shown)
            self.assertAlmostEqual(cpu, wanted[1], places=1, msg=shown)


class TestWeeklyRun(unittest.TestCase):
    """The suite also runs once a week on GitHub with nothing changed: the requirements are minimum versions, so it
    meets each new release of a library (edge-tts 7.4 reported a cut stream its own way) before the server does."""

    def test_the_schedule(self):
        workflow = ROOT / ".github" / "workflows" / "tests.yml"
        if not workflow.exists():
            self.skipTest("the Docker image has no .github folder")
        self.assertRegex(workflow.read_text(encoding="utf-8"), r'(?m)^  schedule:\n    - cron: "0 5 \* \* 1"')
        for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
            line = line.split("#")[0].strip()
            if line:
                self.assertNotIn("==", line, f"{line}: a pinned version never meets a new release")


if __name__ == "__main__":
    unittest.main()
