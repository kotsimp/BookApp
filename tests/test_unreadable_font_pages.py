"""
test_unreadable_font_pages.py - Pages of a digital PDF whose text is in a font without its character map (glyph
numbers: "7^WYS`f7Taa]e" for "Elegant Ebooks"): the parser leaves that text out, and when the work uses AI, Gemini
Vision reads those pages from their picture instead (backend/scan_reader.py).

Covers: finding the pages (4 characters or more in such a font; real text with a stray control character is not one),
remembered per file (not looked for again; another file of the same name is looked at anew); reading them (the text
kept next to the file and given by the parser for those pages only; a sample reads its own pages; a page that cannot be
read keeps its readable text; a used-up quota stops the reading, not the work; no key, nothing read); the job's step;
the translation estimate counts the pages to read; and a scanned PDF keeps its own reading.
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import asyncio
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pymupdf  # noqa: E402

from backend import ai_polisher, job_manager, parsers, scan_reader  # noqa: E402

BODY = "The keeper climbed the narrow stairs every evening before the sun went down over the harbour."
GARBAGE = "7^WYS`f\x037Taa]e\x03"
KEY = "key-for-offline-tests"


def make_pdf(path: Path) -> None:
    with pymupdf.open() as doc:
        page = doc.new_page()  # 1: a title and a publisher's logo in a font without its character map
        page.insert_text((72, 100), "THE BLACK CAT", fontname="tibo", fontsize=30)
        page.insert_text((72, 200), GARBAGE, fontname="cour", fontsize=30)
        doc.new_page().insert_text((72, 100), BODY, fontname="tiro", fontsize=11)  # 2: plain text
        page = doc.new_page()  # 3: text, and a line in such a font
        page.insert_text((72, 100), BODY, fontname="tiro", fontsize=11)
        page.insert_text((72, 300), GARBAGE, fontname="cour", fontsize=14)
        # 4: real text with one stray control character: a readable page
        doc.new_page().insert_text((72, 100), f"{BODY} \x02 and more.", fontname="tiro", fontsize=10)
        # 5: a page of prose with only its running header in such a font: not worth reading from its picture
        page = doc.new_page()
        page.insert_text((72, 40), GARBAGE, fontname="cour", fontsize=9)
        for k in range(6):
            page.insert_text((72, 100 + 14 * k), BODY, fontname="tiro", fontsize=10)
        doc.save(path)


def gemini(answers):
    """A stand-in for Gemini Vision: page picture -> text, in the order the pages are asked."""
    asked = []

    async def call(content, _key, system, *_a, image=None, **_k):
        asked.append((content, system, bool(image)))
        got = answers[len(asked) - 1] if len(asked) <= len(answers) else "TEXT"
        if isinstance(got, BaseException):
            raise got
        return got
    return call, asked


class Base(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.pdf = Path(self.td.name) / "black_cat.pdf"
        make_pdf(self.pdf)

    def tearDown(self):
        self.td.cleanup()

    def read(self, answers, key=KEY, page_range=None):
        call, asked = gemini(answers)
        with mock.patch.object(ai_polisher, "_call_gemini_api", call):
            got = asyncio.run(scan_reader.read_unreadable_pages(str(self.pdf), key, page_range=page_range))
        return got, asked


class TestFinding(Base):

    def test_the_pages_with_an_unreadable_font(self):
        self.assertEqual(parsers.glyph_coded_pages(str(self.pdf)), [1, 3])
        self.assertEqual(scan_reader.unreadable_pages(str(self.pdf)), [1, 3])
        self.assertEqual(scan_reader.unreadable_pages_to_read(str(self.pdf), "pdf", (2, 4)), [3], "a sample's own")
        self.assertEqual(scan_reader.unreadable_pages(str(self.pdf), "docx"), [])

    def test_a_garbled_running_header_is_no_reason(self):
        self.assertNotIn(5, parsers.glyph_coded_pages(str(self.pdf)), "a page of prose, a header in such a font")
        pages = {p["page"]: p["text"] for p in parsers.parse_pdf(str(self.pdf))}
        self.assertNotIn("Taa]e", pages[5], "its garbage is still left out")
        self.assertIn(BODY.split()[1], pages[5])

    def test_a_result_of_an_older_rule_is_looked_at_again(self):
        import json
        scan_reader.unreadable_pages(str(self.pdf))
        side = scan_reader.sidecar_path(str(self.pdf), scan_reader.GLYPH_SUFFIX)
        data = json.loads(side.read_text(encoding="utf-8"))
        self.assertEqual(data["rule"], scan_reader.GLYPH_RULE)
        data.update(rule=1, found=[1, 3, 5], pages={"1": "THE BLACK CAT\n\nElegant Ebooks"})
        side.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(scan_reader.unreadable_pages(str(self.pdf)), [1, 3], "looked for again")
        self.assertEqual(scan_reader.unreadable_page_texts(str(self.pdf)), {1: "THE BLACK CAT\n\nElegant Ebooks"},
                         "the pages read stay")

    def test_looked_for_once_per_file(self):
        scan_reader.unreadable_pages(str(self.pdf))
        with mock.patch.object(parsers, "glyph_coded_pages", side_effect=AssertionError("looked for again")):
            self.assertEqual(scan_reader.unreadable_pages(str(self.pdf)), [1, 3])
        with pymupdf.open() as doc:  # another file of the same name
            doc.new_page().insert_text((72, 100), BODY, fontname="tiro", fontsize=11)
            doc.save(self.pdf)
        self.assertEqual(scan_reader.unreadable_pages(str(self.pdf)), [])

    def test_as_before_until_read(self):
        text = "\n".join(p["text"] for p in parsers.parse_pdf(str(self.pdf)))
        self.assertIn("THE BLACK CAT", text)
        self.assertNotIn("Taa]e", text)


class TestReading(Base):

    def test_read_from_the_picture_and_given_by_the_parser(self):
        got, asked = self.read(["THE BLACK CAT\n\nElegant Ebooks", f"{BODY}\n\nElegant Ebooks"])
        self.assertEqual(got, {"pages": 2, "read": 2})
        self.assertTrue(all(image for _, _, image in asked))
        self.assertIn("exactly as printed", asked[0][1])
        pages = {p["page"]: p["text"] for p in parsers.parse_pdf(str(self.pdf))}
        self.assertEqual(sorted(pages), [1, 2, 3, 4, 5])
        self.assertIn("Elegant Ebooks", pages[1])
        self.assertIn("Elegant Ebooks", pages[3])
        self.assertEqual(" ".join(pages[2].split()), BODY, "other pages as before")
        self.assertEqual(scan_reader.unreadable_pages_to_read(str(self.pdf)), [], "read once")
        got, asked = self.read([])
        self.assertEqual((got["read"], asked), (0, []))

    def test_a_page_that_cannot_be_read_keeps_its_readable_text(self):
        got, _ = self.read([RuntimeError("refused"), f"{BODY}\n\nElegant Ebooks"])
        self.assertEqual(got, {"pages": 2, "read": 1})
        pages = {p["page"]: p["text"] for p in parsers.parse_pdf(str(self.pdf))}
        self.assertIn("THE BLACK CAT", pages[1])
        self.assertNotIn("Taa]e", pages[1])
        self.assertEqual(scan_reader.unreadable_pages_to_read(str(self.pdf)), [1], "tried again next time")

    def test_a_used_up_quota_stops_the_reading_not_the_work(self):
        got, asked = self.read([ai_polisher.DailyQuotaExhaustedError("quota"), "never asked"])
        self.assertEqual((got["read"], len(asked)), (0, 1))

    def test_no_key_nothing_read(self):
        got, asked = self.read(["x"], key="")
        self.assertEqual((got, asked), ({"pages": 2, "read": 0}, []))

    def test_a_sample_reads_its_own_pages(self):
        got, _ = self.read([f"{BODY}\n\nElegant Ebooks"], page_range=(2, 3))
        self.assertEqual(got, {"pages": 1, "read": 1})
        self.assertEqual(scan_reader.unreadable_pages_to_read(str(self.pdf)), [1])

    def test_a_scanned_pdf_keeps_its_own_reading(self):
        with mock.patch.object(scan_reader, "is_scanned_pdf", return_value=True):
            self.assertEqual(scan_reader.unreadable_pages_to_read(str(self.pdf)), [])


class TestJobs(Base):

    def test_the_job_says_what_it_reads(self):
        from backend import main
        job = job_manager.create_job(str(self.pdf), "black_cat.pdf", "pdf")
        steps = []
        real_update = main.update_job

        def update(job_id, **kw):
            if kw.get("current_step"):
                steps.append(kw["current_step"])
            return real_update(job_id, **kw)
        call, _ = gemini(["THE BLACK CAT\n\nElegant Ebooks", "x"])
        try:
            with mock.patch.object(ai_polisher, "_call_gemini_api", call), mock.patch.object(main, "update_job", update):
                asyncio.run(main._read_unreadable_font_pages(job.job_id, str(self.pdf), KEY))
        finally:
            job_manager._jobs.pop(job.job_id, None)
        self.assertTrue(any("μη αναγνώσιμη γραμματοσειρά" in s and "σελίδα 2 από 2" in s for s in steps), steps)
        self.assertIn("Elegant Ebooks", next(parsers.parse_pdf(str(self.pdf)))["text"])

    def test_the_estimate_counts_the_pages_to_read(self):
        from backend import gemini_key_pool, main
        job = types.SimpleNamespace(file_type="pdf", file_path=str(self.pdf), file_name="black_cat.pdf", total_pages=4,
                                    output_format="pdf", scanned=False, read_scanned_text=False, source_lang="english",
                                    target_lang="greek", sample_range=None, job_id="estimate")
        with mock.patch.object(gemini_key_pool, "resolve_gemini_api_key", return_value=KEY):
            with_ai = main._estimate_requests(job, True, False, "standard", "pdf", None, None, None)
            without = main._estimate_requests(job, False, False, "standard", "pdf", None, None, None)
        self.assertEqual(with_ai["requests"]["read"], 2)
        self.assertEqual(without["requests"]["read"], 0, "without AI the pages are not read")


if __name__ == "__main__":
    unittest.main()
