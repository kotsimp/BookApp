"""
test_catalog_updates.py - Gemini's models and Microsoft's voices kept up to date by themselves (backend/
catalog_updates.py): the user's request "a daily refresh of Gemini and Microsoft models, an alert, added to the app
automatically" and "failed or obsolete models must be dropped".

Covers: model names (kind, version, stable); the first list as the starting point (the code's models it lacks counted
missing); a newer stable Flash or Flash-Lite tried and used first in its kind, a preview or a Pro only after the known
ones; a model missing from two daily lists dropped and brought back when listed again; lasting failures on 3 different
days (not found, not in the plan) dropping a model, a success in between forgetting them, a used-up allowance never
counting; a model not in the plan tried again after a week; the order every list is used in (the light list keeps its
light models, never an empty list); the key's list asked again after a day, every page of it, yesterday's list when
Google does not answer; the pipeline trying the new model first and recording a 404; voices: the first list as the
starting point, a new voice that speaks added with its label and a substitute of its sex, one that does not tried the
next day and not before, a voice Microsoft withdrew or that refuses on 3 days dropped (never a language's last one, a
saved choice of it read by another voice), back when listed again, a short list taken for a glitch, the voices taken
out on purpose never added; a narration's voices reported; the news for the page (models for administrators only),
the check-now endpoint for administrators; the daily check off in the sandbox; and in Node the page's notice in both
languages, the changes already seen not shown again.
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from backend import ai_polisher, catalog_updates as cu, database, tts_engine  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DAY = 86400.0
T0 = 1_900_000_000.0  # a fixed "now"; days are moved by adding DAY

# what Google lists today for a free key (the code's own models, and a few others)
LISTED = ["gemini-3.5-flash", "gemini-flash-latest", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite",
          "gemini-flash-lite-latest", "gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash",
          "gemini-3-flash-preview", "gemini-pro-latest", "gemini-2.5-flash", "gemini-2.5-flash-lite"]


def voice(code, gender, place):
    return {"ShortName": code, "Gender": gender, "Locale": "-".join(code.split("-")[:2]),
            "LocaleName": f"Language ({place})", "FriendlyName": f"Microsoft {code} Online (Natural) - Language ({place})"}


MS_VOICES = [voice(c, g, p) for c, g, p in [
    ("el-GR-NestorasNeural", "Male", "Greece"), ("el-GR-AthinaNeural", "Female", "Greece"),
    ("en-US-AriaNeural", "Female", "United States"), ("en-US-GuyNeural", "Male", "United States"),
    ("en-US-JennyNeural", "Female", "United States"), ("en-US-BrianNeural", "Male", "United States"),
    ("en-GB-SoniaNeural", "Female", "United Kingdom"), ("en-GB-RyanNeural", "Male", "United Kingdom"),
    ("en-AU-NatashaNeural", "Female", "Australia"), ("ru-RU-SvetlanaNeural", "Female", "Russia"),
    ("ru-RU-DmitryNeural", "Male", "Russia"), ("ja-JP-NanamiNeural", "Female", "Japan")]]


class Base(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.patches = [mock.patch.object(database, "DB_DIR", Path(self.tmp.name)),
                        mock.patch.object(cu, "_now", lambda: self.now)]
        for p in self.patches:
            p.start()
        self.now = T0
        cu.reset_cache()
        self.restore_voices()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        cu.reset_cache()
        self.restore_voices()
        self.tmp.cleanup()

    @staticmethod
    def restore_voices():
        tts_engine.VOICES.clear()
        tts_engine.VOICES.update({lang: dict(v) for lang, v in tts_engine.BASE_VOICES.items()})
        tts_engine._FALLBACK_VOICES.clear()
        tts_engine._FALLBACK_VOICES.update(tts_engine.BASE_FALLBACKS)

    def next_day(self, days=1):
        self.now += days * DAY

    def events(self, kind=None):
        return [e for e in cu.news()["events"] if kind is None or e["kind"] == kind]

    def info(self, model):
        return json.loads(cu._path().read_text(encoding="utf-8"))["models"]["info"].get(model, {})


# ---------------------------------------------------------------------------
# Gemini models
# ---------------------------------------------------------------------------

class ModelTests(Base):

    def test_names(self):
        self.assertEqual([cu._tier(m) for m in ("gemini-3.9-flash", "gemini-3.9-flash-lite", "gemini-flash-latest",
                                                "gemini-pro-latest", "gemma-3")],
                         ["flash", "flash-lite", "flash", "pro", None])
        self.assertEqual((cu._version("gemini-3.9-flash"), cu._version("gemini-4-flash-lite"),
                          cu._version("gemini-flash-latest")), (3.9, 4.0, None))
        self.assertTrue(cu._stable("gemini-3.9-flash"))
        for name in ("gemini-4-flash-preview", "gemini-3.9-flash-001", "gemini-flash-latest"):
            self.assertFalse(cu._stable(name), name)

    def test_the_first_list_is_the_starting_point(self):
        self.assertEqual(cu.note_models(LISTED[:-2] + ["gemini-1.5-flash-8b"]), [], "nothing tried on the first day")
        self.assertEqual(self.events(), [], "and nothing announced")
        self.assertEqual(self.info("gemini-2.5-flash")["missing"], 1, "named in the code, not listed: counted once")
        self.next_day()
        cu.note_models(LISTED[:-2])
        dropped = self.events("models_dropped")[0]["items"]
        self.assertEqual(sorted(i["name"] for i in dropped), ["gemini-2.5-flash", "gemini-2.5-flash-lite"],
                         "the second list agrees: dropped")
        self.assertTrue(all(i["why"] == "retired" for i in dropped))
        self.assertFalse(cu.is_dropped("gemini-1.5-flash-8b"), "missing for the first time")
        self.next_day()
        cu.note_models(LISTED[:-2])
        self.assertTrue(cu.is_dropped("gemini-1.5-flash-8b"), "two daily lists without it")
        self.assertNotIn("gemini-2.5-flash", cu.arrange(ai_polisher.PREFERRED_FLASH_MODELS), "erased from the lists")

    def test_a_newer_flash_is_tried_and_used_first(self):
        cu.note_models(LISTED)
        self.next_day()
        to_try = cu.note_models(LISTED + ["gemini-3.9-flash", "gemini-3.9-flash-lite", "gemini-4-flash-preview",
                                          "gemini-4-pro", "gemini-3.9-flash-001"])
        self.assertEqual(sorted(to_try), ["gemini-3.9-flash", "gemini-3.9-flash-lite"])
        found = self.events("models_found")[0]["items"]
        self.assertEqual(sorted(i["name"] for i in found), ["gemini-3.9-flash-001", "gemini-4-flash-preview",
                                                             "gemini-4-pro"])
        asked = []

        async def answers(model, key):
            asked.append((model, key))
            return True, ""
        asyncio.run(cu.try_models(to_try, "the-key", prober=answers))
        self.assertEqual(sorted(asked), [("gemini-3.9-flash", "the-key"), ("gemini-3.9-flash-lite", "the-key")])
        order = cu.arrange(ai_polisher.PREFERRED_FLASH_MODELS)
        self.assertEqual(order[0], "gemini-3.9-flash", "first of all")
        self.assertEqual(order.index("gemini-3.9-flash-lite") + 1, order.index("gemini-3.5-flash-lite"),
                         "first of the Flash-Lite models")
        from backend.scan_reader import LIGHT_MODELS_FIRST
        light = cu.arrange(LIGHT_MODELS_FIRST)
        self.assertEqual(light[0], "gemini-3.9-flash-lite")
        self.assertNotIn("gemini-3.9-flash", light, "light work keeps its light models")
        from backend.comic_translator import VISION_MODELS_PRIORITY
        self.assertEqual(cu.arrange(VISION_MODELS_PRIORITY)[0], "gemini-3.9-flash", "comics too")
        self.assertEqual(sorted(i["name"] for e in self.events("model_in_use") for i in e["items"]),
                         ["gemini-3.9-flash", "gemini-3.9-flash-lite"])

    def test_a_new_model_not_in_the_plan_waits_a_week(self):
        cu.note_models(LISTED)
        self.next_day()
        to_try = cu.note_models(LISTED + ["gemini-3.9-flash"])

        async def refuses(model, key):
            return False, "HTTP 429"
        asyncio.run(cu.try_models(to_try, "k", prober=refuses))
        self.assertTrue(cu.is_dropped("gemini-3.9-flash"))
        self.assertEqual(self.events("models_dropped")[-1]["items"][0]["why"], "not_available")
        self.next_day()
        self.assertEqual(cu.note_models(LISTED + ["gemini-3.9-flash"]), [], "not before a week")
        self.next_day(7)
        to_try = cu.note_models(LISTED + ["gemini-3.9-flash"])
        self.assertEqual(to_try, ["gemini-3.9-flash"])

        async def answers(model, key):
            return True, ""
        asyncio.run(cu.try_models(to_try, "k", prober=answers))
        self.assertFalse(cu.is_dropped("gemini-3.9-flash"))
        self.assertEqual(cu.arrange(ai_polisher.PREFERRED_FLASH_MODELS)[0], "gemini-3.9-flash")

    def test_retired_then_back(self):
        cu.note_models(LISTED)
        without = [m for m in LISTED if m != "gemini-3.6-flash"]
        self.next_day()
        cu.note_models(without)
        cu.note_models(without)  # another key the same day: counted once
        self.assertFalse(cu.is_dropped("gemini-3.6-flash"), "one day missing")
        self.next_day()
        cu.note_models(without)
        self.assertTrue(cu.is_dropped("gemini-3.6-flash"), "two daily lists in a row")
        self.next_day()
        cu.note_models(LISTED)
        self.assertFalse(cu.is_dropped("gemini-3.6-flash"))
        self.assertEqual(self.events("models_back")[0]["items"], [{"name": "gemini-3.6-flash"}])

    def test_a_model_another_key_lists_is_not_missing(self):
        cu.note_models(LISTED)
        without = [m for m in LISTED if m != "gemini-3.6-flash"]
        for _ in range(3):
            self.next_day()
            cu.note_models(without)
            cu.note_models(LISTED)
        self.assertFalse(cu.is_dropped("gemini-3.6-flash"))

    def test_lasting_failures_on_three_days(self):
        cu.note_models(LISTED)
        for _ in range(3):
            cu.note_model_failure("gemini-3.7-flash", "not_found")  # the same day: one day
        self.assertFalse(cu.is_dropped("gemini-3.7-flash"))
        self.next_day()
        cu.note_model_failure("gemini-3.7-flash", "not_found")
        cu.note_model_success("gemini-3.7-flash")
        self.assertEqual(self.info("gemini-3.7-flash").get("fail_days"), [], "a success forgets them")
        for _ in range(3):
            self.next_day()
            cu.note_model_failure("gemini-3.7-flash", "not_available")
        self.assertTrue(cu.is_dropped("gemini-3.7-flash"))
        item = self.events("models_dropped")[-1]["items"][0]
        self.assertEqual((item["name"], item["why"]), ("gemini-3.7-flash", "not_available"))

    def test_never_an_empty_list(self):
        for name in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-flash-lite-latest"):
            for _ in range(3):
                self.next_day()
                cu.note_model_failure(name, "not_found")
        from backend.scan_reader import LIGHT_MODELS_FIRST
        self.assertEqual(cu.arrange(LIGHT_MODELS_FIRST), list(LIGHT_MODELS_FIRST), "all dropped: the list as it is")


class FakeResponse:
    def __init__(self, status, data):
        self.status, self._data = status, data

    async def json(self):
        return self._data

    async def text(self):
        return json.dumps(self._data)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_a):
        return False


class FakeSession:
    """Google's ModelService and generateContent, faked."""

    def __init__(self, pages, generate=None):
        self.pages, self.generate, self.gets, self.posts = pages, generate, [], []

    def get(self, url, headers=None, params=None, timeout=None):
        self.gets.append(dict(params or {}))
        page = self.pages[int((params or {}).get("pageToken") or 0)]
        return FakeResponse(page[0], page[1])

    def post(self, url, json=None, headers=None, timeout=None):
        model = url.split("/models/")[1].split(":")[0]
        self.posts.append(model)
        status, body = self.generate(model)
        return FakeResponse(status, body)


def models_page(names, next_token=""):
    return 200, {"models": [{"name": f"models/{n}", "supportedGenerationMethods": ["generateContent"]} for n in names],
                 **({"nextPageToken": next_token} if next_token else {})}


class ModelListTests(Base):

    def setUp(self):
        super().setUp()
        ai_polisher._MODELS_BY_KEY.clear()
        ai_polisher._MODELS_LISTED_AT.clear()

    def tearDown(self):
        ai_polisher._MODELS_BY_KEY.clear()
        ai_polisher._MODELS_LISTED_AT.clear()
        super().tearDown()

    def test_every_page_once_a_day_and_yesterdays_list_without_an_answer(self):
        key = "a-real-looking-key"
        session = FakeSession([models_page(LISTED[:6], "1"), models_page(LISTED[6:])])
        with mock.patch.object(cu, "after_discovery") as noted:
            got = asyncio.run(ai_polisher._get_available_models(key, session))
            self.assertEqual(got, LISTED, "both pages")
            self.assertEqual([g.get("pageToken") for g in session.gets], [None, "1"])
            noted.assert_called_once_with(LISTED, key)
            self.assertEqual(asyncio.run(ai_polisher._get_available_models(key, session)), LISTED)
            self.assertEqual(len(session.gets), 2, "the same day: from memory")
            listed_at = ai_polisher._MODELS_LISTED_AT
            for h in listed_at:
                listed_at[h] -= cu.MODELS_TTL + 1  # a day later
            session.pages = [(503, {"error": "busy"})]
            self.assertEqual(asyncio.run(ai_polisher._get_available_models(key, session)), LISTED,
                             "Google does not answer: yesterday's list")
            self.assertEqual(noted.call_count, 1, "an unanswered list is no list")
            ai_polisher.forget_models_of(key)
            session.pages = [models_page(LISTED[:3])]
            self.assertEqual(asyncio.run(ai_polisher._get_available_models(key, session)), LISTED[:3])

    def test_the_pipeline_tries_the_new_model_first_and_records_a_404(self):
        cu.note_models(LISTED)
        self.next_day()
        to_try = cu.note_models(LISTED + ["gemini-3.9-flash"])

        async def answers(model, key):
            return True, ""
        asyncio.run(cu.try_models(to_try, "k", prober=answers))

        def generate(model):
            if model == "gemini-3.9-flash":
                return 404, {"error": {"code": 404, "message": "models/gemini-3.9-flash is not found"}}
            return 200, {"candidates": [{"content": {"parts": [{"text": "Γεια σου κόσμε, αυτό είναι ένα κείμενο."}]},
                                         "finishReason": "STOP"}], "usageMetadata": {}}
        session = FakeSession([models_page(LISTED + ["gemini-3.9-flash"])], generate)
        with mock.patch.object(ai_polisher, "_get_available_models",
                               mock.AsyncMock(return_value=LISTED + ["gemini-3.9-flash"])), \
                mock.patch("backend.gemini_key_pool.GeminiRateLimiter.acquire", mock.AsyncMock()):
            out = asyncio.run(ai_polisher._call_gemini_api("Hello world, this is a text.", "a-real-looking-key",
                                                           "Translate into Greek.", session=session,
                                                           bypass_cache=True, cache_gate=lambda o: False))
        self.assertTrue(out.startswith("Γεια"))
        self.assertEqual(session.posts[:2], ["gemini-3.9-flash", "gemini-3.5-flash"], "the new model first")
        self.assertEqual(len(self.info("gemini-3.9-flash")["fail_days"]), 1, "its 404 counted")


# ---------------------------------------------------------------------------
# Microsoft voices
# ---------------------------------------------------------------------------

class VoiceTests(Base):

    def check(self, voices, speaks=lambda code: True):
        async def fetch():
            return [dict(v) for v in voices]

        async def speak(code):
            return speaks(code)
        return asyncio.run(cu.check_voices(fetch, speak))

    def test_labels(self):
        self.assertEqual(cu.label_of(voice("en-GB-OliviaNeural", "Female", "United Kingdom")),
                         "Olivia (Female, United Kingdom)")
        self.assertEqual(cu.label_of(voice("fr-FR-LucienMultilingualNeural", "Male", "France")),
                         "Lucien Multilingual (Male)", "the language's main country has no place name")
        self.assertEqual(cu.language_of("pt-BR-ThalitaNeural"), "portuguese")
        self.assertIsNone(cu.language_of("ja-JP-NanamiNeural"))

    def test_new_voices_added_dropped_and_back(self):
        self.assertEqual(self.check(MS_VOICES), {"baseline": 11}, "the first list: where the server starts from")
        self.assertNotIn("Natasha (Female, Australia)", tts_engine.VOICES["english"], "not offered: stays out")
        self.next_day()
        later = [v for v in MS_VOICES if v["ShortName"] != "en-US-GuyNeural"] + [
            voice("en-GB-OliviaNeural", "Female", "United Kingdom"), voice("ru-RU-ArtemNeural", "Male", "Russia"),
            voice("el-GR-AthinaNeural", "Female", "Greece")]
        result = self.check(later, speaks=lambda code: code != "ru-RU-ArtemNeural")
        self.assertEqual((result["added"], result["dropped"]), (1, 1))
        english = tts_engine.VOICES["english"]
        self.assertEqual(english["Olivia (Female, United Kingdom)"], "en-GB-OliviaNeural")
        self.assertNotIn("Guy (Male)", english, "withdrawn by Microsoft: no longer offered")
        self.assertEqual(tts_engine._resolve_voice_code("english", "Guy (Male)"), "en-US-AriaNeural",
                         "a saved choice of it: another voice of the language reads")
        self.assertEqual(tts_engine._FALLBACK_VOICES["en-US-BrianNeural"], "en-GB-RyanNeural",
                         "Brian's substitute was Guy: another male voice now")
        self.assertEqual(tts_engine._FALLBACK_VOICES["en-GB-OliviaNeural"], "en-US-AriaNeural", "a female voice")
        self.assertNotIn("Artem (Male)", tts_engine.VOICES["russian"], "did not speak: not added")
        self.assertEqual(tts_engine.VOICES["greek"], {"Nestoras (Male)": "el-GR-NestorasNeural"},
                         "Athina, taken out on purpose, is never added")
        added = self.events("voices_added")[0]["items"]
        self.assertEqual(added, [{"code": "en-GB-OliviaNeural", "label": "Olivia (Female, United Kingdom)",
                                  "language": "english"}])
        self.assertEqual(self.events("voices_dropped")[0]["items"][0]["label"], "Guy (Male)")
        self.now += 3600
        self.assertEqual(self.check(later)["tried"], 0, "the same day: not asked again")
        self.next_day()
        self.check(later + [voice("en-US-GuyNeural", "Male", "United States")])
        self.assertIn("Guy (Male)", tts_engine.VOICES["english"], "listed again: offered again")
        self.assertIn("Artem (Male)", tts_engine.VOICES["russian"], "spoke the next day: added")
        self.assertEqual(self.events("voices_back")[0]["items"][0]["label"], "Guy (Male)")
        cu.reset_cache()
        self.restore_voices()
        cu.apply_voices()  # after a restart
        self.assertIn("Olivia (Female, United Kingdom)", tts_engine.VOICES["english"])

    def test_a_short_list_is_a_glitch(self):
        self.check(MS_VOICES)
        self.next_day()
        self.assertIn("glitch", self.check(MS_VOICES[:4]))
        self.assertEqual(tts_engine.VOICES["english"], tts_engine.BASE_VOICES["english"])
        self.assertEqual(self.events(), [])

    def test_a_voice_that_refuses_on_three_days(self):
        self.check(MS_VOICES)
        for _ in range(2):
            cu.note_voice_result("en-US-JennyNeural", False)  # one day
        self.next_day()
        cu.note_voice_result("en-US-JennyNeural", False)
        cu.note_voice_result("en-US-JennyNeural", True)  # spoke: forgotten
        for _ in range(3):
            self.next_day()
            cu.note_voice_result("en-US-JennyNeural", False)
            cu.note_voice_result("el-GR-NestorasNeural", False)
        self.assertNotIn("Jenny (Female)", tts_engine.VOICES["english"])
        self.assertEqual(self.events("voices_dropped")[0]["items"][0]["why"], "refuses")
        self.assertEqual(tts_engine.VOICES["greek"], {"Nestoras (Male)": "el-GR-NestorasNeural"},
                         "never the last voice of a language")

    def test_a_narration_reports_its_voices(self):
        state = tts_engine.TtsState()
        state.spoke.update({"en-US-AriaNeural", "en-US-JennyNeural"})
        state.refusing.update({"en-US-AriaNeural", "en-GB-SoniaNeural"})
        with mock.patch.object(cu, "note_voice_result") as noted:
            tts_engine._report_voices(state)
        self.assertEqual(sorted(noted.call_args_list), sorted([mock.call("en-US-AriaNeural", True),
                                                               mock.call("en-US-JennyNeural", True),
                                                               mock.call("en-GB-SoniaNeural", False)]),
                         "refused a part but spoke another: in order")


# ---------------------------------------------------------------------------
# The news, the endpoints, the daily check
# ---------------------------------------------------------------------------

class NewsTests(Base):

    def test_news_for_users_and_administrators(self):
        cu.note_models(LISTED)
        self.next_day()
        cu.note_models(LISTED + ["gemini-4-pro"])
        asyncio.run(cu.check_voices(lambda: _ret(MS_VOICES), lambda c: _ret(True)))
        self.next_day()
        asyncio.run(cu.check_voices(lambda: _ret(MS_VOICES + [voice("en-GB-OliviaNeural", "Female", "UK")]),
                                    lambda c: _ret(True)))
        everything = cu.news()
        self.assertEqual([e["kind"] for e in everything["events"]], ["models_found", "voices_added"])
        self.assertEqual(everything["latest"], 2)
        self.assertEqual([e["kind"] for e in cu.news(models=False)["events"]], ["voices_added"])
        self.assertEqual(cu.news(after=1)["events"][0]["kind"], "voices_added", "only what was not seen")
        from backend import main, auth
        with mock.patch.object(auth, "is_enabled", return_value=True), \
                mock.patch.object(main, "current_user", return_value={"role": "user"}):
            self.assertEqual([e["kind"] for e in asyncio.run(main.catalog_news())["events"]], ["voices_added"])
        with mock.patch.object(auth, "is_enabled", return_value=True), \
                mock.patch.object(main, "current_user", return_value={"role": "admin"}):
            self.assertEqual(len(asyncio.run(main.catalog_news())["events"]), 2)
        self.assertTrue(auth.is_admin_path("POST", "/api/catalog/check"), "check now: administrators only")

    def test_the_daily_check_and_its_switch(self):
        with mock.patch.dict(os.environ, {"BOOKAPP_TEST_MODE": "1"}):
            self.assertFalse(cu.monitoring_enabled(), "never in the test sandbox")
        with mock.patch.dict(os.environ, {"BOOKAPP_TEST_MODE": "", "BOOKAPP_CATALOG_CHECK": "0"}):
            self.assertFalse(cu.monitoring_enabled())
        with mock.patch.dict(os.environ, {"BOOKAPP_TEST_MODE": "", "BOOKAPP_CATALOG_CHECK": ""}):
            self.assertTrue(cu.monitoring_enabled())
        with mock.patch.object(cu, "check_voices", mock.AsyncMock(return_value={"listed": 3})), \
                mock.patch.object(cu, "check_models", mock.AsyncMock(return_value={"keys": 1})):
            self.assertEqual(asyncio.run(cu.check_now()), {"voices": {"listed": 3}, "models": {"keys": 1}})
        self.assertEqual(json.loads(cu._path().read_text(encoding="utf-8"))["checked_at"], self.now,
                         "the next one a day later")

    def test_with_accounts_the_server_never_lists_with_a_users_key(self):
        from backend import auth
        with mock.patch.object(auth, "is_enabled", return_value=True):
            self.assertIn("skipped", asyncio.run(cu.check_models()))


async def _ret(value):
    return value


class PageTests(unittest.TestCase):

    def test_the_notice(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js not available in PATH")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = {}; const store = {};
const el = (id) => els[id] || (els[id] = { id, hidden: true, innerHTML: '', dataset: {}, textContent: '' });
const i = vm.createContext({ console, MutationObserver: class { observe() {} }, CustomEvent: class {},
  localStorage: { getItem: () => null, setItem() {} }, navigator: { language: 'el-GR' },
  document: { documentElement: {}, addEventListener() {}, querySelectorAll: () => [], dispatchEvent() {} },
  window: { alert() {}, confirm() { return true; }, prompt() {} }, NodeFilter: {} });
vm.runInContext(fs.readFileSync('frontend/i18n.js', 'utf8') + ';globalThis.I18N = I18N;', i);
const src = fs.readFileSync('frontend/app.js', 'utf8');
const start = src.indexOf("const CATALOG_SEEN_KEY");
const end = src.indexOf("function dismissVoiceHealth()");
const ctx = vm.createContext({ console, I18N: { lang: 'el' }, API: '/api',
  localStorage: { getItem: (k) => store[k] || null, setItem: (k, v) => { store[k] = String(v); } },
  document: { getElementById: el, addEventListener() {} },
  escHtml: (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;'),
  fetch: async (url) => { ctx.asked = url; return { ok: true, json: async () => ctx.answer }; } });
vm.runInContext(src.slice(start, end), ctx);
ctx.answer = { latest: 3, events: [
  { id: 1, kind: 'voices_added', items: [{ code: 'en-GB-OliviaNeural', label: 'Olivia (Female, United Kingdom)', language: 'english' }] },
  { id: 2, kind: 'voices_dropped', items: [{ code: 'en-US-GuyNeural', label: 'Guy (Male)', language: 'english', why: 'removed' }] },
  { id: 3, kind: 'model_in_use', items: [{ name: 'gemini-3.9-flash', first: true }] }] };
(async () => {
  await ctx.refreshCatalogNews();
  assert.strictEqual(ctx.asked, '/api/catalog/news?after=0');
  const banner = el('catalog-news-banner');
  assert.strictEqual(banner.hidden, false);
  const lines = el('catalog-news-list').innerHTML.split('</li>').filter(Boolean).map((l) => l.replace('<li>', ''));
  assert.deepStrictEqual(lines, [
    '🆕 Νέες φωνές της Microsoft στην εφαρμογή: Olivia ♀ · United Kingdom (Αγγλικά).',
    '🔇 Φωνές που αφαιρέθηκαν (τις απέσυρε η Microsoft ή δεν μιλούν): Guy ♂ (Αγγλικά). Όπου ήταν επιλεγμένες, διαβάζει άλλη φωνή της ίδιας γλώσσας.',
    '✨ Νέο μοντέλο Gemini σε χρήση: gemini-3.9-flash.']);
  const en = (s) => i.I18N.text(s, 'en');
  ctx.I18N.lang = 'en';
  ctx.renderCatalogNews(ctx.answer);
  const english = el('catalog-news-list').innerHTML.split('</li>').filter(Boolean).map((l) => en(l.replace('<li>', '')));
  assert.deepStrictEqual(english, [
    '🆕 New Microsoft voices in the app: Olivia ♀ · United Kingdom (English).',
    '🔇 Voices removed (Microsoft withdrew them or they do not speak): Guy ♂ (English). Where they were chosen, another voice of the same language reads.',
    '✨ New Gemini model in use: gemini-3.9-flash.']);
  assert.strictEqual(en('Τα μοντέλα AI και οι φωνές ενημερώθηκαν.'), 'The AI models and the voices were updated.');
  for (const s of ['ℹ️ Νέα μοντέλα Gemini, ως εναλλακτικά: x.', 'ℹ️ Μοντέλα Gemini που επέστρεψαν: x.',
                   '🗑️ Μοντέλα Gemini που αφαιρέθηκαν (αποσύρθηκαν ή αποτυγχάνουν): x.', '🔊 Φωνές που επέστρεψαν: x.']) {
    assert.notStrictEqual(en(s), s, 'no English for: ' + s);
  }
  ctx.dismissCatalogNews();
  assert.strictEqual(store['bookapp-catalog-seen'], '3');
  assert.strictEqual(banner.hidden, true);
  ctx.answer = { latest: 3, events: [] };
  await ctx.refreshCatalogNews();
  assert.strictEqual(ctx.asked, '/api/catalog/news?after=3', 'only what was not seen');
  assert.strictEqual(banner.hidden, true);
  ctx.renderCatalogNews({ latest: 3, events: [{ id: 2, kind: 'voices_added', items: [] }] });
  assert.strictEqual(banner.hidden, true, 'seen before: not again');
  process.stdout.write('OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        r = subprocess.run([node, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30,
                           cwd=str(ROOT))
        self.assertEqual(r.stdout.strip(), "OK", r.stdout + r.stderr)

    def test_the_page_has_the_notice(self):
        index = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="catalog-news-banner"', index)
        self.assertIn('onclick="dismissCatalogNews()"', index)


if __name__ == "__main__":
    unittest.main()
