"""
test_book_insights_more.py - More Book Insights (backend/insights_more.py): characters & terms, chapter by chapter, the
story so far, the back-cover blurb, memorable quotes, the study guide, the timeline and questions to the book.

Gemini is replaced in-process (backend.ai_polisher._call_gemini_api) by a stand-in that answers each task like a model
would, including the mistakes the checks must catch: names that are not in the book, passages that are not word for
word, wrong pages, a chapter left out, the wrong language. A private uvicorn server in this process runs the API.

Covers: pages and their unit (PDF/TXT pages, EPUB chapters); chapter detection and the equal-parts fallback; every
type's content, structure, language and checks; invented names dropped; first pages computed from the book; quotes
verified word for word with their real page; a recap written only from the pages read; the timeline in story order,
and the told order when the ordering loses events; questions answered with cited pages, kept newest first; relevant
pages of a long book; stored results reused without requests; the Glossary from a characters record; the e-reader
catalogue's blurb; and through the API generation, export, glossary, questions, input checks, comics refused, and the
existing summaries unchanged.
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
import socket
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from backend import book_insights as bi
from backend import insights_more as im
from backend.job_manager import create_job, update_job, cleanup_test_jobs

ROOT = Path(__file__).resolve().parent.parent
UPLOADS = ROOT / "temp" / "uploads"

STORY = [
    "Elena Markou keeps the old lighthouse of Port Avra and writes down every ship that passes the cape.",
    "Her brother Nikos returns from the city after many years and asks her to sell the lighthouse.",
    "The harbour council wants to replace the keeper with an automatic lamp before the winter of 1987.",
    "Elena refuses, because the lighthouse is the last thing that connects her with their father.",
    "During a violent storm a fishing boat loses its engine near the northern rocks.",
    "Nikos and Elena climb the tower together and keep the light burning through the night.",
    "The sailors are saved, and the council finally understands why a human keeper still matters.",
    "In the final chapter Nikos decides to stay in Port Avra and helps his sister repair the tower.",
]


def book_text(chapters: int = 4, paras_per_chapter: int = 8, headings: bool = True) -> str:
    out = []
    names = ["One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight"]
    for c in range(chapters):
        if headings:
            out.append(f"Chapter {names[c]}")
        for k in range(paras_per_chapter):
            i = c * paras_per_chapter + k
            out.append(" ".join(STORY[(i + j) % len(STORY)] for j in range(3)) + f" (Scene {c + 1}.{k + 1}.)")
    return "\n\n".join(out)


def write_book(text: str, folder: Path, name: str = "lighthouse.txt") -> Path:
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# The stand-in Gemini
# ---------------------------------------------------------------------------

GR_LINES = ["Η Ελένη Μάρκου φυλάει τον φάρο της Αύρας και ο αδελφός της ο Νίκος επιστρέφει από την πόλη.",
            "Το συμβούλιο θέλει αυτόματο φανό, όμως η Ελένη αρνείται να φύγει από τον πύργο.",
            "Στην καταιγίδα κρατούν μαζί το φως αναμμένο και οι ψαράδες σώζονται."]
EN_LINES = ["Elena Markou keeps the lighthouse of Port Avra while her brother Nikos returns from the city.",
            "The council wants an automatic lamp, but Elena refuses to leave the tower.",
            "In the storm they keep the light burning together and the sailors are saved."]


class FakeGemini:
    def __init__(self):
        self.reset()

    def reset(self):
        self.calls = []
        self.mode = "ok"
        self.dropped_chapter = False
        self.wrong_order = False
        self.delay = None  # content -> seconds: later sections may answer first
        self.in_flight = 0
        self.most_in_flight = 0

    def lines(self, greek: bool, n: int) -> str:
        pool = GR_LINES if greek else EN_LINES
        return " ".join(pool[i % len(pool)] for i in range(n))

    async def __call__(self, content, api_key, system_prompt, session=None, temperature=0.25, exclude_models=None,
                       bypass_cache=False, meta_out=None, cache_gate=None, prefer_models=None):
        from backend.ai_polisher import DailyQuotaExhaustedError
        assert cache_gate is not None and cache_gate("x") and not cache_gate("  ")
        sp = system_prompt
        self.calls.append((sp, content))
        if self.delay:
            self.in_flight += 1
            self.most_in_flight = max(self.most_in_flight, self.in_flight)
            await asyncio.sleep(self.delay(content))
            self.in_flight -= 1
        if self.mode == "quota":
            raise DailyQuotaExhaustedError("⚠️ Εξαντλήθηκε το ημερήσιο όριο του Gemini API (Free Tier).")
        greek = "Modern Greek" in sp
        if self.mode == "wrong_lang":
            greek = not greek
        if "List the words to look for" in sp:
            self.searched = (sp, content)
            hit = "ημερολόγιο" in content
            return json.dumps({"terms": ["Elena", "logbook", "hid", "stairs"] if hit else []})
        if "research notes" in sp:
            return "- " + " ".join(content.split()[:200])
        if "proofreader" in sp:
            return content
        if "list the PEOPLE" in sp:
            people = [{"name": "Elena Markou", "name_out": "Ελένη Μάρκου" if greek else "Elena Markou",
                       "role": "Η φύλακας του φάρου." if greek else "The keeper of the lighthouse.",
                       "relations": "Αδελφή του Νίκου." if greek else "Sister of Nikos."},
                      {"name": "Nikos", "name_out": "Νίκος" if greek else "Nikos",
                       "role": "Ο αδελφός της που επιστρέφει." if greek else "Her brother who returns.",
                       "relations": ""},
                      {"name": "Captain Zorbas", "name_out": "Καπετάν Ζορμπάς",
                       "role": "Ένας καπετάνιος." if greek else "A captain.", "relations": ""}]
            terms = [{"term": "harbour council", "term_out": "λιμενικό συμβούλιο" if greek else "harbour council",
                      "definition": "Η αρχή του λιμανιού." if greek else "The authority of the harbour."}]
            if self.mode == "mixed_name":  # a Latin letter in a Greek spelling (live finding: "Ο Μαύρος Gατος")
                people[1]["name_out"] = "Nίκος"
            english = "A harbour pilot from the city who works for the Coast Guard and the Port Authority of Avra."
            if self.mode in ("latin_role", "latin_all"):  # a weaker model left names in Latin script (live finding)
                people[1]["role"] = english
            if self.mode == "latin_all":
                people[0]["role"] = people[0]["relations"] = terms[0]["definition"] = english
            if self.mode == "both_ways":  # named as a person and as a term
                people.append({"name": "Harbour Council", "name_out": "Λιμενικό Συμβούλιο", "role": "Το συμβούλιο.",
                               "relations": ""})
            return "```json\n" + json.dumps({"people": people, "terms": terms}, ensure_ascii=False) + "\n```"
        if "summarise EACH chapter" in sp:
            out = []
            for n, title in re.findall(r"<<CH (\d+)>> ?([^\n]*)", content):
                if self.mode == "drop_chapter" and n == "2" and not self.dropped_chapter:
                    self.dropped_chapter = True
                    continue
                english_title = not greek or (self.mode == "mixed_titles" and int(n) % 2)  # as Gemini at times
                out.append({"n": int(n), "title": (f"Chapter {n}" if english_title else f"Κεφάλαιο {n}"),
                            "summary": self.lines(greek, 2)})
            return json.dumps({"chapters": out}, ensure_ascii=False)
        if "detailed account of the ONE chapter" in sp:
            heading = "## Το λιμάνι" if greek else "## The harbour"
            return heading + "\n\n" + self.lines(greek, 9) + "\n\n" + self.lines(greek, 6)
        if "THE STORY SO FAR" in sp or "BACK-COVER BLURB" in sp:
            return self.lines(greek, 4 if "BLURB" in sp else 6)
        if "memorable, meaningful passages" in sp:
            pages = re.findall(r"\[\[(\d+)\]\]\n([^\n]+)", content)
            quotes = []
            if pages:
                page, text = pages[0]
                sentence = re.split(r"(?<=\.) ", text)[0]
                quotes.append({"quote": sentence, "page": int(page), "note": "Δείχνει τον φάρο." if greek else "It shows the lighthouse."})
                quotes.append({"quote": "The lighthouse was the brightest star in the whole wide world.",
                               "page": int(page), "note": "Επινοημένο." if greek else "Invented."})
                if len(pages) > 1:
                    later = re.split(r"(?<=\.) ", pages[-1][1])[1]
                    quotes.append({"quote": later, "page": int(page), "note": "Σε άλλη σελίδα." if greek else "On another page."})
            return json.dumps({"quotes": quotes}, ensure_ascii=False)
        if "STUDY GUIDE" in sp:
            heads = ["Θέματα", "Ερωτήσεις συζήτησης", "Κουίζ", "Απαντήσεις"] if greek else \
                ["Themes", "Discussion questions", "Quiz", "Answers"]
            count = 2 if self.mode == "short_guide" else 4
            if self.mode == "titled_themes":  # theme titles are capitalised words the book never uses (live finding)
                return ("## Themes\n- Nature and Tradition: " + self.lines(greek, 2) + "\n- Collaboration Across "
                        "Generations: " + self.lines(greek, 2) + "\n- Estrangement: " + self.lines(greek, 1) + " (see [[2]])"
                        + "".join(f"\n\n## {h}\n{self.lines(greek, 5)}" for h in heads[1:]))
            return "\n\n".join(f"## {h}\n{self.lines(greek, 5)}" for h in heads[:count])
        if "KEY IDEAS of a NON-FICTION book" in sp:
            heads = ["Κεντρική θέση", "Βασικές ιδέες", "Βασικοί όροι", "Συμπεράσματα"] if greek else \
                ["Main thesis", "Key ideas", "Key terms", "Takeaways"]
            page = (re.findall(r"\[\[(\d+)\]\]", content) or ["1"])[0]
            return "\n\n".join(f"## {h}\n- {self.lines(greek, 4)} [[{page}]]" for h in heads)
        if "list the main EVENTS" in sp:
            pages = [int(p) for p in re.findall(r"\[\[(\d+)\]\]", content)]
            events = [{"page": p, "when": ("χειμώνας 1987" if greek else "winter 1987") if k == 0 else "",
                       "event": self.lines(greek, 1)} for k, p in enumerate(pages[:2])]
            return json.dumps({"events": events}, ensure_ascii=False)
        if "in the order they HAPPEN" in sp:
            events = json.loads(content)["events"]
            if self.mode == "lossy_order":  # an ordering that lost every event
                events = []
            return json.dumps({"events": list(reversed(events))}, ensure_ascii=False)
        if "answer a reader's question" in sp:
            page = (re.findall(r"\[\[(\d+)\]\]", content) or ["1"])[0]
            if self.mode == "quoted_narrator":  # the book's own English words and its narrator's name (live finding)
                return (f"Ο αφηγητής είναι ο Siri Keeton, που μιλά σε πρώτο πρόσωπο από τις πρώτες γραμμές του "
                        f"βιβλίου: \"Imagine you are Siri Keeton\" (σ. {page}). Περιγράφει τι βλέπει και τι σκέφτεται ο "
                        f"ίδιος, χωρίς να εξηγεί ακόμη ποιος είναι ή πού βρίσκεται. Ως τη σελίδα αυτή το βιβλίο δεν "
                        f"λέει τίποτα άλλο γι' αυτόν.")
            ref = "σ." if greek else "p."
            body = GR_LINES[0] if greek else EN_LINES[0]
            boat = "Το σκάφος λεγόταν *Γκάνετ*." if greek else "The boat was called *Gannet*."
            return f"{body} {boat} ({ref} {page})"
        if "SHORT SUMMARY" in sp:
            return "\n\n".join([self.lines(greek, 7), self.lines(greek, 6)])
        return self.lines(greek, 3)


FAKE = FakeGemini()


def run(coro):
    return asyncio.run(coro)


class ModuleTests(unittest.TestCase):
    def setUp(self):
        FAKE.reset()
        self.patch = mock.patch("backend.ai_polisher._call_gemini_api", FAKE)
        self.patch.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.book = write_book(book_text(), self.dir)
        self.out = self.dir / "out"
        self.out.mkdir()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def make(self, insight_type, language="greek", **kw):
        return run(im.generate_extra(str(self.book), "txt", insight_type, language, "fake-key",
                                     title="lighthouse", job_output_dir=self.out, **kw))

    # ---- the book page by page ----

    def test_pages_and_units(self):
        pages, unit = im.extract_pages(str(self.book), "txt")
        self.assertEqual(unit, "page")
        self.assertGreater(len(pages), 3)
        self.assertEqual([n for n, _ in pages], list(range(1, len(pages) + 1)))
        self.assertTrue(all("[[" not in t and "⟦" not in t for _, t in pages))
        from ebooklib import epub
        book = epub.EpubBook()
        book.set_identifier("x")
        book.set_title("Lighthouse")
        book.set_language("en")
        chapters = []
        for i in range(3):
            ch = epub.EpubHtml(title=f"C{i}", file_name=f"c{i}.xhtml", lang="en")
            ch.content = f"<h1>Chapter {i + 1}</h1>" + "".join(f"<p>{s}</p>" for s in STORY)
            book.add_item(ch)
            chapters.append(ch)
        book.add_item(epub.EpubNcx())
        book.add_item(epub.EpubNav())
        book.spine = chapters
        epub.write_epub(str(self.dir / "b.epub"), book)
        pages, unit = im.extract_pages(str(self.dir / "b.epub"), "epub")
        self.assertEqual(unit, "chapter")
        found = im.detect_chapters(pages, unit)
        self.assertEqual([c["title"] for c in found], ["Chapter 1", "Chapter 2", "Chapter 3"])
        with self.assertRaises(bi.InsightsError):
            im.extract_pages(str(self.dir / "b.cbz"), "cbz")

    def test_chapters_from_headings_or_equal_parts(self):
        pages, unit = im.extract_pages(str(self.book), "txt")
        chapters = im.detect_chapters(pages, unit)
        self.assertEqual([c["title"] for c in chapters], ["Chapter One", "Chapter Two", "Chapter Three", "Chapter Four"])
        self.assertTrue(all(c["first"] <= c["last"] for c in chapters))
        self.assertEqual([c["n"] for c in chapters], [1, 2, 3, 4])
        plain = write_book(book_text(chapters=6, headings=False), self.dir, "plain.txt")
        pages, unit = im.extract_pages(str(plain), "txt")
        parts = im.detect_chapters(pages, unit)
        self.assertGreaterEqual(len(parts), 2)
        self.assertTrue(all(p["title"] is None for p in parts))
        self.assertEqual(sum(p["last"] - p["first"] + 1 for p in parts), len(pages), "every page in one part")

    def novel(self) -> Path:
        """A novel in named parts (no 'Chapter' words), listed on a contents page without page numbers, with
        acknowledgments at the end; the second part is long (as Blindsight: Prologue, Theseus, Rorschach...)."""
        para = lambda i: " ".join(STORY[(i + j) % len(STORY)] for j in range(4)) + f" (Scene {i}.)"  # noqa: E731
        pages = ["The Lighthouse\nA. Writer", "Prologue\nThe Harbour\nThe Storm\nAcknowledgments"]
        pages.append("Prologue\n\n" + "\n\n".join(para(i) for i in range(3)))
        pages.append("The Harbour\n\n" + "\n\n".join(para(i) for i in range(3, 6)))
        pages += ["\n\n".join(para(i) for i in range(k, k + 3)) for k in range(6, 36, 3)]  # the Harbour goes on
        pages.append("The Storm\n\n" + "\n\n".join(para(i) for i in range(36, 39)))
        pages.append("\n\n".join(para(i) for i in range(39, 42)))
        pages.append("Acknowledgments\n\nMy thanks to the keepers of the lighthouses of the Aegean, who answered my "
                     "questions about lamps, storms and the long nights of winter, and to my editor.")
        return write_book("\n".join(f"=== PAGE {n} ===\n{t}" for n, t in enumerate(pages, 1)), self.dir, "novel.txt")

    def test_named_parts_from_a_contents_list_and_long_parts_in_pieces(self):
        pages, unit = im.extract_pages(str(self.novel()), "txt")
        self.assertEqual(im._listed_titles(pages)[0], 2, "page 2 is the contents list")
        whole = im.detect_chapters(pages, unit)
        self.assertEqual([c["title"] for c in whole], ["Prologue", "The Harbour", "The Storm"],
                         "parts named on the contents page; not the contents page itself, nor the acknowledgments")
        self.assertEqual([(c["first"], c["last"]) for c in whole], [(3, 3), (4, 14), (15, 16)])
        with mock.patch.object(im, "CHAPTER_MAX_CHARS", 6000), mock.patch.object(im, "PIECE_CHARS", 3500):
            parts = im.detect_chapters(pages, unit)
            harbour = [c for c in parts if c["title"] == "The Harbour"]
            self.assertGreaterEqual(len(harbour), 3, "a long part comes in pieces")
            self.assertEqual([c["piece"] for c in harbour], [(k, len(harbour)) for k in range(1, len(harbour) + 1)])
            self.assertEqual(harbour[0]["first"], 4)
            self.assertEqual(harbour[-1]["last"], 14)
            self.assertTrue(all(a["last"] + 1 == b["first"] for a, b in zip(harbour, harbour[1:])),
                            "cut where pages end, nothing left out")
            self.assertIn("(Scene 20.)", "".join(c["text"] for c in harbour), "its middle is there too")
            self.assertEqual([c["n"] for c in parts], list(range(1, len(parts) + 1)))
            self.book = self.dir / "novel.txt"
            FAKE.mode = "mixed_titles"
            rec = self.make("chapter_summaries")
        titles = [c["title"] for c in rec["data"]["chapters"]]
        self.assertEqual(titles[1:1 + len(harbour)], [f"Κεφάλαιο 2 ({k}/{len(harbour)})" for k in range(1, len(harbour) + 1)],
                         "the pieces share one title in the output language; the piece's number is ours")
        self.assertTrue(any("(2/" in sp_c for _, sp_c in FAKE.calls), "the model is told which piece it reads")
        self.assertNotIn("Acknowledgments", rec["text"])

    def test_sections_at_once_give_the_same_result_as_one_by_one(self):
        """A long book's sections (and chapter groups) are asked a few at a time when the key pool allows it; the
        answers are merged in the book's order, so every kind comes out exactly as when asked one by one."""
        self.book = write_book(book_text(chapters=8, paras_per_chapter=30), self.dir, "long.txt")
        whole = im.page_sections

        def first_scene(content):
            m = re.search(r"\(Scene (\d+)\.", content)
            return int(m.group(1)) if m else 0

        def results(parallel):
            FAKE.reset()
            FAKE.delay = lambda content: max(0.0, 0.08 - 0.01 * first_scene(content))  # the book's start answers last
            with mock.patch("backend.gemini_key_pool.parallel_requests", lambda *a, **k: parallel), \
                    mock.patch.object(im, "page_sections", lambda pages, max_chars=None: whole(pages, 6000)), \
                    mock.patch.object(im, "CHAPTER_BATCH_CHARS", 6000):
                out = {kind: run(im.generate_extra(str(self.book), "txt", kind, "greek", "fake-key", title="lighthouse"))
                       for kind in ("characters", "chapter_summaries", "quotes", "timeline")}
            return out, FAKE.most_in_flight

        one_by_one, most = results(1)
        self.assertEqual(most, 1)
        at_once, most = results(4)
        self.assertGreater(most, 1, "requests in flight together")
        self.assertLessEqual(most, 4)
        for kind in one_by_one:
            self.assertEqual(at_once[kind]["text"], one_by_one[kind]["text"], kind)
            self.assertEqual(at_once[kind]["data"], one_by_one[kind]["data"], kind)
            self.assertEqual(at_once[kind]["warnings"], one_by_one[kind]["warnings"], kind)
        self.assertGreater(len(at_once["quotes"]["data"]["quotes"]), 1)

    def test_each_keeps_the_order_and_stops_on_an_error(self):
        ctx = im._Ctx(pages=[], unit="page", full="", lang="greek", src_lang="english", api_key="k", session=None,
                      title="t", words=0)
        steps, finished = [], []
        ctx.progress = lambda pct, text: steps.append((pct, text))
        mode = {"now": "ok"}
        flight = {"now": 0, "most": 0}

        async def ask(i):
            if mode["now"] == "quota" and i == 0:
                raise bi.InsightsError("quota_exhausted")
            flight["now"] += 1
            flight["most"] = max(flight["most"], flight["now"])
            try:
                await asyncio.sleep(0.01 * (5 - i))
            finally:
                flight["now"] -= 1
            if mode["now"] == "rejected" and i == 2:
                raise bi.InsightsError("ai_output_rejected", "unreadable", http_status=502)
            finished.append(i)
            return i * 10

        def each(**kw):
            finished.clear()
            return run(im._each(ctx, list(range(5)), ask, "Τμήμα {}/{}…", 10, 80, **kw))

        with mock.patch("backend.gemini_key_pool.parallel_requests", lambda *a, **k: 3):
            self.assertEqual(each(), [0, 10, 20, 30, 40], "in the items' order")
            self.assertNotEqual(finished, sorted(finished), "although they finished out of order")
            self.assertEqual(flight["most"], 3, "no more than allowed at once")
            self.assertEqual(steps[0], (10, "Τμήμα 0/5…"))
            self.assertEqual(steps[-1], (90, "Τμήμα 5/5…"))
            mode["now"] = "rejected"
            self.assertEqual(each(skip_rejected=True), [0, 10, None, 30, 40], "an unreadable answer is skipped")
            with self.assertRaises(bi.InsightsError):
                each()
            mode["now"] = "quota"
            with self.assertRaises(bi.InsightsError) as err:
                each(skip_rejected=True)
            self.assertEqual(err.exception.code, "quota_exhausted", "any other error stops the run")
            self.assertEqual(finished, [], "the requests still running are cancelled")

    def test_pdf_bookmarks_and_a_refrain_that_is_no_contents_list(self):
        import pymupdf
        doc = pymupdf.open()
        heads = {1: "Dawn", 3: None, 5: "Dusk"}  # page 3 is bookmarked 'Noon' but has no such line
        for n in range(1, 7):
            page = doc.new_page()
            body = " ".join(STORY[(n + j) % len(STORY)] for j in range(4)) + f" (Page {n}.)"
            page.insert_textbox(pymupdf.Rect(50, 50, 550, 800), (heads.get(n) or "") + "\n\n" + body, fontsize=11)
        doc.set_toc([[1, "Part One", 1], [2, "Dawn", 1], [2, "Noon", 3], [1, "Part Two", 5], [2, "Dusk", 5]])
        doc.save(str(self.dir / "parts.pdf"))
        doc.close()
        outline = im.pdf_outline(str(self.dir / "parts.pdf"), "pdf")
        self.assertEqual(outline, [("Part One", 1), ("Dawn", 1), ("Noon", 3), ("Part Two", 5), ("Dusk", 5)],
                         "as deep as the chapters go")
        self.assertEqual(im.pdf_outline(str(self.book), "txt"), [])
        pages, unit = im.extract_pages(str(self.dir / "parts.pdf"), "pdf")
        chapters = im.detect_chapters(pages, unit, outline)
        self.assertEqual([(c["title"], c["first"], c["last"]) for c in chapters],
                         [("Dawn", 1, 2), ("Noon", 3, 4), ("Dusk", 5, 6)])
        # short lines that come back soon after (a refrain) are no contents list
        song = ["The sea is calling\nThe wind is high\nWe sail at dawn\nAnd sing"]
        song += [f"The sea is calling\n{' '.join(STORY[:2])}\nThe wind is high\nWe sail at dawn" for _ in range(3)]
        song += [" ".join(STORY[k % 8:k % 8 + 3]) for k in range(26)]
        poem = write_book("\n".join(f"=== PAGE {n} ===\n{t}" for n, t in enumerate(song, 1)), self.dir, "song.txt")
        self.assertEqual(im._listed_titles(im.extract_pages(str(poem), "txt")[0]), (None, []))

    # ---- each kind ----

    def test_characters_and_glossary(self):
        rec = self.make("characters")
        names = [p["name"] for p in rec["data"]["people"]]
        self.assertEqual(names, ["Elena Markou", "Nikos"], "a name the book does not have is dropped")
        self.assertEqual(rec["data"]["people"][0]["first"], 1)
        # how the reader first meets them, for the EPUB's Characters page (no later turns of the story)
        self.assertTrue(all(p.get("intro") for p in rec["data"]["people"]), rec["data"]["people"])
        self.assertTrue(all(t.get("intro") for t in rec["data"]["terms"]), rec["data"]["terms"])
        self.assertIn("- **Ελένη Μάρκου** (Elena Markou) — Η φύλακας του φάρου. Σχέσεις: Αδελφή του Νίκου. · σ. 1",
                      rec["text"])
        self.assertIn("## Πρόσωπα", rec["text"])
        self.assertIn("## Όροι", rec["text"])
        self.assertEqual(rec["label"], "Πρόσωπα & όροι")
        self.assertEqual(im.glossary_items(rec), [("Elena Markou", "Ελένη Μάρκου"), ("Nikos", "Νίκος"),
                                                  ("harbour council", "λιμενικό συμβούλιο")])
        stored = bi.load_insight(self.out, "characters", "greek")
        self.assertEqual(stored["text"], rec["text"])
        english = self.make("characters", "english")
        self.assertEqual(im.glossary_items(english), [], "no Greek spellings in an English list")

    def test_a_book_without_headings_leaves_out_its_title_page_and_notice(self):
        """Live finding (The Black Cat from Elegant Ebooks): with no chapter headings, its title page and copyright
        page were part of the story, and its author and the e-book's maker were listed as its people."""
        story = "\n\n".join(" ".join(STORY[(i + j) % len(STORY)] for j in range(5)) for i in range(4))
        pages = ["THE\nBLACK CAT\nBY\nEDGAR ALLAN POE",
                 "COPYRIGHT INFORMATION\nShort Story: “The Black Cat”\nAuthor: Edgar Allan Poe, 1809–49\n"
                 "The original short story is in the public domain in the United States.\n"
                 "This PDF ebook was created by José Menéndez."] + [story] * 6
        self.book = write_book("\n".join(f"=== PAGE {n} ===\n{t}" for n, t in enumerate(pages, 1)), self.dir, "cat.txt")
        pages, unit = im.extract_pages(str(self.book), "txt")
        self.assertEqual(im.front_matter_pages(pages), {1, 2})
        parts = im.detect_chapters(pages, unit)
        self.assertEqual(parts[0]["first"], 3, "the parts begin with the story")
        self.assertEqual(sum(p["last"] - p["first"] + 1 for p in parts), len(pages) - 2)
        self.assertTrue({1, 2}.isdisjoint(n for n, _ in im.story_pages(pages, unit)))
        rec = self.make("characters")
        sent = "\n".join(c for sp, c in FAKE.calls if "list the PEOPLE" in sp)
        for left_out in ("Menéndez", "EDGAR ALLAN POE", "public domain"):
            self.assertNotIn(left_out, sent, left_out)
        task = next(sp for sp, c in FAKE.calls if "list the PEOPLE" in sp)
        self.assertIn("never in the book's own language", task)
        self.assertIn("A named animal or other being that takes part in the story", task)
        self.assertIn("the maker of the e-book", task)
        self.assertEqual(rec["version"], "1.2-c3")
        # the first page of a story is no title page; a Greek notice is one; never the whole book
        self.assertEqual(im.front_matter_pages([(1, story), (2, story)]), set())
        self.assertEqual(im.front_matter_pages([(1, "Ο ΜΑΥΡΟΣ ΓΑΤΟΣ"), (2, "© Πνευματικά δικαιώματα: Εκδόσεις Φάρος. "
                                                                         "Πρώτη έκδοση 2026."), (3, story)]), {1, 2})
        self.assertEqual(im.front_matter_pages([(1, "THE END")]), set())
        self.assertEqual(im.front_matter_pages([(1, story), (2, "Copyright 2026")]), set(), "only before the work")

    def test_a_spelling_with_a_latin_letter_is_no_greek_spelling(self):
        """Live finding: 'The Black Cat' -> 'Ο Μαύρος Gατος' (a Latin G) would have gone to the Glossary and into every
        later translation."""
        FAKE.mode = "mixed_name"
        rec = self.make("characters")
        nikos = next(p for p in rec["data"]["people"] if p["name"] == "Nikos")
        self.assertEqual(nikos["name_out"], "", "the name shows as the book writes it")
        self.assertNotIn("Nikos", [src for src, _ in im.glossary_items(rec)])
        self.assertIn(("Elena Markou", "Ελένη Μάρκου"), im.glossary_items(rec))
        rec2 = {"data": {"people": [{"name": "Pluto", "name_out": "Πλούτωνας"}],
                         "terms": [{"term": "The Black Cat", "term_out": "Ο Μαύρος Gατος"}]}}
        self.assertEqual(im.glossary_items(rec2), [("Pluto", "Πλούτωνας")])
        # a person the book never names (live finding: "my wife" -> "Η σύζυγος του αφηγητή") is no Glossary term
        rec3 = {"data": {"people": [{"name": "my wife", "name_out": "Η σύζυγος του αφηγητή"},
                                    {"name": "Pluto", "name_out": "Πλούτωνας"}],
                         "terms": [{"term": "cellar", "term_out": "κελάρι"}]}}
        self.assertEqual(im.glossary_items(rec3), [("Pluto", "Πλούτωνας"), ("cellar", "κελάρι")])
        self.assertTrue(im.mixed_script("Ο Μαύρος Gατος"))
        self.assertTrue(im.mixed_script("Η γυναīκα"))
        for fine in ("Ο Μαύρος Γάτος", "Pluto", "Πλούτωνας (Pluto)", "Έντγκαρ Άλαν Πόε"):
            self.assertFalse(im.mixed_script(fine), fine)

    def test_one_chapter_in_detail_has_only_its_title_as_heading(self):
        """Live finding: the model put '## I' under the chapter's title, against 'No other headings'."""
        async def answer(ctx, material, prompt, check, temperature=0.3):
            return "## Η Μαυρόγατα\n## I\n\nΟ αφηγητής θυμάται τα παιδικά του χρόνια.\n\n### Η φωτιά\nΤο σπίτι καίγεται."
        pages, unit = im.extract_pages(str(self.book), "txt")
        ctx = im._Ctx(pages=pages, unit=unit, full="", lang="greek", src_lang="english", api_key="k", session=None,
                      title="t", words=0, chapter=1)
        with mock.patch.object(im, "_text_call", answer):
            text, data = run(im._chapter(ctx))
        self.assertTrue(text.startswith("## 1. Η Μαυρόγατα\nΟ αφηγητής"), text)
        self.assertEqual(text.count("#"), 2, "only the title's heading")
        self.assertIn("Το σπίτι καίγεται.", text, "the text under a dropped heading stays")
        self.assertEqual(data["chapter"]["title"], "Η Μαυρόγατα")

    def test_one_chapter_whose_paragraphs_open_with_hashes(self):
        """Live finding (The Black Cat): every paragraph came opened with '## ', so dropping the extra headings left the
        account empty: 39 characters, a title and the pages, taken as done. A paragraph marked as a heading keeps its
        words now, and the check reads the account as it will be shown."""
        para = ("Ο αφηγητής αρχίζει να καταγράφει μια σειρά από φρικτά και οικιακά γεγονότα που τον κατέστρεψαν, "
                "γνωρίζοντας ότι κανείς δεν θα πιστέψει την ιστορία του.")
        async def answer(ctx, material, prompt, check, temperature=0.3):
            return f"## Η ιστορία του Πλούτωνα\n\n## {para}\n\n## {para}"
        pages, unit = im.extract_pages(str(self.book), "txt")
        ctx = im._Ctx(pages=pages, unit=unit, full="", lang="greek", src_lang="english", api_key="k", session=None,
                      title="t", words=0, chapter=1)
        with mock.patch.object(im, "_text_call", answer):
            text, data = run(im._chapter(ctx))
        self.assertTrue(text.startswith(f"## 1. Η ιστορία του Πλούτωνα\n{para}\n\n{para}"), text)
        self.assertEqual(text.count("#"), 2, "only the title's heading")
        self.assertEqual(im._chapter_parts("## Τίτλος\n## Α\n## Β")[1], "", "headings alone: no account")
        empty = im._Ctx(pages=pages, unit=unit, full="", lang="greek", src_lang="english", api_key="k", session=None,
                        title="t", words=0, chapter=1)
        chapter_text = im.detect_chapters(pages, unit, [])[0]["text"]
        self.assertTrue(im._common_checks(im._chapter_parts("## Τίτλος\n## Α\n## Β")[1], empty, chapter_text,
                                          min_words=20), "refused (asked again, then an error)")

    def test_characters_only_from_the_work_itself(self):
        """Live finding (Blindsight): the title page, the contents and the epigraphs put the author and the quoted
        writers among the people. Only the work's own pages are read now, without epigraph attributions."""
        text = self.novel().read_text(encoding="utf-8")
        text = text.replace("Prologue\n\n", "Prologue\n\n“The sea keeps every promise.”\n—Ernest Hemingway\n\n", 1)
        text += ("\n=== PAGE 17 ===\nNotes and References\n\n"
                 + "Professor Ada Lovelace described the lamps of the old lighthouses in a paper of 1843. " * 6)
        self.book = write_book(text, self.dir, "epigraphs.txt")
        rec = self.make("characters")
        sent = "\n".join(c for sp, c in FAKE.calls if "list the PEOPLE" in sp)
        self.assertIn("(Scene 0.)", sent)
        self.assertIn("The sea keeps every promise", sent, "the epigraph's words stay")
        for left_out in ("A. Writer", "Ernest Hemingway", "My thanks", "Ada Lovelace"):
            self.assertNotIn(left_out, sent, left_out)
        self.assertTrue(all("Leave out the book's author" in sp for sp, c in FAKE.calls if "list the PEOPLE" in sp))
        self.assertTrue(all(p["first"] >= 3 for p in rec["data"]["people"]), "first pages within the work")
        self.assertEqual(rec["version"], im.record_version("characters"))
        self.assertNotEqual(im.record_version("characters"), im.EXTRA_VERSION, "only the characters are made again")
        self.assertEqual(im.record_version("quotes"), im.EXTRA_VERSION)
        pages, unit = im.extract_pages(str(self.book), "txt")
        self.assertIn("Notes and References", [c["title"] for c in im.detect_chapters(pages, unit)],
                      "chapter by chapter still summarises the notes")
        for line in ("—Ted Bundy", "— Ian Anderson, Catfish Rising", "—1 Samuel 10:6", "—Emerson M. Pugh",
                     "—Τεντ Μπάντι", "—Α΄ Βασιλέων 10:6", "—Jesus the Nazorean"):
            self.assertTrue(im.is_attribution(line), line)
        for line in ("— Ναι.", "— Πού πας; ρώτησε ο Νίκος.", "—and turned—", "—vampires—", "— Νίκο!",
                     "Ted Bundy", "— Ελένη, άκουσέ με", "— Μα τι λες"):
            self.assertFalse(im.is_attribution(line), line)

    def test_characters_with_a_description_in_latin_script(self):
        """A description left in English no longer rejects the whole list (its cached answers would reject it on
        every try): that description is left out with a note, and the person stays."""
        FAKE.mode = "latin_role"
        rec = self.make("characters")
        self.assertEqual([p["name"] for p in rec["data"]["people"]], ["Elena Markou", "Nikos"])
        self.assertEqual(rec["data"]["people"][1]["role"], "")
        self.assertIn("- **Νίκος** (Nikos) · σ. 1", rec["text"])
        self.assertEqual(rec["warnings"], ["1 description(s) in another language or script left out"])
        self.assertNotIn("Coast Guard", rec["text"])
        self.assertIn("Η φύλακας του φάρου", rec["text"], "the others keep theirs")
        FAKE.mode = "latin_all"
        rec = run(im.generate_extra(str(self.book), "txt", "characters", "greek", "fake-key", title="lighthouse"))
        self.assertEqual(rec["warnings"], ["3 description(s) in another language or script left out"])
        self.assertEqual(im.glossary_items(rec)[:2], [("Elena Markou", "Ελένη Μάρκου"), ("Nikos", "Νίκος")],
                         "the names still go to the Glossary")

    def test_characters_short_forms_and_names_given_both_ways(self):
        """Live finding (Blindsight): "Isaac Szpindel", "Szpindel" and "Isaac" were three people, and the ship
        "Theseus" was a person and a term. Short forms go into the one fullest name; a name given both ways is a term."""
        people = [("Isaac Szpindel", "Άιζακ Σπίντελ", "Βιολόγος."), ("Szpindel", "Σπίντελ", "Ο βιολόγος του πληρώματος."),
                  ("Isaac", "Άιζακ", ""), ("Major Amanda Bates", "Ταγματάρχης Αμάντα Μπέιτς", ""),
                  ("Amanda Bates", "Αμάντα Μπέιτς", "Στρατιωτικός."), ("Bates", "Μπέιτς", ""), ("Major", "Ταγματάρχης", ""),
                  ("John Smith", "Τζον Σμιθ", ""), ("John Doe", "Τζον Ντο", ""), ("John", "Τζον", "")]
        store = {n.casefold(): {"name": n, "name_out": o, "role": r, "relations": ""} for n, o, r in people}
        im._fold_short_names(store, "name", "name_out", ("role", "relations"))
        self.assertEqual(sorted(store), ["isaac szpindel", "john", "john doe", "john smith", "major amanda bates"],
                         "'John' of two Johns stays")
        self.assertEqual(store["isaac szpindel"]["role"], "Ο βιολόγος του πληρώματος.", "the fullest description")
        self.assertEqual(sorted(store["isaac szpindel"]["aka"]), [("Isaac", "Άιζακ"), ("Szpindel", "Σπίντελ")])
        self.assertEqual(len(store["major amanda bates"]["aka"]), 3)
        pairs = im.glossary_items({"data": {"people": list(store.values()), "terms": []}})
        self.assertIn(("Szpindel", "Σπίντελ"), pairs, "short forms go to the Glossary too")
        self.assertIn(("Isaac Szpindel", "Άιζακ Σπίντελ"), pairs)
        FAKE.mode = "both_ways"
        rec = self.make("characters")
        self.assertNotIn("harbour council", [p["name"].casefold() for p in rec["data"]["people"]])
        self.assertIn("harbour council", [t["term"] for t in rec["data"]["terms"]])

    def test_chapter_summaries_and_a_missed_chapter(self):
        FAKE.mode = "drop_chapter"
        rec = self.make("chapter_summaries")
        self.assertTrue(FAKE.dropped_chapter, "the stand-in left chapter 2 out once")
        self.assertEqual([c["n"] for c in rec["data"]["chapters"]], [1, 2, 3, 4])
        self.assertTrue(all(c["summary"] for c in rec["data"]["chapters"]), "the missed chapter is asked again")
        self.assertEqual(bi._heading_count(rec["text"]), 4)
        self.assertRegex(rec["text"], r"## 1\. Κεφάλαιο 1\n.+ \(σ\. 1(–\d+)?\)")
        self.assertEqual(rec["warnings"], [])

    def test_one_chapter_in_detail(self):
        rec = self.make("chapter", chapter=2)
        self.assertEqual(rec["chapter"], 2)
        self.assertEqual(rec["data"]["chapter"]["title"], "Το λιμάνι")
        self.assertTrue(rec["text"].startswith("## 2. Το λιμάνι\n"), rec["text"][:40])
        self.assertRegex(rec["text"], r"\(σ\. \d+(–\d+)?\)$")
        self.assertEqual(rec["label"], "Κεφάλαιο 2: Το λιμάνι")
        given = [c for sp, c in FAKE.calls if "ONE chapter" in sp][0]
        self.assertIn("(Scene 2.1.)", given, "the chapter's own text")
        self.assertNotIn("(Scene 1.", given)
        self.assertNotIn("(Scene 3.", given, "nothing from the chapters after it")
        self.assertTrue(self.make("chapter", chapter=2).get("reused"), "kept: asked again, no request")
        third = self.make("chapter", chapter=3)
        self.assertFalse(third.get("reused"), "another chapter is made")
        self.assertEqual(third["chapter"], 3)
        for bad in (None, 0, 99):
            with self.assertRaises(bi.InsightsError):
                self.make("chapter", chapter=bad)
        # a piece of a long part keeps its number
        self.book = self.novel()
        with mock.patch.object(im, "CHAPTER_MAX_CHARS", 6000), mock.patch.object(im, "PIECE_CHARS", 3500):
            rec = self.make("chapter", chapter=2)
        self.assertRegex(rec["data"]["chapter"]["title"], r"^Το λιμάνι \(1/\d\)$")

    def test_recap_reads_only_the_pages_read(self):
        pages, _ = im.extract_pages(str(self.book), "txt")
        rec = self.make("recap", until=2)
        self.assertEqual(rec["label"], "Η ιστορία ως τώρα (σ. 2)")
        given = [c for sp, c in FAKE.calls if "THE STORY SO FAR" in sp][0]
        scenes = lambda text: set(re.findall(r"\(Scene \d+\.\d+\.\)", text))  # noqa: E731  (unique per paragraph)
        self.assertTrue(scenes(pages[1][1]) & scenes(given), "the chosen page reaches the model")
        for _, later in pages[2:]:
            self.assertFalse((scenes(later) - scenes(pages[1][1])) & scenes(given),
                             "nothing after the chosen page reaches the model")
        self.assertEqual(rec["until"], 2)
        with self.assertRaises(bi.InsightsError):
            self.make("recap", until=None)
        with self.assertRaises(bi.InsightsError):
            self.make("recap", until=0)

    def test_a_page_before_the_text_says_where_it_begins(self):
        """Blindsight's text begins on page 4 (pages 1-3 are its cover and blank pages): a question "up to page 3"
        answered only "Invalid choice." Now: from which page (an EPUB: chapter) the book's text begins."""
        pages, _ = im.extract_pages(str(self.book), "txt")
        later = [(n + 3, t) for n, t in pages]  # text from page 4
        want = "Το κείμενο του βιβλίου αρχίζει από τη σελίδα 4: διαλέξτε αυτή ή μεγαλύτερη σελίδα."
        with mock.patch.object(im, "extract_pages", return_value=(later, "page")):
            with self.assertRaises(bi.InsightsError) as cm:
                run(im.ask_book(str(self.book), "txt", "Who is the narrator?", "greek", "fake-key", until=3))
            self.assertEqual((cm.exception.code, cm.exception.user_message, cm.exception.http_status),
                             ("before_text", want, 400))
            self.assertEqual(cm.exception.to_dict(), {"code": "before_text", "message": want}, "what the page shows")
            for kind in ("recap", "characters_so_far", "relations"):
                with self.assertRaises(bi.InsightsError) as cm:
                    self.make(kind, until=2)
                self.assertEqual(cm.exception.user_message, want, kind)
            with self.assertRaises(bi.InsightsError) as cm:
                self.make("recap", until=None)
            self.assertEqual(cm.exception.code, "invalid_request", "no page chosen at all: as before")
            self.assertEqual(FAKE.calls, [], "refused before asking Gemini")
            rec = run(im.ask_book(str(self.book), "txt", "Who is the narrator?", "greek", "fake-key", until=4,
                                  job_output_dir=self.out))
            self.assertTrue(rec["answer"], "from page 4: answered")
        with mock.patch.object(im, "extract_pages", return_value=([(2, t) for _, t in pages[:1]], "chapter")):
            with self.assertRaises(bi.InsightsError) as cm:
                run(im.ask_book(str(self.book), "epub", "Who is the narrator?", "greek", "fake-key", until=1))
        self.assertEqual(cm.exception.user_message,
                         "Το κείμενο του βιβλίου αρχίζει από το κεφάλαιο 2: διαλέξτε αυτό ή μεγαλύτερο κεφάλαιο.")
        with mock.patch.object(im, "extract_pages", return_value=([], "page")):
            with self.assertRaises(bi.InsightsError) as cm:
                run(im.ask_book(str(self.book), "txt", "Who is the narrator?", "greek", "fake-key", until=3))
        self.assertEqual((cm.exception.code, cm.exception.http_status), ("insufficient_text", 422), "no text at all")
        # the whole series' questions say the same for the book chosen
        src = Path("backend/series_insights.py").read_text(encoding="utf-8")
        self.assertIn("raise bi.page_limit_error(pages, until, unit)", src)
        self.assertNotIn("a question up to a page needs a page from", src)

    def test_blurb_and_the_catalogue_description(self):
        rec = self.make("blurb")
        self.assertGreater(bi.count_words(rec["text"]), 40)
        from backend.api import connections as api
        job = types.SimpleNamespace(job_id="lighthouse-job", target_lang="greek")
        (self.dir / "lighthouse-job").mkdir()
        bi.save_insight(self.dir / "lighthouse-job", rec)
        with mock.patch.object(api, "OUTPUT_DIR", self.dir):
            self.assertEqual(api._blurb(job), rec["text"])
            self.assertEqual(api._blurb(types.SimpleNamespace(job_id="none", target_lang="greek")), "")

    def test_quotes_are_word_for_word_with_their_page(self):
        pages, _ = im.extract_pages(str(self.book), "txt")
        rec = self.make("quotes")
        quotes = rec["data"]["quotes"]
        self.assertTrue(quotes)
        for q in quotes:
            page_text = dict(pages)[q["page"]]
            self.assertIn(im._fold(q["quote"]), im._fold(page_text), "every quote is on its page, word for word")
        self.assertTrue(all("brightest star" not in q["quote"] for q in quotes), "an invented passage is left out")
        self.assertTrue(any("not found word for word" in w for w in rec["warnings"]))
        self.assertIn("**«", rec["text"])
        self.assertIsNone(im.verify_quote("Too short.", 1, pages))
        self.assertEqual(im.verify_quote(" ".join(STORY[0].split()) + "  ", None, pages),
                         next(n for n, t in pages if STORY[0] in t))

    def test_study_guide_needs_its_four_sections(self):
        rec = self.make("study_guide")
        self.assertEqual(bi._heading_count(rec["text"]), 4)
        FAKE.reset()
        FAKE.mode = "short_guide"
        with self.assertRaises(bi.InsightsError) as ctx:
            self.make("study_guide", "english")
        self.assertEqual(ctx.exception.code, "ai_output_rejected")
        self.assertEqual(sum(1 for sp, _ in FAKE.calls if "STUDY GUIDE" in sp), 2, "written once more, then refused")

    def test_study_guide_with_theme_titles_and_page_markers(self):
        FAKE.mode = "titled_themes"
        rec = self.make("study_guide", "english")
        self.assertIn("- Nature and Tradition: ", rec["text"], "theme titles are no unknown names")
        self.assertIn("(see (p. 2))", rec["text"], "a page cited as [[N]] reads as the reader's page")
        self.assertNotIn("[[", rec["text"])

    def test_key_ideas_of_a_non_fiction_book(self):
        rec = self.make("key_ideas", "english")
        self.assertEqual(bi._heading_count(rec["text"]), 4)
        self.assertEqual((rec["label"], rec["kind"]), ("Key ideas", "key_ideas"))
        self.assertRegex(rec["text"], r"\(p\. \d+\)", "its evidence with the page")
        self.assertNotIn("[[", rec["text"])
        self.assertTrue(self.make("key_ideas", "english").get("reused"), "stored, not asked again")
        self.assertEqual(self.make("key_ideas")["label"], "Βασικές ιδέες")
        with mock.patch.object(FAKE, "lines", lambda greek, n: "Short."):
            with self.assertRaises(bi.InsightsError):  # too short: written once more, then refused
                run(im.generate_extra(str(self.book), "txt", "key_ideas", "english", "fake-key", title="lighthouse"))

    def test_a_follow_up_question_reads_the_earlier_exchange(self):
        first = run(im.ask_book(str(self.book), "txt", "Who is Nikos?", "english", "fake-key", job_output_dir=self.out))
        self.assertNotIn("follow_up_of", first)
        FAKE.reset()
        second = run(im.ask_book(str(self.book), "txt", "And what does he want?", "english", "fake-key",
                                 job_output_dir=self.out, follow_up_of="Who is Nikos?"))
        sp, content = next((s, c) for s, c in FAKE.calls if "answer a reader's question" in s)
        self.assertIn("FOLLOW-UP", sp)
        self.assertIn("<EARLIER>\nQ: Who is Nikos?\nA: " + first["answer"], content)
        self.assertEqual(second["follow_up_of"], "Who is Nikos?")
        FAKE.reset()
        run(im.ask_book(str(self.book), "txt", "Did he get it?", "english", "fake-key", job_output_dir=self.out,
                        follow_up_of="And what does he want?"))
        content = next(c for s, c in FAKE.calls if "answer a reader's question" in s)
        self.assertLess(content.index("Q: Who is Nikos?"), content.index("Q: And what does he want?"),
                        "the chain, oldest first")
        FAKE.reset()
        alone = run(im.ask_book(str(self.book), "txt", "Where is the harbour?", "english", "fake-key",
                                job_output_dir=self.out, follow_up_of="A question never asked"))
        self.assertNotIn("follow_up_of", alone, "an unknown question: it stands alone")
        self.assertFalse(any("<EARLIER>" in c for _, c in FAKE.calls))

    def test_a_follow_up_never_reads_an_answer_from_further_on(self):
        run(im.ask_book(str(self.book), "txt", "Who is Nikos?", "english", "fake-key", job_output_dir=self.out))
        run(im.ask_book(str(self.book), "txt", "Who is Elena?", "english", "fake-key", job_output_dir=self.out,
                        until=3))
        run(im.ask_book(str(self.book), "txt", "Who is Zorbas?", "english", "fake-key", job_output_dir=self.out,
                        until=1))
        for follows, follows_until, until, read in (("Who is Nikos?", None, 2, False),   # whole book: no
                                                    ("Who is Elena?", 3, 2, False),      # a later page: no
                                                    ("Who is Zorbas?", 1, 2, True),      # an earlier page: yes
                                                    ("Who is Elena?", 3, None, True)):   # asked of the whole book
            FAKE.reset()
            rec = run(im.ask_book(str(self.book), "txt", f"And then? ({follows})", "english", "fake-key",
                                  job_output_dir=self.out, until=until, follow_up_of=follows,
                                  follow_up_until=follows_until))
            content = next(c for s, c in FAKE.calls if "answer a reader's question" in s)
            self.assertEqual("<EARLIER>" in content, read, (follows, until))
            self.assertEqual(rec.get("follow_up_of"), follows if read else None)

    def test_the_pages_follow_text_read_from_page_pictures(self):
        import backend.parsers as parsers_mod
        from backend.scan_reader import GLYPH_SUFFIX, sidecar_path
        calls = []
        original = parsers_mod.parse_document

        def counting(*a, **k):
            calls.append(1)
            return original(*a, **k)
        with mock.patch.object(parsers_mod, "parse_document", counting):
            im._PAGES_CACHE.clear()
            im.extract_pages(str(self.book), "txt")
            im.extract_pages(str(self.book), "txt")
            self.assertEqual(len(calls), 1, "cached")
            side = sidecar_path(str(self.book), GLYPH_SUFFIX)
            side.write_text("{}", encoding="utf-8")
            try:
                im.extract_pages(str(self.book), "txt")
            finally:
                side.unlink()
            self.assertEqual(len(calls), 2, "pages read from their picture since: read again")

    def test_tidy(self):
        self.assertEqual(im.tidy("As told ([[12]]) and [[3]].", "greek", "page"), "As told (σ. 12) and (σ. 3).")
        self.assertEqual(im.tidy("See [[4]].", "english", "chapter"), "See (ch. 4).")
        self.assertEqual(im.tidy("The *Gannet* sailed; **bold** stays; 2 * 3 = 6.", "english", "page"),
                         "The Gannet sailed; **bold** stays; 2 * 3 = 6.")
        self.assertEqual(im.tidy("- **«Quote»** (p. 1) — note", "english", "page"), "- **«Quote»** (p. 1) — note")

    def test_timeline_in_story_order(self):
        rec = self.make("timeline", "english")
        events = rec["data"]["events"]
        told = [c for sp, c in FAKE.calls if "in the order they HAPPEN" in sp]
        self.assertEqual(len(told), 1)
        self.assertEqual([e["page"] for e in events], [e["page"] for e in reversed(json.loads(told[0])["events"])])
        self.assertIn("- **winter 1987** — ", rec["text"])
        FAKE.reset()
        FAKE.mode = "lossy_order"
        rec = self.make("timeline", "greek")
        self.assertIn("the events are in the order the book tells them", rec["warnings"])

    def test_wrong_language_and_quota(self):
        FAKE.mode = "wrong_lang"
        with self.assertRaises(bi.InsightsError) as ctx:
            self.make("blurb")
        self.assertEqual(ctx.exception.code, "ai_output_rejected")
        FAKE.reset()
        FAKE.mode = "quota"
        with self.assertRaises(bi.InsightsError) as ctx:
            self.make("characters")
        self.assertEqual(ctx.exception.code, "quota_exhausted")

    def test_stored_results_are_reused(self):
        first = self.make("chapter_summaries", "english")
        calls = len(FAKE.calls)
        again = self.make("chapter_summaries", "english")
        self.assertTrue(again.get("reused"))
        self.assertEqual(len(FAKE.calls), calls, "no request for a result already made")
        self.assertEqual(again["text"], first["text"])
        recap2 = self.make("recap", "english", until=2)
        recap3 = self.make("recap", "english", until=3)
        self.assertFalse(recap3.get("reused"), "another page is another recap")
        self.assertNotEqual(recap2["source_hash"], recap3["source_hash"])

    def test_questions(self):
        rec = run(im.ask_book(str(self.book), "txt", "Γιατί αρνείται η Ελένη να πουλήσει τον φάρο;", "auto",
                              "fake-key", title="lighthouse", job_output_dir=self.out))
        self.assertEqual(rec["language"], "greek")
        self.assertEqual(rec["pages"], [1])
        self.assertIn("(σ. 1)", rec["answer"])
        self.assertNotIn("*", rec["answer"], "no italics asterisks in an answer (live finding)")
        self.assertTrue(rec["whole_book"])
        rec2 = run(im.ask_book(str(self.book), "txt", "Who is Nikos?", "auto", "fake-key", job_output_dir=self.out))
        self.assertEqual(rec2["language"], "english")
        history = im.list_questions(self.out)
        self.assertEqual([h["question"] for h in history], ["Who is Nikos?", "Γιατί αρνείται η Ελένη να πουλήσει τον φάρο;"])
        run(im.ask_book(str(self.book), "txt", "Who is Nikos?", "english", "fake-key", job_output_dir=self.out))
        self.assertEqual(len(im.list_questions(self.out)), 2, "the same question is kept once")
        with self.assertRaises(bi.InsightsError):
            run(im.ask_book(str(self.book), "txt", "?", "auto", "fake-key"))
        # deleting: one question by its text, an unknown one changes nothing, then every question
        self.assertEqual(im.delete_questions(self.out, "Who is Nikos?"), 1)
        self.assertEqual([h["question"] for h in im.list_questions(self.out)],
                         ["Γιατί αρνείται η Ελένη να πουλήσει τον φάρο;"])
        self.assertEqual(im.delete_questions(self.out, "Not asked"), 0)
        self.assertEqual(len(im.list_questions(self.out)), 1)
        run(im.ask_book(str(self.book), "txt", "Who is Nikos?", "auto", "fake-key", job_output_dir=self.out))
        self.assertEqual(im.delete_questions(self.out), 2)
        self.assertEqual(im.list_questions(self.out), [])
        self.assertFalse((self.out / "insights" / "qa.json").exists())
        self.assertEqual(im.delete_questions(self.out), 0, "nothing to delete is no error")

    def test_an_answer_quoting_the_book_in_english_is_shown(self):
        """Live finding: "ποιος ειναι ο αφηγητης?" up to page 3 was refused twice ("names and titles stayed in Latin
        letters"): the answer quoted the book's English words and its narrator's name. It is shown, in one request."""
        FAKE.mode = "quoted_narrator"
        try:
            asked = len(FAKE.calls)
            rec = run(im.ask_book(str(self.book), "txt", "ποιος ειναι ο αφηγητης?", "auto", "fake-key",
                                  job_output_dir=self.out, until=1))
        finally:
            FAKE.mode = "ok"
        self.assertEqual(rec["language"], "greek")
        self.assertIn("Siri Keeton", rec["answer"])
        self.assertEqual(rec["pages"], [1])
        self.assertEqual(len(FAKE.calls) - asked, 1, "no second large request")
        FAKE.mode = "wrong_lang"  # an answer in the wrong language is still refused
        try:
            with self.assertRaises(bi.InsightsError) as ctx:
                run(im.ask_book(str(self.book), "txt", "Ποιος είναι ο Νίκος;", "auto", "fake-key"))
        finally:
            FAKE.mode = "ok"
        self.assertEqual(ctx.exception.code, "ai_output_rejected")

    def test_relevant_pages_of_a_long_book(self):
        pages = [(n, ("Weather notes about clouds and rain. " * 40)) for n in range(1, 60)]
        pages[30] = (31, "The keeper Elena hid the logbook under the stairs of the lighthouse. " * 10)
        chosen = im.relevant_pages("Where did Elena hide the logbook?", pages, budget=6000)
        numbers = [n for n, _ in chosen]
        self.assertIn(31, numbers)
        self.assertEqual(numbers, sorted(numbers), "in book order")
        self.assertLessEqual(sum(len(t) for _, t in chosen), 6000)
        self.assertEqual(im.relevant_pages("anything", pages[:3], budget=10_000), pages[:3], "a short book goes whole")
        spread = [n for n, _ in im.relevant_pages("Πού είναι το σημειωματάριο;", pages, budget=6000)]
        self.assertTrue(spread and min(spread) < 15 and max(spread) > 45, f"no shared word: spread {spread}")
        found = [n for n, _ in im.relevant_pages("Πού είναι το σημειωματάριο;", pages, budget=6000,
                                                 terms=["logbook", "hide"])]
        self.assertIn(31, found, "search words in the book's language")

    def test_a_greek_question_about_a_long_english_book(self):
        """Live finding (Blindsight): a Greek question shares no word with an English book, so only its last pages
        (the licence) were sent and every answer was "the text does not say". Now search words in the book's own
        language find the passage; without any, pages spread over the whole book go; a chapter overview goes along."""
        weather = "Weather notes about clouds and rain over the northern cape of the island. " * 30
        pages = [weather + f"(Day {n}.)" for n in range(1, 41)]
        pages[24] = "The keeper Elena hid the logbook under the stairs of the lighthouse. " * 12
        pages[-1] = "Licence. Permission is granted to copy, distribute and transmit this work. " * 12
        book = write_book("\n".join(f"=== PAGE {n} ===\n{t}" for n, t in enumerate(pages, 1)), self.dir, "long.txt")
        asked = lambda: [c for sp, c in FAKE.calls if "answer a reader's question" in sp][-1]  # noqa: E731
        with mock.patch.object(im, "ASK_FULL_CHARS", 12000):
            rec = run(im.ask_book(str(book), "txt", "Πού έκρυψε η Ελένη το ημερολόγιο;", "auto", "fake-key",
                                  job_output_dir=self.out))
            self.assertFalse(rec["whole_book"])
            self.assertIn("written in English", FAKE.searched[0], "search words in the book's language")
            self.assertIn("hid the logbook", asked(), "the passage is found")
            self.assertLessEqual(len(asked()), 12000 + 2000)
            run(im.ask_book(str(book), "txt", "Τι καιρό κάνει στο νησί;", "auto", "fake-key", job_output_dir=self.out))
            sent = [int(n) for n in re.findall(r"\[\[(\d+)\]\]", asked())]
            self.assertTrue(min(sent) <= 10 and max(sent) >= 30, f"spread over the whole book: {sent}")
            self.assertNotEqual(sorted(sent), [39, 40], "not just the last pages")
            self.assertNotIn("<OVERVIEW>", asked())
            bi.save_insight(self.out, {"insight_type": "chapter_summaries", "language": "greek",
                                       "text": "## 1. Ο φάρος\nΗ Ελένη κρατά το ημερολόγιο του φάρου. (σ. 1–40)"})
            run(im.ask_book(str(book), "txt", "Τι γίνεται στο τέλος;", "auto", "fake-key", job_output_dir=self.out))
            self.assertIn("<OVERVIEW>\n## 1. Ο φάρος", asked(), "the chapter overview made earlier goes along")
        whole = run(im.ask_book(str(self.book), "txt", "Ποιος είναι ο Νίκος;", "auto", "fake-key"))
        self.assertTrue(whole["whole_book"])
        self.assertNotIn("<OVERVIEW>", asked(), "a short book goes whole, as before")

    def test_existing_types_are_unchanged(self):
        self.assertEqual(list(bi.INSIGHT_TYPES), ["one_sentence", "short_summary", "extended_summary",
                                                  "standard_synopsis", "extended_synopsis"])
        self.assertFalse(set(bi.INSIGHT_TYPES) & set(im.EXTRA_TYPES))
        with self.assertRaises(bi.InsightsError):
            run(im.generate_extra(str(self.book), "txt", "short_summary", "greek", "k"))


# ---------------------------------------------------------------------------
# Through the API (a private server in this process, so the stand-in applies)
# ---------------------------------------------------------------------------

_PORT = None


def _start_server():
    global _PORT
    if _PORT:
        return
    import uvicorn
    from backend.main import app
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    _PORT = s.getsockname()[1]
    s.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=_PORT, log_level="error", lifespan="off"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{_PORT}/api/health", timeout=0.5)
            return
        except Exception:
            time.sleep(0.1)


def api(method, path, data=None, raw=False):
    body = json.dumps(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{_PORT}/api{path}", data=body, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            payload = r.read()
            return r.status, (payload if raw else json.loads(payload.decode("utf-8")))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8"))
        except Exception:
            return e.code, {}


def wait_task(task_id, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        st, t = api("GET", f"/insights/tasks/{task_id}")
        if t.get("status") in ("done", "error"):
            return t
        time.sleep(0.1)
    raise AssertionError("task timed out")


def new_job(text: str, name="test_insights_more.txt", layout=None):
    job = create_job("", name, "txt")
    src = UPLOADS / job.job_id / name
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_text(text, encoding="utf-8")
    update_job(job.job_id, file_path=str(src), file_type="txt", **({"layout_mode": layout} if layout else {}))
    return job.job_id


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = mock.patch("backend.ai_polisher._call_gemini_api", FAKE)
        cls.patch.start()
        _start_server()
        cls.job = new_job(book_text())

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()
        cleanup_test_jobs()

    def setUp(self):
        FAKE.reset()

    def generate(self, insight_type, language="greek", **extra):
        st, data = api("POST", "/insights/generate", {"job_id": self.job, "insight_type": insight_type,
                                                       "language": language, "api_key": "fake-key", **extra})
        self.assertEqual(st, 200, data)
        return wait_task(data["task_id"])

    def test_every_kind_through_the_api(self):
        for kind in ("characters", "chapter_summaries", "blurb", "quotes", "study_guide", "timeline"):
            t = self.generate(kind)
            self.assertEqual(t["status"], "done", (kind, t.get("error")))
            self.assertEqual(t["result"]["insight_type"], kind)
            self.assertTrue(t["result"]["text"])
        t = self.generate("recap", until=2)
        self.assertEqual(t["status"], "done", t.get("error"))
        st, listing = api("GET", f"/insights/{self.job}")
        kinds = {r["insight_type"] for r in listing["insights"]}
        self.assertTrue({"characters", "chapter_summaries", "recap", "blurb", "quotes", "study_guide", "timeline"} <= kinds)

    def test_export_glossary_and_checks(self):
        self.assertEqual(self.generate("characters")["status"], "done")
        st, data = api("POST", "/insights/export", {"job_id": self.job, "insight_type": "characters",
                                                     "language": "greek", "format": "pdf"})
        self.assertEqual(st, 200, data)
        st, pdf = api("GET", data["url"].replace("/api", "", 1), raw=True)
        self.assertEqual(st, 200)
        self.assertTrue(pdf.startswith(b"%PDF"))
        st, added = api("POST", "/insights/glossary", {"job_id": self.job, "language": "greek"})
        self.assertEqual(st, 200, added)
        self.assertEqual(added["added"], 3)
        st, glossary = api("GET", "/glossary")
        self.assertEqual(glossary.get("Elena Markou"), "Ελένη Μάρκου")
        st, only = api("POST", "/insights/glossary", {"job_id": self.job, "language": "greek", "sources": ["Nikos"]})
        self.assertEqual(only["added"], 1)
        st, err = api("POST", "/insights/glossary", {"job_id": self.job, "language": "english"})
        self.assertEqual(st, 404, "no English characters record yet")
        st, err = api("POST", "/insights/generate", {"job_id": self.job, "insight_type": "recap", "api_key": "k"})
        self.assertEqual(st, 400, "the story so far needs its page")
        st, err = api("POST", "/insights/generate", {"job_id": self.job, "insight_type": "poems", "api_key": "k"})
        self.assertEqual(st, 400)
        comic = new_job(book_text(), name="test_insights_comic.txt", layout="comic")
        st, err = api("POST", "/insights/generate", {"job_id": comic, "insight_type": "quotes", "api_key": "k"})
        self.assertEqual(st, 400, "comics have no text to quote")

    def test_questions_through_the_api(self):
        st, data = api("POST", "/insights/ask", {"job_id": self.job, "question": "Who keeps the lighthouse?",
                                                  "api_key": "fake-key"})
        self.assertEqual(st, 200, data)
        t = wait_task(data["task_id"])
        self.assertEqual(t["status"], "done", t.get("error"))
        self.assertIn("(p. 1)", t["result"]["answer"])
        st, listing = api("GET", f"/insights/{self.job}/questions")
        self.assertEqual(listing["questions"][0]["question"], "Who keeps the lighthouse?")
        st, err = api("POST", "/insights/ask", {"job_id": self.job, "question": "?", "api_key": "k"})
        self.assertEqual(st, 400)
        # deleting through the API: one by its text, then all; neither asked for is refused
        for q in ("Who is Nikos?", "Where is the lighthouse?"):
            st, data = api("POST", "/insights/ask", {"job_id": self.job, "question": q, "api_key": "fake-key"})
            self.assertEqual(wait_task(data["task_id"])["status"], "done")
        st, err = api("DELETE", f"/insights/{self.job}/questions")
        self.assertEqual(st, 400, "no question named and not all: nothing is deleted")
        st, err = api("DELETE", f"/insights/{self.job}/questions?question=%20")
        self.assertEqual(st, 400)
        self.assertEqual(len(api("GET", f"/insights/{self.job}/questions")[1]["questions"]), 3)
        st, data = api("DELETE", f"/insights/{self.job}/questions?question=Who%20is%20Nikos%3F")
        self.assertEqual(st, 200, data)
        self.assertEqual(data["deleted"], 1)
        self.assertEqual([q["question"] for q in data["questions"]], ["Where is the lighthouse?", "Who keeps the lighthouse?"])
        st, data = api("DELETE", f"/insights/{self.job}/questions?all=true")
        self.assertEqual((st, data["deleted"], data["questions"]), (200, 2, []))
        st, err = api("DELETE", "/insights/0123456789abcdef0123456789abcdef/questions?all=true")
        self.assertEqual(st, 404, "an unknown book")

    def test_analysis_gives_the_page_range(self):
        st, a = api("GET", f"/insights/{self.job}/analysis")
        self.assertEqual(st, 200)
        self.assertEqual((a["first_page"], a["unit"]), (1, "page"))
        self.assertGreater(a["last_page"], 3)
        self.assertEqual([c["title"] for c in a["chapters"]], ["Chapter One", "Chapter Two", "Chapter Three", "Chapter Four"])
        self.assertEqual([c["n"] for c in a["chapters"]], [1, 2, 3, 4])
        self.assertTrue(all(c["first"] <= c["last"] and c["piece"] is None for c in a["chapters"]))

    def test_one_chapter_through_the_api(self):
        t = self.generate("chapter", chapter=3)
        self.assertEqual(t["status"], "done", t.get("error"))
        self.assertEqual((t["result"]["insight_type"], t["result"]["chapter"]), ("chapter", 3))
        self.assertTrue(t["result"]["text"].startswith("## 3. "))
        st, err = api("POST", "/insights/generate", {"job_id": self.job, "insight_type": "chapter", "language": "greek",
                                                      "api_key": "fake-key"})
        self.assertEqual(st, 400, err)
        st, data = api("POST", "/insights/export", {"job_id": self.job, "insight_type": "chapter", "language": "greek",
                                                     "format": "txt"})
        self.assertEqual(st, 200, data)

    def test_existing_summaries_still_work(self):
        st, data = api("POST", "/insights/generate", {"job_id": self.job, "insight_type": "summary",
                                                       "language": "english", "api_key": "fake-key"})
        self.assertEqual(st, 200, data)
        t = wait_task(data["task_id"])
        self.assertEqual(t["status"], "done", t.get("error"))
        self.assertEqual(t["result"]["insight_type"], "short_summary")


if __name__ == "__main__":
    unittest.main()
