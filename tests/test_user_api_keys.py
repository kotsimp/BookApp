"""
test_user_api_keys.py - Every user's own Gemini API keys (user accounts mode, BOOKAPP_AUTH=1; backend/user_keys.py).

Covers: accounts off keeps the one shared pool in config/settings.json; with accounts on each user, administrators
too, adds, sees (masked) and uses only their own keys, never another user's (not even a masked form sent back) and
never a server-wide one (settings.json, GEMINI_API_KEY); rotation, quota circuit breaker, cooldown resets and
usage accounting per user, so one user's used-up quota never stops another's work; the quota monitor releasing only
the user whose key is usable again; the batch queue translating a document with the keys of who queued it and, when
that user's quota runs out, holding only that user's documents while the others go on (also after a restart); the
shared pool moving once to the first administrator; keys deleted with the account; and over HTTP: users manage
their own keys, the shared settings stay with the administrators, the 🔑 window opens for everyone.
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import asyncio
import json
import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from backend import ai_polisher, auth, job_manager, main, queue_manager as qm, user_keys  # noqa: E402
from backend import gemini_key_pool as pool_mod  # noqa: E402
from backend.gemini_key_pool import GeminiKeyPool, mask_api_key, resolve_gemini_api_key  # noqa: E402
from backend.request_context import acting_for_keys  # noqa: E402
from backend.settings_manager import load_settings, save_settings  # noqa: E402
from test_auth import PW, fresh_auth_store, login, req, _start  # noqa: E402


def fake_key(tag: str) -> str:
    """A made-up key in the shape of a Google key, assembled at run time (no key-shaped literal in the source)."""
    import hashlib
    body = ("UserKeys" + tag + "x" * 40)[:29] + hashlib.md5(tag.encode()).hexdigest()[:4]  # distinct masked forms
    return "AI" + "za" + "Sy" + body


K_ANNA1, K_ANNA2, K_BEN, K_ADMIN, K_SHARED = (fake_key(t) for t in ("Anna1", "Anna2", "Ben", "Admin", "Shared"))


def run(coro):
    return asyncio.run(coro)


class Base(unittest.TestCase):

    def setUp(self):
        self._env = mock.patch.dict(os.environ, {"BOOKAPP_AUTH": "1"})
        self._env.start()
        os.environ.pop("GEMINI_API_KEY", None)
        self._settings = load_settings()
        save_settings({k: v for k, v in self._settings.items()
                       if k not in ("gemini_api_keys", "gemini_api_key", "gemini_quota_exhausted_until",
                                    ai_polisher._OWNER_BREAKERS_SETTING)})
        fresh_auth_store()
        self.clear_quota_state()
        self.jobs = []

    def tearDown(self):
        for jid in self.jobs:
            try:
                run(main.delete_job(jid))
            except Exception:
                pass
        qm._queue_items.clear()
        qm._queue_paused = qm._queue_paused_for_quota = qm._queue_auto_start = False
        qm._queue_task = None
        qm._owner_quota_paused_at.clear()
        qm.save_queue()
        self.clear_quota_state()
        fresh_auth_store()
        self._env.stop()
        save_settings(self._settings)

    @staticmethod
    def clear_quota_state():
        pool_mod._KEY_COOLDOWNS.clear()
        pool_mod._MODEL_COOLDOWNS.clear()
        pool_mod._RR_INDEX.clear()
        pool_mod.GeminiRateLimiter.reset()
        ai_polisher._QUOTA_UNTIL_BY_OWNER.clear()
        ai_polisher._owner_breakers_loaded = False
        ai_polisher._GEMINI_DAILY_QUOTA_EXHAUSTED_UNTIL = 0.0

    def users(self, *names, role="user"):
        return [auth.create_user(n, PW, role=role)["id"] for n in names]


# ===========================================================================
# Keys, rotation, breaker and usage per user (no HTTP)
# ===========================================================================

class TestOwnKeys(Base):

    def test_accounts_off_keeps_the_shared_pool(self):
        os.environ.pop("BOOKAPP_AUTH")
        self.assertFalse(user_keys.enabled())
        GeminiKeyPool.set_keys([K_SHARED])
        self.assertEqual(load_settings().get("gemini_api_keys"), [K_SHARED])
        self.assertEqual(GeminiKeyPool.get_keys(), [K_SHARED])
        self.assertEqual(resolve_gemini_api_key(), K_SHARED)
        with auth._db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM user_api_keys").fetchone()[0], 0)
        GeminiKeyPool.set_keys([])

    def test_each_user_sees_and_uses_only_own_keys(self):
        anna, ben = self.users("anna", "ben")
        with acting_for_keys(anna):
            self.assertEqual(GeminiKeyPool.set_keys([K_ANNA1, K_ANNA2, K_ANNA1]), [K_ANNA1, K_ANNA2])
        with acting_for_keys(ben):
            self.assertEqual(GeminiKeyPool.get_keys(), [])
            self.assertEqual(resolve_gemini_api_key(), "")
            # a masked form of someone else's key is never turned into that key
            self.assertEqual(GeminiKeyPool.set_keys([mask_api_key(K_ANNA1), K_BEN]), [K_BEN])
            self.assertEqual(resolve_gemini_api_key(mask_api_key(K_ANNA1)), K_BEN, "Anna's masked key: Ben's own")
            self.assertEqual(GeminiKeyPool.get_pool_status()["total_keys"], 1)
        with acting_for_keys(anna):
            self.assertEqual(GeminiKeyPool.get_keys(), [K_ANNA1, K_ANNA2])
            self.assertEqual(GeminiKeyPool.set_keys([mask_api_key(K_ANNA2)]), [K_ANNA2])  # own masked key kept
        self.assertNotIn("gemini_api_keys", load_settings())  # nothing in the shared settings

    def test_no_server_wide_key_with_accounts_on(self):
        self.users("anna")
        settings = load_settings()
        settings["gemini_api_key"] = K_SHARED
        save_settings(settings)
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": K_SHARED}):
            with acting_for_keys(""):
                self.assertEqual((GeminiKeyPool.get_keys(), resolve_gemini_api_key()), ([], ""))
            with acting_for_keys("someone"):
                self.assertEqual((GeminiKeyPool.get_keys(), resolve_gemini_api_key()), ([], ""))

    def test_rotation_breaker_and_resets_are_per_user(self):
        anna, ben = self.users("anna", "ben")
        with acting_for_keys(anna):
            GeminiKeyPool.set_keys([K_ANNA1, K_ANNA2])
            self.assertEqual([GeminiKeyPool.next_key() for _ in range(3)], [K_ANNA1, K_ANNA2, K_ANNA1])
        with acting_for_keys(ben):
            GeminiKeyPool.set_keys([K_BEN])
            self.assertEqual(GeminiKeyPool.next_key(), K_BEN)
        with acting_for_keys(anna):
            self.assertEqual(GeminiKeyPool.next_key(), K_ANNA2)  # Ben's turns did not move Anna's

            GeminiKeyPool.mark_key_exhausted(K_ANNA1, 3600)
            self.assertFalse(ai_polisher.is_gemini_quota_exhausted())
            GeminiKeyPool.mark_key_exhausted(K_ANNA2, 3600)  # all of Anna's keys: her breaker trips
            self.assertTrue(ai_polisher.is_gemini_quota_exhausted())
            self.assertTrue(ai_polisher.get_gemini_quota_info()["exhausted"])
        with acting_for_keys(ben):
            self.assertFalse(ai_polisher.is_gemini_quota_exhausted(), "Anna's quota never stops Ben")
            GeminiKeyPool.reset_quota()  # Ben's reset leaves Anna's cooldowns alone
            ai_polisher.reset_gemini_quota_exhaustion()
        with acting_for_keys(anna):
            self.assertTrue(ai_polisher.is_gemini_quota_exhausted())
            self.assertTrue(GeminiKeyPool.is_key_exhausted(K_ANNA1))
            GeminiKeyPool.reset_quota()
            self.assertFalse(ai_polisher.is_gemini_quota_exhausted())

    def test_breaker_survives_restart_and_monitor_releases_only_usable_owners(self):
        anna, ben = self.users("anna", "ben")
        with acting_for_keys(anna):
            GeminiKeyPool.set_keys([K_ANNA1])
            ai_polisher.trip_gemini_quota_exhaustion(3600)
        with acting_for_keys(ben):
            GeminiKeyPool.set_keys([K_BEN])
            GeminiKeyPool.mark_key_exhausted(K_BEN, 3600)  # Ben's only key: his breaker trips
            self.assertTrue(ai_polisher.is_gemini_quota_exhausted())
        self.assertIn(anna, load_settings()[ai_polisher._OWNER_BREAKERS_SETTING])
        ai_polisher._QUOTA_UNTIL_BY_OWNER.clear()  # a restart: the breakers come back from settings.json
        ai_polisher._owner_breakers_loaded = False
        with acting_for_keys(anna):
            self.assertTrue(ai_polisher.is_gemini_quota_exhausted())
        # the monitor (no user in context): Anna's key is usable, so her breaker goes; Ben's key still cools down
        GeminiKeyPool.check_cooldowns()
        with acting_for_keys(anna):
            self.assertFalse(ai_polisher.is_gemini_quota_exhausted())
        with acting_for_keys(ben):
            self.assertTrue(ai_polisher.is_gemini_quota_exhausted())
            pool_mod._KEY_COOLDOWNS[K_BEN] = time.time() - 1  # his cooldown ends
        GeminiKeyPool.check_cooldowns()
        with acting_for_keys(ben):
            self.assertFalse(ai_polisher.is_gemini_quota_exhausted())
        self.assertNotIn(ai_polisher._OWNER_BREAKERS_SETTING, load_settings())

    def test_usage_is_counted_for_the_key_owner(self):
        anna, ben = self.users("anna", "ben")
        from backend.request_context import set_current_user, reset_current_user
        token = set_current_user({"id": anna, "username": "anna", "role": "user"})
        try:
            with acting_for_keys(ben):  # e.g. Ben queued Anna's document
                ai_polisher.record_gemini_usage({"usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5}})
        finally:
            reset_current_user(token)
        usage = ai_polisher.get_daily_gemini_usage_by_user()
        self.assertEqual(usage[ben]["total_tokens"], 15)
        self.assertNotIn(anna, usage)

    def test_keys_go_with_the_account(self):
        admin, anna = self.users("boss", role="admin")[0], self.users("anna")[0]
        with acting_for_keys(anna):
            GeminiKeyPool.set_keys([K_ANNA1])
        auth.delete_user({"id": admin, "username": "boss"}, anna)
        self.assertEqual(user_keys.get_keys(anna), [])
        with auth._db() as c:
            self.assertEqual(c.execute("SELECT COUNT(*) FROM user_api_keys").fetchone()[0], 0)

    def test_shared_pool_moves_once_to_the_first_administrator(self):
        settings = load_settings()
        settings.update(gemini_api_keys=[K_SHARED, K_ADMIN], gemini_api_key=K_SHARED)
        save_settings(settings)
        self.assertIsNone(user_keys.migrate_legacy_keys(), "no administrator yet: nothing moves")
        self.assertEqual(load_settings()["gemini_api_keys"], [K_SHARED, K_ADMIN])
        first = auth.create_user("first", PW, role="admin")["id"]
        time.sleep(0.01)
        later = auth.create_user("later", PW, role="admin")["id"]
        anna = self.users("anna")[0]
        self.assertEqual(user_keys.migrate_legacy_keys(), "first")
        self.assertEqual(user_keys.get_keys(first), [K_SHARED, K_ADMIN])
        self.assertEqual((user_keys.get_keys(later), user_keys.get_keys(anna)), ([], []))
        left = load_settings()
        self.assertNotIn("gemini_api_keys", left)
        self.assertNotIn("gemini_api_key", left)
        self.assertIsNone(user_keys.migrate_legacy_keys(), "only once")
        self.assertTrue(any(e["action"] == "gemini_keys_moved" for e in auth.list_audit()))
        os.environ.pop("BOOKAPP_AUTH")
        self.assertIsNone(user_keys.migrate_legacy_keys(), "accounts off: the shared pool stays shared")


# ===========================================================================
# Batch queue: the keys of who queued it; only that user's documents wait
# ===========================================================================

class TestQueuePerUser(Base):

    def job(self, owner, name):
        job = job_manager.create_job("", name, "pdf", owner=owner)
        self.jobs.append(job.job_id)
        return job.job_id

    def queue(self, user_id, job_id):
        from backend.request_context import set_current_user, reset_current_user
        token = set_current_user({"id": user_id, "username": "", "role": "user"})
        try:
            return qm.add_to_queue(job_id, quota_behavior="wait")
        finally:
            reset_current_user(token)

    def test_only_the_users_own_documents_wait(self):
        anna, ben = self.users("anna", "ben")
        with acting_for_keys(anna):
            GeminiKeyPool.set_keys([K_ANNA1])
        with acting_for_keys(ben):
            GeminiKeyPool.set_keys([K_BEN])
        a1, a2 = self.job(anna, "anna1.pdf"), self.job(anna, "anna2.pdf")
        b1 = self.job(ben, "ben1.pdf")
        for owner, jid in ((anna, a1), (anna, a2), (ben, b1)):
            self.assertEqual(self.queue(owner, jid).queued_by, owner)

        ran = []

        async def pipeline(item):
            from backend.request_context import key_owner_id
            ran.append((item.job_id, item_owner := key_owner_id()))
            if item_owner == anna:  # Anna's keys run out on her first document
                with acting_for_keys(anna):
                    ai_polisher.trip_gemini_quota_exhaustion(3600)
                raise ai_polisher.DailyQuotaExhaustedError("⚠️ Εξαντλήθηκε το ημερήσιο όριο του Gemini API (Free Tier).")
            job_manager.update_job(item.job_id, status="done")

        async def execute(item):  # what main._execute_queue_item does around the pipeline
            from backend.request_context import set_key_owner
            set_key_owner(qm.item_key_owner(item))
            await pipeline(item)

        run(qm._process_queue_loop(execute))
        self.assertEqual(ran, [(a1, anna), (b1, ben)], "Anna's second document is not even started")
        self.assertEqual([i.status for i in qm._queue_items], ["waiting_quota", "waiting_quota", "done"])
        self.assertFalse(qm._queue_paused, "the queue goes on for the others")
        self.assertTrue(qm.is_queue_paused_for_quota())

        # the viewer sees only own documents waiting
        from backend.request_context import set_current_user, reset_current_user
        for uid, waiting in ((anna, True), (ben, False)):
            token = set_current_user({"id": uid, "username": "", "role": "user"})
            try:
                with acting_for_keys(uid):
                    self.assertEqual(qm.get_queue_state()["paused_for_quota"], waiting)
            finally:
                reset_current_user(token)

        # the monitor: nothing yet (Anna's quota still used up), then her quota renews and her documents go on
        with mock.patch.object(qm, "start_queue") as start:
            qm._owner_quota_paused_at.clear()
            self.assertFalse(qm.resume_quota_waiting_items(mock.AsyncMock()))
            start.assert_not_called()
            with acting_for_keys(anna):
                ai_polisher.reset_gemini_quota_exhaustion()
            self.assertFalse(qm.resume_quota_waiting_items(mock.AsyncMock()), "at most once a minute per user")
            qm._owner_quota_paused_at.clear()
            self.assertTrue(qm.resume_quota_waiting_items(mock.AsyncMock()))
            start.assert_called_once()
        self.assertEqual([i.status for i in qm._queue_items], ["queued", "queued", "done"])

    def test_new_keys_resume_only_the_savers_documents(self):
        anna, ben = self.users("anna", "ben")
        for uid, key in ((anna, K_ANNA1), (ben, K_BEN)):
            with acting_for_keys(uid):
                GeminiKeyPool.set_keys([key])
        a1, b1 = self.job(anna, "a.pdf"), self.job(ben, "b.pdf")
        self.queue(anna, a1)
        self.queue(ben, b1)
        for item in qm._queue_items:
            item.status = "waiting_quota"
        with mock.patch.object(qm, "start_queue"):
            with acting_for_keys(anna):
                self.assertTrue(qm.resume_queue_after_quota(mock.AsyncMock()))
        self.assertEqual([i.status for i in qm._queue_items], ["queued", "waiting_quota"])

    def test_waiting_documents_do_not_hold_the_queue_after_a_restart(self):
        anna = self.users("anna")[0]
        a1 = self.job(anna, "a.pdf")
        self.queue(anna, a1)
        qm._queue_items[0].status = "waiting_quota"
        qm._queue_paused_for_quota = True
        job_manager.update_job(a1, status="waiting_quota")
        qm.save_queue()
        saved = json.loads(qm._state_file().read_text(encoding="utf-8"))
        self.assertEqual(saved["items"][0]["queued_by"], anna)
        qm._queue_items.clear()
        qm.restore_queue()
        self.assertEqual((qm._queue_items[0].queued_by, qm._queue_items[0].status), (anna, "waiting_quota"))
        self.assertFalse(qm._queue_paused)
        self.assertEqual(qm.item_key_owner(qm._queue_items[0]), anna)

    def test_restart_paused_queue_resumes_but_a_pause_by_hand_holds(self):
        anna = self.users("anna")[0]
        with acting_for_keys(anna):
            GeminiKeyPool.set_keys([K_ANNA1])
        waiting, unfinished = self.job(anna, "a.pdf"), self.job(anna, "b.pdf")
        self.queue(anna, waiting)
        self.queue(anna, unfinished)
        qm._queue_items[0].status = "waiting_quota"
        qm._queue_items[1].status = "running"  # the server stopped while it ran
        qm._queue_paused_for_quota = True
        qm.save_queue()
        qm._queue_items.clear()
        qm.restore_queue()
        self.assertTrue(qm._queue_paused, "a restart never starts work by itself...")
        with mock.patch.object(qm, "start_queue") as start:
            self.assertTrue(qm.resume_quota_waiting_items(mock.AsyncMock()), "...but quota renewed: it goes on")
            start.assert_called_once()
            qm._queue_items[0].status = "waiting_quota"
            qm.pause_queue()  # by hand
            qm._owner_quota_paused_at.clear()
            self.assertFalse(qm.resume_quota_waiting_items(mock.AsyncMock()))
            with acting_for_keys(anna):
                self.assertFalse(qm.resume_queue_after_quota(mock.AsyncMock()), "saving keys does not undo a pause")
            start.assert_called_once()

    def test_documents_of_a_deleted_account_use_the_new_owners_keys(self):
        admin = self.users("boss", role="admin")[0]
        anna = self.users("anna")[0]
        jid = self.job(anna, "a.pdf")
        item = self.queue(anna, jid)
        self.assertEqual(qm.item_key_owner(item), anna)
        auth.delete_user({"id": admin, "username": "boss"}, anna)
        job_manager.update_job(jid, owner=admin)  # "transfer": the books go to the administrator
        self.assertEqual(qm.item_key_owner(item), admin)

    def test_settings_applied_on_start_use_the_queuers_keys(self):
        anna, ben = self.users("anna", "ben")
        with acting_for_keys(anna):
            GeminiKeyPool.set_keys([K_ANNA1])
        a1 = self.job(anna, "a.pdf")
        self.queue(anna, a1)
        with acting_for_keys(ben):  # Ben has no key, Anna does: her document keeps "wait"
            qm.apply_settings_to_queued_items(source_lang="english", target_lang="greek")
        self.assertEqual(qm._queue_items[0].quota_behavior, "wait")


# ===========================================================================
# HTTP: users manage their own keys; shared settings stay with administrators
# ===========================================================================

class TestOwnKeysHttp(Base):

    @classmethod
    def setUpClass(cls):
        _start()

    def sign_in(self, name, role="user"):
        self.user_ids = getattr(self, "user_ids", {})
        self.user_ids[name] = auth.create_user(name, PW, role=role)["id"]
        st, cookie, _, _ = login(name)
        self.assertEqual(st, 200)
        return cookie

    def test_users_manage_only_their_own_keys(self):
        admin = self.sign_in("boss", "admin")
        anna = self.sign_in("anna")
        ben = self.sign_in("ben")
        st, _, js = req("POST", "/api/settings", cookie=anna, body={"gemini_api_keys": [K_ANNA1, K_ANNA2]})
        self.assertEqual(st, 200, js)
        st, _, js = req("POST", "/api/gemini/pool", cookie=admin, body={"keys": [K_ADMIN]})
        self.assertEqual((st, js["keys_count"]), (200, 1))

        st, _, js = req("GET", "/api/settings", cookie=anna)
        self.assertEqual(js["gemini_api_keys"], [mask_api_key(K_ANNA1), mask_api_key(K_ANNA2)])
        self.assertTrue(js["has_gemini_key"])
        self.assertNotIn("UserKeys", json.dumps(js))  # masked only
        for cookie in (ben, admin):
            st, _, js = req("GET", "/api/settings", cookie=cookie)
            self.assertNotIn(mask_api_key(K_ANNA1), json.dumps(js), "nobody else sees Anna's keys, not even masked")
        st, _, js = req("GET", "/api/settings", cookie=ben)
        self.assertEqual((js["gemini_api_keys"], js["has_gemini_key"], js["default_engine"]), ([], False, "free"))
        st, _, js = req("GET", "/api/gemini/pool", cookie=ben)
        self.assertEqual((st, js["total_keys"]), (200, 0))
        st, _, js = req("GET", "/api/gemini/status", cookie=ben)
        self.assertEqual(st, 200)
        self.assertNotIn(mask_api_key(K_ADMIN), json.dumps(js))
        self.assertEqual(js["usage_today"]["requests"], 0)

        # Ben sends Anna's masked key back: it is dropped, never resolved to her key
        st, _, js = req("POST", "/api/settings", cookie=ben, body={"gemini_api_keys": [mask_api_key(K_ANNA1)]})
        self.assertEqual(st, 200)
        st, _, js = req("GET", "/api/settings", cookie=ben)
        self.assertEqual(js["gemini_api_keys"], [])

        # clearing and resetting act on one's own keys only
        st, _, _ = req("POST", "/api/gemini/reset-quota", cookie=ben)
        self.assertEqual(st, 200)
        st, _, _ = req("DELETE", "/api/settings/gemini_api_keys", cookie=admin)
        self.assertEqual(st, 200)
        st, _, js = req("GET", "/api/settings", cookie=admin)
        self.assertEqual(js["gemini_api_keys"], [])
        st, _, js = req("GET", "/api/settings", cookie=anna)
        self.assertEqual(len(js["gemini_api_keys"]), 2, "the administrator's Clear All left Anna's keys alone")
        self.assertNotIn("gemini_api_keys", load_settings())

    def test_shared_settings_stay_with_administrators(self):
        admin = self.sign_in("boss", "admin")
        anna = self.sign_in("anna")
        for body in ({"final_refinement_enabled": False}, {"default_quota_behavior": "fallback"},
                     {"gemini_api_keys": [K_ANNA1], "final_refinement_enabled": False}):
            st, _, _ = req("POST", "/api/settings", cookie=anna, body=body)
            self.assertEqual(st, 403, body)
        st, _, js = req("GET", "/api/settings", cookie=anna)
        self.assertEqual(js["gemini_api_keys"], [], "a refused request changes nothing")
        st, _, _ = req("POST", "/api/settings", cookie=admin, body={"final_refinement_enabled": True})
        self.assertEqual(st, 200)

    def test_polish_key_becomes_the_users_own(self):
        anna = self.sign_in("anna")
        with mock.patch("backend.ai_polisher.polish_text_with_gemini", side_effect=RuntimeError("stop here")):
            req("POST", "/api/polish", cookie=anna, body={"text": "Καλημέρα.", "api_key": K_ANNA1})
        self.jobs += [j.job_id for j in job_manager.list_jobs() if j.owner == self.user_ids["anna"]]
        st, _, js = req("GET", "/api/settings", cookie=anna)
        self.assertEqual(js["gemini_api_keys"], [mask_api_key(K_ANNA1)])
        settings = load_settings()
        self.assertNotIn("gemini_api_key", settings)
        self.assertNotEqual(os.environ.get("GEMINI_API_KEY"), K_ANNA1)


class TestOwnKeysPage(unittest.TestCase):

    def test_key_window_is_everyones(self):
        index = (Path(__file__).resolve().parent.parent / "frontend" / "index.html").read_text(encoding="utf-8")
        button = index.split('id="btn-settings"')[0].rsplit("<button", 1)[1]
        self.assertNotIn("auth-admin-only", button)
        self.assertIn('id="gemini-own-keys-note" class="auth-only"', index)
        app = (Path(__file__).resolve().parent.parent / "frontend" / "app.js").read_text(encoding="utf-8")
        opener = app.split("async function openApiKeyModal()")[1].split("\n}\n")[0]
        self.assertNotIn("authIsRestrictedUser", opener)


if __name__ == "__main__":
    unittest.main(verbosity=2)
