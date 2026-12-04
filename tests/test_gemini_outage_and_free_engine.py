"""
test_gemini_outage_and_free_engine.py - An AI translation is Gemini's, or it says it is not.

A user queued 5 books (EPUB -> EPUB, AI Polish) with "Wait for the renewal" chosen. The books finished quicker than
expected and nothing said anything was wrong. What the code did:
- "Wait" covered only the daily limit (DailyQuotaExhaustedError). When Gemini could not answer for any other reason
  (every key at its per-minute limit, 503 overloaded, timeouts, a dropped connection) a batch was handed to Google's
  free engine, silently, in "wait" mode too: only one INFO line in the server log said so.
- "Continue with the free engine" did the same after the daily limit, and the finished book did not say how much.
The old tests asserted the silent hand-off as correct ("dropped segment falls back individually") and only ever
raised the daily-limit error, so they could not see it.

Now, for every AI path (EPUB/DOCX kept as they are, and PDF/TXT/... page by page):
- 'wait': Gemini not answering now is asked again after growing pauses (hours in all), never given to the free
  engine; after the last pause the job stops, resumable (GeminiUnavailableError, not a quota stop);
- 'fallback': asked again briefly, then the free engine, and the finished job says how much of the text and why;
- an answer that is cut short, blocked or unusable: smaller batches first; what still fails goes to the free engine
  in either mode, and the finished job says so;
- a resumed translation still counts what the free engine translated before;
- Session History shows a finished job's warning; the page shows the notes in Greek and English;
- scripts/check_translations.py measures it for books translated before (read-only).
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import sys
sys.path.insert(0, ".")
import asyncio
import json
import re
import shutil
import sqlite3
import subprocess
import tempfile

import unittest
from pathlib import Path
from unittest import mock

import aiohttp

import backend.ai_polisher as ap
import backend.ai_segment_translator as st
from backend.ai_polisher import (
    DailyQuotaExhaustedError, GeminiUnavailableError, free_engine_notes, gemini_outage, record_free_engine,
    wait_out_gemini_outage,
)

OVERLOADED = "Gemini API error (503): The model is overloaded. Please try again later."
PER_MINUTE = "Gemini API error (429): Resource has been exhausted (e.g. check quota)."  # every key's per-minute limit
SHORT = (0.01, 0.01, 0.01)  # the pauses, shortened

def _segments_answer(content):
    blocks = re.findall(r"⟦(\d+)⟧ (.*?)(?=\n\n⟦|\n</TEXT_TO_TRANSLATE>)", content, re.S)
    return "\n\n".join(f"⟦{n}⟧ ΕΛ[{t}]" for n, t in blocks)

class Gemini:
    """A stand-in for _call_gemini_api: fails as told (by call number or by the text asked), else translates."""

    def __init__(self, fail=None, answer=_segments_answer):
        self.calls = 0
        self.fail = fail or (lambda n, content: None)
        self.answer = answer

    async def __call__(self, content, api_key, system, session=None, temperature=0.25, **kw):
        self.calls += 1
        error = self.fail(self.calls, content)
        if isinstance(error, tuple):  # (seconds, error): fails after a while
            await asyncio.sleep(error[0])
            error = error[1]
        if error is not None:
            raise error
        return self.answer(content)

class FreeEngine:
    def __init__(self):
        self.texts = []

    async def __call__(self, text, *a, **k):
        self.texts.append(text)
        return f"FREE[{text}]"

class TestOutageRecognised(unittest.TestCase):

    def test_what_is_an_outage(self):
        print("-> Gemini not answering now, told apart from the daily limit and from a bad answer...")
        for e in (RuntimeError(OVERLOADED), RuntimeError(PER_MINUTE), RuntimeError("Model gemini-2.5-flash timed out after 45s."),
                  asyncio.TimeoutError(), aiohttp.ClientConnectionError("Cannot connect to host"),
                  RuntimeError("Gemini API error (500): Internal error"), RuntimeError("All Gemini candidate models failed."),
                  ConnectionResetError("Connection reset by peer")):
            self.assertTrue(gemini_outage(e), repr(e))
        for e in (DailyQuotaExhaustedError("quota"), PermissionError("API key not valid"),
                  ap._ContentBlockedError("SAFETY"), ap._TruncatedOutputError("MAX_TOKENS"),
                  ap._BadAnswerError("Unusable translation answer: untranslated (unavailable)"),
                  RuntimeError("Gemini API error (400): Request contains an invalid argument."), ValueError("bad page range")):
            self.assertFalse(gemini_outage(e), repr(e))
        self.assertEqual(ap.free_engine_reason(DailyQuotaExhaustedError("q")), "quota")
        self.assertEqual(ap.free_engine_reason(RuntimeError(OVERLOADED)), "unavailable")
        self.assertEqual(ap.free_engine_reason(ap._ContentBlockedError("SAFETY")), "answers")
        self.assertEqual(ap.free_engine_reason(None), "answers")
        print("   Outages recognised: OK")

    def test_wait_asks_again_and_never_gives_up_to_the_free_engine(self):
        print("-> 'Wait': asked again after growing pauses; after the last one a resumable stop...")
        slept, told = [], []

        async def no_sleep(s):
            slept.append(s)

        async def flaky_then_fine(results=[RuntimeError(OVERLOADED), RuntimeError(PER_MINUTE), "ΕΛ"]):  # noqa: B006
            r = results.pop(0)
            if isinstance(r, Exception):
                raise r
            return r

        with mock.patch.object(ap, "GEMINI_OUTAGE_WAITS", (30, 60, 120)), mock.patch("asyncio.sleep", new=no_sleep):
            self.assertEqual(asyncio.run(wait_out_gemini_outage(flaky_then_fine, "wait", told.append)), "ΕΛ")
            self.assertEqual((slept, told), ([30, 60], [30, 60]))

            async def never():
                raise RuntimeError(OVERLOADED)
            slept.clear()
            with self.assertRaises(GeminiUnavailableError) as cm:
                asyncio.run(wait_out_gemini_outage(never, "wait"))
            self.assertEqual(slept, [30, 60, 120], "every pause waited")
            self.assertIn("None of the text was given to the free engine: press Resume", str(cm.exception))

            # 'fallback': a short wait, then the error itself (the caller gives that text to the free engine)
            slept.clear()
            with mock.patch.object(ap, "GEMINI_OUTAGE_WAITS_FALLBACK", (15, 45)):
                with self.assertRaises(RuntimeError) as cm:
                    asyncio.run(wait_out_gemini_outage(never, "fallback"))
            self.assertNotIsInstance(cm.exception, GeminiUnavailableError)
            self.assertEqual(slept, [15, 45])

            # not an outage: at once, no pause (the daily limit has its own stop; a bad answer is split by the caller)
            for error in (DailyQuotaExhaustedError("q"), ap._ContentBlockedError("SAFETY"), PermissionError("key")):
                slept.clear()

                async def bad(e=error):
                    raise e
                with self.assertRaises(type(error)):
                    asyncio.run(wait_out_gemini_outage(bad, "wait"))
                self.assertEqual(slept, [], repr(error))
        self.assertEqual(len(ap.GEMINI_OUTAGE_WAITS) and round(sum(ap.GEMINI_OUTAGE_WAITS) / 3600), 6, "hours, not minutes")
        print("   'Wait' waits: OK")

    def test_the_finished_jobs_notes(self):
        print("-> What the finished job says...")
        self.assertEqual(free_engine_notes({}), [])
        self.assertEqual(free_engine_notes({"chars": 1000}), [], "Gemini translated all of it: nothing to say")
        report = {"chars": 10000}
        record_free_engine(report, 600, "quota", parts=3)
        record_free_engine(report, 30, "answers")
        self.assertEqual(free_engine_notes(report), [
            "The free engine (Google), not Gemini, translated 6.3% of the text (4 passages).",
            "The Gemini keys reached their daily limit, and continuing with the free engine was chosen.",
            "Gemini's answers for some passages were unusable (cut short, blocked or incomplete)."])
        report = {"chars": 1000}
        record_free_engine(report, 400, "unavailable", parts=7)
        self.assertEqual(free_engine_notes(report)[0], "The free engine (Google), not Gemini, translated 40% of the text (7 passages).")
        self.assertEqual(free_engine_notes(report)[1], "Gemini was not answering (per-minute limit, overload or connection).")
        tiny = {"chars": 10 ** 7}
        record_free_engine(tiny, 11, "answers")
        self.assertIn("translated 0.1% of the text (1 passages)", free_engine_notes(tiny)[0], "a little is never 0%")
        record_free_engine(None, 50, "quota")  # no report: nothing breaks
        print("   The notes: OK")

class TestBooksKeptAsTheyAre(unittest.TestCase):
    """EPUB -> EPUB and DOCX -> DOCX with AI Polish: translate_segments_with_gemini (the user's queue)."""

    def run_segments(self, segs, gemini, behavior, **kw):
        free, report = FreeEngine(), {}
        with mock.patch("backend.ai_polisher._call_gemini_api", new=gemini), \
             mock.patch.object(ap, "GEMINI_OUTAGE_WAITS", SHORT), mock.patch.object(ap, "GEMINI_OUTAGE_WAITS_FALLBACK", (0.01,)):
            out = asyncio.run(st.translate_segments_with_gemini(segs, "english", "greek", "k", quota_behavior=behavior,
                                                                fallback_translate=free, report=report, **kw))
        return out, free, report

    def test_wait_waits_out_an_outage(self):
        print("-> EPUB/DOCX, 'wait': Gemini overloaded twice, then answers: all of it Gemini's...")
        told = []
        gemini = Gemini(fail=lambda n, c: RuntimeError(OVERLOADED if n == 1 else PER_MINUTE) if n <= 2 else None)
        out, free, report = self.run_segments(["Chapter One", "It was a dark night."], gemini, "wait", on_wait=told.append)
        self.assertEqual(out, ["ΕΛ[Chapter One]", "ΕΛ[It was a dark night.]"])
        self.assertEqual(free.texts, [], "nothing given to the free engine")
        self.assertEqual(len(told), 2, "the job's step says it waits")
        self.assertEqual(free_engine_notes(report), [])
        self.assertEqual(report["chars"], len("Chapter One") + len("It was a dark night."))
        print("   Waited, Gemini translated: OK")

    def test_wait_stops_rather_than_hand_over(self):
        print("-> EPUB/DOCX, 'wait': Gemini never answers: a resumable stop, the free engine never asked...")
        free = FreeEngine()
        with mock.patch("backend.ai_polisher._call_gemini_api", new=Gemini(fail=lambda n, c: RuntimeError(OVERLOADED))), \
             mock.patch.object(ap, "GEMINI_OUTAGE_WAITS", SHORT):
            with self.assertRaises(GeminiUnavailableError):
                asyncio.run(st.translate_segments_with_gemini(["A", "B"], "english", "greek", "k", quota_behavior="wait",
                                                              fallback_translate=free))
        self.assertEqual(free.texts, [])
        print("   Stopped, nothing handed over: OK")

    def test_fallback_hands_over_and_says_so(self):
        print("-> EPUB/DOCX, 'fallback': overloaded, or the daily limit: the free engine, and the job is told...")
        out, free, report = self.run_segments(["A", "B"], Gemini(fail=lambda n, c: RuntimeError(OVERLOADED)), "fallback")
        self.assertEqual(out, ["FREE[A]", "FREE[B]"])
        self.assertEqual(report["reasons"], {"unavailable": 2})
        self.assertEqual(free_engine_notes(report)[1], "Gemini was not answering (per-minute limit, overload or connection).")
        out, free, report = self.run_segments(["A", "B"], Gemini(fail=lambda n, c: DailyQuotaExhaustedError("q")), "fallback")
        self.assertEqual(out, ["FREE[A]", "FREE[B]"])
        self.assertEqual(report, {"chars": 2, "free_chars": 2, "free_parts": 2, "reasons": {"quota": 2}})
        self.assertIn("100% of the text (2 passages)", free_engine_notes(report)[0])
        print("   Handed over and said: OK")

    def test_the_daily_limit_with_wait(self):
        print("-> EPUB/DOCX, 'wait', the daily limit: the job stops for the renewal, as before...")
        free = FreeEngine()
        with mock.patch("backend.ai_polisher._call_gemini_api", new=Gemini(fail=lambda n, c: DailyQuotaExhaustedError("q"))):
            with self.assertRaises(DailyQuotaExhaustedError):
                asyncio.run(st.translate_segments_with_gemini(["A"], "english", "greek", "k", quota_behavior="wait",
                                                              fallback_translate=free))
        self.assertEqual(free.texts, [])
        print("   The daily limit: OK")

    def test_a_bad_answer_is_split_then_told(self):
        print("-> EPUB/DOCX: a blocked answer is asked again in halves; a passage Gemini drops goes to the free engine, told...")
        # the whole batch blocked; each half answers
        blocked_once = Gemini(fail=lambda n, c: ap._ContentBlockedError("SAFETY") if n == 1 else None)
        out, free, report = self.run_segments(["One.", "Two.", "Three.", "Four."], blocked_once, "wait")
        self.assertEqual(out, ["ΕΛ[One.]", "ΕΛ[Two.]", "ΕΛ[Three.]", "ΕΛ[Four.]"])
        self.assertEqual((free.texts, blocked_once.calls), ([], 3), "two halves, nothing handed over")
        # one passage Gemini leaves out of its answer, also when asked again: that one alone, in 'wait' too, and the
        # job says so
        drops_two = Gemini(answer=lambda c: re.sub(r"⟦\d+⟧ ΕΛ\[Two\.\]", "", _segments_answer(c)))
        out, free, report = self.run_segments(["One.", "Two.", "Three."], drops_two, "wait")
        self.assertEqual(out, ["ΕΛ[One.]", "FREE[Two.]", "ΕΛ[Three.]"])
        self.assertEqual(report["reasons"], {"answers": 4})
        self.assertEqual(free_engine_notes(report)[1],
                         "Gemini's answers for some passages were unusable (cut short, blocked or incomplete).")
        print("   Split, then told: OK")

    def test_the_stand_in_for_google_does_not_wait(self):
        print("-> Without AI, Gemini standing in for a refusing Google: unchanged, no pauses...")
        src = Path("backend/translator.py").read_text(encoding="utf-8")
        call = src[src.index("out = await translate_segments_with_gemini("):]
        call = call[:call.index(")\n")]
        self.assertIn('quota_behavior="fallback"', call)
        self.assertIn("outage_waits=()", call, "a stand-in: the free engines keep the text, at once")
        slept = []

        async def no_sleep(s):
            slept.append(s)

        async def leave_out(_t):
            return ""
        with mock.patch("backend.ai_polisher._call_gemini_api", new=Gemini(fail=lambda n, c: RuntimeError(OVERLOADED))), \
             mock.patch("asyncio.sleep", new=no_sleep):
            out = asyncio.run(st.translate_segments_with_gemini(["A"], "english", "greek", "k", quota_behavior="fallback",
                                                                fallback_translate=leave_out, outage_waits=()))
        self.assertEqual((out, slept), ([""], []))
        print("   The stand-in: OK")

def _pages_answer(content):
    body = content.split("<TEXT_TO_TRANSLATE>")[-1].split("</TEXT_TO_TRANSLATE>")[0]
    pages = re.findall(r"=== PAGE (\d+) ===", body)
    return "\n\n".join(f"=== PAGE {n} ===\nΑυτή είναι η ελληνική μετάφραση της σελίδας {n}." for n in pages)

class TestPagesOfABook(unittest.TestCase):
    """PDF, TXT, EPUB -> PDF ...: translate_and_polish_direct_with_gemini."""

    def setUp(self):
        from backend.job_manager import create_job, update_job
        self.dir = Path(tempfile.mkdtemp(prefix="bookapp_direct_"))
        self.src = self.dir / "test_direct_book.txt"
        self.src.write_text("\n".join(f"=== PAGE {n} ===\nThis is page {n} of the story, where the night was dark and "
                                      f"the wind was cold." for n in range(1, 5)), encoding="utf-8")
        self.out = self.dir / "test_direct_book_translated_greek.txt"
        self.job = create_job(str(self.src), self.src.name, "txt")
        update_job(self.job.job_id, mode="translate")

    def tearDown(self):
        from backend.job_manager import cleanup_test_jobs
        cleanup_test_jobs()
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_direct(self, gemini, behavior, report=None):
        free = FreeEngine()
        with mock.patch("backend.ai_polisher._call_gemini_api", new=gemini), \
             mock.patch("backend.translator._translate_with_retry", new=free), \
             mock.patch.object(ap, "GEMINI_OUTAGE_WAITS", SHORT), mock.patch.object(ap, "GEMINI_OUTAGE_WAITS_FALLBACK", (0.01,)):
            res = asyncio.run(ap.translate_and_polish_direct_with_gemini(
                job_id=self.job.job_id, file_path=str(self.src), file_type="txt", source_lang="english",
                target_lang="greek", output_path=str(self.out), api_key="AQ.TestKey", quota_behavior=behavior,
                report=report))
        return res, free

    def test_wait_waits_out_an_outage(self):
        print("-> Pages, 'wait': per-minute limit on every key twice, then answers: all of it Gemini's...")
        report = {}
        res, free = self.run_direct(Gemini(fail=lambda n, c: RuntimeError(PER_MINUTE) if n <= 2 else None,
                                           answer=_pages_answer), "wait", report)
        text = Path(res).read_text(encoding="utf-8")
        self.assertIn("ελληνική μετάφραση της σελίδας 4", text)
        self.assertEqual(free.texts, [], "nothing given to the free engine")
        self.assertEqual(free_engine_notes(report), [])
        self.assertGreater(report["chars"], 200)
        print("   Waited, Gemini translated: OK")

    def test_wait_stops_rather_than_hand_over(self):
        print("-> Pages, 'wait': Gemini never answers: a resumable stop, the free engine never asked...")
        with self.assertRaises(GeminiUnavailableError):
            self.run_direct(Gemini(fail=lambda n, c: RuntimeError(OVERLOADED), answer=_pages_answer), "wait", {})
        print("   Stopped: OK")

    def test_wait_and_a_timed_out_page(self):
        print("-> Pages, 'wait': a request that timed out is split, and halves that time out make the batch wait...")
        # the first two requests time out (the batch, then its first half): the batch waits, then Gemini answers
        report = {}
        res, free = self.run_direct(
            Gemini(fail=lambda n, c: RuntimeError("Model gemini-2.5-flash timed out after 60s.") if n <= 2 else None,
                   answer=_pages_answer), "wait", report)
        self.assertEqual(free.texts, [], "a timed-out half never went to the free engine in 'wait'")
        self.assertIn("ελληνική μετάφραση της σελίδας 1", Path(res).read_text(encoding="utf-8"))
        print("   Timeouts: OK")

    def test_fallback_hands_over_and_says_so(self):
        print("-> Pages, 'fallback': Gemini overloaded: the free engine, and the job is told...")
        report = {}
        res, free = self.run_direct(Gemini(fail=lambda n, c: RuntimeError(OVERLOADED), answer=_pages_answer),
                                    "fallback", report)
        self.assertEqual(len(free.texts), 4, "the four pages")
        self.assertEqual(report["reasons"], {"unavailable": report["free_chars"]})
        self.assertEqual(report["free_chars"], report["chars"])
        self.assertIn("translated 100% of the text (4 passages)", free_engine_notes(report)[0])
        print("   Handed over and said: OK")

    def test_a_resumed_translation_still_counts_it(self):
        print("-> Pages: stopped half-way, then resumed: what the free engine did before is still told...")
        self.src.write_text("\n".join(f"=== PAGE {n} ===\nThis is page {n} of the story, where the night was dark and "
                                      f"the wind was cold." for n in range(1, 7)), encoding="utf-8")  # two batches

        def first_run(n, content):
            if any(f"=== PAGE {k} ===" in content for k in (1, 2, 3)):
                return ap._ContentBlockedError("SAFETY")  # batch 1: blocked to the last page, all of it the free engine's
            if "=== PAGE 4 ===" in content:
                return (0.5, PermissionError("API key not valid"))  # the job stops here, once batch 1 is saved
            return None

        with self.assertRaises(PermissionError):
            self.run_direct(Gemini(fail=first_run, answer=_pages_answer), "fallback", {})
        cp = json.loads((self.out.parent / ".direct_ai_checkpoint.json").read_text(encoding="utf-8"))
        self.assertEqual(list(cp["free"]), ["0"], "the checkpoint keeps what the free engine did")
        report = {}
        _, free = self.run_direct(Gemini(answer=_pages_answer), "fallback", report)
        self.assertEqual(free.texts, [], "the resumed run: batch 1 from the checkpoint, batch 2 Gemini's")
        self.assertEqual(report["reasons"], {"answers": report["free_chars"]})
        self.assertIn("(3 passages)", free_engine_notes(report)[0], "batch 1's three pages")
        print("   Resumed and still told: OK")

class TestTheFinishedJob(unittest.TestCase):

    def _epub(self, path):
        from ebooklib import epub
        book = epub.EpubBook()
        book.set_identifier("id-free-engine")
        book.set_title("Keeper")
        book.set_language("en")
        ch = epub.EpubHtml(title="C1", file_name="c1.xhtml", lang="en")
        ch.content = ("<html><body><h1>Chapter One</h1><p>The keeper climbed the stairs.</p>"
                      "<p>The light turned all night.</p></body></html>")
        book.add_item(ch)
        book.spine = ["nav", ch]
        book.add_item(epub.EpubNcx())
        book.add_item(epub.EpubNav())
        epub.write_epub(str(path), book, {})

    def _run(self, behavior, gemini):
        import backend.main as main_mod
        from backend.job_manager import create_job, get_job, update_job
        job = create_job("", "test_free_engine_book.epub", "epub")
        src = self.dir / "test_free_engine_book.epub"
        self._epub(src)
        out = str(main_mod._job_output_dir(job.job_id) / "test_free_engine_book_translated_greek.txt")
        update_job(job.job_id, output_format="epub", layout_mode="standard", status="running", mode="translate",
                   quota_behavior=behavior)
        free = FreeEngine()
        with mock.patch("backend.ai_polisher._call_gemini_api", new=gemini), \
             mock.patch("backend.translator._translate_with_retry", new=free), \
             mock.patch.object(ap, "GEMINI_OUTAGE_WAITS", SHORT), mock.patch.object(ap, "GEMINI_OUTAGE_WAITS_FALLBACK", (0.01,)), \
             mock.patch("backend.gemini_key_pool.resolve_gemini_api_key", return_value="test-key"), \
             mock.patch("backend.parsers.detect_is_graphic_novel", return_value={"is_comic": False, "is_scanned": False}), \
             mock.patch("backend.main._start_suggestions_check"):
            asyncio.run(main_mod._run_translation(job.job_id, str(src), "epub", "english", "greek", out, True, None,
                                                  behavior))
        return get_job(job.job_id), free

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="bookapp_finished_"))

    def tearDown(self):
        from backend.job_manager import cleanup_test_jobs
        cleanup_test_jobs()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_fallback_the_book_says_it(self):
        print("-> The user's case, 'fallback': EPUB -> EPUB with AI, Gemini overloaded: the finished book says so...")
        j, free = self._run("fallback", Gemini(fail=lambda n, c: RuntimeError(OVERLOADED)))
        self.assertEqual(j.status, "done", j.error)
        self.assertTrue(free.texts)
        self.assertTrue(j.current_step.startswith("⚠️ "), j.current_step)
        self.assertIn("The free engine (Google), not Gemini, translated 100% of the text (4 passages).", j.current_step)
        self.assertIn("Gemini was not answering (per-minute limit, overload or connection).", j.current_step)
        # Session History shows it on the book's line
        import backend.main as main_mod
        row = next(r for r in asyncio.run(main_mod.all_jobs(include_tests=True)) if r["job_id"] == j.job_id)
        self.assertEqual(row["note"], j.current_step)
        print("   The finished book says it: OK")

    def test_wait_the_book_stops_resumable(self):
        print("-> The user's case, 'wait': Gemini never answers: the book stops, resumable, nothing from the free engine...")
        from backend.job_manager import is_quota_stop, is_resumable
        j, free = self._run("wait", Gemini(fail=lambda n, c: RuntimeError(OVERLOADED)))
        self.assertEqual(free.texts, [])
        self.assertEqual(j.status, "error")
        self.assertIn("None of the text was given to the free engine: press Resume", j.error)
        self.assertFalse(is_quota_stop(j), "not mistaken for the daily limit")
        self.assertTrue(is_resumable(j))
        print("   Stopped, resumable: OK")

    def test_ai_polish_without_a_key_says_so(self):
        print("-> AI Polish ticked, no Gemini key (Basic mode's default): the free engine translates and the book says so...")
        import backend.main as main_mod
        from backend.job_manager import create_job, get_job, update_job
        job = create_job("", "test_no_key_book.epub", "epub")
        src = self.dir / "test_no_key_book.epub"
        self._epub(src)
        out = str(main_mod._job_output_dir(job.job_id) / "test_no_key_book_translated_greek.txt")
        update_job(job.job_id, output_format="epub", layout_mode="standard", status="running", mode="translate",
                   quota_behavior="fallback")
        free = FreeEngine()
        with mock.patch("backend.format_preserver._translate_with_retry", new=free), \
             mock.patch("backend.gemini_key_pool.resolve_gemini_api_key", return_value=None), \
             mock.patch("backend.parsers.detect_is_graphic_novel", return_value={"is_comic": False, "is_scanned": False}), \
             mock.patch("backend.main._start_suggestions_check"):
            asyncio.run(main_mod._run_translation(job.job_id, str(src), "epub", "english", "greek", out, True, None,
                                                  "fallback"))
        j = get_job(job.job_id)
        self.assertEqual(j.status, "done", j.error)
        self.assertTrue(free.texts)
        self.assertIn("AI Polish was on, but there was no Gemini key: the free engine (Google) translated it.",
                      j.current_step)
        print("   No key, said: OK")

    def test_gemini_answers_nothing_to_say(self):
        print("-> Gemini translated all of it: no note...")
        j, free = self._run("wait", Gemini())
        self.assertEqual((j.status, free.texts), ("done", []))
        self.assertFalse(j.current_step.startswith("⚠"), j.current_step)
        import backend.main as main_mod
        row = next(r for r in asyncio.run(main_mod.all_jobs(include_tests=True)) if r["job_id"] == j.job_id)
        self.assertEqual(row["note"], "")
        print("   No note: OK")

def _balloons_answer(content):
    drafts = content.split("<DRAFT_TO_POLISH>")[-1]
    return "\n\n".join(f"⟦{n}⟧ Ωραία: {t.strip()}" for n, t in re.findall(r"⟦(\d+)⟧ (.*?)(?=\n\n⟦|\n</DRAFT_TO_POLISH>)",
                                                                       drafts, re.S))


class TestComics(unittest.TestCase):
    """A digital comic's balloons: the free engine writes a draft and Gemini polishes it. A page Gemini did not polish
    kept the draft without a word, also with 'wait'."""
    KEY = "AQ.Ab8RealKeyExample"
    BALLOONS = [{"source": "Look out!", "draft": "Πρόσεχε!"}, {"source": "Run!", "draft": "Τρέξε!"}]

    def polish(self, gemini, behavior, **kw):
        import backend.comic_translator as ct
        report = {}
        with mock.patch("backend.ai_polisher._call_gemini_api", new=gemini), \
             mock.patch.object(ap, "is_gemini_quota_exhausted", return_value=False), \
             mock.patch.object(ap, "GEMINI_OUTAGE_WAITS", SHORT), mock.patch.object(ap, "GEMINI_OUTAGE_WAITS_FALLBACK", (0.01,)):
            out = asyncio.run(ct._ai_polish_comic_balloons([dict(b) for b in self.BALLOONS], self.KEY, "greek", behavior,
                                                           report=report, **kw))
        return out, report

    def test_the_polish_waits_and_says_what_kept_the_draft(self):
        print("-> Comics: Gemini overloaded waits ('wait'), keeps the drafts and says so ('fallback')...")
        told = []
        out, report = self.polish(Gemini(fail=lambda n, c: RuntimeError(OVERLOADED) if n <= 2 else None,
                                         answer=_balloons_answer), "wait", on_wait=told.append)
        self.assertEqual(out, ["Ωραία: Πρόσεχε!", "Ωραία: Τρέξε!"])
        self.assertEqual((len(told), free_engine_notes(report)), (2, []), "waited twice, then Gemini's")
        with self.assertRaises(GeminiUnavailableError):
            self.polish(Gemini(fail=lambda n, c: RuntimeError(OVERLOADED)), "wait")
        out, report = self.polish(Gemini(fail=lambda n, c: RuntimeError(OVERLOADED)), "fallback")
        self.assertEqual(out, ["Πρόσεχε!", "Τρέξε!"], "the free engine's drafts")
        self.assertEqual(report["reasons"], {"unavailable": len("Look out!") + len("Run!")})
        # one balloon left out of Gemini's answer: that one keeps its draft, in 'wait' too, and it is said
        out, report = self.polish(Gemini(answer=lambda c: _balloons_answer(c).split("\n\n")[0]), "wait")
        self.assertEqual(out, ["Ωραία: Πρόσεχε!", "Τρέξε!"])
        self.assertEqual(report["reasons"], {"answers": len("Run!")})
        print("   Comic polish: OK")

    def test_a_page_keeps_its_drafts_only_with_a_note(self):
        print("-> Comics: a page the polish failed on keeps the drafts, the report says so; 'wait' stops the job...")
        import pymupdf
        import backend.comic_translator as ct
        greek = {"Look out!": "Πρόσεχε!", "Run!": "Τρέξε!"}

        async def free(text, *_a, **_k):
            return greek[text]

        def page_run(polish):
            doc = pymupdf.open()
            page = doc.new_page(width=400, height=300)
            clusters = [{"text": t, "rect": pymupdf.Rect(20, 20 + 80 * i, 200, 70 + 80 * i),
                         "original_boxes": [pymupdf.Rect(20, 20 + 80 * i, 200, 70 + 80 * i)]}
                        for i, t in enumerate(greek)]
            report = {}
            with mock.patch.object(ct, "_translate_with_retry", free), \
                 mock.patch.object(ct._translator, "google_is_refusing", lambda: False), \
                 mock.patch.object(ct, "_ai_polish_comic_balloons", polish):
                out = asyncio.run(ct._translate_page_vector(page, clusters, "english", "greek",
                                                            ct._get_comic_font_path(), api_key=self.KEY, report=report))
            return out, report
        out, report = page_run(mock.AsyncMock(side_effect=ap._ContentBlockedError("SAFETY")))
        self.assertEqual(out, ["Πρόσεχε!", "Τρέξε!"])
        self.assertEqual(report, {"chars": 13, "free_chars": 13, "free_parts": 2, "reasons": {"answers": 13}})
        self.assertIn("translated 100% of the text (2 passages)", free_engine_notes(report)[0])
        with self.assertRaises(GeminiUnavailableError):
            page_run(mock.AsyncMock(side_effect=GeminiUnavailableError("silent for hours")))
        out, report = page_run(mock.AsyncMock(return_value=["Ωραία: Πρόσεχε!", "Ωραία: Τρέξε!"]))
        self.assertEqual((out, free_engine_notes(report)), (["Ωραία: Πρόσεχε!", "Ωραία: Τρέξε!"], []))
        src = Path("backend/comic_translator.py").read_text(encoding="utf-8")
        self.assertIn("notes.extend(free_engine_notes(polish_report))", src, "the finished comic says it")
        self.assertIn("quota_behavior=quota_behavior, report=polish_report, on_wait=_waiting", src)
        print("   Comic pages: OK")


PARAGRAPH = ("Ο φύλακας του φάρου ανέβαινε κάθε βράδυ τις στενές σκάλες πριν δύσει ο ήλιος, και από την κορυφή "
             "έβλεπε τις βάρκες των ψαράδων να γυρίζουν μία μία στο γκρίζο νερό. ")


def _polish_answer(content):
    body = content.split("<TEXT_TO_POLISH>")[-1].split("</TEXT_TO_POLISH>")[0]
    body = body.split("<DRAFT_TO_POLISH>")[-1].split("</DRAFT_TO_POLISH>")[0] if "<DRAFT_TO_POLISH>" in body else body
    return "ΕΠΙΜΕΛΗΜΕΝΟ " + body.strip()


class TestAudiobookPolish(unittest.TestCase):
    """AI Polish for spoken audio (numbers in words, foreign names in Greek letters): when Gemini did not answer, a part
    was read as written without a word, also with 'wait'; a daily limit inside a split half was swallowed."""
    LONG = "\n\n".join([PARAGRAPH * 3] * 12)  # unpaginated, over 4,000 characters: the chunk path
    SHORT = PARAGRAPH * 2                       # the one-request path

    def polish(self, text, gemini, behavior, waits=True):
        report = {}
        with mock.patch("backend.ai_polisher._call_gemini_api", new=gemini), \
             mock.patch.object(ap, "GEMINI_OUTAGE_WAITS", SHORT), mock.patch.object(ap, "GEMINI_OUTAGE_WAITS_FALLBACK", (0.01,)), \
             mock.patch.object(ap, "_TRANSIENT_RETRY_DELAY", 0.01):
            out = asyncio.run(ap.polish_text_with_gemini(text, api_key="AQ.TestKey", style="audiobook",
                                                         quota_behavior=behavior, report=report,
                                                         wait_out_outages=waits))
        return out, report

    def test_wait_waits_and_fallback_says_what_is_read_as_written(self):
        print("-> Audiobook polish: 'wait' waits for Gemini; 'fallback' reads as written and says so...")
        for text in (self.LONG, self.SHORT):
            out, report = self.polish(text, Gemini(fail=lambda n, c: RuntimeError(OVERLOADED) if n <= 2 else None,
                                                   answer=_polish_answer), "wait")
            self.assertIn("ΕΠΙΜΕΛΗΜΕΝΟ", out, "waited, then Gemini's")
            self.assertEqual(ap.polish_notes(report), [])
            with self.assertRaises(GeminiUnavailableError):
                self.polish(text, Gemini(fail=lambda n, c: RuntimeError(OVERLOADED)), "wait")
            out, report = self.polish(text, Gemini(fail=lambda n, c: RuntimeError(OVERLOADED)), "fallback")
            self.assertNotIn("ΕΠΙΜΕΛΗΜΕΝΟ", out, "read as written (it failed the audiobook before)")
            self.assertEqual(ap.polish_notes(report), [
                "100% of the text is read as written, without AI Polish for spoken audio, because Gemini was not answering"])
        print("   Waited / read as written, said: OK")

    def test_a_split_half_never_hides_the_daily_limit(self):
        print("-> Audiobook polish: a half that met the daily limit stops 'wait' (it was kept as written)...")
        def fail(n, content):
            if n == 1:
                return ap._ContentBlockedError("SAFETY")  # the chunk blocked: asked again in halves
            return DailyQuotaExhaustedError("quota") if n == 2 else None
        with self.assertRaises(DailyQuotaExhaustedError):
            self.polish(self.LONG, Gemini(fail=fail, answer=_polish_answer), "wait")
        # one paragraph Gemini blocks whenever it is sent: the pieces around it are polished (it is asked in smaller and
        # smaller halves), that one is read as written and counted
        text = "\n\n".join([PARAGRAPH * 3] * 6 + ["Ο ΜΠΛΟΚ φύλακας μιλούσε στη θάλασσα όλη τη νύχτα."] + [PARAGRAPH * 3] * 6)
        out, report = self.polish(text, Gemini(fail=lambda n, c: ap._ContentBlockedError("SAFETY") if "ΜΠΛΟΚ" in c
                                               else None, answer=_polish_answer), "wait")
        self.assertIn("ΕΠΙΜΕΛΗΜΕΝΟ", out)
        notes = ap.polish_notes(report)
        self.assertEqual(len(notes), 1)
        self.assertTrue(notes[0].endswith("% of the text is read as written, without AI Polish for spoken audio, "
                                          "because Gemini's answers were unusable"), notes)
        print("   Halves: OK")

    def test_the_other_callers_as_before(self):
        print("-> The editor's polish and the 2nd pass: as before (one more try, no hours of waiting)...")
        gemini = Gemini(fail=lambda n, c: RuntimeError(OVERLOADED))
        with self.assertRaises(RuntimeError) as cm:
            self.polish(self.LONG, gemini, "wait", waits=False)
        self.assertNotIsInstance(cm.exception, GeminiUnavailableError)
        self.assertEqual(gemini.calls, 2, "one more try after a short pause, as before")

    def test_the_editors_polish_says_what_it_left(self):
        print("-> The editor's ✨ AI Polish: a part Gemini did not answer stays as it was, and the result says so...")
        import backend.main as main_mod
        from backend.job_manager import get_job
        left = {"share": 4}

        async def polish(*, text, report=None, **kw):
            report["chars"] = len(text)
            if left["share"]:
                record_free_engine(report, len(text) // left["share"], "unavailable")
            return "ΕΠΙΜΕΛΗΜΕΝΟ " + text
        text = "Ο φύλακας του φάρου ανέβαινε κάθε βράδυ τις στενές σκάλες. " * 8
        with mock.patch("backend.ai_polisher.polish_text_with_gemini", new=polish), \
             mock.patch("backend.gemini_key_pool.resolve_gemini_api_key", return_value="test-key"):
            res = asyncio.run(main_mod.polish_translation(main_mod.PolishRequest(text=text, style="formal")))
            self.assertEqual(res["note"], "AI Polish left 25% of the text as it was, because Gemini was not answering.")
            self.assertEqual(get_job(res["job_id"]).current_step, "⚠️ " + res["note"], "Session History shows it")
            left["share"] = 0
            res = asyncio.run(main_mod.polish_translation(main_mod.PolishRequest(text=text, style="formal")))
        self.assertEqual((res["note"], get_job(res["job_id"]).current_step), ("", "AI Polishing complete!"))
        app = Path("frontend/app.js").read_text(encoding="utf-8")
        self.assertIn("if (data.note) toast(`⚠️ ${data.note}`, 'warning');", app, "the page says it instead of 'complete'")
        print("   The editor's polish: OK")

    def test_the_audiobook_reads_the_report(self):
        print("-> The audiobook: waits for Gemini, its last step says what was read as written...")
        src = Path("backend/tts_engine.py").read_text(encoding="utf-8")
        call = src[src.index("raw_text = await polish_text_with_gemini("):]
        call = call[:call.index("\n            )")]
        for part in ("report=polish_report", "wait_out_outages=True", "on_wait=lambda seconds"):
            self.assertIn(part, call)
        self.assertIn("notices = list(retired_notices) + polish_notices + polish_notes(polish_report)", src)
        self.assertIn('"AI Polish for spoken audio was on, but there was no Gemini key: "', src)
        report = {"chars": 1000}
        record_free_engine(report, 63, "quota")
        record_free_engine(report, 7, "answers")
        self.assertEqual(ap.polish_notes(report), [
            "6.3% of the text is read as written, without AI Polish for spoken audio, because the Gemini keys reached their daily limit",
            "0.7% of the text is read as written, without AI Polish for spoken audio, because Gemini's answers were unusable"])
        print("   The audiobook: OK")


def _scanned_pdf(path, pages):
    import io
    import pymupdf
    from PIL import Image
    doc = pymupdf.open()
    for n in range(pages):
        buf = io.BytesIO()
        Image.new("RGB", (300, 420), (160 + 20 * n, 160 + 20 * n, 160 + 20 * n)).save(buf, "JPEG")
        doc.new_page(width=300, height=420).insert_image(pymupdf.Rect(0, 0, 300, 420), stream=buf.getvalue())
    doc.save(str(path))
    doc.close()
    return path


class TestScannedImages(unittest.TestCase):
    """Gemini Vision reads a scanned book's pages before the translation, and a scanned comic's balloons. With 'wait'
    a page Gemini did not answer (per-minute limits, overloaded) stopped the book after two tries a few seconds apart
    (the queue moved on), or left the comic's page untranslated. Now they wait like the rest of the work."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="bookapp_scans_"))

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_a_scanned_book_waits_for_gemini(self):
        print("-> A scanned book's pages: 'wait' waits for Gemini; Book Insights and 'fallback' as before...")
        from backend import scan_reader

        def read(gemini, behavior, name):
            src = _scanned_pdf(self.dir / name, 1)
            with mock.patch("backend.ai_polisher._call_gemini_api", new=gemini), \
                 mock.patch.object(ap, "GEMINI_OUTAGE_WAITS", SHORT):
                return asyncio.run(scan_reader.read_scanned_text(str(src), "AQ.TestKey", quota_behavior=behavior))
        told = []
        gemini = Gemini(fail=lambda n, c: RuntimeError(OVERLOADED) if n <= 2 else None,
                        answer=lambda c: "Ο φύλακας ανέβαινε τις σκάλες του φάρου κάθε βράδυ.")
        src = _scanned_pdf(self.dir / "waits.pdf", 1)
        with mock.patch("backend.ai_polisher._call_gemini_api", new=gemini), \
             mock.patch.object(ap, "GEMINI_OUTAGE_WAITS", SHORT):
            done = asyncio.run(scan_reader.read_scanned_text(str(src), "AQ.TestKey", quota_behavior="wait",
                                                             on_wait=told.append))
        self.assertEqual((done["read"], done["complete"], gemini.calls, len(told)), (1, True, 3, 2))
        with self.assertRaises(GeminiUnavailableError):
            read(Gemini(fail=lambda n, c: RuntimeError(OVERLOADED)), "wait", "silent.pdf")
        for behavior in (None, "fallback"):  # Book Insights (on the page) and 'fallback': two tries, then the error
            gemini = Gemini(fail=lambda n, c: RuntimeError(OVERLOADED))
            with mock.patch("backend.scan_reader.asyncio.sleep", new=mock.AsyncMock()):
                with self.assertRaises(scan_reader.ScanReadError):
                    read(gemini, behavior, f"before_{behavior}.pdf")
            self.assertEqual(gemini.calls, 2, behavior)
        src = Path("backend/main.py").read_text(encoding="utf-8")
        self.assertIn("await _read_scanned_book(job_id, file_path, resolved_key, page_range, quota_behavior)", src)
        self.assertIn("quota_behavior=quota_behavior)", src[src.index("a scanned book: Gemini Vision reads the text of "
                                                                       "its page images first"):][:400], "the audiobook")
        print("   Scanned book: OK")

    def test_a_scanned_comic_waits_for_gemini(self):
        print("-> A scanned comic's pages: 'wait' waits for Gemini instead of leaving a page untranslated...")
        import backend.comic_translator as ct
        from backend import job_manager
        from backend.database import db_delete_job
        said = [{"box_2d": [100, 100, 300, 700], "original_text": "Hi there", "translated_text": "ΓΕΙΑ ΣΟΥ!"}]

        def run(fail_page_two, behavior, pages=2):
            calls = []

            async def detect(_img, *_a, status_out=None, **_k):
                calls.append(1)
                failing = fail_page_two(len(calls))
                status_out["succeeded"], status_out["error"] = (not failing), (failing or "")
                return [] if failing else [dict(i) for i in said]
            src = _scanned_pdf(self.dir / f"comic_{behavior}_{uuid_hex()}.pdf", pages)
            notes = []
            job = job_manager.create_job(str(src), src.name, "pdf")
            try:
                with mock.patch.object(ct, "_detect_comic_balloons_vision_async", detect), \
                     mock.patch.object(ct, "_ai_polish_comic_balloons", mock.AsyncMock(return_value=[])), \
                     mock.patch("backend.glossary.load_glossary", return_value={}), \
                     mock.patch("backend.gemini_key_pool.resolve_gemini_api_key", return_value="AQ.Ab8RealKeyExample"), \
                     mock.patch.object(ap, "GEMINI_OUTAGE_WAITS", SHORT):
                    asyncio.run(ct.translate_comic_document(
                        job.job_id, str(src), "pdf", "english", "greek", str(src.parent / f"{src.stem}_out" / "c.txt"),
                        api_key="AQ.Ab8RealKeyExample", quota_behavior=behavior, notes=notes))
            finally:
                job_manager._jobs.pop(job.job_id, None)
                db_delete_job(job.job_id)
            return calls, notes
        overloaded = "gemini-3-flash-preview: HTTP 503 (overloaded)"
        calls, notes = run(lambda n: overloaded if n in (2, 3) else "", "wait")
        self.assertEqual((len(calls), [n for n in notes if "untranslated" in n]), (4, []), "waited, then translated")
        with self.assertRaises(GeminiUnavailableError):
            run(lambda n: overloaded if n >= 2 else "", "wait")
        # the daily limit keeps its own stop (not hours of waiting); 'fallback': the page untranslated, noted, as before
        calls, notes = run(lambda n: "gemini-3-flash-preview: HTTP 429 (daily quota used up)" if n == 2 else "", "fallback",
                           pages=4)  # (half the pages or more failing stops the job)
        self.assertEqual(len(calls), 4)
        self.assertTrue(any("1 page(s) left untranslated" in n for n in notes), notes)
        print("   Scanned comic: OK")


class Asked:
    """A stand-in for _call_gemini_api that sees the instructions too: answer(content, system) -> text, or an error."""

    def __init__(self, answer):
        self.answer = answer
        self.asked = []  # (content, system)

    async def __call__(self, content, api_key, system, session=None, temperature=0.25, **kw):
        self.asked.append((content, system))
        out = self.answer(content, system)
        if isinstance(out, Exception):
            raise out
        return out

    def again(self):
        """The requests of the second chance."""
        return [c for c, s in self.asked if _second_try(s)]


def _second_try(system):
    return "ΔΕΥΤΕΡΗ ΠΡΟΣΠΑΘΕΙΑ" in system or "SECOND ATTEMPT" in system


STORY = ("This is page {n} of the story, where the keeper climbed the narrow stairs of the old lighthouse every evening "
         "before the sun went down, and from the top he watched the fishing boats come home across the grey water.")
GREEK = ("Αυτή είναι η σελίδα {n} της ιστορίας, όπου ο φύλακας ανέβαινε κάθε βράδυ τις στενές σκάλες του παλιού φάρου "
         "πριν δύσει ο ήλιος, και από την κορυφή έβλεπε τις ψαρόβαρκες να γυρίζουν πάνω από το γκρίζο νερό.")


def _greek_pages(content, copy=()):
    """Gemini's answer for the pages asked: in Greek, but the pages in `copy` left in English."""
    body = content.split("<TEXT_TO_TRANSLATE>")[-1].split("</TEXT_TO_TRANSLATE>")[0]
    return "\n\n".join(f"=== PAGE {n} ===\n" + (STORY if int(n) in copy else GREEK).format(n=n)
                       for n in re.findall(r"=== PAGE (\d+) ===", body))


class TestTheSecondChance(unittest.TestCase):
    """The user: "translate again automatically only the pages that still remained in the original language and the
    0.1% from the free engine, before presenting the result". Before a translation is shown, the pages (PDF, TXT, ...)
    and passages (EPUB/DOCX kept as they are) the free engine translated, and pages that still carry prose in the
    original language, are asked of Gemini again, with a rule for a second attempt; a translation that passes the
    checks replaces them, and the job's free-engine note no longer counts them."""

    KEY = "AQ.Ab8RealKeyExample"  # like a real key: the test keys ('AQ.Test...') skip the checks and the second chance

    def setUp(self):
        from backend.job_manager import create_job, update_job
        self.dir = Path(tempfile.mkdtemp(prefix="bookapp_second_"))
        self.src = self.dir / "test_second_chance.txt"
        self.write_pages(4)
        self.out = self.dir / "test_second_chance_translated_greek.txt"
        self.job = create_job(str(self.src), self.src.name, "txt")
        update_job(self.job.job_id, mode="translate")

    def tearDown(self):
        from backend.job_manager import cleanup_test_jobs
        cleanup_test_jobs()
        shutil.rmtree(self.dir, ignore_errors=True)

    def write_pages(self, n):
        self.src.write_text("\n".join(f"=== PAGE {k} ===\n{STORY.format(n=k)}" for k in range(1, n + 1)), encoding="utf-8")

    def run_direct(self, gemini, behavior="wait", report=None, key=KEY, passes=False):
        """passes: Gemini's answers pass the answer checks (a page with a copied passage the checks let through)."""
        from backend import job_manager
        free, steps, real_update = FreeEngine(), [], job_manager.update_job

        def spy(job_id, **kw):
            if kw.get("current_step"):
                steps.append(kw["current_step"])
            return real_update(job_id, **kw)
        with mock.patch("backend.ai_polisher._call_gemini_api", new=gemini), \
             mock.patch("backend.translator._translate_with_retry", new=free), \
             mock.patch.object(job_manager, "update_job", new=spy), \
             mock.patch.object(ap, "GEMINI_OUTAGE_WAITS", SHORT), mock.patch.object(ap, "GEMINI_OUTAGE_WAITS_FALLBACK", (0.01,)), \
             mock.patch.object(ap, "is_gemini_quota_exhausted", return_value=False), \
             mock.patch.object(ap, "_answer_problem", new=(lambda *a, **k: None) if passes else ap._answer_problem), \
             mock.patch.object(ap, "detect_greek_output_issues",
                               new=(lambda *a, **k: []) if passes else ap.detect_greek_output_issues):
            res = asyncio.run(ap.translate_and_polish_direct_with_gemini(
                job_id=self.job.job_id, file_path=str(self.src), file_type="txt", source_lang="english",
                target_lang="greek", output_path=str(self.out), api_key=key, quota_behavior=behavior, report=report))
        return Path(res).read_text(encoding="utf-8"), free, steps

    def leftovers(self, text):
        return ap.translation_leftover_notes(text, self.src.read_text(encoding="utf-8"))

    def test_a_page_the_free_engine_had_is_gemini_s(self):
        print("-> Pages: Gemini copies page 3 in English: the free engine had it; asked again, Gemini translates it...")
        gemini = Asked(lambda c, s: _greek_pages(c, copy=() if _second_try(s) else (3,)))
        report = {}
        text, free, steps = self.run_direct(gemini, "wait", report)
        self.assertTrue(free.texts, "the first time, page 3 went to the free engine (the answer checks)")
        self.assertEqual(len(gemini.again()), 1, "page 3 alone, asked again")
        self.assertIn("=== PAGE 3 ===", gemini.again()[0])
        self.assertNotIn("FREE[", text, "the free engine's page replaced")
        self.assertIn("η σελίδα 3 της ιστορίας", text)
        self.assertEqual(text.count("ψαρόβαρκες"), 4, "each page once")
        self.assertEqual((report.get("free_chars", 0), report.get("free_parts", 0), report.get("reasons") or {}),
                         (0, 0, {}), report)
        self.assertEqual(free_engine_notes(report), [], "the finished job: no free-engine note")
        self.assertIn("🔁 Asking Gemini again for 1 page(s) left in the original language or translated by the free "
                      "engine...", steps)
        self.assertEqual(self.leftovers(text), [])
        print("   The free engine's page, Gemini's now: OK")

    def test_a_page_left_in_english_is_translated(self):
        print("-> Pages: a page left in English that the checks let through: asked again, replaced...")
        gemini = Asked(lambda c, s: _greek_pages(c, copy=() if _second_try(s) else (2,)))
        text, free, steps = self.run_direct(gemini, "wait", {}, passes=True)
        self.assertEqual(free.texts, [])
        self.assertEqual(len(gemini.again()), 1)
        self.assertIn("η σελίδα 2 της ιστορίας", text)
        self.assertNotIn("narrow stairs", text)
        self.assertEqual(self.leftovers(text), [])
        self.assertTrue(any(s.startswith("🔁 ") for s in steps), steps)
        print("   The English page, translated: OK")

    def test_what_gemini_keeps_again_stays_and_is_told(self):
        print("-> Pages: Gemini keeps page 2 in English again (perhaps on purpose): it stays, and the job says so...")
        gemini = Asked(lambda c, s: _greek_pages(c, copy=(2,)))
        text, free, _ = self.run_direct(gemini, "wait", {}, passes=True)
        self.assertEqual(len(gemini.again()), 1)
        self.assertIn("narrow stairs", text, "the page as it was")
        self.assertEqual(text.count("=== PAGE 2 ==="), 1)
        notes = self.leftovers(text)
        self.assertEqual(len(notes), 1, notes)
        self.assertIn("1 page(s) still contain text in the original language (pages 2 of the original), also after "
                      "asking Gemini again", notes[0])
        # the free engine's page Gemini again does not translate: the free engine's, and still counted
        report = {}
        gemini = Asked(lambda c, s: ap._ContentBlockedError("SAFETY") if "=== PAGE 3 ===" in c else _greek_pages(c))
        text, free, _ = self.run_direct(gemini, "wait", report)
        self.assertEqual(len(gemini.again()), 1, "asked again once")
        self.assertIn("FREE[", text)
        self.assertEqual(report["reasons"], {"answers": report["free_chars"]})
        self.assertIn("(1 passages)", free_engine_notes(report)[0])
        print("   Kept, and told: OK")

    def test_a_sample_then_the_whole_book(self):
        print("-> Pages: a page the second chance fixed in the 🧪 sample is not counted again by the whole book...")
        gemini = Asked(lambda c, s: _greek_pages(c, copy=() if _second_try(s) else (3,)))
        report = {}
        free = FreeEngine()
        with mock.patch("backend.ai_polisher._call_gemini_api", new=gemini), \
             mock.patch("backend.translator._translate_with_retry", new=free), \
             mock.patch.object(ap, "is_gemini_quota_exhausted", return_value=False):
            asyncio.run(ap.translate_and_polish_direct_with_gemini(
                job_id=self.job.job_id, file_path=str(self.src), file_type="txt", source_lang="english",
                target_lang="greek", output_path=str(self.out), api_key=self.KEY, quota_behavior="wait",
                page_range=(1, 2), report=report))
        self.assertTrue(free.texts, "the sample: page 3 went to the free engine first")
        self.assertEqual(report.get("free_chars", 0), 0, "the sample: fixed by the second chance")
        cp = json.loads((self.out.parent / ".direct_ai_checkpoint.json").read_text(encoding="utf-8"))
        self.assertEqual(cp.get("free") or {}, {}, "the checkpoint no longer counts the fixed page")
        # the whole book reuses the sample's batch: nothing from the free engine in it now
        report = {}
        text, free, _ = self.run_direct(Asked(lambda c, s: _greek_pages(c)), "wait", report)
        self.assertEqual(free.texts, [])
        self.assertEqual(free_engine_notes(report), [], report)
        self.assertIn("η σελίδα 3 της ιστορίας", text)
        print("   The sample's fixed page, not counted again: OK")

    def test_a_refusal_costs_little(self):
        print("-> Pages: a page of four paragraphs Gemini blocks again costs 3 requests at most, not one per paragraph...")
        self.src.write_text("\n".join(f"=== PAGE {k} ===\n" + "\n\n".join(STORY.format(n=k) for _ in range(4))
                                      for k in range(1, 5)), encoding="utf-8")

        def paragraphs(content):  # each English paragraph answered by a Greek one, the page markers kept
            body = content.split("<TEXT_TO_TRANSLATE>")[-1].split("</TEXT_TO_TRANSLATE>")[0]
            return re.sub(r"This is page (\d+) of the story[^\n]*", lambda m: GREEK.format(n=m.group(1)), body).strip()

        def blocks_page_3(text):
            body = text.split("<TEXT_TO_TRANSLATE>")[-1]
            return "=== PAGE 3 ===" in body or ("=== PAGE" not in body and "page 3 of" in body)
        gemini = Asked(lambda c, s: ap._ContentBlockedError("SAFETY") if blocks_page_3(c) else paragraphs(c))
        report = {}
        text, free, _ = self.run_direct(gemini, "wait", report)
        first = len([c for c, s in gemini.asked if not _second_try(s) and blocks_page_3(c)])
        self.assertGreater(first, 3, "the first time, split down to its paragraphs")
        self.assertTrue(1 <= len(gemini.again()) <= 3, [c[:140] for c in gemini.again()])
        self.assertTrue(all(blocks_page_3(c) for c in gemini.again()), "page 3 alone")
        self.assertIn("FREE[", text)
        self.assertTrue(free_engine_notes(report), "still counted, and said")
        print(f"   {first} requests the first time, {len(gemini.again())} the second: OK")

    def test_a_page_with_two_reasons(self):
        print("-> Pages: a page whose halves the free engine took for two reasons: fixed, both reasons go...")
        report = {}
        ap.record_free_engine(report, 100, "answers")
        ap.record_free_engine(report, 50, "unavailable")
        entry = {}
        ap.record_free_engine(entry, 60, "answers")
        ap.record_free_engine(entry, 40, "unavailable")
        page = {"chars": 100, "parts": 2, "reasons": {"answers": 60, "unavailable": 40}}
        ap._forget_free_page(report, page)
        self.assertEqual(report, {"free_chars": 50, "free_parts": 0, "reasons": {"answers": 40, "unavailable": 10}})
        ap._forget_free_page(entry, page)
        self.assertEqual(entry, {"free_chars": 0, "free_parts": 0, "reasons": {}})
        # a checkpoint written by 27eb0ce: [chars, why, parts]
        self.assertEqual(ap._free_page_entry([30, "answers", 1]),
                         {"chars": 30, "parts": 1, "reasons": {"answers": 30}})
        print("   Both reasons: OK")

    def test_gemini_not_answering_stops_it(self):
        print("-> Pages, 'fallback': Gemini overloaded: the second chance stops, not one request per page...")
        self.write_pages(12)
        report = {}
        gemini = Asked(lambda c, s: RuntimeError(OVERLOADED))
        text, free, _ = self.run_direct(gemini, "fallback", report)
        self.assertEqual(len(free.texts), 12)
        self.assertLess(len(gemini.again()), 12, "stopped once Gemini did not answer")
        self.assertEqual(report["free_chars"], report["chars"], "still counted, all of it")
        print("   Stopped: OK")

    def test_the_test_keys_skip_it(self):
        print("-> Pages: the test keys (and so the other suites) as before: no second chance...")
        gemini = Asked(lambda c, s: _greek_pages(c, copy=(2,)))
        self.run_direct(gemini, "wait", {}, key="AQ.TestKey")
        self.assertEqual(gemini.again(), [])
        print("   As before: OK")

    def run_segments(self, segs, gemini, behavior="wait"):
        free, report = FreeEngine(), {}
        with mock.patch("backend.ai_polisher._call_gemini_api", new=gemini), \
             mock.patch.object(ap, "GEMINI_OUTAGE_WAITS", SHORT), mock.patch.object(ap, "GEMINI_OUTAGE_WAITS_FALLBACK", (0.01,)):
            out = asyncio.run(st.translate_segments_with_gemini(segs, "english", "greek", "k", quota_behavior=behavior,
                                                                fallback_translate=free, report=report))
        return out, free, report

    def test_a_passage_left_out_is_asked_again(self):
        print("-> EPUB/DOCX: a passage Gemini leaves out is asked again, and Gemini translates it...")
        gemini = Asked(lambda c, s: _segments_answer(c) if _second_try(s)
                       else _segments_answer(c).replace("⟦2⟧ ΕΛ[Two.]", ""))
        out, free, report = self.run_segments(["One.", "Two.", "Three."], gemini)
        self.assertEqual(out, ["ΕΛ[One.]", "ΕΛ[Two.]", "ΕΛ[Three.]"])
        self.assertEqual(free.texts, [])
        self.assertEqual(gemini.again(), ["<TEXT_TO_TRANSLATE>\n⟦1⟧ Two.\n</TEXT_TO_TRANSLATE>"], "that passage alone")
        self.assertEqual(free_engine_notes(report), [])
        # a passage left in English again is not a translation: the free engine's, and told
        long = "The keeper climbed the narrow stairs of the old lighthouse every evening."
        gemini = Asked(lambda c, s: f"⟦1⟧ {long}" if _second_try(s)
                       else _segments_answer(c).replace(f"⟦2⟧ ΕΛ[{long}]", ""))
        out, free, report = self.run_segments(["One.", long, "Three."], gemini)
        self.assertEqual(len(gemini.again()), 1)
        self.assertEqual(out, ["ΕΛ[One.]", f"FREE[{long}]", "ΕΛ[Three.]"])
        self.assertEqual(report["reasons"], {"answers": len(long)})
        print("   Asked again: OK")

    def test_a_paragraph_handed_back_in_english(self):
        print("-> EPUB/DOCX: a long paragraph Gemini hands back in English is not taken for its translation...")
        para = ("The wand flew out of his hand and the stranger laughed, a cold and terrible sound that filled the dark "
                "hall, and for a long moment nobody moved while the candles guttered and the rain beat against the "
                "high windows of the old castle where they had gathered that night to wait for the end.")
        greek = ("Το ραβδί του έφυγε από το χέρι και ο ξένος γέλασε, ένας ήχος ψυχρός και τρομερός που γέμισε τη "
                 "σκοτεινή αίθουσα.")
        segs = ["Chapter Nine", para, "The end."]

        def copies_it(c, s):  # the paragraph handed back as it was; with the rule of a second attempt, translated
            out = _segments_answer(c)
            return out.replace(f"ΕΛ[{para}]", greek if _second_try(s) else para)
        out, free, report = self.run_segments(segs, Asked(copies_it))
        self.assertEqual(out, ["ΕΛ[Chapter Nine]", greek, "ΕΛ[The end.]"], "asked again, Gemini's")
        self.assertEqual((free.texts, free_engine_notes(report)), ([], []))
        # handed back in English every time: the free engine's, and said (never the English kept silently)
        gemini = Asked(lambda c, s: _segments_answer(c).replace(f"ΕΛ[{para}]", para))
        out, free, report = self.run_segments(segs, gemini)
        self.assertEqual(out[1], f"FREE[{para}]")
        self.assertEqual(report["reasons"], {"answers": len(para)})
        self.assertTrue(free_engine_notes(report))
        # a short line kept on purpose (a name, a title) is still not refused
        gemini = Asked(lambda c, s: _segments_answer(c).replace(f"ΕΛ[{para}]", greek).replace("ΕΛ[The end.]", "The end."))
        out, free, report = self.run_segments(segs, gemini)
        self.assertEqual((out[1], out[2], free.texts), (greek, "The end.", []))
        print("   Not taken for a translation: OK")

    def test_the_daily_limit_and_an_outage(self):
        print("-> EPUB/DOCX, 'fallback': the daily limit's passages are not asked again; an outage stops it...")
        out, free, report = self.run_segments(["A", "B"], Asked(lambda c, s: DailyQuotaExhaustedError("q")), "fallback")
        self.assertEqual(out, ["FREE[A]", "FREE[B]"])
        self.assertEqual(report["reasons"], {"quota": 2})
        gemini = Asked(lambda c, s: RuntimeError(OVERLOADED))
        segs = [f"Line {k}." for k in range(30)]  # six groups of the second chance
        out, free, report = self.run_segments(segs, gemini, "fallback")
        self.assertEqual(len(free.texts), 30)
        self.assertLessEqual(len(gemini.again()), 3, "the groups already asking (three at a time), then no more")
        self.assertEqual(report["reasons"], {"unavailable": sum(len(s) for s in segs)})
        print("   The daily limit, and an outage: OK")


def uuid_hex():
    import uuid
    return uuid.uuid4().hex[:6]


class TestThePage(unittest.TestCase):

    def test_history_and_the_words(self):
        print("-> The page: Session History shows a finished job's warning, in Greek and English...")
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not available in PATH")
        app = Path("frontend/app.js").read_text(encoding="utf-8")
        for old in ("(χωρίς όρια χρήσης)", "διατηρεί 100% την ποιότητα Gemini"):
            self.assertNotIn(old, app, "the quota choices say what they do")
        html = Path("frontend/index.html").read_text(encoding="utf-8")
        self.assertIn("αν το Gemini απλώς δεν απαντά (όριο ανά λεπτό, υπερφόρτωση), ξαναρωτά μετά από λίγο", html)
        css = Path("frontend/style.css").read_text(encoding="utf-8")
        self.assertIn(".history-note {", css)
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
function makeEl(id) {
  const cls = new Set();
  return { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, title: '', href: '', dataset: {},
    style: { display: '' }, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; },
    removeAttribute() {}, appendChild() {}, click() {}, remove() {}, children: [], scrollIntoView() {},
    getBoundingClientRect: () => ({ top: 10 }), append() {}, replaceChildren() {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c), toggle() {} },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const els = new Map();
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const store = {};
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} }, Notification: undefined, URLSearchParams,
  Audio: class { play() { return Promise.resolve(); } }, navigator: {},
  localStorage: { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); },
    removeItem: (k) => { delete store[k]; } },
  fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null, hidden: false,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, createTextNode: (data) => ({ data }),
    body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
const note = '⚠️ The free engine (Google), not Gemini, translated 6.3% of the text (12 passages). Gemini was not answering (per-minute limit, overload or connection).';
ctx.renderHistory([
  { job_id: 'a', file_name: 'Book <1>.epub', status: 'done', mode: 'translate', progress: 100, note },
  { job_id: 'b', file_name: 'Book 2.epub', status: 'done', mode: 'translate', progress: 100, note: '' }]);
const grid = getEl('history-grid').innerHTML;
assert.strictEqual((grid.match(/class="history-note"/g) || []).length, 1, 'only the book with a warning');
assert.ok(grid.includes('<div class="history-note" title="' + note + '">' + note + '</div>'), grid);
// the server's words in either language
const i18n = vm.createContext({ console, MutationObserver: class { observe() {} }, CustomEvent: class {},
  localStorage: { getItem: () => null, setItem() {} }, navigator: { language: 'el-GR' },
  document: { documentElement: {}, addEventListener() {}, querySelectorAll: () => [], dispatchEvent() {} },
  window: { alert() {}, confirm() { return true; }, prompt() {} }, NodeFilter: {} });
vm.runInContext(fs.readFileSync('frontend/i18n.js', 'utf8') + ';globalThis.I18N = I18N;', i18n);
const el = (t) => i18n.I18N.text(t, 'el');
const en = (t) => i18n.I18N.text(t, 'en');
assert.strictEqual(el(note), '⚠️ Η δωρεάν μηχανή (Google), όχι το Gemini, μετέφρασε το 6.3% του κειμένου (12 κομμάτια). Το Gemini δεν απαντούσε (όριο ανά λεπτό, υπερφόρτωση ή σύνδεση).');
assert.strictEqual(en(el(note)), note);
for (const s of ['The Gemini keys reached their daily limit, and continuing with the free engine was chosen.',
  'AI Polish was on, but there was no Gemini key: the free engine (Google) translated it.',
  '⚠️ AI Polish left 25% of the text as it was, because Gemini was not answering.',
  '⚠️ AI Polish left 6.3% of the text as it was, because the Gemini keys reached their daily limit. AI Polish left 0.7% of the text as it was, because Gemini\'s answers were unusable.',
  '⚠️ Audiobook ready! 6.3% of the text is read as written, without AI Polish for spoken audio, because the Gemini keys reached their daily limit; 0.7% of the text is read as written, without AI Polish for spoken audio, because Gemini\'s answers were unusable.',
  '⚠️ Audiobook ready! 6.3% of the text is read as written, without AI Polish for spoken audio, because Gemini was not answering; 2 part(s) in a script this voice cannot read were skipped.',
  '⚠️ Audiobook ready! 100% of the text is read as written, without AI Polish for spoken audio, because Gemini was not answering.',
  '⚠️ Audiobook ready! AI Polish for spoken audio was on, but there was no Gemini key: the text is read as written.',
  'Gemini\'s answers for some passages were unusable (cut short, blocked or incomplete).',
  '⏳ Gemini is not answering right now (per-minute limit, overload or connection): asking again in 120 s. Nothing is given to the free engine.',
  '⏳ Gemini is not answering right now: asking again in 15 s, then the free engine translates this part.',
  '⚠️ Gemini did not translate batch 3 of 40: the free engine translated it.',
  'Gemini did not answer for 6 hours (per-minute limit, overload or connection). None of the text was given to the free engine: press Resume to continue from where it stopped.']) {
  assert.notStrictEqual(el(s), s, 'in Greek: ' + s);
  assert.strictEqual(en(el(s)), s);
}
assert.ok(el('⏳ Gemini is not answering right now (per-minute limit, overload or connection): asking again in 120 s. Nothing is given to the free engine.').includes('νέα ερώτηση σε 120 δευτ.'));
for (const g of ['Αν εξαντληθεί το ημερήσιο όριο, η εργασία σταματά με ασφάλεια στο checkpoint και περιμένει τον ζωντανό χρονοδιακόπτη ή νέο API Key· αν το Gemini απλώς δεν απαντά (όριο ανά λεπτό, υπερφόρτωση), ξαναρωτά μετά από λίγο. Η δωρεάν μηχανή μεταφράζει μόνο σπάνια κομμάτια που το Gemini δεν μπορεί να μεταφράσει, και το τέλος της εργασίας το αναφέρει.',
  'Αν εξαντληθεί το όριο Gemini ή το Gemini δεν απαντά, η εργασία συνεχίζει με τη δωρεάν μηχανή μετάφρασης (που έχει δικά της όρια)· το τέλος της εργασίας λέει πόσο από το κείμενο μετέφρασε εκείνη.']) {
  assert.notStrictEqual(en(g), g, 'in English: ' + g.slice(0, 40));
}
process.stdout.write('OK');
"""
        res = subprocess.run([node_bin, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)
        print("   The page: OK")

class TestTheCheckScript(unittest.TestCase):

    def test_it_counts_what_the_free_engine_did(self):
        print("-> scripts/check_translations.py: read-only, counts the free engine's share of a finished book...")
        from backend.database import DB_PATH, compute_cache_key, db_set_cached_translation
        from backend.job_manager import create_job, update_job, cleanup_test_jobs
        import backend.main as main_mod
        tmp = Path(tempfile.mkdtemp(prefix="bookapp_check_"))
        try:
            src = tmp / "test_check_Keeper.epub"
            TestTheFinishedJob._epub(None, src)
            job = create_job(str(src), src.name, "epub")
            out_dir = main_mod._job_output_dir(job.job_id)
            (out_dir / "test_check_Keeper_translated_greek.txt").write_text(
                "Κεφάλαιο Ένα\n\nThe light turned all night and the keeper slept until morning.", encoding="utf-8")
            update_job(job.job_id, mode="translate", status="done", output_format="epub", ai_polish=True, max_quality=True,
                       source_lang="english", target_lang="greek",
                       quota_behavior="wait", output_path=str(out_dir / "test_check_Keeper_translated_greek.epub"),
                       revision_report={"status": "skipped", "reason": "format_preserved_output"},
                       gemini_usage={"requests": 1, "cached": 0, "output_tokens": 120})
            db_set_cached_translation(compute_cache_key("The light turned all night.", "english", "greek", engine="google_v2"),
                                      "The light turned all night.", "Το φως γύριζε όλη νύχτα.", "english", "greek", "google")
            def rows():
                with sqlite3.connect(DB_PATH) as c:
                    return (c.execute("SELECT * FROM translation_cache ORDER BY cache_key").fetchall(),
                            c.execute("SELECT * FROM jobs ORDER BY job_id").fetchall())
            before = rows()
            res = subprocess.run([sys.executable, "scripts/check_translations.py", "test_check_Keeper"], capture_output=True,
                                 text=True, encoding="utf-8", timeout=120)
            report = res.stdout
            self.assertEqual(res.returncode, 0, res.stderr[-1500:])
            self.assertIn("1 job(s) with 'test_check_keeper'", report)
            self.assertIn("epub -> epub   english -> greek   AI polish: True   🏆 2nd pass asked: True", report)
            self.assertIn("'reason': 'format_preserved_output'", report)
            self.assertIn("the book: 4 texts, 74 characters, 1 Gemini batches", report)  # a heading, two paragraphs, the contents entry
            self.assertRegex(report, r"translated by the FREE engine during this job: 1 texts, 27 characters = \d+\.\d% of the book")
            self.assertIn("'The light turned all night.'", report)
            self.assertIn("paragraphs of the translation still in English letters: 1", report)
            self.assertEqual(rows(), before, "read-only: no job, no cache row (not even its hit count) changed")
            with sqlite3.connect(DB_PATH) as c:  # a cache row from before the job: not this job's
                c.execute("UPDATE translation_cache SET created_at = 1 WHERE source_text = 'The light turned all night.'")
            report = subprocess.run([sys.executable, "scripts/check_translations.py", "test_check_Keeper"], capture_output=True,
                                    text=True, encoding="utf-8", timeout=120).stdout
            self.assertIn("during this job: 0 texts", report)
            self.assertRegex(report, r"another [1-9]\d* of its texts were in the free engine's cache from before this job")  # other suites cache some too
        finally:
            cleanup_test_jobs()
            shutil.rmtree(tmp, ignore_errors=True)
        print("   The check script: OK")

if __name__ == "__main__":
    unittest.main()
