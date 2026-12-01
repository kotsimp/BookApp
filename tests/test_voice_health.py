"""
test_voice_health.py - Whether Microsoft's neural voices still answer (backend/voice_health.py), and the
administrators' banner while they do not.

Covers: the check (a short sentence read aloud; a second voice when the first gives nothing; no answer in time), what it
keeps (since when it fails, when it last worked) and when it runs next (a day; an hour while it fails); an audiobook that
got no audio for any of its parts counts as a failed check; the check never runs in the test sandbox and can be turned
off; the endpoints (the banner for everyone without user accounts, for the administrators only with them; checking now
is the administrators'); and in Node the page's banner (shown, hidden, ✕, "check now").
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from backend import auth, job_manager, voice_health  # noqa: E402
from backend import tts_engine as tts  # noqa: E402
from test_auth import PW, _start, fresh_auth_store, login, req  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def voices(answers):
    """A stand-in for the voice service: voice -> bytes of audio, or an exception to raise."""
    asked = []

    async def audio_bytes(voice):
        asked.append(voice)
        got = answers.get(voice, 1000)
        if isinstance(got, BaseException):
            raise got
        return got
    return audio_bytes, asked


class Base(unittest.TestCase):
    def setUp(self):
        voice_health._state_path().unlink(missing_ok=True)
        self._env = mock.patch.dict(os.environ)
        self._env.start()

    def tearDown(self):
        self._env.stop()
        voice_health._state_path().unlink(missing_ok=True)

    def check(self, answers):
        fake, asked = voices(answers)
        with mock.patch.object(voice_health, "_audio_bytes", fake):
            return asyncio.run(voice_health.check_voices()), asked


class TestCheck(Base):

    def test_a_working_service(self):
        self.assertIsNone(voice_health.status()["ok"], "never checked")
        self.assertEqual(voice_health.next_check_in(), 0.0, "never checked: now")
        st, asked = self.check({})
        self.assertEqual((st["ok"], st["failing_since"], st["error"]), (True, None, ""))
        self.assertAlmostEqual(st["last_ok"], time.time(), delta=5)
        self.assertEqual(asked, [voice_health.CHECK_VOICES[0]], "one voice is enough")
        self.assertAlmostEqual(voice_health.next_check_in(), voice_health.CHECK_EVERY, delta=10)

    def test_one_voice_refusing_is_not_the_service_down(self):
        st, asked = self.check({voice_health.CHECK_VOICES[0]: 0})
        self.assertTrue(st["ok"])
        self.assertEqual(asked, list(voice_health.CHECK_VOICES))

    def test_a_service_that_does_not_answer(self):
        ok, _ = self.check({})
        st, _ = self.check({v: ConnectionError("403 Forbidden") for v in voice_health.CHECK_VOICES})
        self.assertFalse(st["ok"])
        self.assertIn("403 Forbidden", st["error"])
        self.assertEqual(st["last_ok"], ok["last_ok"], "when it last worked is kept")
        since = st["failing_since"]
        self.assertAlmostEqual(voice_health.next_check_in(), voice_health.RECHECK_FAILING, delta=10, msg="hourly")
        st, _ = self.check({v: 0 for v in voice_health.CHECK_VOICES})
        self.assertEqual(st["failing_since"], since, "since the first failure")
        self.assertIn("no audio", st["error"])
        st, _ = self.check({})
        self.assertEqual((st["ok"], st["failing_since"]), (True, None), "working again")

    def test_no_answer_in_time(self):
        async def slow(_voice):
            await asyncio.sleep(5)
            return 1000
        with mock.patch.object(voice_health, "_audio_bytes", slow), mock.patch.object(voice_health, "CHECK_TIMEOUT", 0.05):
            st = asyncio.run(voice_health.check_voices())
        self.assertFalse(st["ok"])
        self.assertIn("no answer", st["error"])

    def test_never_in_the_sandbox_and_can_be_turned_off(self):
        self.assertFalse(voice_health.monitoring_enabled(), "the test sandbox")
        os.environ.pop("BOOKAPP_TEST_MODE")
        os.environ.pop("BOOKAPP_VOICE_CHECK", None)  # (GitHub's Docker job turns it off for the whole container)
        self.assertTrue(voice_health.monitoring_enabled())
        os.environ["BOOKAPP_VOICE_CHECK"] = "0"
        self.assertFalse(voice_health.monitoring_enabled())

    def test_an_audiobook_without_any_audio_counts_as_a_failed_check(self):
        class Silent:
            def __init__(self, *_a, **_k):
                pass

            async def save(self, _path):
                from edge_tts.exceptions import NoAudioReceived
                raise NoAudioReceived("no audio")

        async def no_wait(*_a, **_k):
            await _sleep(0.002)

        _sleep = asyncio.sleep
        with tempfile.TemporaryDirectory() as td:
            src, out = Path(td) / "book.txt", Path(td) / "book.mp3"
            src.write_text("The sea is calm today and the harbour is full of boats. " * 20, encoding="utf-8")
            job = job_manager.create_job(str(src), "book.txt", "txt")
            try:
                with mock.patch.object(tts.edge_tts, "Communicate", Silent), \
                        mock.patch.object(tts.asyncio, "sleep", no_wait):
                    with self.assertRaises(tts.NarrationError):
                        asyncio.run(tts.generate_audiobook(
                            job_id=job.job_id, file_path=str(src), file_type="txt", language="english",
                            voice_name="Guy (Male)", output_path=str(out), translated_text_path=str(src)))
            finally:
                job_manager._jobs.pop(job.job_id, None)
        st = voice_health.status()
        self.assertEqual((st["ok"], st["source"]), (False, "audiobook"))


class TestEndpoints(Base):

    def test_without_accounts_everyone_sees_the_banner(self):
        os.environ.pop("BOOKAPP_AUTH", None)
        _start()
        st, _, js = req("GET", "/api/voices/health")
        self.assertEqual((st, js["ok"], js["alert"]), (200, None, False), "never checked: no banner")
        fake, _ = voices({v: 0 for v in voice_health.CHECK_VOICES})
        with mock.patch.object(voice_health, "_audio_bytes", fake):
            st, _, js = req("POST", "/api/voices/health/check")
        self.assertEqual((st, js["ok"], js["alert"]), (200, False, True))
        self.assertTrue(js["edge_tts_version"])
        st, _, js = req("GET", "/api/voices/health")
        self.assertTrue(js["alert"])
        fake, _ = voices({})
        with mock.patch.object(voice_health, "_audio_bytes", fake):
            st, _, js = req("POST", "/api/voices/health/check")
        self.assertEqual((js["ok"], js["alert"]), (True, False))

    def test_with_accounts_the_banner_and_the_check_are_the_administrators(self):
        os.environ["BOOKAPP_AUTH"] = "1"
        fresh_auth_store()
        _start()
        try:
            auth.create_user("boss", PW, role="admin")
            auth.create_user("anna", PW, role="user")
            _, c_boss, _, _ = login("boss")
            _, c_anna, _, _ = login("anna")
            voice_health.record(False, "403 Forbidden")
            st, _, js = req("GET", "/api/voices/health", cookie=c_anna)
            self.assertEqual((st, js["ok"], js["alert"]), (200, False, False), "a user: no banner")
            st, _, _ = req("POST", "/api/voices/health/check", cookie=c_anna)
            self.assertEqual(st, 403)
            st, _, js = req("GET", "/api/voices/health", cookie=c_boss)
            self.assertTrue(js["alert"])
            fake, _ = voices({})
            with mock.patch.object(voice_health, "_audio_bytes", fake):
                st, _, js = req("POST", "/api/voices/health/check", cookie=c_boss)
            self.assertEqual((st, js["ok"], js["alert"]), (200, True, False))
        finally:
            fresh_auth_store()


class TestPage(unittest.TestCase):

    def test_the_banner(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js not available in PATH")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
const getEl = (id) => { if (!els.has(id)) els.set(id, { id, hidden: true, disabled: false, textContent: '', style: {},
  classList: { add() {}, remove() {} }, addEventListener() {} }); return els.get(id); };
let answer = {}; const posted = []; const toasts = [];
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} }, Audio: class {}, URLSearchParams,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, navigator: {},
  fetch: async (url, opts) => { posted.push([url, (opts || {}).method || 'GET']); return { ok: true, status: 200, json: async () => answer }; },
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: { lang: 'el' }, getElementById: getEl, querySelector: () => null, hidden: false,
    querySelectorAll: () => [], addEventListener() {}, createElement: () => getEl('x' + Math.random()),
    body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
ctx.toast = (m, kind) => toasts.push([m, kind]);
(async () => {
  const banner = getEl('voice-health-banner');
  answer = { ok: true, alert: false };
  await ctx.refreshVoiceHealth();
  assert.strictEqual(banner.hidden, true, 'voices answer: no banner');
  answer = { ok: false, alert: true, failing_since: 1764600000, edge_tts_version: '7.3.1' };
  await ctx.refreshVoiceHealth();
  assert.strictEqual(banner.hidden, false);
  assert.ok(getEl('voice-health-detail').textContent.includes('7.3.1'));
  answer = { ok: false, alert: false };
  await ctx.refreshVoiceHealth();
  assert.strictEqual(banner.hidden, true, 'not an administrator');
  // check now: answered again
  answer = { ok: true, alert: false };
  await ctx.checkVoicesNow();
  assert.ok(posted.some(([u, m]) => u.endsWith('/api/voices/health/check') && m === 'POST'), JSON.stringify(posted));
  assert.strictEqual(toasts.pop()[1], 'success');
  assert.strictEqual(banner.hidden, true);
  // ✕: hidden until the page is opened again
  answer = { ok: false, alert: true, failing_since: 1764600000 };
  await ctx.refreshVoiceHealth();
  assert.strictEqual(banner.hidden, false);
  ctx.dismissVoiceHealth();
  await ctx.refreshVoiceHealth();
  assert.strictEqual(banner.hidden, true);
  console.log('banner ok');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / "banner.js"
            script.write_text(harness, encoding="utf-8")
            res = subprocess.run([node, str(script)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", timeout=60)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("banner ok", res.stdout)
        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="voice-health-banner" class="voice-health-banner" role="alert" hidden', html)
        self.assertLess(html.index('id="voice-health-banner"'), html.index('id="tab-translate"'), "above every tab")


if __name__ == "__main__":
    unittest.main()
