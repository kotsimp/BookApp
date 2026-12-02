"""
test_paid_ai_engines.py - Optional paid AI engines next to Gemini: Claude (Anthropic) and OpenAI (backend/ai_engines.py,
anthropic_engine.py, openai_engine.py, frontend/ai_engine.js). The official SDKs are replaced by fakes at their client
class: nothing leaves the computer and nothing is charged.

Covers: Gemini stays the default and nothing changes without a pick; a paid engine runs only when picked with its key;
keys checked when saved, kept when sent back masked, removed when emptied (the engine then goes back to Gemini); the
page and every endpoint see keys masked only; with user accounts each user's own engine, keys and model, never anyone
else's, deleted with the account; the rest of the app gets a marker, never the key, and comics and the free engine's
stand-in stay on Gemini; the Claude request (Opus 5.5 by default, cached instructions, effort, no temperature,
streaming, server-side refusal fallbacks on Opus / Sonnet 5.5 only, images) and the OpenAI request (instructions,
input, store=False, reasoning effort only for light and best-quality work, no temperature, images); the cost from
each company's usage and prices, also for a declined or cut-off answer; a cut-off answer, a declined one; every error
as a stop with a message (key rejected, no credit, a limit, a model not available, a missing package) that is never
taken for a Gemini quota stop (each retry would cost) nor rewritten as a Gemini message, passing failures as passing;
the gateway handing a marker to the engine with its own cache entries; a translation with Claude end to end and a
translation stopped by Claude's rejection with its message; Book Insights' stop message; the queue not waiting for
Gemini when a paid engine is picked; the estimate with its cost; the HTTP endpoints (settings, the free key check,
today's spend for the user and in the Users window); and in Node the page: the 💳 notes, the badge, the estimate, the
spend lines and their English.
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import asyncio
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import types
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import anthropic  # noqa: E402
import httpx2  # noqa: E402
import openai  # noqa: E402

from backend import ai_engines, ai_polisher, auth, anthropic_engine, openai_engine  # noqa: E402
from backend import book_insights as bi, job_manager, queue_manager as qm  # noqa: E402
from backend.gemini_key_pool import GeminiKeyPool, mask_api_key, rejected_key_message, resolve_gemini_api_key  # noqa: E402
from backend.request_context import acting_for_keys  # noqa: E402
from backend.settings_manager import load_settings, save_settings  # noqa: E402
from test_auth import PW, _start, fresh_auth_store, login, req  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def fake_key(prefix: str, tag: str) -> str:
    """A made-up key in the shape of a real one, assembled at run time (no key-shaped literal in the source)."""
    return prefix + (tag + "Q" * 30)[:30] + hashlib.md5(tag.encode()).hexdigest()[:8]


K_CLAUDE = fake_key("sk-" + "ant-" + "api03-", "Claude")
K_CLAUDE_2 = fake_key("sk-" + "ant-" + "api03-", "ClaudeTwo")
K_OPENAI = fake_key("sk-" + "proj-", "OpenAI")
K_GEMINI = "AI" + "za" + "Sy" + ("PaidEnginesGemini" + "x" * 20)[:33]
SYSTEM = "You translate English into Modern Greek. Keep the meaning."
TEXT = "The lighthouse keeper climbed the narrow stairs every evening before the sun went down."
GREEK = "Ο φύλακας του φάρου ανέβαινε τις στενές σκάλες κάθε βράδυ πριν δύσει ο ήλιος."
FALLBACK_BETA = anthropic_engine.FALLBACK_BETA


def run(coro):
    return asyncio.run(coro)


async def _aiter(items):
    for item in items:
        yield item


# ---------------------------------------------------------------------------
# The SDKs' client classes, faked
# ---------------------------------------------------------------------------

def claude_msg(text=GREEK, model="claude-opus-5-5", stop="end_turn", inp=1000, out=500, write=0, read=0):
    return types.SimpleNamespace(
        content=[types.SimpleNamespace(type="text", text=text)], model=model, stop_reason=stop, stop_details=None,
        usage=types.SimpleNamespace(input_tokens=inp, output_tokens=out, cache_creation_input_tokens=write,
                                    cache_read_input_tokens=read))


class _Final:
    def __init__(self, msg):
        self.msg = msg

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def get_final_message(self):
        return self.msg


class FakeClaude:
    calls: list = []
    keys: list = []
    models = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"]
    answer = staticmethod(lambda params: claude_msg())

    def __init__(self, api_key=None, max_retries=None, timeout=None, **_kw):
        FakeClaude.keys.append(api_key)
        self.messages = types.SimpleNamespace(stream=lambda **kw: self._stream("messages", kw))
        self.beta = types.SimpleNamespace(messages=types.SimpleNamespace(stream=lambda **kw: self._stream("beta", kw)))
        if api_key and "Bad" in api_key:
            self.models = types.SimpleNamespace(list=lambda **kw: (_ for _ in ()).throw(
                claude_error(anthropic.AuthenticationError, 401, "authentication_error", "invalid x-api-key")))
        else:
            self.models = types.SimpleNamespace(list=lambda **kw: _aiter(
                [types.SimpleNamespace(id=m) for m in FakeClaude.models]))

    def _stream(self, kind, params):
        FakeClaude.calls.append((kind, params))
        return _Final(FakeClaude.answer(params))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False


def claude_error(cls, status, etype, message):
    resp = httpx2.Response(status, request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    return cls(message, response=resp, body={"type": "error", "error": {"type": etype, "message": message}})


def openai_resp(text=GREEK, model="gpt-6.2-astra", status="completed", reason=None, inp=1000, cached=0, out=500):
    return types.SimpleNamespace(
        output_text=text, model=model, status=status,
        incomplete_details=types.SimpleNamespace(reason=reason) if reason else None,
        usage=types.SimpleNamespace(input_tokens=inp, output_tokens=out,
                                    input_tokens_details=types.SimpleNamespace(cached_tokens=cached)))


class FakeOpenAI:
    calls: list = []
    keys: list = []
    answer = staticmethod(lambda params: openai_resp())

    def __init__(self, api_key=None, max_retries=None, timeout=None, **_kw):
        FakeOpenAI.keys.append(api_key)
        self.responses = types.SimpleNamespace(create=self._create)
        self.models = types.SimpleNamespace(list=lambda **kw: _aiter(
            [types.SimpleNamespace(id=m) for m in ("gpt-6.2-astra", "gpt-6-luna", "text-embedding-4")]))

    async def _create(self, **params):
        FakeOpenAI.calls.append(params)
        result = FakeOpenAI.answer(params)
        if isinstance(result, Exception):
            raise result
        return result

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False


def openai_error(cls, status, message, code=None):
    resp = httpx2.Response(status, request=httpx2.Request("POST", "https://api.openai.com/v1/responses"))
    return cls(message, response=resp, body={"message": message, "type": code or "error", "code": code})


def raises(exc):
    def _answer(_params):
        raise exc
    return _answer


class Base(unittest.TestCase):

    def setUp(self):
        self._env = mock.patch.dict(os.environ)
        self._env.start()
        os.environ.pop("BOOKAPP_AUTH", None)
        os.environ.pop("GEMINI_API_KEY", None)
        self._settings = load_settings()
        save_settings({k: v for k, v in self._settings.items() if k not in (
            "gemini_api_keys", "gemini_api_key", "ai_engine", "anthropic_api_key", "anthropic_model",
            "openai_api_key", "openai_model", "gemini_quota_exhausted_until", ai_polisher._OWNER_BREAKERS_SETTING)})
        fresh_auth_store()
        self._fakes = [mock.patch.object(anthropic, "AsyncAnthropic", FakeClaude),
                       mock.patch.object(openai, "AsyncOpenAI", FakeOpenAI)]
        for f in self._fakes:
            f.start()
        FakeClaude.calls, FakeClaude.keys = [], []
        FakeOpenAI.calls, FakeOpenAI.keys = [], []
        FakeClaude.answer = staticmethod(lambda params: claude_msg())
        FakeOpenAI.answer = staticmethod(lambda params: openai_resp())
        ai_engines._DAILY.update(date="", by_owner={})
        self.forget_measurements()
        ai_polisher._QUOTA_UNTIL_BY_OWNER.clear()
        ai_polisher._owner_breakers_loaded = False
        ai_polisher._GEMINI_DAILY_QUOTA_EXHAUSTED_UNTIL = 0.0
        self.jobs = []

    def tearDown(self):
        from backend import main
        for jid in self.jobs:
            try:
                run(main.delete_job(jid))
            except Exception:
                pass
        for f in self._fakes:
            f.stop()
        self.forget_measurements()
        fresh_auth_store()
        save_settings(self._settings)
        self._env.stop()

    @staticmethod
    def forget_measurements():
        ai_engines._MEASURE.clear()
        ai_engines._measure_loaded = True
        for path in (ai_engines._measure_path(), ai_engines._spend_path()):  # and the months' spending, the limits
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    def accounts_on(self):
        os.environ["BOOKAPP_AUTH"] = "1"

    def users(self, *names, role="user"):
        return [auth.create_user(n, PW, role=role)["id"] for n in names]

    def pick(self, engine, **keys):
        """Saves keys (anthropic=..., openai=...) and picks an engine, in the current user's context."""
        return ai_engines.set_config(engine, {k: v for k, v in keys.items()}, None)


# ===========================================================================
# The choice: Gemini by default, a paid engine only when picked with its key
# ===========================================================================

class TestChoice(Base):

    def test_gemini_stays_the_default(self):
        GeminiKeyPool.set_keys([K_GEMINI])
        self.assertEqual(ai_engines.get_config()["engine"], "gemini")
        self.assertIsNone(ai_engines.chosen_paid_engine())
        self.assertEqual(resolve_gemini_api_key(), K_GEMINI)
        cfg = ai_engines.public_config()
        self.assertEqual(cfg["ai_engine"], "gemini")
        mine = cfg["paid_engines"]["anthropic"]
        self.assertEqual((mine["key"], mine["has_key"], mine["model"]), ("", False, "claude-opus-5-5"))
        self.assertEqual(mine["costs"]["claude-opus-5-5"]["basis"]["kind"], "rough", "nothing measured yet")
        self.assertEqual(cfg["paid_engines"]["openai"]["model"], "gpt-6.2-astra")

    def test_keys_are_checked_when_saved(self):
        with self.assertRaises(ValueError) as e:
            self.pick("anthropic")
        self.assertIn("βάλτε πρώτα το κλειδί", str(e.exception))
        with self.assertRaises(ValueError) as e:
            self.pick(None, anthropic=K_GEMINI)
        self.assertIn("«sk-ant-»", str(e.exception))
        with self.assertRaises(ValueError) as e:
            self.pick(None, openai=K_CLAUDE)
        self.assertIn("κλειδί Claude", str(e.exception))
        with self.assertRaises(ValueError):
            ai_engines.set_config(None, None, {"anthropic": "claude-3-opus"})
        with self.assertRaises(ValueError):
            ai_engines.set_config("bard", None, None)
        self.assertEqual(ai_engines.get_config()["engine"], "gemini", "nothing saved by a refused change")

    def test_the_app_gets_a_marker_never_the_key(self):
        GeminiKeyPool.set_keys([K_GEMINI])
        cfg = self.pick("anthropic", anthropic=K_CLAUDE)
        self.assertEqual(cfg["ai_engine"], "anthropic")
        self.assertEqual(resolve_gemini_api_key(), "@engine:anthropic")
        self.assertEqual(resolve_gemini_api_key(gemini_only=True), K_GEMINI, "comics and the free engine's stand-in")
        self.assertEqual(resolve_gemini_api_key("@engine:anthropic", gemini_only=True), K_GEMINI)
        page = json.dumps(ai_engines.public_config())
        self.assertNotIn(K_CLAUDE, page)
        self.assertIn(mask_api_key(K_CLAUDE), page)
        self.pick(None, anthropic=mask_api_key(K_CLAUDE))  # sent back masked: kept
        self.assertEqual(ai_engines.get_config()["anthropic"]["key"], K_CLAUDE)
        self.pick(None, anthropic="")  # emptied: removed, and the engine goes back to Gemini
        self.assertEqual(ai_engines.get_config()["engine"], "gemini")
        self.assertEqual(resolve_gemini_api_key(), K_GEMINI)

    def test_accounts_off_one_shared_setting(self):
        self.pick("openai", openai=K_OPENAI)
        stored = load_settings()
        self.assertEqual((stored["ai_engine"], stored["openai_api_key"]), ("openai", K_OPENAI))
        self.assertEqual(resolve_gemini_api_key(), "@engine:openai")

    def test_settings_not_readable_never_charge(self):
        with mock.patch.object(ai_engines, "get_config", side_effect=OSError("disk")):
            self.assertIsNone(ai_engines.chosen_paid_engine())


class TestPerUser(Base):

    def test_each_user_has_own_engine_and_keys(self):
        self.accounts_on()
        anna, ben, carl = self.users("anna", "ben", "carl")
        with acting_for_keys(anna):
            self.pick("anthropic", anthropic=K_CLAUDE)
        with acting_for_keys(ben):
            self.pick("openai", openai=K_OPENAI)
            self.assertEqual(resolve_gemini_api_key(), "@engine:openai")
            self.assertNotIn(mask_api_key(K_CLAUDE), json.dumps(ai_engines.public_config()))
            self.pick(None, anthropic=mask_api_key(K_CLAUDE))  # Anna's masked key: never becomes Ben's
            self.assertEqual(ai_engines.get_config()["anthropic"]["key"], "")
        with acting_for_keys(carl):
            self.assertEqual((ai_engines.get_config()["engine"], resolve_gemini_api_key()), ("gemini", ""))
        with acting_for_keys(anna):
            self.assertEqual(resolve_gemini_api_key(), "@engine:anthropic")
        with acting_for_keys(""):  # nobody signed in: nothing but the free engines
            self.assertEqual(ai_engines.get_config()["engine"], "gemini")
            with self.assertRaises(ValueError):
                self.pick("anthropic", anthropic=K_CLAUDE)
        self.assertNotIn("anthropic_api_key", load_settings(), "nothing in the shared settings")

    def test_engine_and_keys_go_with_the_account(self):
        self.accounts_on()
        boss, anna = self.users("boss", role="admin")[0], self.users("anna")[0]
        with acting_for_keys(anna):
            self.pick("anthropic", anthropic=K_CLAUDE)
        auth.delete_user({"id": boss, "username": "boss", "role": "admin"}, anna)
        with auth._db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM user_ai_engines").fetchone()[0], 0)

    def test_the_queue_does_not_wait_for_gemini_with_a_paid_engine(self):
        self.accounts_on()
        anna, = self.users("anna")
        with acting_for_keys(anna):
            GeminiKeyPool.set_keys([K_GEMINI])
            GeminiKeyPool.mark_key_exhausted(K_GEMINI, 3600)  # her Gemini day is used up
        self.assertTrue(qm._owner_out_of_quota(anna, "gemini"))
        self.assertTrue(qm._owner_out_of_quota(anna, "anthropic"), "queued for Claude, but Claude is not picked")
        with acting_for_keys(anna):
            self.pick("anthropic", anthropic=K_CLAUDE)
        self.assertFalse(qm._owner_out_of_quota(anna, "anthropic"), "a paid engine has no daily allowance to wait for")
        self.assertTrue(qm._owner_has_quota(anna, "anthropic"))
        self.assertTrue(qm._owner_out_of_quota(anna, "gemini"), "queued for Gemini: waits for Gemini, never charged")
        self.assertFalse(qm._owner_has_quota(anna, "gemini"))
        self.assertTrue(qm._owner_out_of_quota(anna, "openai"), "queued for OpenAI, Claude picked since: Gemini")

    def test_a_queued_document_keeps_the_engine_it_was_queued_for(self):
        """Picking a paid engine never charges for what was queued before it; switching back stops the charges."""
        from backend import main
        self.accounts_on()
        anna, = self.users("anna")
        seen = []

        async def fake_translation(job_id, *args, **kwargs):
            seen.append((ai_engines.chosen_paid_engine(), resolve_gemini_api_key()))
            job_manager.update_job(job_id, status="done")

        def queue(name):
            with acting_for_keys(anna):
                job = job_manager.create_job(name, name, "docx", owner=anna)  # never read: the translation is faked
                self.jobs.append(job.job_id)
                item = qm.add_to_queue(job.job_id, "english", "greek")
            qm._queue_items.remove(item)  # run here, not by the queue processor
            return item

        def start(item):
            seen.clear()
            with mock.patch.object(main, "_run_translation", fake_translation):
                run(main._execute_queue_item(item))
            return seen[0]

        with acting_for_keys(anna):
            GeminiKeyPool.set_keys([K_GEMINI])
        before = queue("queued_for_gemini.docx")
        with acting_for_keys(anna):
            self.pick("anthropic", anthropic=K_CLAUDE)
        after = queue("queued_for_claude.docx")
        self.assertEqual((before.engine, after.engine), ("gemini", "anthropic"))
        self.assertEqual(start(before), (None, K_GEMINI), "queued for Gemini, Claude picked since: Gemini, free")
        self.assertEqual(start(after), ("anthropic", "@engine:anthropic"), "queued for Claude, still picked")
        with acting_for_keys(anna):
            self.pick("gemini")
        self.assertEqual(start(after), (None, K_GEMINI), "back to Gemini: what is still queued stops charging")
        self.assertFalse(ai_engines._GEMINI_ONLY.get(), "nothing leaks out of the queued document's task")


# ===========================================================================
# The requests
# ===========================================================================

class TestClaude(Base):

    def setUp(self):
        super().setUp()
        self.pick("anthropic", anthropic=K_CLAUDE)

    def test_the_request(self):
        answer = run(ai_engines.generate("anthropic", SYSTEM, TEXT, effort="medium"))
        self.assertEqual(answer.text, GREEK)
        kind, p = FakeClaude.calls[-1]
        self.assertEqual(FakeClaude.keys[-1], K_CLAUDE)
        self.assertEqual((kind, p["model"], p["max_tokens"]), ("beta", "claude-opus-5-5", 32000))
        self.assertEqual(p["system"], [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}])
        self.assertEqual(p["output_config"], {"effort": "medium"})
        self.assertEqual((p["betas"], p["fallbacks"]), ([FALLBACK_BETA], "default"))
        for absent in ("temperature", "top_p", "top_k", "thinking"):
            self.assertNotIn(absent, p)
        ai_engines.set_config(None, None, {"anthropic": "claude-haiku-5-5"})
        run(ai_engines.generate("anthropic", SYSTEM, TEXT, effort="low"))
        kind, p = FakeClaude.calls[-1]
        self.assertEqual((kind, p["model"], p["output_config"]), ("messages", "claude-haiku-5-5", {"effort": "low"}))
        self.assertNotIn("fallbacks", p, "Haiku 5.5 has no server-side fallback")

    def test_an_image(self):
        run(ai_engines.generate("anthropic", SYSTEM, "Read the page.", image=("image/png", b"\x89PNG data")))
        block = FakeClaude.calls[-1][1]["messages"][0]["content"][0]
        self.assertEqual((block["type"], block["source"]["type"], block["source"]["media_type"]),
                         ("image", "base64", "image/png"))

    def test_the_cost(self):
        FakeClaude.answer = staticmethod(lambda p: claude_msg(inp=1000, out=500, write=2000, read=3000))
        with ai_polisher.track_gemini_usage() as usage:
            run(ai_engines.generate("anthropic", SYSTEM, TEXT))
        expected = (1000 * 4.00 + 2000 * 5.00 + 3000 * 0.20 + 500 * 20.00) / 1_000_000
        paid = usage["paid"]["anthropic"]
        self.assertAlmostEqual(paid["cost_usd"], expected, places=6)
        self.assertEqual((paid["requests"], paid["input_tokens"], paid["output_tokens"]), (1, 6000, 500))
        self.assertEqual(paid["model_label"], "Claude Opus 5.5")
        self.assertEqual(usage["requests"], 0, "no Gemini request counted")
        self.assertAlmostEqual(ai_engines.paid_usage_today()["anthropic"]["cost_usd"], expected, places=6)

    def test_a_declined_or_cut_off_answer_is_billed_too(self):
        FakeClaude.answer = staticmethod(lambda p: claude_msg(stop="refusal"))
        with ai_polisher.track_gemini_usage() as usage:
            with self.assertRaises(ai_engines.PaidAnswerBlocked):
                run(ai_engines.generate("anthropic", SYSTEM, TEXT))
            FakeClaude.answer = staticmethod(lambda p: claude_msg(stop="max_tokens"))
            with self.assertRaises(ai_engines.PaidAnswerTruncated):
                run(ai_engines.generate("anthropic", SYSTEM, TEXT))
        self.assertEqual(usage["paid"]["anthropic"]["requests"], 2)
        self.assertGreater(usage["paid"]["anthropic"]["cost_usd"], 0)

    def test_errors_stop_with_a_message(self):
        cases = [
            (claude_error(anthropic.AuthenticationError, 401, "authentication_error", f"invalid x-api-key {K_CLAUDE}"),
             "απέρριψε το κλειδί Claude"),
            (claude_error(anthropic.APIStatusError, 402, "billing_error", "billing problem"), "δεν έχει υπόλοιπο"),
            (claude_error(anthropic.BadRequestError, 400, "invalid_request_error",
                          "Your credit balance is too low to access the Anthropic API."), "δεν έχει υπόλοιπο"),
            (claude_error(anthropic.RateLimitError, 429, "rate_limit_error", "monthly spend limit reached"),
             "όριο αιτημάτων ή δαπάνης"),
            (claude_error(anthropic.NotFoundError, 404, "not_found_error", "model: claude-opus-5-5"),
             "δεν είναι διαθέσιμο"),
            (claude_error(anthropic.PermissionDeniedError, 403, "permission_error", "not allowed"), "δεν επιτρέπει"),
        ]
        for exc, words in cases:
            FakeClaude.answer = staticmethod(raises(exc))
            with self.assertRaises(ai_engines.PaidEngineError, msg=words) as stop:
                run(ai_engines.generate("anthropic", SYSTEM, TEXT))
            text = str(stop.exception)
            self.assertIn(words, text)
            self.assertNotIn(K_CLAUDE, text, "the key never in a message")
            self.assertFalse(job_manager.is_quota_error(text), f"never a Gemini quota stop: {text}")
            self.assertIsNone(rejected_key_message(stop.exception), "never rewritten as a Gemini message")
            self.assertIsInstance(stop.exception, PermissionError, "every pipeline stops on it")
        for exc in (claude_error(anthropic.InternalServerError, 529, "overloaded_error", "Overloaded"),
                    anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com"))):
            FakeClaude.answer = staticmethod(raises(exc))
            with self.assertRaises(RuntimeError) as passing:
                run(ai_engines.generate("anthropic", SYSTEM, TEXT))
            self.assertNotIsInstance(passing.exception, ai_engines.PaidEngineError, "a passing failure")

    def test_a_missing_package_says_how_to_install_it(self):
        import backend
        loaded = backend.anthropic_engine
        try:
            with mock.patch.dict(sys.modules, {"anthropic": None}):  # a server where the SDK is not installed
                sys.modules.pop("backend.anthropic_engine", None)
                delattr(backend, "anthropic_engine")
                with self.assertRaises(ai_engines.PaidEngineError) as stop:
                    run(ai_engines.generate("anthropic", SYSTEM, TEXT))
        finally:
            sys.modules["backend.anthropic_engine"] = backend.anthropic_engine = loaded
        self.assertIn("pip install -r requirements.txt", str(stop.exception))
        self.assertIn("«anthropic»", str(stop.exception))


class TestOpenAI(Base):

    def setUp(self):
        super().setUp()
        self.pick("openai", openai=K_OPENAI)

    def test_the_request(self):
        answer = run(ai_engines.generate("openai", SYSTEM, TEXT, effort="medium"))
        self.assertEqual(answer.text, GREEK)
        p = FakeOpenAI.calls[-1]
        self.assertEqual(FakeOpenAI.keys[-1], K_OPENAI)
        self.assertEqual((p["model"], p["instructions"], p["store"], p["max_output_tokens"]),
                         ("gpt-6.2-astra", SYSTEM, False, 32000))
        self.assertEqual(p["input"], [{"role": "user", "content": [{"type": "input_text", "text": TEXT}]}])
        self.assertNotIn("reasoning", p, "the model's own effort for ordinary work")
        self.assertNotIn("temperature", p)
        run(ai_engines.generate("openai", SYSTEM, TEXT, effort="high", image=("image/jpeg", b"jpg")))
        p = FakeOpenAI.calls[-1]
        self.assertEqual(p["reasoning"], {"effort": "high"})
        self.assertTrue(p["input"][0]["content"][1]["image_url"].startswith("data:image/jpeg;base64,"))

    def test_the_cost_counts_cached_input_apart(self):
        FakeOpenAI.answer = staticmethod(lambda p: openai_resp(inp=1000, cached=400, out=500))
        with ai_polisher.track_gemini_usage() as usage:
            run(ai_engines.generate("openai", SYSTEM, TEXT))
        expected = (600 * 8.00 + 400 * 0.40 + 500 * 40.00) / 1_000_000
        self.assertAlmostEqual(usage["paid"]["openai"]["cost_usd"], expected, places=6)

    def test_cut_off_and_declined(self):
        FakeOpenAI.answer = staticmethod(lambda p: openai_resp(status="incomplete", reason="max_output_tokens"))
        with self.assertRaises(ai_engines.PaidAnswerTruncated):
            run(ai_engines.generate("openai", SYSTEM, TEXT))
        FakeOpenAI.answer = staticmethod(lambda p: openai_resp(text=""))
        with self.assertRaises(ai_engines.PaidAnswerBlocked):
            run(ai_engines.generate("openai", SYSTEM, TEXT))

    def test_errors_stop_with_a_message(self):
        cases = [
            (openai_error(openai.RateLimitError, 429, "You exceeded your current quota", "insufficient_quota"),
             "δεν έχει υπόλοιπο"),
            (openai_error(openai.RateLimitError, 429, "Rate limit reached for requests"), "όριο αιτημάτων ή δαπάνης"),
            (openai_error(openai.AuthenticationError, 401, f"Incorrect API key provided: {K_OPENAI}"),
             "απέρριψε το κλειδί OpenAI"),
        ]
        for exc, words in cases:
            FakeOpenAI.answer = staticmethod(lambda p, exc=exc: exc)
            with self.assertRaises(ai_engines.PaidEngineError) as stop:
                run(ai_engines.generate("openai", SYSTEM, TEXT))
            text = str(stop.exception)
            self.assertIn(words, text)
            self.assertNotIn(K_OPENAI, text)
            self.assertNotIn("quota", text.lower(), "OpenAI's word never reaches the quota checks")
            self.assertFalse(job_manager.is_quota_error(text))


# ===========================================================================
# The app with a paid engine
# ===========================================================================

class TestPipelines(Base):

    def test_the_gateway_hands_a_marker_to_the_engine_with_its_own_cache(self):
        self.pick("anthropic", anthropic=K_CLAUDE)
        marker = resolve_gemini_api_key()
        with ai_polisher.track_gemini_usage() as usage:
            first = run(ai_polisher._call_gemini_api(TEXT, marker, SYSTEM, cache_gate=lambda o: True))
            again = run(ai_polisher._call_gemini_api(TEXT, marker, SYSTEM, cache_gate=lambda o: True))
        self.assertEqual((first, again), (GREEK, GREEK))
        self.assertEqual(len(FakeClaude.calls), 1, "the same request again: from the cache, not charged")
        self.assertEqual((usage["paid"]["anthropic"]["requests"], usage["paid"]["anthropic"]["cached"]), (1, 1))
        user_text = FakeClaude.calls[0][1]["messages"][0]["content"][0]["text"]
        self.assertTrue(user_text.startswith("--- INPUT TEXT ---\n"), user_text[:40])
        run(ai_polisher._call_gemini_api("Another text to translate.", marker, SYSTEM, prefer_models=["x"],
                                         bypass_cache=True))
        self.assertEqual(FakeClaude.calls[-1][1]["output_config"], {"effort": "low"}, "light work: low effort")
        token = ai_polisher._FULL_MODELS_ONLY.set(True)
        try:
            run(ai_polisher._call_gemini_api("Revise it.", marker, SYSTEM, bypass_cache=True))
        finally:
            ai_polisher._FULL_MODELS_ONLY.reset(token)
        self.assertEqual(FakeClaude.calls[-1][1]["output_config"], {"effort": "high"}, "best quality: high effort")

    def test_answers_are_errors_the_pipelines_know(self):
        self.pick("openai", openai=K_OPENAI)
        FakeOpenAI.answer = staticmethod(lambda p: openai_resp(status="incomplete", reason="max_output_tokens"))
        with self.assertRaises(ai_polisher._TruncatedOutputError):
            run(ai_polisher._call_gemini_api(TEXT, "@engine:openai", SYSTEM, bypass_cache=True))
        FakeOpenAI.answer = staticmethod(lambda p: openai_resp(text=""))
        with self.assertRaises(ai_polisher._ContentBlockedError):
            run(ai_polisher._call_gemini_api(TEXT, "@engine:openai", SYSTEM, bypass_cache=True))

    def test_comics_and_the_free_engines_stand_in_stay_on_gemini(self):
        GeminiKeyPool.set_keys([K_GEMINI])
        self.pick("anthropic", anthropic=K_CLAUDE)
        from backend import translator
        with mock.patch.object(ai_polisher, "is_gemini_quota_exhausted", return_value=False):
            self.assertEqual(translator._failover_key(), K_GEMINI)
        src = (ROOT / "backend" / "comic_translator.py").read_text(encoding="utf-8")
        self.assertIn("resolve_gemini_api_key(api_key, gemini_only=True)", src)

    def test_book_insights_stop_says_what_happened(self):
        err = bi._classify_ai_error(ai_engines.PaidEngineError("💳 Ο λογαριασμός σας στην Anthropic δεν έχει υπόλοιπο."))
        self.assertEqual(err.code, "paid_engine")
        self.assertEqual(err.to_dict()["message"], "💳 Ο λογαριασμός σας στην Anthropic δεν έχει υπόλοιπο.")

    def test_a_paid_stop_is_not_a_quota_stop(self):
        from backend import main
        stop = ai_engines.PaidEngineError("⏳ Ο λογαριασμός σας στην OpenAI έφτασε ένα όριο")
        with mock.patch.object(ai_polisher, "is_gemini_quota_exhausted", return_value=True):
            self.assertFalse(main._is_quota_failure(stop, True))


class TestHttp(Base):

    @classmethod
    def setUpClass(cls):
        _start()

    def upload(self, paragraphs, name="book.docx", cookie=None):
        import docx
        d = docx.Document()
        for p in paragraphs:
            d.add_paragraph(p)
        buf = io.BytesIO()
        d.save(buf)
        b = "----paid" + uuid.uuid4().hex
        body = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
                "Content-Type: application/octet-stream\r\n\r\n").encode() + buf.getvalue() + f"\r\n--{b}--\r\n".encode()
        st, _, js = req("POST", "/api/upload", cookie=cookie, raw=body, content_type=f"multipart/form-data; boundary={b}")
        self.assertEqual(st, 200, js)
        self.jobs.append(js["job_id"])
        return js["job_id"]

    def wait(self, job_id, cookie=None):
        for _ in range(300):
            st, _, js = req("GET", f"/api/status/{job_id}", cookie=cookie)
            if js.get("status") in ("done", "error", "waiting_quota"):
                return js
            time.sleep(0.2)
        return js

    @staticmethod
    def claude_translates(params):
        import re
        text = params["messages"][0]["content"][-1]["text"]
        marks = re.findall(r"⟦(\d+)⟧", text)
        if marks:
            return claude_msg("\n\n".join(f"⟦{n}⟧ {GREEK}" for n in marks))
        return claude_msg(GREEK)

    def test_a_translation_with_claude(self):
        self.pick("anthropic", anthropic=K_CLAUDE)
        FakeClaude.answer = staticmethod(self.claude_translates)
        job = self.upload(["The lighthouse keeper climbed the narrow stairs every evening.",
                           "From the top he could see the fishing boats returning to the harbour."])
        st, _, js = req("POST", "/api/translate", body={"job_id": job, "source_lang": "english",
                                                       "target_lang": "greek", "output_format": "docx",
                                                       "ai_polish": True})
        self.assertEqual(st, 200, js)
        res = self.wait(job)
        self.assertEqual(res["status"], "done", res.get("error"))
        paid = (res.get("gemini_usage") or {}).get("paid", {}).get("anthropic", {})
        self.assertGreaterEqual(paid.get("requests", 0), 1)
        self.assertGreater(paid.get("cost_usd", 0), 0)
        self.assertEqual((res["gemini_usage"]["requests"]), 0, "no Gemini request")
        self.assertTrue(all(k == K_CLAUDE for k in FakeClaude.keys))

    def test_a_rejected_key_stops_the_translation_with_its_message(self):
        self.pick("anthropic", anthropic=K_CLAUDE)
        FakeClaude.answer = staticmethod(raises(claude_error(anthropic.AuthenticationError, 401,
                                                             "authentication_error", "invalid x-api-key")))
        job = self.upload(["The keeper wrote in his logbook every night about the sea."])
        req("POST", "/api/translate", body={"job_id": job, "source_lang": "english", "target_lang": "greek",
                                            "output_format": "docx", "ai_polish": True})
        res = self.wait(job)
        self.assertEqual(res["status"], "error")
        self.assertTrue(res["error"].startswith("❌ Η Anthropic απέρριψε το κλειδί Claude"), res["error"])
        self.assertNotIn("Google", res["error"])

    def test_the_estimate_gives_the_cost(self):
        job = self.upload(["The lighthouse keeper climbed the narrow stairs every evening. " * 40] * 6, name="e.docx")
        st, _, gem = req("GET", f"/api/translate/estimate/{job}?ai_polish=true&output_format=pdf")
        self.assertIsNone(gem.get("paid"), "Gemini: no cost")
        self.pick("anthropic", anthropic=K_CLAUDE)
        st, _, e = req("GET", f"/api/translate/estimate/{job}?ai_polish=true&output_format=pdf")
        self.assertEqual((st, e["engine"]), (200, "anthropic"))
        self.assertGreater(e["paid"]["high_usd"], e["paid"]["low_usd"])
        self.assertGreater(e["paid"]["low_usd"], 0)
        self.assertEqual(e["paid"]["model_label"], "Claude Opus 5.5")
        st, _, c = req("GET", f"/api/translate/estimate/{job}?ai_polish=true&layout_mode=comic")
        self.assertIsNone(c.get("paid"), "comics use Gemini")

    def test_settings_check_key_and_spend_per_user(self):
        self.accounts_on()
        boss, anna = self.users("boss", role="admin")[0], self.users("anna")[0]
        st, admin, _, _ = login("boss")
        st, user, _, _ = login("anna")
        st, _, js = req("POST", "/api/settings", cookie=user, body={"ai_engine": "anthropic",
                                                                     "anthropic_api_key": K_CLAUDE})
        self.assertEqual(st, 200, js)
        st, _, js = req("GET", "/api/settings", cookie=user)
        self.assertEqual((js["ai_engine"], js["has_ai_key"], js["has_gemini_key"], js["default_engine"]),
                         ("anthropic", True, False, "anthropic"))
        self.assertEqual(js["paid_engines"]["anthropic"]["key"], mask_api_key(K_CLAUDE))
        self.assertNotIn(K_CLAUDE, json.dumps(js))
        st, _, js = req("GET", "/api/settings", cookie=admin)
        self.assertEqual(js["ai_engine"], "gemini", "Anna's engine is hers")
        self.assertNotIn(mask_api_key(K_CLAUDE), json.dumps(js))
        st, _, js = req("POST", "/api/settings", cookie=user, body={"openai_api_key": "not a key"})
        self.assertEqual(st, 400)
        self.assertIn("«sk-»", js["detail"])
        st, _, js = req("POST", "/api/ai/check-key", cookie=user, body={"engine": "anthropic"})
        self.assertTrue(js["ok"], js)
        self.assertEqual(js["models"], ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"])
        st, _, js = req("POST", "/api/ai/check-key", cookie=user,
                        body={"engine": "anthropic", "key": "sk-ant-Bad" + "x" * 30})
        self.assertFalse(js["ok"])
        self.assertIn("απέρριψε το κλειδί Claude", js["message"])
        self.assertEqual(len(FakeClaude.calls), 0, "checking a key sends no charged request")

        with acting_for_keys(anna):
            run(ai_engines.generate("anthropic", SYSTEM, TEXT))
        st, _, js = req("GET", "/api/gemini/status", cookie=user)
        self.assertEqual((js["ai_engine"], js["ai_engine_label"]), ("anthropic", "Claude Opus 5.5"))
        self.assertEqual(js["paid_usage_today"]["anthropic"]["requests"], 1)
        st, _, js = req("GET", "/api/auth/me", cookie=user)
        self.assertEqual(js["paid_usage_today"]["anthropic"]["requests"], 1)
        st, _, js = req("GET", "/api/gemini/status", cookie=admin)
        self.assertEqual(js["paid_usage_today"], {}, "the administrator's own spend")
        st, _, js = req("GET", "/api/auth/users", cookie=admin)
        row = next(u for u in js["users"] if u["username"] == "anna")
        self.assertEqual(row["paid_usage_today"]["anthropic"]["requests"], 1)
        self.assertNotIn(mask_api_key(K_CLAUDE), json.dumps(js), "spend, never keys")


class TestHttpMonthlyLimit(TestHttp):
    """The limit through the 🔑 window's endpoint, in the estimate and in a translation it stops."""

    def test_the_limit_in_settings_estimate_and_translation(self):
        self.pick("anthropic", anthropic=K_CLAUDE)
        st, _, js = req("POST", "/api/settings", body={"paid_monthly_limit_usd": 25})
        self.assertEqual((st, js["paid_spending"]["limit_usd"]), (200, 25), js)
        self.assertEqual(req("GET", "/api/settings")[2]["paid_spending"]["limit_usd"], 25)
        st, _, js = req("POST", "/api/settings", body={"paid_monthly_limit_usd": -5})
        self.assertEqual(st, 400)
        self.assertIn("μηνιαίο όριο", js["detail"])
        job = self.upload(["The lighthouse keeper climbed the narrow stairs every evening. " * 40] * 6, name="l.docx")
        st, _, e = req("GET", f"/api/translate/estimate/{job}?ai_polish=true&output_format=pdf")
        self.assertEqual(e["paid"]["month_left_usd"], 25)
        ai_engines.add_month_spend(30)  # the month is past its limit
        st, _, e = req("GET", f"/api/translate/estimate/{job}?ai_polish=true&output_format=pdf")
        self.assertEqual(e["paid"]["month_left_usd"], 0)
        FakeClaude.answer = staticmethod(self.claude_translates)
        req("POST", "/api/translate", body={"job_id": job, "source_lang": "english", "target_lang": "greek",
                                            "output_format": "docx", "ai_polish": True})
        res = self.wait(job)
        self.assertEqual(res["status"], "error")
        self.assertTrue(res["error"].startswith("Έφτασε το μηνιαίο όριο δαπάνης για Claude και OpenAI"), res["error"])
        self.assertEqual(FakeClaude.calls, [], "not one paid request")
        st, _, js = req("POST", "/api/settings", body={"paid_monthly_limit_usd": 0})
        self.assertEqual(js["paid_spending"]["limit_usd"], 0)
        st, _, e = req("GET", f"/api/translate/estimate/{job}?ai_polish=true&output_format=pdf")
        self.assertNotIn("month_left_usd", e["paid"], "no limit, nothing left to say")

    # the class's own tests are TestHttp's: not run twice
    test_a_translation_with_claude = test_a_rejected_key_stops_the_translation_with_its_message = None
    test_the_estimate_gives_the_cost = test_settings_check_key_and_spend_per_user = None


# ===========================================================================
# The monthly spending limit (the user's request: "AI spending doesn't bankrupt me")
# ===========================================================================

class TestMonthlyLimit(Base):

    def setUp(self):
        super().setUp()
        self.pick("anthropic", anthropic=K_CLAUDE)
        FakeClaude.answer = staticmethod(lambda p: claude_msg(inp=1000, out=500))  # $0.014 a request

    def test_the_month_adds_up_and_the_limit_stops_paid_requests(self):
        run(ai_engines.generate("anthropic", SYSTEM, TEXT))
        run(ai_engines.generate("anthropic", SYSTEM, TEXT))
        spent = ai_engines.spending()
        self.assertAlmostEqual(spent["spent_usd"], 0.028, places=6)
        self.assertEqual((spent["limit_usd"], spent["month"]), (0, time.strftime("%Y-%m")), "no limit until set")
        self.assertEqual(ai_engines.set_monthly_limit(0.02)["limit_usd"], 0.02)
        sent = len(FakeClaude.calls)
        with self.assertRaises(ai_engines.PaidEngineError) as cm:
            run(ai_engines.generate("anthropic", SYSTEM, TEXT))
        self.assertEqual(len(FakeClaude.calls), sent, "nothing sent, nothing charged")
        self.assertEqual(str(cm.exception), "Έφτασε το μηνιαίο όριο δαπάνης για Claude και OpenAI: $0.03 από $0.02 "
                                             "αυτόν τον μήνα. Αυξήστε το όριο στο 🔑 ή διαλέξτε το Gemini (δωρεάν).")
        self.assertNotIsInstance(cm.exception, ai_polisher.DailyQuotaExhaustedError,
                                 "never taken for a Gemini quota stop (each retry would cost)")
        ai_engines.set_monthly_limit(10)
        run(ai_engines.generate("anthropic", SYSTEM, TEXT))
        ai_engines.set_monthly_limit(0)
        self.assertEqual(ai_engines.spending()["limit_usd"], 0, "0 removes the limit")
        self.assertIsNone(ai_engines.month_limit_reached())

    def test_the_limit_is_an_amount(self):
        for bad in (-1, "abc", float("nan"), 1e9, None):
            with self.assertRaises(ValueError, msg=repr(bad)):
                ai_engines.set_monthly_limit(bad)
        self.assertEqual(ai_engines.set_monthly_limit("12.5")["limit_usd"], 12.5)

    def test_past_months_do_not_count_and_old_ones_go(self):
        path = ai_engines._spend_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        old = {f"{2000 + i // 12}-{i % 12 + 1:02d}": 1.0 for i in range(30)}
        path.write_text(json.dumps({"": {"limit_usd": 1, "months": old}}), encoding="utf-8")
        self.assertEqual(ai_engines.spending()["spent_usd"], 0, "only this month counts")
        self.assertIsNone(ai_engines.month_limit_reached())
        ai_engines.add_month_spend(0.5)
        months = json.loads(path.read_text(encoding="utf-8"))[""]["months"]
        self.assertEqual(len(months), ai_engines.MONTHS_KEPT)
        self.assertEqual(months[time.strftime("%Y-%m")], 0.5)
        path.write_text("{ not json", encoding="utf-8")
        self.assertEqual(ai_engines.spending()["spent_usd"], 0, "an unreadable file: kept aside, started afresh")
        corrupt = path.with_name(path.name + ".corrupt")
        self.assertEqual(corrupt.read_text(encoding="utf-8"), "{ not json")
        corrupt.unlink()

    def test_each_user_their_own_month_and_limit(self):
        self.accounts_on()
        boss = self.users("boss", role="admin")[0]
        anna, ben = self.users("anna", "ben")
        for uid in (anna, ben):
            with acting_for_keys(uid):
                self.pick("anthropic", anthropic=K_CLAUDE)
        with acting_for_keys(anna):
            run(ai_engines.generate("anthropic", SYSTEM, TEXT))
            ai_engines.set_monthly_limit(0.01)
            with self.assertRaises(ai_engines.PaidEngineError):
                run(ai_engines.generate("anthropic", SYSTEM, TEXT))
        with acting_for_keys(ben):
            self.assertEqual(ai_engines.spending()["spent_usd"], 0)
            run(ai_engines.generate("anthropic", SYSTEM, TEXT))  # Anna's limit is hers
        with acting_for_keys(""):
            with self.assertRaises(ValueError):
                ai_engines.set_monthly_limit(5)
        auth.delete_user({"id": boss, "username": "boss", "role": "admin"}, anna)
        self.assertNotIn(anna, json.loads(ai_engines._spend_path().read_text(encoding="utf-8")),
                         "a deleted user's months and limit go too")


# ===========================================================================
# The real cost: measured from every request, used by every estimate
# ===========================================================================

GREEK_PAGE = ("Ο φύλακας του φάρου ανέβαινε τις στενές σκάλες κάθε βράδυ πριν δύσει ο ήλιος, και από την κορυφή "
              "έβλεπε τις βάρκες να γυρίζουν μία μία στο λιμάνι. ") * 6


class TestRealCost(Base):

    def test_long_prompts_pay_their_own_prices(self):
        long = ai_engines.Answer(text="x", model="claude-haiku-5-5", input_tokens=150_000, output_tokens=1_000)
        self.assertAlmostEqual(ai_engines.cost_usd("anthropic", "claude-haiku-5-5", long),
                               (150_000 * 0.50 + 1_000 * 2.50) / 1_000_000, places=8, msg="Haiku above 100K tokens")
        short = ai_engines.Answer(text="x", model="claude-haiku-5-5", input_tokens=90_000, output_tokens=1_000)
        self.assertAlmostEqual(ai_engines.cost_usd("anthropic", "claude-haiku-5-5", short),
                               (90_000 * 0.10 + 1_000 * 0.50) / 1_000_000, places=8)
        big = ai_engines.Answer(text="x", model="gpt-6.2-astra", input_tokens=280_000, cached_tokens=20_000,
                                output_tokens=2_000)
        self.assertAlmostEqual(ai_engines.cost_usd("openai", "gpt-6.2-astra", big),
                               (280_000 * 16.00 + 20_000 * 0.80 + 2_000 * 60.00) / 1_000_000, places=8,
                               msg="OpenAI above 272K tokens")
        opus = ai_engines.Answer(text="x", model="claude-opus-5-5", input_tokens=500_000, output_tokens=1_000)
        self.assertAlmostEqual(ai_engines.cost_usd("anthropic", "claude-opus-5-5", opus),
                               (500_000 * 4.00 + 1_000 * 20.00) / 1_000_000, places=8, msg="Opus 5.5: one price")

    def test_a_measured_request_makes_the_estimate(self):
        self.pick("anthropic", anthropic=K_CLAUDE)
        rough = ai_engines.estimate_cost("anthropic", "claude-opus-5-5", 1, 12_000)
        self.assertEqual(rough["basis"]["kind"], "rough")
        system, text = "S" * 1_000, "The keeper climbed the stairs. " * 100  # 3,100 characters of English
        FakeClaude.answer = staticmethod(lambda p: claude_msg(text=GREEK_PAGE, inp=1_025, out=len(GREEK_PAGE)))
        run(ai_engines.generate("anthropic", system, text))
        e = ai_engines.estimate_cost("anthropic", "claude-opus-5-5", 1, 12_000)
        self.assertEqual(e["basis"], {"kind": "measured", "requests": 1})
        cpt = (1_000 + len(text)) / 1_025                     # characters per input token, measured
        tok_in = (12_000 + 1_000) / cpt
        tok_out = 13_200 * 1.0                                # one token per answer character, measured
        total = tok_in * 4.00 / 1e6 + tok_out * 20.00 / 1e6
        self.assertAlmostEqual(e["low_usd"], round(total * 0.85, 2), places=2)
        self.assertAlmostEqual(e["high_usd"], round(total * 1.2, 2), places=2)
        # kept on disk: a restart still has it
        ai_engines._MEASURE.clear()
        ai_engines._measure_loaded = False
        self.assertEqual(ai_engines.measurement("anthropic", "claude-opus-5-5")["requests"], 1)
        saved = ai_engines._measure_path().read_text(encoding="utf-8")
        self.assertNotIn("keeper", saved, "totals only, never the text")
        self.assertNotIn(K_CLAUDE, saved)

    def test_the_cache_lowers_the_measured_input_price(self):
        self.pick("anthropic", anthropic=K_CLAUDE)
        FakeClaude.answer = staticmethod(lambda p: claude_msg(text=GREEK_PAGE, inp=100, read=900, out=700))
        run(ai_engines.generate("anthropic", "S" * 900, "The keeper climbed the stairs. " * 20))
        m = ai_engines.measurement("anthropic", "claude-opus-5-5")
        self.assertAlmostEqual(m["in_price"], (100 * 4.00 + 900 * 0.20) / 1e6 / 1_000, places=12)

    def test_a_dated_model_name_is_priced_and_measured_as_its_model(self):
        self.pick("openai", openai=K_OPENAI)
        ai_engines.set_config(None, None, {"openai": "gpt-6-luna"})
        FakeOpenAI.answer = staticmethod(lambda p: openai_resp(text=GREEK_PAGE, model="gpt-6-luna-2026-09-01",
                                                               inp=1_000, out=800))
        with ai_polisher.track_gemini_usage() as usage:
            run(ai_engines.generate("openai", SYSTEM, "The keeper climbed the stairs. " * 20))
        self.assertAlmostEqual(usage["paid"]["openai"]["cost_usd"], (1_000 * 0.10 + 800 * 0.50) / 1e6, places=8)
        self.assertIsNotNone(ai_engines.measurement("openai", "gpt-6-luna"))

    def test_a_refusal_fallback_model_is_priced_at_its_own_price(self):
        """Opus 5.5 / Sonnet 5.5 may be answered by a fallback model: billed, counted and measured at that model's
        price, though it is never offered."""
        self.pick("anthropic", anthropic=K_CLAUDE)
        FakeClaude.answer = staticmethod(lambda p: claude_msg(text=GREEK_PAGE, model="claude-opus-4-8",
                                                              inp=1_000, out=500))
        answer = run(ai_engines.generate("anthropic", SYSTEM, TEXT))
        self.assertAlmostEqual(answer.extra["cost_usd"], (1_000 * 5.00 + 500 * 25.00) / 1e6, places=8,
                               msg="not at Opus 5.5's $4 / $20")
        self.assertAlmostEqual(ai_engines.paid_usage_today()["anthropic"]["cost_usd"], answer.extra["cost_usd"],
                               places=8)
        self.assertIsNotNone(ai_engines.measurement("anthropic", "claude-opus-4-8"), "measured as the model that answered")
        self.assertIsNone(ai_engines.measurement("anthropic", "claude-opus-5-5"))
        self.assertIsNone(ai_engines.model_info("anthropic", "claude-opus-4-8"), "never offered")
        with self.assertRaises(ValueError):
            ai_engines.set_config(None, None, {"anthropic": "claude-opus-4-8"})
        self.assertEqual(ai_engines.known_model("anthropic", "claude-sonnet-5"), "claude-sonnet-5",
                         "not taken for Sonnet 5.5")

    def test_the_limiter_belongs_to_its_event_loop(self):
        """Four requests at a time per engine, per event loop: a later loop never gets a dead loop's limiter."""
        async def limiters():
            return ai_engines._semaphore("anthropic"), ai_engines._semaphore("anthropic"), ai_engines._semaphore("openai")

        import gc
        gc.collect()
        alive = len(ai_engines._SEMAPHORES)  # a running loop's, such as the test server's
        first, again, other = run(limiters())
        self.assertIs(first, again)
        self.assertIsNot(first, other, "each engine its own")
        self.assertIsNot(run(limiters())[0], first, "a new loop, a new limiter")
        del first, again, other
        gc.collect()
        self.assertEqual(len(ai_engines._SEMAPHORES), alive, "closed loops are forgotten with their limiters")

    def test_the_cost_test(self):
        self.assertFalse(run(ai_engines.cost_test("anthropic"))["ok"], "no key: nothing sent")
        self.pick("anthropic", anthropic=K_CLAUDE)
        cost = ai_engines.public_config()["paid_engines"]["anthropic"]["costs"]["claude-opus-5-5"]
        self.assertGreater(cost["cost_test_usd"], 0)
        self.assertEqual(cost["basis"]["kind"], "rough")
        FakeClaude.answer = staticmethod(lambda p: claude_msg(text=GREEK_PAGE * 2, inp=2_100, out=2_400))
        r = run(ai_engines.cost_test("anthropic"))
        self.assertTrue(r["ok"], r)
        self.assertAlmostEqual(r["cost_usd"], (2_100 * 4.00 + 2_400 * 20.00) / 1e6, places=6)
        self.assertEqual(r["basis"]["kind"], "measured")
        self.assertGreater(r["per_100_pages_high"], r["per_100_pages_low"])
        kind, params = FakeClaude.calls[-1]
        self.assertIn(ai_engines.COST_TEST_TEXT, params["messages"][0]["content"][0]["text"])
        self.assertEqual(len(FakeClaude.calls), 1, "one request")
        self.assertEqual(ai_engines.paid_usage_today()["anthropic"]["requests"], 1, "counted in today's spend")
        cost = ai_engines.public_config()["paid_engines"]["anthropic"]["costs"]["claude-opus-5-5"]
        self.assertEqual(cost["basis"], {"kind": "measured", "requests": 1})
        FakeClaude.answer = staticmethod(raises(claude_error(anthropic.AuthenticationError, 401,
                                                             "authentication_error", "invalid x-api-key")))
        r = run(ai_engines.cost_test("anthropic"))
        self.assertFalse(r["ok"])
        self.assertIn("απέρριψε το κλειδί Claude", r["message"])

    def test_the_estimate_endpoint_says_its_basis(self):
        _start()
        self.pick("anthropic", anthropic=K_CLAUDE)
        job = TestHttp.upload(self, ["The lighthouse keeper climbed the narrow stairs every evening. " * 40] * 6,
                              name="basis.docx")
        st, _, e = req("GET", f"/api/translate/estimate/{job}?ai_polish=true&output_format=pdf&source_lang=english")
        self.assertEqual(e["paid"]["basis"]["kind"], "rough")
        FakeClaude.answer = staticmethod(lambda p: claude_msg(text=GREEK_PAGE * 2, inp=2_100, out=2_400))
        st, _, r = req("POST", "/api/ai/cost-test", body={"engine": "anthropic"})
        self.assertTrue(r["ok"], r)
        st, _, e2 = req("GET", f"/api/translate/estimate/{job}?ai_polish=true&output_format=pdf&source_lang=english")
        self.assertEqual(e2["paid"]["basis"], {"kind": "measured", "requests": 1})
        self.assertNotEqual((e["paid"]["low_usd"], e["paid"]["high_usd"]), (e2["paid"]["low_usd"], e2["paid"]["high_usd"]))


class TestPage(unittest.TestCase):
    """frontend/ai_engine.js in Node: the 💳 notes, the badge, the estimate, the spend and their English."""

    def test_the_page(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js not installed")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const mk = (id, data) => ({ id, dataset: data || {}, style: { display: 'none' }, innerHTML: '', textContent: '',
  title: '', classList: { toggle() {} } });
const notes = [mk('n1', { paidNote: 'translate' }), mk('n2', { paidNote: 'audiobook' }), mk('n3', { paidNote: 'ask' })];
const nav = mk('nav-gemini-quota-badge');
const classes = new Set();
const els = { 'nav-gemini-quota-badge': nav, 'ai-engine-monthly-limit': { value: '' },
  'ai-engine-month-spent': { textContent: '', classList: { toggle: (c, on) => (on ? classes.add(c) : classes.delete(c)) } } };
const ctx = vm.createContext({ console, API: '/api', toasts: [],
  document: { querySelectorAll: (sel) => (sel === '.paid-engine-note' ? notes : []),
              getElementById: (id) => els[id] || null, querySelector: () => null },
  escHtml: (s) => String(s), toast: (m, t) => ctx.toasts.push([m, t]), setTimeout: () => 0 });
vm.runInContext(fs.readFileSync('frontend/ai_engine.js', 'utf8'), ctx);
const cat = { prices_as_of: '2026-12-01', engines: {
  anthropic: { label: 'Claude', company: 'Anthropic', default_model: 'claude-opus-5-5', models: [] },
  openai: { label: 'OpenAI', company: 'OpenAI', default_model: 'gpt-6.2-astra', models: [] } } };
ctx.applyAiEngineState({ ai_engine: 'gemini', ai_engine_label: 'Gemini', paid_engines: {}, ai_engine_catalogue: cat });
assert(notes.every((n) => n.style.display === 'none'), 'Gemini: no 💳 note');
assert.strictEqual(ctx.showPaidEngineBadge(), false);
ctx.applyAiEngineState({ ai_engine: 'anthropic', ai_engine_label: 'Claude Opus 5.5', paid_engines: {}, ai_engine_catalogue: cat });
assert(notes.every((n) => n.style.display === ''), 'a paid engine: every note shows');
assert(notes[0].innerHTML.includes('💳 Μηχανή AI: Claude Opus 5.5 — κάθε αίτημα χρεώνεται στον λογαριασμό σας στην Anthropic.'));
assert(notes[0].innerHTML.includes('Τα κόμικ μεταφράζονται με το Gemini (δωρεάν).'));
assert(notes[1].innerHTML.includes('Οι φωνές είναι δωρεάν.'));
assert(notes[2].innerHTML.includes('🔑 Αλλαγή'));
assert.strictEqual(ctx.showPaidEngineBadge(), true);
assert.strictEqual(nav.textContent, '💳 Claude Opus 5.5');
const est = ctx.formatPaidEstimate({ total: 12, paid: { model_label: 'Claude Opus 5.5', company: 'Anthropic', low_usd: 1.2, high_usd: 2.05 } });
assert(est.includes('💳 Εκτίμηση με Claude Opus 5.5: ~12 αιτήματα, περίπου $1.20–$2.05'), est);
const usage = { requests: 0, paid: { anthropic: { model_label: 'Claude Opus 5.5', label: 'Claude', requests: 3, cached: 1,
  input_tokens: 9000, output_tokens: 3000, cost_usd: 0.0049 } } };
assert.strictEqual(ctx.usageMetaText(usage), ' · 💳 Claude Opus 5.5: 3 αιτήματα · ~12.000 tokens · ≈ < $0.01 · 1 από cache');
ctx.notifyPaidUsage('job1', usage);
ctx.notifyPaidUsage('job1', usage);
assert.strictEqual(ctx.toasts.length, 1, 'once per job');
assert.strictEqual(ctx.toasts[0][1], 'warning');
assert(ctx.paidUsageTodayHtml(usage.paid).includes('💳 Claude σήμερα: 3 αιτήματα'));
// the English
const i = vm.createContext({ console, MutationObserver: class { observe() {} }, CustomEvent: class {},
  localStorage: { getItem: () => null, setItem() {} }, navigator: { language: 'el-GR' },
  document: { documentElement: {}, addEventListener() {}, querySelectorAll: () => [], dispatchEvent() {} },
  window: { alert() {}, confirm() { return true; }, prompt() {} }, NodeFilter: {} });
vm.runInContext(fs.readFileSync('frontend/i18n.js', 'utf8') + ';globalThis.I18N = I18N;', i);
const en = (s) => i.I18N.text(s, 'en');
assert.strictEqual(en('💳 Μηχανή AI: Claude Opus 5.5 — κάθε αίτημα χρεώνεται στον λογαριασμό σας στην Anthropic.'),
  '💳 AI engine: Claude Opus 5.5 — every request is charged to your Anthropic account.');
assert.strictEqual(en('💳 Εκτίμηση με Claude Opus 5.5: ~12 αιτήματα, περίπου $1.20–$2.05'),
  '💳 Estimate with Claude Opus 5.5: ~12 requests, about $1.20–$2.05');
assert.strictEqual(en('💳 Claude σήμερα: 3 αιτήματα · ~12.000 tokens · ≈ $0.21'), '💳 Claude today: 3 requests · ~12.000 tokens · ≈ $0.21');
assert.strictEqual(en('💳 Ο λογαριασμός σας στην OpenAI δεν έχει υπόλοιπο ή η χρέωση απέτυχε. Προσθέστε υπόλοιπο στον λογαριασμό σας ή διαλέξτε το Gemini (δωρεάν) στο 🔑.'),
  '💳 Your OpenAI account has no credit left or the payment failed. Add credit to your account or pick Gemini (free) in 🔑.');
assert.strictEqual(en('Claude Opus 5.5 — $4 / $20 ανά εκατ. tokens (είσοδος / έξοδος)'), 'Claude Opus 5.5 — $4 / $20 per million tokens (input / output)');
const measured = ctx.formatPaidEstimate({ total: 3, paid: { model_label: 'Claude Opus 5.5', company: 'Anthropic',
  low_usd: 0.5, high_usd: 0.7, basis: { kind: 'measured', requests: 4 } } });
assert(measured.includes('📏 Από 4 πραγματικά αιτήματα.'), measured);
assert(est.includes('📏 Πρόχειρη εκτίμηση'), est);
assert.strictEqual(en('📏 Μετρημένο: περίπου $0.50–$0.70 ανά 100 σελίδες (4 πραγματικά αιτήματα)'),
  '📏 Measured: about $0.50–$0.70 per 100 pages (4 real requests)');
assert.strictEqual(en('✅ Πραγματικό κόστος: $0.0213 για 1 αίτημα (2.100 tokens εισόδου, 2.400 εξόδου). Μετάφραση 100 σελίδων: περίπου $8.10–$11.40.'),
  '✅ Real cost: $0.0213 for 1 request (2.100 input tokens, 2.400 output). Translating 100 pages: about $8.10–$11.40.');
assert.strictEqual(en('Η δοκιμή στέλνει ένα πραγματικό αίτημα (μία σελίδα κειμένου) στο Claude Opus 5.5 και χρεώνεται στον λογαριασμό σας στην Anthropic: περίπου $0.05. Συνέχεια;'),
  'The test sends one real request (one page of text) to Claude Opus 5.5 and is charged to your Anthropic account: about $0.05. Continue?');
assert.strictEqual(en('🧪 Δοκιμή πραγματικού κόστους'), '🧪 Test the real cost');
// the monthly spending limit (🔑): the field, this month's cost, the estimate's warnings, what is saved
ctx.applyAiEngineState({ ai_engine: 'anthropic', ai_engine_label: 'Claude Opus 5.5', paid_engines: {}, ai_engine_catalogue: cat,
  paid_spending: { month: '2026-12', spent_usd: 3.2, limit_usd: 25 } });
ctx.renderMonthlyLimit();
assert.strictEqual(els['ai-engine-monthly-limit'].value, '25');
assert.strictEqual(els['ai-engine-month-spent'].textContent, 'Αυτόν τον μήνα: $3.20 από $25.00.');
assert.strictEqual(en(els['ai-engine-month-spent'].textContent), 'This month: $3.20 of $25.00.');
assert(!classes.has('over'));
ctx.applyAiEngineState({ ai_engine: 'anthropic', ai_engine_label: 'Claude Opus 5.5', paid_engines: {}, ai_engine_catalogue: cat,
  paid_spending: { month: '2026-12', spent_usd: 25.4, limit_usd: 25 } });
ctx.renderMonthlyLimit();
assert(classes.has('over'), 'the month reached its limit: marked');
ctx.applyAiEngineState({ ai_engine: 'gemini', ai_engine_label: 'Gemini', paid_engines: {}, ai_engine_catalogue: cat,
  paid_spending: { month: '2026-12', spent_usd: 0, limit_usd: 0 } });
ctx.renderMonthlyLimit();
assert.strictEqual(els['ai-engine-monthly-limit'].value, '', 'no limit: an empty field');
assert.strictEqual(en(els['ai-engine-month-spent'].textContent), 'This month: $0.00.');
const paidEst = (left) => ctx.formatPaidEstimate({ total: 12, paid: { model_label: 'Claude Opus 5.5', company: 'Anthropic',
  low_usd: 1.2, high_usd: 2.05, month_left_usd: left } });
assert(paidEst(1.5).includes('⚠️ Μένουν $1.50 από το μηνιαίο όριο: η εργασία μπορεί να σταματήσει πριν τελειώσει.'), paidEst(1.5));
assert(paidEst(0).includes('⛔ Το μηνιαίο όριο δαπάνης έχει εξαντληθεί'), paidEst(0));
assert(!paidEst(5).includes('μηνιαίο όριο'), 'it fits: no warning');
assert(!ctx.formatPaidEstimate({ total: 1, paid: { model_label: 'x', company: 'y', low_usd: 9, high_usd: 9 } }).includes('όριο'));
assert.strictEqual(en('⚠️ Μένουν $1.50 από το μηνιαίο όριο: η εργασία μπορεί να σταματήσει πριν τελειώσει.'),
  '⚠️ $1.50 left of the monthly limit: the job may stop before it finishes.');
assert.strictEqual(en('Έφτασε το μηνιαίο όριο δαπάνης για Claude και OpenAI: $25.40 από $25.00 αυτόν τον μήνα. Αυξήστε το όριο στο 🔑 ή διαλέξτε το Gemini (δωρεάν).'),
  'The monthly spending limit for Claude and OpenAI was reached: $25.40 of $25.00 this month. Raise the limit in 🔑 or pick Gemini (free).');
assert.strictEqual(en('Too many requests in a short time: try again in 3 minute(s).'), 'Too many requests in a short time: try again in 3 minute(s).');
assert.strictEqual(i.I18N.text('Too many requests in a short time: try again in 3 minute(s).', 'el'),
  'Πάρα πολλά αιτήματα σε λίγο χρόνο: δοκιμάστε ξανά σε 3 λεπτό(ά).');
const saved = [];
ctx.fetch = async (url, opts) => { saved.push(JSON.parse(opts.body)); return { ok: true, json: async () => ({}) }; };
els['ai-engine-monthly-limit'].value = '12,5';
ctx.saveAiEngine().then(() => {
  assert.strictEqual(saved[0].paid_monthly_limit_usd, 12.5, 'saved with the engine (a comma counts as the decimal point)');
  els['ai-engine-monthly-limit'].value = '';
  return ctx.saveAiEngine();
}).then(() => {
  assert.strictEqual(saved[1].paid_monthly_limit_usd, 0, 'an empty field: no limit');
  process.stdout.write('OK');
}).catch((e) => { console.error(e); process.exit(1); });
"""
        r = subprocess.run([node, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30,
                           cwd=str(ROOT))
        self.assertEqual(r.stdout.strip(), "OK", r.stdout + r.stderr)

    def test_the_key_window_has_the_engine_and_the_notes(self):
        index = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        for needle in ('id="ai-engine-section"', 'name="ai-engine" value="gemini"', 'value="anthropic"',
                       'value="openai"', 'id="ai-engine-warning"', 'data-paid-note="translate"',
                       'data-paid-note="audiobook"', 'data-paid-note="insights"', 'data-paid-note="ask"',
                       'onclick="runAiCostTest(\'anthropic\')"', 'onclick="runAiCostTest(\'openai\')"',
                       'id="ai-engine-anthropic-measured"',
                       '<script src="ai_engine.js?v='):
            self.assertIn(needle, index)
        self.assertIn("anthropic>=", (ROOT / "requirements.txt").read_text(encoding="utf-8"))
        self.assertIn("openai>=", (ROOT / "requirements.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
