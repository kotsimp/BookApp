"""
test_database_and_cache.py - Unit & Functional Tests for SQLite Database, Persistence & Semantic Cache.
Tests:
1. Schema initialization and index creation.
2. Job persistence, retrieval, listing, and updates.
3. Cache key computation, hit counters, and semantic cache operations.
4. JobManager integration with SQLite across mock memory restarts.
5. Temp storage cleanup routine.
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import sys
sys.path.insert(0, ".")
import time
import unittest

from backend.database import (
    init_db,
    db_save_job,
    db_get_job,
    db_list_jobs,
    db_delete_job,
    compute_cache_key,
    db_get_cached_translation,
    db_set_cached_translation,
    db_get_cache_stats,
)
from backend.job_manager import create_job, update_job, get_job, _jobs
from backend.storage_cleaner import clean_temp_storage


class TestDatabaseAndCache(unittest.TestCase):

    def setUp(self):
        init_db()

    def test_job_persistence_crud(self):
        print("-> 1. Testing SQLite Job CRUD Operations...")
        test_id = f"test-db-job-{int(time.time()*1000)}"
        job_data = {
            "job_id": test_id,
            "file_path": "/fake/path/book.pdf",
            "file_name": "book.pdf",
            "file_type": "pdf",
            "status": "running",
            "mode": "translate",
            "progress": 45,
            "current_step": "Translating page 4...",
            "total_chunks": 10,
            "done_chunks": 4,
            "created_at": time.time(),
            "updated_at": time.time(),
            "output_path": None,
            "output_format": "pdf",
            "layout_mode": "literature",
            "error": None,
            "metadata": {"author": "Test Author", "pages": 10},
        }

        db_save_job(job_data)
        saved = db_get_job(test_id)
        self.assertIsNotNone(saved)
        self.assertEqual(saved["job_id"], test_id)
        self.assertEqual(saved["status"], "running")
        self.assertEqual(saved["progress"], 45)
        self.assertEqual(saved["layout_mode"], "literature")

        # Update
        job_data["status"] = "done"
        job_data["progress"] = 100
        job_data["output_path"] = "/fake/path/book_translated.pdf"
        db_save_job(job_data)

        updated = db_get_job(test_id)
        self.assertEqual(updated["status"], "done")
        self.assertEqual(updated["progress"], 100)
        self.assertEqual(updated["output_path"], "/fake/path/book_translated.pdf")

        # List
        all_jobs = db_list_jobs(limit=50)
        self.assertTrue(any(j["job_id"] == test_id for j in all_jobs))

        # Delete
        deleted = db_delete_job(test_id)
        self.assertTrue(deleted)
        self.assertIsNone(db_get_job(test_id))
        print("   SQLite Job CRUD: OK")

    def test_semantic_translation_cache(self):
        print("-> 2. Testing Semantic Translation Cache & Hit Counter...")
        src_text = "The stars whispered secrets across the quiet void of space."
        src_lang = "english"
        tgt_lang = "greek"
        engine = "google"

        key = compute_cache_key(src_text, src_lang, tgt_lang, engine)
        self.assertIsInstance(key, str)
        self.assertEqual(len(key), 64)  # SHA-256 length

        # A text cached by an earlier run or test would prove nothing: a unique one
        unique_src = f"Unique sentence {time.time()} - The clock ticked softly."
        unique_key = compute_cache_key(unique_src, src_lang, tgt_lang, engine)
        self.assertIsNone(db_get_cached_translation(unique_key))

        expected_trans = "Το ρολόι χτυπούσε απαλά."
        db_set_cached_translation(unique_key, unique_src, expected_trans, src_lang, tgt_lang, engine)

        # Retrieve from cache
        cached = db_get_cached_translation(unique_key)
        self.assertEqual(cached, expected_trans)

        # Second hit
        cached_2 = db_get_cached_translation(unique_key)
        self.assertEqual(cached_2, expected_trans)

        stats = db_get_cache_stats()
        self.assertGreaterEqual(stats["cached_entries"], 1)
        self.assertGreaterEqual(stats["total_hits"], 2)
        print(f"   Semantic Cache (Entries: {stats['cached_entries']}, Hits: {stats['total_hits']}): OK")

    def test_job_manager_sqlite_sync_and_restart(self):
        print("-> 3. Testing JobManager SQLite Synchronization across Restarts...")
        job = create_job("test_doc.docx", "test_doc.docx", "docx")
        job_id = job.job_id

        update_job(job_id, status="running", progress=50, current_step="Polishing...")

        # Verify it exists in memory
        self.assertIn(job_id, _jobs)
        self.assertEqual(get_job(job_id).progress, 50)

        # Simulate server restart by clearing in-memory cache
        del _jobs[job_id]
        self.assertNotIn(job_id, _jobs)

        # get_job should seamlessly restore it from SQLite
        restored = get_job(job_id)
        self.assertIsNotNone(restored)
        self.assertEqual(restored.job_id, job_id)
        self.assertEqual(restored.status, "running")
        self.assertEqual(restored.progress, 50)
        self.assertEqual(restored.current_step, "Polishing...")

        # Clean up test job from memory and SQLite
        _jobs.pop(job_id, None)
        db_delete_job(job_id)
        self.assertIsNone(db_get_job(job_id))
        print("   JobManager SQLite Sync & Restart Recovery: OK")

    def test_storage_cleaner_routine(self):
        print("-> 4. Testing Storage Cleaner Routine...")
        # Run cleaner with 1000 hours cutoff to test execution without deleting recent valid files
        res = clean_temp_storage(max_age_hours=1000, dry_run=True)
        self.assertIn("files_deleted", res)
        self.assertIn("bytes_freed_mb", res)
        self.assertTrue(res["dry_run"])
        print(f"   Storage Cleaner: OK (Scanned temp storage, {res['files_deleted']} candidate files)")


class TestCacheHousekeeping(unittest.TestCase):
    """The user: "shouldn't [the cache] be deleted at some point for the app not to grow too much". The translation
    cache had no limit and was never cleaned; the container's log had no limit either. Now: the entries of older
    versions go, entries unused for 6 months go, above 500 MB the least recently used go, the room goes back to the
    disk; 💾 Storage shows the disk, each user's books and the cache, with its limits (backend/housekeeping.py).
    Each test works on a database file of its own: the suite's other cache rows are never touched."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        import backend.database as database
        self.database = database
        self.dir = Path(tempfile.mkdtemp(prefix="bookapp_cache_"))
        self.patches = [mock.patch.object(database, "DB_DIR", self.dir),
                        mock.patch.object(database, "DB_PATH", self.dir / "bookapp.db")]
        for p in self.patches:
            p.start()
        init_db()

    def tearDown(self):
        import shutil
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.dir, ignore_errors=True)

    def _rows(self):
        import sqlite3
        c = sqlite3.connect(str(self.dir / "bookapp.db"))
        try:
            return {r[0]: r[1:] for r in c.execute(
                "SELECT cache_key, engine, created_at, last_used, hits FROM translation_cache")}
        finally:
            c.close()

    def _put(self, key, engine, text="Το κείμενο.", source="The text.", when=None, langs=("draft", "greek")):
        import sqlite3
        db_set_cached_translation(key, source, text, langs[0], langs[1], engine=engine)
        if when is not None:
            c = sqlite3.connect(str(self.dir / "bookapp.db"))
            with c:
                c.execute("UPDATE translation_cache SET created_at = ?, last_used = ? WHERE cache_key = ?", (when, when, key))
            c.close()

    def test_a_database_from_before_gets_last_used(self):
        print("-> The cache: a database from before gets 'last_used', from when its entries were made...")
        import sqlite3
        path = self.dir / "bookapp.db"
        path.unlink()
        c = sqlite3.connect(str(path))
        with c:
            c.execute("CREATE TABLE translation_cache (cache_key TEXT PRIMARY KEY, source_text TEXT, translated_text TEXT, "
                      "source_lang TEXT, target_lang TEXT, engine TEXT, created_at REAL, hits INTEGER DEFAULT 1)")
            c.execute("INSERT INTO translation_cache VALUES ('k1', 'a', 'α', 'en', 'el', 'google', 1000.0, 3)")
        c.close()
        init_db()
        self.assertEqual(self._rows()["k1"], ("google", 1000.0, 1000.0, 3))
        init_db()  # again: nothing changes
        # a use moves it on, a new entry starts now
        before = time.time()
        self.assertEqual(db_get_cached_translation("k1"), "α")
        self._put("k2", "gemini_polish_v5")
        rows = self._rows()
        self.assertGreaterEqual(rows["k1"][2], before)
        self.assertGreaterEqual(rows["k2"][2], before)
        print("   last_used: OK")

    def test_older_versions_go_the_ones_in_use_stay(self):
        print("-> The cache: the entries of older versions go; those the code asks for stay...")
        for key, engine in (("v3", "gemini_polish_v3"), ("v4", "gemini_polish_v4"), ("v0", "gemini_polish"),
                            ("cv1", "gemini_comic_vision"), ("v5", "gemini_polish_v5"), ("cv2", "gemini_comic_vision_v2"),
                            ("paid", "paid_v1:claude:claude-opus-5-5")):
            self._put(key, engine)
        v2 = compute_cache_key("Hello there.", "english", "greek", engine="google_v2")
        v1 = compute_cache_key("Hello there.", "english", "greek", engine="google")
        self._put(v2, "google", source="Hello there.", text="Γεια σας.", langs=("english", "greek"))
        self._put(v1, "google", source="Hello there.", text="Γεια σας.", langs=("english", "greek"))
        removed = self.database.db_clean_translation_cache()
        self.assertEqual(removed["old_versions"], 5)
        self.assertEqual(set(self._rows()), {"v5", "cv2", "paid", v2})
        print("   Older versions: OK")

    def test_unused_for_months_go_recently_used_stay(self):
        print("-> The cache: entries unused for 6 months go; an old entry used lately stays...")
        now = time.time()
        self._put("old", "gemini_polish_v5", when=now - 200 * 86400)
        self._put("old_but_used", "gemini_polish_v5", when=now - 400 * 86400)
        self.assertIsNotNone(db_get_cached_translation("old_but_used"))  # used today
        self._put("new", "gemini_polish_v5")
        removed = self.database.db_clean_translation_cache(max_age_days=180)
        self.assertEqual(removed["unused"], 1)
        self.assertEqual(set(self._rows()), {"old_but_used", "new"})
        print("   Unused for 6 months: OK")

    def test_above_the_limit_the_least_recently_used_go(self):
        print("-> The cache: above its size, the least recently used go first, down to 90%...")
        now = time.time()
        text = "Μ" * 5000  # 10,000 bytes
        for n in range(10):
            self._put(f"k{n}", "gemini_polish_v5", text=text, source="x", when=now - (10 - n) * 3600)
        size = self.database.db_cache_size()
        self.assertEqual(size["entries"], 10)
        limit = size["bytes"] // 2
        removed = self.database.db_clean_translation_cache(max_bytes=limit)
        left = self.database.db_cache_size()
        self.assertLessEqual(left["bytes"], int(limit * 0.9))
        self.assertEqual(removed["over_limit"], 10 - left["entries"])
        kept = sorted(self._rows())
        self.assertEqual(kept, [f"k{n}" for n in range(10 - left["entries"], 10)], "the most recently used stay")
        self.assertEqual(self.database.db_clean_translation_cache(everything=True)["all"], left["entries"])
        self.assertEqual(self.database.db_cache_size()["entries"], 0)
        print("   Size limit: OK")

    def test_the_room_goes_back_to_the_disk(self):
        print("-> The cache: VACUUM gives the room of what was removed back to the disk...")
        for n in range(300):
            self._put(f"k{n}", "gemini_polish_v4", text="Λ" * 4000, source="y")
        size_before = (self.dir / "bookapp.db").stat().st_size
        self.assertEqual(self.database.db_reclaim_space(min_bytes=1), 0, "nothing free yet: nothing done")
        self.database.db_clean_translation_cache()
        returned = self.database.db_reclaim_space(min_free_bytes=10 ** 9, min_share=0.2, min_bytes=1)
        self.assertGreater(returned, 0)
        self.assertLess(self.database._db_file_bytes(), size_before)
        print(f"   VACUUM gave back {returned // 1024} KB: OK")

    def test_every_engine_the_code_asks_for_is_kept(self):
        print("-> The cache: every engine name the code reads is in CACHE_ENGINES_IN_USE (never cleaned away)...")
        import re
        from pathlib import Path
        names, prefixes = set(), set()
        for f in Path("backend").rglob("*.py"):
            src = f.read_text(encoding="utf-8")
            for call in re.findall(r"(?:compute_cache_key|db_set_cached_translation)\([^)]*\)", src, re.S):
                names.update(re.findall(r'engine="([^"]+)"', call))
            prefixes.update(re.findall(r'cache_engine = f"([a-z0-9_]+:)', src))
        names.discard(self.database.GOOGLE_KEY_ENGINE)  # the free engine's key name; its entries say "google"
        self.assertTrue(names, "the code's engine names were found")
        self.assertLessEqual(names, set(self.database.CACHE_ENGINES_IN_USE), names - set(self.database.CACHE_ENGINES_IN_USE))
        self.assertLessEqual(prefixes, set(self.database.CACHE_ENGINE_PREFIXES_IN_USE), prefixes)
        src = Path("backend/translator.py").read_text(encoding="utf-8")
        self.assertIn(f'engine="{self.database.GOOGLE_KEY_ENGINE}"', src, "the free engine's keys")
        print(f"   {sorted(names)} + {sorted(prefixes)}: OK")

    def test_the_daily_pass_and_its_limits(self):
        print("-> Housekeeping: the limits (6 months, 500 MB), the pass, and never while a job is at work...")
        import asyncio
        from unittest import mock
        from backend import housekeeping, settings_manager
        store = {}
        with mock.patch.object(settings_manager, "get_setting", side_effect=lambda k, d=None: store.get(k, d)), \
             mock.patch.object(settings_manager, "save_setting", side_effect=lambda k, v: store.__setitem__(k, v)):
            self.assertEqual(housekeeping.cache_limits(), {"max_days": 180, "max_mb": 500})
            self.assertEqual(housekeeping.set_cache_limits(30, 0), {"max_days": 30, "max_mb": 0})
            for bad in ((-1, 5), ("x", 5), (5, 10 ** 9)):
                with self.assertRaises(ValueError):
                    housekeeping.set_cache_limits(*bad)
            now = time.time()
            self._put("stale", "gemini_polish_v5", when=now - 40 * 86400)
            self._put("fresh", "gemini_polish_v5")
            self._put("v4", "gemini_polish_v4")
            report = housekeeping.clean_cache(reclaim=False)
            self.assertEqual((report["removed"]["old_versions"], report["removed"]["unused"]), (1, 1))
            self.assertEqual(set(self._rows()), {"fresh"})
            self.assertEqual(housekeeping.last_cleanup()["removed_entries"], 2)

            class Running:
                def done(self):
                    return False
            with mock.patch.dict("backend.job_manager._active_tasks", {"a-job": Running()}):
                self.assertTrue(housekeeping.busy())
                self.assertEqual(housekeeping.run_daily(), {"skipped": "busy"})
            self.assertFalse(housekeeping.busy())
            with mock.patch("backend.storage_cleaner.clean_temp_storage", return_value={"files_deleted": 0}) as scratch:
                done = housekeeping.run_daily()
            self.assertEqual(scratch.call_args.kwargs, {"max_age_hours": 24})
            self.assertIn("removed", done)
        self.assertFalse(housekeeping.daily_enabled(), "never in the test sandbox")
        # the routes are the administrators' (with user accounts), and answer
        from backend import auth
        for method, path in (("GET", "/api/admin/storage"), ("PUT", "/api/admin/cache"),
                             ("POST", "/api/admin/cache/clean")):
            self.assertTrue(auth.is_admin_path(method, path), path)
        import backend.main as main_mod
        with mock.patch.object(housekeeping, "TEMP_DIR", self.dir / "temp"), \
             mock.patch.object(housekeeping, "DATA_DIR", self.dir):
            overview = asyncio.run(main_mod.admin_storage_overview())
            emptied = asyncio.run(main_mod.admin_cache_clean({"all": True}))
        self.assertIn("cache", overview)
        self.assertEqual(emptied["removed"]["all"], 1)
        print("   The daily pass: OK")

    def test_a_locked_database_does_not_fail_the_cleanup(self):
        print("-> Housekeeping: VACUUM refused ('database is locked'): the entries are removed all the same...")
        import sqlite3
        from unittest import mock
        from backend import housekeeping
        self._put("v4", "gemini_polish_v4")
        with mock.patch.object(self.database, "db_reclaim_space",
                               side_effect=sqlite3.OperationalError("database is locked")):
            report = housekeeping.clean_cache(reclaim=True)
        self.assertEqual((report["removed_entries"], report["disk_returned"], report["reclaimed"]), (1, 0, False))
        self.assertEqual(self._rows(), {})
        print("   A locked database: OK")

    def test_the_storage_overview(self):
        print("-> 💾 Storage: the disk, each user's originals, translations, audiobooks and Library, and the rest...")
        import json
        import sqlite3
        from unittest import mock
        from backend import auth, housekeeping, library_books
        temp, data = self.dir / "temp", self.dir
        c = sqlite3.connect(str(self.dir / "bookapp.db"))
        with c:
            for job_id, owner in (("job-anna", "u-anna"), ("job-admin", ""), ("job-gone-user", "u-gone")):
                c.execute("INSERT INTO jobs (job_id, status, created_at, updated_at, metadata_json) VALUES (?, 'done', 0, 0, ?)",
                          (job_id, json.dumps({"owner": owner})))
        c.close()

        def put(path, size):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"x" * size)
        put(temp / "uploads" / "job-anna" / "book.epub", 1000)
        put(temp / "outputs" / "job-anna" / "book_translated_greek.epub", 2000)
        put(temp / "outputs" / "job-anna" / "book_audiobook_greek.mp3", 5000)
        put(temp / "uploads" / "job-admin" / "a.pdf", 300)
        put(temp / "outputs" / "job-deleted" / "left.pdf", 700)  # a folder without its job
        put(temp / "backups" / "b.zip", 50)
        put(temp / "chunk_1.mp3", 40)
        put(data / "series_insights" / "s1" / "x.pdf", 60)
        with mock.patch.object(housekeeping, "TEMP_DIR", temp), mock.patch.object(housekeeping, "DATA_DIR", data), \
             mock.patch.object(library_books, "usage_by_owner", return_value={"u-anna": 4000}), \
             mock.patch.object(auth, "is_enabled", return_value=True), \
             mock.patch.object(auth, "list_users", return_value=[{"id": "u-anna", "username": "anna"}]):
            o = housekeeping.storage_overview()
        users = {u["kind"] + ":" + u["user"]: u for u in o["users"]}
        self.assertEqual(users["user:anna"], {"user": "anna", "kind": "user", "jobs": 1, "originals": 1000,
                                              "translations": 2000, "audiobooks": 5000, "library": 4000, "total": 12000})
        self.assertEqual(users["admins:"]["originals"], 300, "the administrators' jobs (no owner)")
        self.assertEqual(users["deleted:"]["jobs"], 1, "a user deleted since")
        self.assertEqual(o["users"][0]["user"], "anna", "the largest first")
        # without accounts: one row, every job and the Library in it (owners from a time with accounts too)
        with mock.patch.object(housekeeping, "TEMP_DIR", temp), mock.patch.object(housekeeping, "DATA_DIR", data), \
             mock.patch.object(library_books, "usage_by_owner", return_value={"u-anna": 4000, "": 10}), \
             mock.patch.object(auth, "is_enabled", return_value=False):
            one = housekeeping.storage_overview()
        self.assertEqual([(u["kind"], u["jobs"], u["total"]) for u in one["users"]], [("everyone", 3, 12000 + 300 + 10)])
        self.assertFalse(one["accounts"])
        self.assertEqual((o["other"]["leftovers"], o["other"]["backups"], o["other"]["scratch"],
                          o["other"]["series_insights"]), (700, 50, 40, 60))
        self.assertGreater(o["other"]["database"], 0)
        self.assertTrue(o["accounts"])
        self.assertEqual(o["app_total"], 12000 + 300 + sum(o["other"].values()))
        self.assertEqual(o["cache"]["limits"]["max_days"] >= 0, True)
        self.assertGreater(o["disk"]["total"], 0)
        # library_books.usage_by_owner itself
        with mock.patch.object(library_books, "_load", return_value={"books": {
                "1": {"owner": "u-anna", "size": 10}, "2": {"owner": "u-anna", "size": 5}, "3": {"size": 7}}}):
            self.assertEqual(library_books.usage_by_owner(), {"u-anna": 15, "": 7})
        print("   Storage overview: OK")

    @unittest.skipUnless(__import__("pathlib").Path("docker-compose.yml").is_file(),
                         "docker-compose.yml is not part of the Docker image (checked in the repository's runs)")
    def test_the_containers_log_is_limited(self):
        print("-> docker-compose.yml: the container's log at most 5 files of 20 MB...")
        from pathlib import Path
        compose = Path("docker-compose.yml").read_text(encoding="utf-8")
        self.assertRegex(compose, r'(?s)logging:\s*\n\s*driver: json-file\s*\n\s*options:\s*\n\s*max-size: "20m"\s*\n\s*max-file: "5"')
        print("   The log limit: OK")

    def test_the_page_in_greek_and_english(self):
        print("-> 💾 Storage on the page (Greek and English)...")
        import shutil
        import subprocess
        from pathlib import Path
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js not installed (the Docker image has none; the repository's runs check it)")
        index = Path("frontend/index.html").read_text(encoding="utf-8")
        self.assertRegex(index, r'class="theme-toggle-btn auth-admin-only" id="btn-storage" onclick="openStorageModal\(\)"')
        nav = index[index.index('<nav class="tab-nav"'):index.index("</nav>", index.index('<nav class="tab-nav"'))]
        self.assertNotIn("btn-storage", nav, "the tab bar keeps its rows on a phone (test_frontend_contracts_and_ui 25)")
        self.assertIn('<script src="storage.js?v=', index)
        script = r"""
const fs = require('fs'); const vm = require('vm');
const els = {};
const el = (id) => (els[id] = els[id] || { id, textContent: '', innerHTML: '', value: '', style: {} });
const ctx = vm.createContext({ console, API: '/api', escHtml: (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;'),
  toast: () => {}, parseApiError: async () => '', document: { getElementById: el, activeElement: null }, window: {} });
vm.runInContext(fs.readFileSync('frontend/storage.js', 'utf8'), ctx);
ctx.renderStorage({ accounts: true, app_total: 3 * 1024 ** 2, disk: { total: 500 * 1024 ** 3, free: 120.5 * 1024 ** 3 },
  users: [{ user: '<b>anna</b>', kind: 'user', jobs: 2, originals: 1024, translations: 2 * 1024 ** 2, audiobooks: 0, library: 0, total: 2 * 1024 ** 2 + 1024 },
          { user: '', kind: 'admins', jobs: 1, originals: 0, translations: 0, audiobooks: 0, library: 0, total: 0 },
          { user: '', kind: 'deleted', jobs: 1, originals: 0, translations: 0, audiobooks: 0, library: 0, total: 0 }],
  other: { database: 59 * 1024 ** 2, series_insights: 0, backups: 0, leftovers: 0, scratch: 0 },
  cache: { entries: 12345, bytes: 47.3 * 1024 ** 2, oldest_use: 1700000000, limits: { max_days: 180, max_mb: 500 },
           last_cleanup: { at: 1700000000, removed_entries: 1161 } } });
const assert = require('assert');
assert.ok(els['storage-disk'].textContent.startsWith('Δίσκος: ελεύθερα 120,5 GB από 500 GB · το BookApp πιάνει 3 MB.'), els['storage-disk'].textContent);
const t = els['storage-users'].innerHTML;
assert.ok(t.includes('&lt;b>anna&lt;/b>') && !t.includes('<b>anna'), 'a name is escaped');
assert.ok(t.includes('<td>2 MB</td>') && t.includes('<td>1 KB</td>'), t);
assert.ok(t.includes('<td><span translate="no">&lt;b>anna&lt;/b></span></td>'), 'only a name is kept from translation');
assert.ok(t.includes('<td>(διαχειριστές)</td>') && t.includes('<td>(διαγραμμένος χρήστης)</td>'), 'the words of the page: translated');
assert.ok(els['storage-other'].innerHTML.includes('<span>Βάση δεδομένων: 59 MB</span> · <span>'), els['storage-other'].innerHTML);
assert.ok(els['storage-cache'].textContent.startsWith('12.345 καταχωρίσεις · 47,3 MB · η παλαιότερη χρήση: '), els['storage-cache'].textContent);
assert.strictEqual(els['cache-max-days'].value, '180');
assert.strictEqual(els['cache-max-mb'].value, '500');
assert.ok(els['storage-last'].textContent.includes('αφαιρέθηκαν 1161 καταχωρίσεις'), els['storage-last'].textContent);
// in English
const i18n = vm.createContext({ console, MutationObserver: class { observe() {} }, CustomEvent: class {},
  localStorage: { getItem: () => null, setItem() {} }, navigator: { language: 'el-GR' },
  document: { documentElement: {}, addEventListener() {}, querySelectorAll: () => [], dispatchEvent() {} },
  window: { alert() {}, confirm() { return true; }, prompt() {} }, NodeFilter: {} });
vm.runInContext(fs.readFileSync('frontend/i18n.js', 'utf8') + ';globalThis.I18N = I18N;', i18n);
const en = (s) => i18n.I18N.text(s, 'en');
assert.strictEqual(en(els['storage-disk'].textContent), 'Disk: 120,5 GB free of 500 GB · BookApp takes 3 MB.');
assert.strictEqual(en(els['storage-cache'].textContent).replace(/: .*\.$/, ''), '12.345 entries · 47,3 MB · oldest use');
assert.strictEqual(en('Βάση δεδομένων: 59 MB'), 'Database: 59 MB');
assert.strictEqual(en('🧹 Αφαιρέθηκαν 1.161 καταχωρίσεις (13,4 MB).'), '🧹 1.161 entries removed (13,4 MB).');
assert.strictEqual(en('💾 Χώρος στον δίσκο'), '💾 Disk space');
assert.strictEqual(en('Χώρος'), 'Storage');
for (const s of ['📚 Ανά χρήστη', '🧠 Μνήμη μεταφράσεων (cache)', 'Σβήνονται όσες δεν χρησιμοποιήθηκαν για', 'ημέρες',
  'Μέγιστο μέγεθος', '🧹 Καθαρισμός τώρα', '🗑️ Άδειασμα', '(διαχειριστές)', 'Όλα τα βιβλία', 'Εργασίες', 'Πρωτότυπα',
  'Μεταφράσεις', 'Σύνολο', 'Η μνήμη μεταφράσεων είναι άδεια.', '(διαγραμμένος χρήστης)',
  '0 = χωρίς όριο. Ο έλεγχος γίνεται αυτόματα μία φορά την ημέρα, όταν δεν τρέχει καμία εργασία.',
  'Οι ημέρες είναι από 0 έως 3650 και τα MB από 0 έως 1000000.', 'Τα όρια είναι ακέραιοι αριθμοί (0 = χωρίς όριο).']) {
  assert.ok(!/[Ͱ-Ͽ]/.test(en(s)), 'in English: ' + s + ' -> ' + en(s));
}
// without user accounts: one row, all the books
ctx.renderStorage({ accounts: false, users: [{ user: '', kind: 'everyone', jobs: 7, originals: 1, translations: 0, audiobooks: 0, library: 0, total: 1 }], other: {}, cache: {} });
assert.ok(els['storage-users'].innerHTML.includes('<td>Όλα τα βιβλία</td>'), els['storage-users'].innerHTML);
process.stdout.write('OK');
"""
        out = subprocess.run([node, "-"], input=script, capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.stdout.strip(), "OK", out.stderr[-1500:])
        print("   The page: OK")


if __name__ == "__main__":
    unittest.main()
