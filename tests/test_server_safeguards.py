"""
test_server_safeguards.py - The server's safeguards from the user's checklist.

Covers: limits on the requests that start costly work (backend/rate_limit.py: which requests count, per user or
address, the window, 429 with Retry-After and a message in both languages, reading never limited, off with
BOOKAPP_RATE_LIMIT=0); error messages without the server's paths or keys (backend/safe_errors.py, in a job's error
and progress line, and in the error answers); the page's files revalidated instead of downloaded on every visit
(Cache-Control: no-cache, 304 with the ETag) and compressed (gzip) while downloads, audio and the API pass as they are;
search engines kept out (X-Robots-Tag on every answer, robots.txt reachable without signing in or pairing, the pages'
robots tag). Uses an in-process server on a private port.
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import gzip
import http.client
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from backend import auth, device_pairing, job_manager, rate_limit  # noqa: E402
from backend.database import db_delete_job  # noqa: E402
from backend.safe_errors import public_text  # noqa: E402
import test_auth  # noqa: E402
from test_auth import _start, req  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def raw_get(path, headers=None):
    """(status, headers in lower case, the body's bytes as sent)."""
    c = http.client.HTTPConnection("127.0.0.1", test_auth._PORT, timeout=30)
    c.request("GET", path, headers={"User-Agent": "Mozilla/5.0 (test)", **(headers or {})})
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, body


# ---------------------------------------------------------------------------
# Limits on costly requests
# ---------------------------------------------------------------------------

class RateLimitRulesTests(unittest.TestCase):

    def setUp(self):
        rate_limit.reset()

    def tearDown(self):
        rate_limit.reset()

    def test_which_requests_count(self):
        g = rate_limit.group_of
        self.assertEqual([g("POST", p) for p in ("/api/upload", "/api/translate", "/api/audiobook",
                                                 "/api/insights/ask", "/api/backup/restore", "/api/backup")],
                         ["upload", "job", "job", "ai", "upload", "job"])
        self.assertEqual(g("POST", "/api/cover/abc"), "upload")
        self.assertEqual(g("POST", "/api/queue/abc/retry"), "job")
        self.assertEqual(g("GET", "/api/tts/preview"), "voice")
        for method, path in (("GET", "/api/jobs"), ("GET", "/api/download/x"), ("GET", "/"), ("POST", "/api/settings"),
                             ("POST", "/api/auth/login"), ("GET", "/api/translate"), ("POST", "/api/queue/add")):
            self.assertIsNone(g(method, path), f"{method} {path}: never limited")

    def test_the_window_per_user(self):
        with mock.patch.dict(rate_limit.LIMITS, {"job": 3}):
            t = 1000.0
            self.assertEqual([rate_limit.check("user:anna", "job", t + i) for i in range(3)], [0, 0, 0])
            wait = rate_limit.check("user:anna", "job", t + 10)
            self.assertEqual(wait, rate_limit.WINDOW_SECONDS - 10, "until the first one leaves the window")
            self.assertEqual(rate_limit.check("user:ben", "job", t + 10), 0, "another user: their own count")
            self.assertEqual(rate_limit.check("user:anna", "ai", t + 10), 0, "another kind: its own count")
            self.assertEqual(rate_limit.check("user:anna", "job", t + rate_limit.WINDOW_SECONDS + 1), 0, "later: again")

    def test_the_message(self):
        self.assertEqual(rate_limit.message(61), "Too many requests in a short time: try again in 2 minute(s).")
        self.assertEqual(rate_limit.message(5), "Too many requests in a short time: try again in 1 minute(s).")

    def test_ordinary_use_never_reaches_them(self):
        self.assertGreaterEqual(rate_limit.LIMITS["upload"], 3 * 20, "three batches of 20 books")
        self.assertGreaterEqual(rate_limit.LIMITS["job"], 20)
        self.assertGreaterEqual(rate_limit.LIMITS["ai"], 30)

    def test_memory_stays_small(self):
        with mock.patch.object(rate_limit, "MAX_KEYS", 50):
            for i in range(200):
                rate_limit.check(f"ip:{i}", "job", 1000.0 + i)
            self.assertLessEqual(len(rate_limit._hits), 50)

    def test_on_by_default_off_by_choice(self):
        with mock.patch.dict(os.environ, {"BOOKAPP_RATE_LIMIT": ""}):
            self.assertTrue(rate_limit.enabled())
        for off in ("0", "false", "off", "no"):
            with mock.patch.dict(os.environ, {"BOOKAPP_RATE_LIMIT": off}):
                self.assertFalse(rate_limit.enabled())


class RateLimitHttpTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _start()

    def setUp(self):
        rate_limit.reset()

    def tearDown(self):
        rate_limit.reset()

    def test_too_many_translations_from_one_address(self):
        with mock.patch.dict(os.environ, {"BOOKAPP_RATE_LIMIT": "1"}), mock.patch.dict(rate_limit.LIMITS, {"job": 2}):
            statuses = [req("POST", "/api/translate", body={})[0] for _ in range(2)]
            self.assertEqual(statuses, [422, 422], "counted, then answered as before (an empty request)")
            st, headers, js = req("POST", "/api/translate", body={})
            self.assertEqual(st, 429)
            self.assertEqual(js["detail"], "Too many requests in a short time: try again in 10 minute(s).")
            self.assertEqual(headers["retry-after"], str(js["retry_after"]))
            self.assertEqual(req("GET", "/api/health")[0], 200, "reading is never limited")
            self.assertEqual(req("POST", "/api/upload")[0], 422, "uploads have their own count")
        with mock.patch.dict(os.environ, {"BOOKAPP_RATE_LIMIT": "0"}), mock.patch.dict(rate_limit.LIMITS, {"job": 2}):
            self.assertEqual(req("POST", "/api/translate", body={})[0], 422, "turned off: as before")


# ---------------------------------------------------------------------------
# Error messages without the server's paths or keys
# ---------------------------------------------------------------------------

class SafeErrorTests(unittest.TestCase):

    def test_paths_become_file_names(self):
        cases = {
            "[Errno 2] No such file or directory: '/app/temp/uploads/3f2a/Black Cat.pdf'":
                "[Errno 2] No such file or directory: 'Black Cat.pdf'",
            "[Errno 13] Permission denied: 'C:\\\\Users\\\\User\\\\Documents\\\\BookApp\\\\temp\\\\book.epub'":
                "[Errno 13] Permission denied: 'book.epub'",
            "Cannot open C:\\Users\\me\\a.pdf now": "Cannot open a.pdf now",
            "Failed to read document: cannot open /volume1/docker/bookapp/temp/x.docx":
                "Failed to read document: cannot open x.docx",
            "open \\\\nas\\share\\books\\x.pdf": "open x.pdf",
        }
        for given, wanted in cases.items():
            self.assertEqual(public_text(given), wanted, given)

    def test_the_apps_own_words_stay(self):
        for text in ("See http://nas:8000/api/download/abc?format=pdf and /api/jobs and /opds/x/book",
                     "Ελέγξτε τη σύνδεση: 1/2 τμήματα, 10:30, a/b", "⚠️ Exported PDF (Formatting Preserved)",
                     "✨ AI translation: segment 3 of 40 (preserving formatting)..."):
            self.assertEqual(public_text(text), text)
        self.assertIsNone(public_text(None))
        self.assertEqual(public_text(""), "")

    def test_keys_are_cut(self):
        google = "AI" + "za" + "Sy" + "Q" * 33
        claude = "sk-" + "ant-" + "api03-" + "Q" * 40
        out = public_text(f"400 for url https://generativelanguage.googleapis.com/x:generateContent?key={google} "
                          f"and invalid x-api-key {claude}")
        self.assertNotIn(google, out)
        self.assertNotIn(claude, out)
        self.assertIn("?key=…", out)
        self.assertIn("sk-ant…", out)
        self.assertEqual(len(public_text("x" * 5000)), 1000, "a long message is cut")

    def test_a_jobs_error_and_progress_line(self):
        job = job_manager.create_job("", "book.pdf", "pdf")
        try:
            job_manager.update_job(job.job_id, status="error",
                                   error="Failed to read document: [Errno 2] No such file: '/app/temp/uploads/x/book.pdf'",
                                   current_step="Reading C:\\Users\\me\\BookApp\\temp\\book.pdf")
            got = job_manager.get_job(job.job_id)
            self.assertEqual(got.error, "Failed to read document: [Errno 2] No such file: 'book.pdf'")
            self.assertEqual(got.current_step, "Reading book.pdf")
            job_manager.update_job(job.job_id, error=None)
            self.assertIsNone(job_manager.get_job(job.job_id).error, "cleared as before")
        finally:
            job_manager._jobs.pop(job.job_id, None)
            db_delete_job(job.job_id)


# ---------------------------------------------------------------------------
# The page's files: revalidated, compressed; search engines kept out
# ---------------------------------------------------------------------------

class PageDeliveryTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        _start()

    def test_the_pages_files_are_revalidated_not_downloaded_again(self):
        for path in ("/", "/app.js?v=1", "/style.css", "/index.html"):
            st, headers, _ = raw_get(path)
            self.assertEqual((st, headers.get("cache-control")), (200, "no-cache"), path)
            self.assertNotIn("pragma", headers)
        st, headers, _ = raw_get("/app.js")
        etag = headers["etag"]
        st, headers, body = raw_get("/app.js", {"If-None-Match": etag})
        self.assertEqual((st, body), (304, b""), "unchanged: nothing sent again")

    def test_the_pages_files_are_compressed(self):
        st, headers, body = raw_get("/app.js", {"Accept-Encoding": "gzip"})
        self.assertEqual((st, headers.get("content-encoding")), (200, "gzip"))
        whole = (ROOT / "frontend" / "app.js").read_bytes()
        self.assertEqual(gzip.decompress(body), whole)
        self.assertLess(len(body), len(whole) / 3, "about four times smaller")
        st, headers, body = raw_get("/app.js")
        self.assertNotIn("content-encoding", headers, "a client that does not ask for it gets it as it is")
        self.assertEqual(body, whole)

    def test_downloads_audio_and_the_api_pass_as_they_are(self):
        from backend.main import _compressible
        for path in ("/api/jobs", "/api/download/x", "/api/progress/x", "/api/cover/x", "/opds/t/book/x/epub",
                     "/kosync/users/auth", "/api/tts/preview"):
            self.assertFalse(_compressible(path), path)
        for path in ("/", "/app.js", "/style.css", "/login", "/manifest.json", "/icon.svg", "/robots.txt"):
            self.assertTrue(_compressible(path), path)
        st, headers, _ = raw_get("/api/health", {"Accept-Encoding": "gzip"})
        self.assertNotIn("content-encoding", headers)

    def test_search_engines_keep_out(self):
        for path in ("/", "/api/health", "/app.js"):
            self.assertEqual(raw_get(path)[1].get("x-robots-tag"), "noindex, nofollow", path)
        st, _, body = raw_get("/robots.txt")
        self.assertEqual((st, body.decode().split()), (200, ["User-agent:", "*", "Disallow:", "/"]))
        self.assertTrue(auth.is_open_path("/robots.txt"), "also before signing in")
        self.assertTrue(device_pairing.is_open_path("/robots.txt"), "and on a device not paired")
        for page in ("index.html", "login.html"):
            html = (ROOT / "frontend" / page).read_text(encoding="utf-8")
            self.assertEqual(html.count('<meta name="robots" content="noindex, nofollow" />'), 1, page)


if __name__ == "__main__":
    unittest.main()
