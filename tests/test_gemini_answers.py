"""
test_gemini_answers.py - Only complete Gemini answers count, a blocked text costs one request per model, and the
request's own label is in the language of its instructions. Transport-level fake: nothing leaves the computer.
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import asyncio
import json
import re
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backend import ai_polisher, gemini_key_pool
from backend import translation_prompts as tp

MODELS = ["gemini-3.5-flash", "gemini-flash-latest", "gemini-3.5-flash-lite"]
TEXT = "The captain counted the boats in the quiet harbour before the evening storm. " * 8


class Response:
    status = 200

    def __init__(self, data):
        self.data = data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def json(self, **_kw):
        return self.data


class Session:
    def __init__(self, reason, text):
        self.reason, self.text, self.sent = reason, text, []

    def post(self, url, json=None, **_kw):
        self.sent.append((url, json))
        parts = [{"text": self.text}] if self.text else []
        return Response({"candidates": [{"finishReason": self.reason, "content": {"parts": parts}}]})


async def no_wait(*_a, **_k):
    pass


class TestAnswers(unittest.TestCase):
    def ask(self, session, system="Translate into English."):
        async def models(*_a, **_k):
            return list(MODELS)

        with mock.patch.object(ai_polisher, "_get_available_models", models), \
                mock.patch.object(ai_polisher, "is_gemini_quota_exhausted", return_value=False), \
                mock.patch.object(gemini_key_pool.GeminiRateLimiter, "acquire", no_wait), \
                mock.patch.object(ai_polisher.asyncio, "sleep", no_wait):
            return asyncio.run(ai_polisher._call_gemini_api(
                TEXT, "key-for-offline-tests", system, session=session, bypass_cache=True, cache_gate=lambda _o: False))

    def test_a_complete_answer_is_used(self):
        self.assertEqual(self.ask(Session("STOP", TEXT)), TEXT.strip())

    def test_an_interrupted_answer_is_not_a_result(self):
        for reason in ("RECITATION", "SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "LANGUAGE", "OTHER"):
            with self.assertRaises(ai_polisher._ContentBlockedError, msg=reason):
                self.ask(Session(reason, TEXT[: int(len(TEXT) * 0.9)]))

    def test_a_block_costs_one_request_per_model(self):
        session = Session("SAFETY", "")
        with self.assertRaises(ai_polisher._ContentBlockedError):
            self.ask(session)
        self.assertEqual(len(session.sent), len(MODELS))

    def test_the_label_follows_the_language_of_the_instructions(self):
        for system, greek in (("Translate into English.", False), ("Μετάφρασε στα ελληνικά.", True)):
            session = Session("STOP", TEXT)
            self.ask(session, system)
            sent = session.sent[0][1]["contents"][0]["parts"][0]["text"]
            rest = sent.replace(system, "", 1).replace(TEXT, "")
            self.assertEqual(bool(re.search("[Ͱ-Ͽ]", rest)), greek, system)

    def test_a_long_register_of_names_does_not_flip_the_label(self):
        register = "\n".join(f"- Cunningham Hall {n} -> Κάνιγχαμ" for n in range(200))
        greek_job = tp.build_direct_translation_prompt("english", "greek") + tp.dossier_header("translation", "greek") + register
        english_job = tp.build_direct_translation_prompt("greek", "english") + "\n" + "Καπετάνιος Παπαδόπουλος\n" * 300
        for system, greek in ((greek_job, True), (english_job, False)):
            session = Session("STOP", TEXT)
            self.ask(session, system)
            sent = session.sent[0][1]["contents"][0]["parts"][0]["text"]
            rest = sent.replace(system, "", 1).replace(TEXT, "")
            self.assertEqual(bool(re.search("[Ͱ-Ͽ]", rest)), greek, system[:60])


class TestLimits(unittest.TestCase):
    """The shapes the API sends: every 429 carries the sentence about plan and billing."""

    MINUTE = "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"
    DAY = "GenerateRequestsPerDayPerProjectPerModel-FreeTier"

    def category(self, violations, delay="21s"):
        body = {"error": {"code": 429, "message": "You exceeded your current quota, please check your plan and billing "
                          "details.", "status": "RESOURCE_EXHAUSTED", "details": [
                              {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
                                  {"quotaId": qid, "quotaValue": value, "quotaDimensions": {"model": MODELS[0]}}
                                  for qid, value in violations]},
                              {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}]}}
        return gemini_key_pool.parse_gemini_error(429, json.dumps(body))["category"]

    def test_a_per_minute_limit_is_a_short_wait(self):
        self.assertEqual(self.category([(self.MINUTE, "15")]), "RATE_LIMIT_TRANSIENT")
        self.assertEqual(self.category([("GenerateContentInputTokensPerModelPerMinute-FreeTier", "250000")]),
                         "RATE_LIMIT_TRANSIENT")

    def test_a_daily_limit_decides_wherever_it_is_listed(self):
        for order in ([(self.DAY, "20"), (self.MINUTE, "15")], [(self.MINUTE, "15"), (self.DAY, "20")]):
            self.assertEqual(self.category(order), "QUOTA_EXCEEDED_DAILY_MODEL")

    def test_no_allowance_is_a_plan_restriction(self):
        self.assertEqual(self.category([(self.MINUTE, "0")]), "MODEL_TIER_RESTRICTED")


# ---------------------------------------------------------------------------
# A key that has used up its day. Google's free tier names a model in every daily-limit answer (never the key), the
# model behind an alias, and answers 404 for models it no longer offers a key; the answers below have the shape of
# Google's own (December 2026).
# ---------------------------------------------------------------------------

K1 = "AI" + "za" + "SyAnswersKeyOne" + "x" * 20
K2 = "AI" + "za" + "SyAnswersKeyTwo" + "y" * 20
FLASH, ALIAS, LITE, GONE = "gemini-3.5-flash", "gemini-flash-latest", "gemini-3.5-flash-lite", "gemini-2.5-pro"


class Answer:
    def __init__(self, status, body):
        self.status, self.body = status, body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def json(self, **_kw):
        return self.body

    async def text(self):
        return json.dumps(self.body)


def ok():
    return Answer(200, {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": TEXT}]}}]})


def day_limit(model, limit, retry):
    """Google's 429 for a model's daily limit (the shape it sends: message lines, QuotaFailure, RetryInfo)."""
    msg = ("You exceeded your current quota, please check your plan and billing details. For more information on this "
           "error, head to: https://aistudio.google.com/docs/rate-limits.\n"
           f"* Quota exceeded for metric: generativelanguage.googleapis.com/generate_content_free_tier_requests, "
           f"limit: {limit}, model: {model}, description: Generate content requests per day limit exceeded on Free "
           f"Tier.\nPlease retry in {retry}s.")
    violation = {"quotaMetric": "generativelanguage.googleapis.com/generate_content_free_tier_requests",
                 "quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier",
                 "quotaDimensions": {"location": "global", "model": model}}
    if limit:
        violation["quotaValue"] = str(limit)
    return Answer(429, {"error": {"code": 429, "message": msg, "status": "RESOURCE_EXHAUSTED", "details": [
        {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [violation]},
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": f"{retry}s"}]}})


def gone(model):
    return Answer(404, {"error": {"code": 404, "status": "NOT_FOUND", "message":
                                  f"This model models/{model} is no longer available to new users."}})


def busy():
    return Answer(503, {"error": {"code": 503, "status": "UNAVAILABLE", "message": "The model is overloaded."}})


class Google:
    """Answers every request by its key and model, as the API does."""

    def __init__(self, answer):
        self.answer, self.sent = answer, []

    def post(self, url, json=None, headers=None, **_kw):
        model = url.split("/models/")[1].split(":")[0]
        key = (headers or {}).get("x-goog-api-key")
        self.sent.append((key, model))
        return self.answer(key, model)


SPENT = {FLASH: lambda: day_limit(FLASH, 20, 30000), ALIAS: lambda: day_limit(FLASH, 20, 30000),
         LITE: lambda: day_limit(LITE, 1500, 20000), GONE: lambda: gone(GONE)}


class TestSpentKeys(unittest.TestCase):
    """A key with no model left for the day is spent (red, with the time it is ready again), the next key goes on."""

    def setUp(self):
        self._env = mock.patch.dict("os.environ")
        self._env.start()
        import os
        os.environ.pop("BOOKAPP_AUTH", None)
        self.clear()

    def tearDown(self):
        self.clear()
        self._env.stop()

    @staticmethod
    def clear():
        for table in (gemini_key_pool._KEY_COOLDOWNS, gemini_key_pool._MODEL_COOLDOWNS, gemini_key_pool._INVALID_KEYS,
                      gemini_key_pool._RR_INDEX, ai_polisher._MODEL_SLOW_UNTIL):
            table.clear()
        ai_polisher.release_gemini_quota_breaker()

    def ask(self, session, keys, models=(FLASH, ALIAS, LITE, GONE), prefer=None):
        async def discovered(*_a, **_k):
            return list(models)

        with mock.patch.object(gemini_key_pool.GeminiKeyPool, "get_keys", lambda: list(keys)), \
                mock.patch.object(ai_polisher, "_get_available_models", discovered), \
                mock.patch.object(gemini_key_pool.GeminiRateLimiter, "acquire", no_wait), \
                mock.patch.object(ai_polisher.asyncio, "sleep", no_wait):
            return asyncio.run(ai_polisher._call_gemini_api(
                TEXT, "", "Translate into English.", session=session, bypass_cache=True,
                cache_gate=lambda _o: False, prefer_models=prefer))

    def pool(self, keys):
        with mock.patch.object(gemini_key_pool.GeminiKeyPool, "get_keys", lambda: list(keys)):
            return gemini_key_pool.GeminiKeyPool.get_pool_status(), ai_polisher.is_gemini_quota_exhausted()

    def test_an_alias_waits_with_the_model_google_names(self):
        # Google's answer for gemini-pro-latest names gemini-3.1-pro, with a limit of 0 and "retry in 27 min"
        answers = {"gemini-pro-latest": lambda: day_limit("gemini-3.1-pro", 0, 1664), LITE: ok}
        google = Google(lambda _k, m: answers[m]())
        self.assertEqual(self.ask(google, [K1], ("gemini-pro-latest", LITE), prefer=["gemini-pro-latest"]), TEXT.strip())
        for model in ("gemini-pro-latest", "gemini-3.1-pro"):
            self.assertTrue(gemini_key_pool.GeminiKeyPool.is_model_exhausted(K1, model), model)
        # a limit of 0: not in this plan today, whatever the retry says
        self.assertGreater(gemini_key_pool._MODEL_COOLDOWNS[(K1, "gemini-pro-latest")] - time.time(), 80000)
        google.sent.clear()
        self.ask(google, [K1], ("gemini-pro-latest", LITE), prefer=["gemini-pro-latest"])
        self.assertEqual(google.sent, [(K1, LITE)], "the alias is not asked again")

    def test_a_key_with_no_model_left_is_spent_and_the_job_waits(self):
        google = Google(lambda _k, m: SPENT[m]())
        with self.assertRaises(ai_polisher.DailyQuotaExhaustedError) as stop:
            self.ask(google, [K1])
        self.assertIn("Εξαντλήθηκε το ημερήσιο όριο", str(stop.exception))
        status, stopped = self.pool([K1])
        slot = status["slots"][0]
        self.assertTrue(slot["is_exhausted"] and not slot["is_invalid"], "the key is shown spent (red)")
        # ready again when its first model is renewed (Flash-Lite: 20000 s), not in an hour
        self.assertAlmostEqual(slot["reset_timestamp"] - time.time(), 20000, delta=60)
        self.assertTrue(stopped, "the user's work waits: red badge, banner and countdown")
        google.sent.clear()
        with self.assertRaises(ai_polisher.DailyQuotaExhaustedError):
            self.ask(google, [K1])
        self.assertEqual(google.sent, [], "a spent key is not asked again")

    def test_the_next_key_goes_on_when_one_is_spent(self):
        google = Google(lambda k, m: SPENT[m]() if k == K1 else ok())
        self.assertEqual(self.ask(google, [K1, K2]), TEXT.strip())
        self.assertEqual(google.sent[0][0], K1)
        status, stopped = self.pool([K1, K2])
        self.assertEqual([s["is_exhausted"] for s in status["slots"]], [True, False])
        self.assertFalse(stopped)

    def test_a_passing_overload_does_not_spend_the_key(self):
        answers = dict(SPENT, **{LITE: busy})  # Flash at its limit, Flash-Lite only overloaded for now
        google = Google(lambda _k, m: answers[m]())
        with self.assertRaises(RuntimeError) as err:
            self.ask(google, [K1])
        self.assertNotIsInstance(err.exception, ai_polisher.DailyQuotaExhaustedError)
        self.assertFalse(gemini_key_pool.GeminiKeyPool.is_key_exhausted(K1), "Flash-Lite may answer the next time")

    def test_work_limited_to_some_models_never_spends_the_key(self):
        google = Google(lambda _k, m: SPENT[m]())
        token = ai_polisher._FULL_MODELS_ONLY.set(True)  # e.g. the best-quality pass: full models only
        try:
            with self.assertRaises(RuntimeError):
                self.ask(google, [K1])
        finally:
            ai_polisher._FULL_MODELS_ONLY.reset(token)
        self.assertFalse(gemini_key_pool.GeminiKeyPool.is_key_exhausted(K1), "Flash-Lite still works for other work")

    def test_a_renewal_keeps_the_other_keys_marks(self):
        k3 = "AI" + "za" + "SyAnswersKeyBad" + "z" * 20
        keys = [K1, K2, k3]
        with mock.patch.object(gemini_key_pool.GeminiKeyPool, "get_keys", lambda: list(keys)):
            P = gemini_key_pool.GeminiKeyPool
            P.mark_key_invalid(k3, 400, json.dumps({"error": {"message": "API key not valid."}}))
            P.mark_key_exhausted(K2, 3600)
            P.mark_key_exhausted(K1, 3600)  # every key: the breaker trips
            self.assertTrue(ai_polisher.is_gemini_quota_exhausted())
            gemini_key_pool._KEY_COOLDOWNS[K1] = time.time() - 1  # K1 is renewed
            P.check_cooldowns()
            self.assertFalse(ai_polisher.is_gemini_quota_exhausted())
            slots = P.get_pool_status()["slots"]
        self.assertEqual([(s["is_exhausted"], s["is_invalid"]) for s in slots],
                         [(False, False), (True, False), (True, True)], "K2 still spent, the rejected key still red")


if __name__ == "__main__":
    unittest.main()
