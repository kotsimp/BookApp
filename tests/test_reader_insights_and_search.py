"""
test_reader_insights_and_search.py - The reader's features: Book Insights without spoilers, the relationship map, the
vocabulary, "previously in the series", the book at a glance, search in every book and the e-reader catalogue's
folders. Gemini is the stand-in of test_book_insights_more (with answers for the new tasks, mistakes included).

1. No spoilers: "characters so far" and questions up to a page read only the pages up to there; the whole book's
   characters list (Glossary, EPUB page, series) is never replaced; a question asked both ways is kept twice and
   deleted one at a time; a long book's chapter overview stops at the page; the earlier kinds' stored results are
   still reused (their source hash did not change).
2. The relationship map: drawn from the characters list (made first when missing, kept), links only between the
   people of the list, one per pair, a label in another language left out, a list of fewer than two people or a
   map without links rejected, reused without requests.
3. The vocabulary: only words the book has (the page corrected), no names, no meanings in the wrong language, one
   per dictionary form, the sentence each comes in, the words of the book's own translation; the CSV for Anki.
4. Previously in the series: the earlier books in order from what Book Insights keeps, a synopsis made for a book
   without any, a comic left out, one section per book, stored and reused.
5. The book at a glance: words, times, dialogue, names (a Greek name's forms together), difficulty, chapters.
6. Search in every book: accents, case and longer forms; phrases; pages per book; another user's books never;
   changed and deleted books; the search without FTS5 gives the same pages.
7. The e-reader catalogue: the first page as before when there is nothing to put in folders; Series, Reading now
   and Recent when there is.
8. Everything through the API, against a private server in this process.
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import sys
sys.path.insert(0, ".")
sys.path.insert(0, "tests")
import asyncio
import json
import os
import re
import tempfile
import time
import types
import unittest
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from backend import book_insights as bi
from backend import book_stats
from backend import insights_more as im
from backend import library_search as ls

import test_book_insights_more as more

ATOM = "{http://www.w3.org/2005/Atom}"


# ---------------------------------------------------------------------------
# The stand-in Gemini, with answers for the new tasks
# ---------------------------------------------------------------------------

class Fake(more.FakeGemini):
    def reset(self):
        super().reset()
        self.translated_given = False

    async def __call__(self, content, api_key, system_prompt, session=None, temperature=0.25, exclude_models=None,
                       bypass_cache=False, meta_out=None, cache_gate=None, prefer_models=None):
        sp = system_prompt
        greek = "Modern Greek" in sp
        if "learner of" in sp:  # the vocabulary
            self.calls.append((sp, content))
            self.translated_given = self.translated_given or "<TRANSLATION>" in content
            pages = [int(p) for p in re.findall(r"\[\[(\d+)\]\]", content.split("<TRANSLATION>")[0])]
            first, last = pages[0], pages[-1]
            words = [
                {"word": "lighthouse", "lemma": "lighthouse", "meaning": "φάρος" if greek else "a tower with a lamp",
                 "page": last},  # cited on the wrong page: corrected to the first page that has it
                {"word": "harbour", "lemma": "harbour", "meaning": "λιμάνι" if greek else "a port", "page": first},
                {"word": "flibbertigibbet", "lemma": "flibbertigibbet", "meaning": "φλύαρος", "page": first},
                {"word": "Elena", "lemma": "Elena", "meaning": "Ελένη", "page": first},
                {"word": "council", "lemma": "council", "meaning": "a governing body" if greek else "συμβούλιο",
                 "page": first},
                {"word": "harbour", "lemma": "harbour", "meaning": "λιμάνι", "page": first},
            ]
            return json.dumps({"words": words}, ensure_ascii=False)
        if "List the RELATIONS" in sp:  # the relationship map
            self.calls.append((sp, content))
            assert len(json.loads(content)["people"]) >= 2
            if self.mode == "no_links":
                return json.dumps({"links": []})
            wrong = self.mode == "wrong_label"  # a label in the other language
            links = [{"a": 0, "b": 1, "label": "αδελφή" if greek != wrong else "sister"},
                     {"a": 1, "b": 0, "label": "αδελφός"},              # the same pair again
                     {"a": 0, "b": 0, "label": "self"},                 # never a link to oneself
                     {"a": 0, "b": 99, "label": "nobody"}]              # not in the list
            return json.dumps({"links": links}, ensure_ascii=False)
        if "list the PEOPLE" in sp and self.mode == "mixed_sections":
            # live finding (Blindsight up to page 40): one section answered in English, the next in Greek with the
            # names left in Latin letters
            self.calls.append((sp, content))
            self.sections_seen = getattr(self, "sections_seen", 0) + 1
            if self.sections_seen == 1:
                people = [{"name": "Elena Markou", "name_out": "Ελένη Μάρκου",
                           "role": "The keeper of the old lighthouse of Port Avra, who writes down every ship.",
                           "relations": "Sister of Nikos."},
                          {"name": "Nikos", "name_out": "Νίκος", "role": "Her brother.", "relations": ""}]
            else:
                people = [{"name": "Elena Markou", "name_out": "Ελένη Μάρκου", "role": "Η φύλακας του φάρου.",
                           "relations": "Αδελφή του Nikos."},
                          {"name": "Nikos", "name_out": "Νίκος", "role": "Ο αδελφός της Elena Markou.", "relations": ""}]
            return json.dumps({"people": people, "terms": []}, ensure_ascii=False)
        if "PREVIOUSLY IN THE SERIES" in sp:
            self.calls.append((sp, content))
            titles = re.findall(r"<<BOOK \d+: ([^>]+)>>", content)
            if self.mode == "one_heading":
                return f"## {titles[0]}\n{self.lines(greek, 4)}\n\n{self.lines(greek, 4)}"
            body = "\n\n".join(f"## {t}\n{self.lines(greek, 4)}" for t in titles)
            return body + f"\n\n## {'Πού βρίσκεται η ιστορία' if greek else 'Where things stand'}\n{self.lines(greek, 3)}"
        return await super().__call__(content, api_key, system_prompt, session=session, temperature=temperature,
                                      exclude_models=exclude_models, bypass_cache=bypass_cache, meta_out=meta_out,
                                      cache_gate=cache_gate, prefer_models=prefer_models)


FAKE = Fake()


def run(coro):
    return asyncio.run(coro)


def scenes(text: str) -> set:
    return set(re.findall(r"\(Scene \d+\.\d+\.\)", text))  # unique per paragraph of the test book


class _Module(unittest.TestCase):
    def setUp(self):
        FAKE.reset()
        self.patch = mock.patch("backend.ai_polisher._call_gemini_api", FAKE)
        self.patch.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.book = more.write_book(more.book_text(), self.dir)
        self.out = self.dir / "out"
        self.out.mkdir()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def make(self, insight_type, language="greek", **kw):
        return run(im.generate_extra(str(self.book), "txt", insight_type, language, "fake-key",
                                     title="lighthouse", job_output_dir=self.out, **kw))

    def given(self, marker):
        return [c for sp, c in FAKE.calls if marker in sp]


# ---------------------------------------------------------------------------
# 1. No spoilers
# ---------------------------------------------------------------------------

class NoSpoilerTests(_Module):
    def test_characters_so_far_read_only_the_pages_read_and_keep_the_whole_list(self):
        pages, _ = im.extract_pages(str(self.book), "txt")
        whole = self.make("characters")
        FAKE.calls.clear()
        rec = self.make("characters_so_far", until=2)
        self.assertEqual(rec["insight_type"], "characters_so_far")
        self.assertEqual(rec["kind"], "characters")
        self.assertEqual(rec["label"], "Πρόσωπα ως τώρα (σ. 2)")
        sent = " ".join(self.given("list the PEOPLE"))
        self.assertTrue(scenes(pages[1][1]) & scenes(sent), "the pages read reach the model")
        for _, later in pages[2:]:
            self.assertFalse((scenes(later) - scenes(pages[1][1])) & scenes(sent), "nothing after the page does")
        self.assertTrue(rec["data"]["people"])
        kept = bi.load_insight(self.out, "characters", "greek")
        self.assertEqual(kept["text_hash"], whole["text_hash"], "the whole book's list (Glossary, EPUB, series) stays")
        self.assertTrue((self.out / "insights" / "characters_so_far_greek.json").is_file())
        for bad in (None, 0):
            with self.assertRaises(bi.InsightsError):
                self.make("characters_so_far", until=bad)

    def test_sections_in_mixed_languages_keep_the_greek_descriptions(self):
        """Live finding (Blindsight up to page 40): a section answered in English, the next in Greek with names in
        Latin letters. The English descriptions won as the longer ones and every description was then blanked, so
        the relationship map had nothing to draw. Now the Greek ones win and their names are written in Greek."""
        FAKE.mode = "mixed_sections"
        halves = lambda pages, max_chars=0: [pages[:len(pages) // 2], pages[len(pages) // 2:]]  # noqa: E731
        with mock.patch.object(im, "page_sections", halves):
            rec = self.make("characters_so_far", until=4)
        people = {p["name"]: p for p in rec["data"]["people"]}
        self.assertEqual(people["Elena Markou"]["role"], "Η φύλακας του φάρου.")
        self.assertEqual(people["Elena Markou"]["relations"], "Αδελφή του Νίκος.", "the name in the list's Greek")
        self.assertEqual(people["Nikos"]["role"], "Ο αδελφός της Ελένη Μάρκου.")
        self.assertEqual(rec["warnings"], [], "nothing blanked")
        self.assertEqual(im._greek_names("The brother of Nikos.", {"nikos": "Νίκος"}), "The brother of Nikos.",
                         "an English description is left to the language check")
        self.assertFalse(im._better("A longer description in English.", "Ελληνικά.", "greek"))
        self.assertTrue(im._better("Μεγαλύτερη ελληνική περιγραφή.", "Ελληνικά.", "greek"))
        self.assertEqual(im._greek_spellings([{"term": "Mission Control", "term_out": "Κέντρο Ελέγχου"}]), {},
                         "a translated term does not line up word by word")
        # a short Greek description with a long name is still Greek (live finding: "Γιος του Jim Moore.")
        spell = im._greek_spellings([{"name": "Jim Moore", "name_out": "Τζιμ Μουρ"}])
        self.assertEqual(im._greek_names("Γιος του Jim Moore.", spell), "Γιος του Τζιμ Μουρ.")
        # a word with letters of another script is never copied, the clean ones are (live finding: "Τζิม" with Thai
        # look-alikes, and "Jim" alone known as "Τζιμ")
        spell = im._greek_spellings([{"name": "Jim Moore", "name_out": "Τζิม Μουρ", "aka": [("Jim", "Τζιμ")]}])
        self.assertEqual(spell, {"moore": "Μουρ", "jim": "Τζιμ"})
        self.assertEqual(im._greek_names("Γιος του Jim Moore.", spell), "Γιος του Τζιμ Μουρ.")

    def test_a_question_up_to_a_page(self):
        pages, _ = im.extract_pages(str(self.book), "txt")
        q = "Γιατί αρνείται η Ελένη να πουλήσει τον φάρο;"
        whole = run(im.ask_book(str(self.book), "txt", q, "auto", "fake-key", job_output_dir=self.out))
        self.assertNotIn("until", whole, "a question of the whole book is stored as before")
        prompt, content = [(sp, c) for sp, c in FAKE.calls if "answer a reader's question" in sp][-1]
        self.assertNotIn("has read the book only up to", prompt)
        limited = run(im.ask_book(str(self.book), "txt", q, "auto", "fake-key", job_output_dir=self.out, until=2))
        self.assertEqual(limited["until"], 2)
        prompt, content = [(sp, c) for sp, c in FAKE.calls if "answer a reader's question" in sp][-1]
        self.assertIn("has read the book only up to page 2", prompt)
        self.assertTrue(scenes(pages[1][1]) & scenes(content))
        for _, later in pages[2:]:
            self.assertFalse((scenes(later) - scenes(pages[1][1])) & scenes(content), "nothing after the page")
        history = im.list_questions(self.out)
        self.assertEqual([(h["question"], h.get("until")) for h in history], [(q, 2), (q, None)],
                         "the same question asked both ways is kept twice")
        run(im.ask_book(str(self.book), "txt", q, "auto", "fake-key", job_output_dir=self.out, until=2))
        self.assertEqual(len(im.list_questions(self.out)), 2, "asked again up to the same page: kept once")
        self.assertEqual(im.delete_questions(self.out, q, 2), 1)
        self.assertEqual([h.get("until") for h in im.list_questions(self.out)], [None])
        run(im.ask_book(str(self.book), "txt", q, "auto", "fake-key", job_output_dir=self.out, until=3))
        self.assertEqual(im.delete_questions(self.out, q, None), 1, "only the whole book's answer")
        self.assertEqual([h.get("until") for h in im.list_questions(self.out)], [3])
        run(im.ask_book(str(self.book), "txt", q, "auto", "fake-key", job_output_dir=self.out))
        self.assertEqual(im.delete_questions(self.out, q), 2, "by its text alone: every answer, as before")
        with self.assertRaises(bi.InsightsError):
            run(im.ask_book(str(self.book), "txt", q, "auto", "fake-key", until=0))

    def test_a_long_book_overview_stops_at_the_page(self):
        self.book = more.write_book(more.book_text(paras_per_chapter=30), self.dir, "long.txt")
        self.make("chapter_summaries")
        rows = bi.load_insight(self.out, "chapter_summaries", "greek")["data"]["chapters"]
        until = rows[1]["last"]
        pages, _ = im.extract_pages(str(self.book), "txt")
        read = sum(len(t) for n, t in pages if n <= until)
        with mock.patch.object(im, "ASK_FULL_CHARS", read // 2):  # too long to go whole: by its parts
            run(im.ask_book(str(self.book), "txt", "Τι κάνει η Ελένη;", "greek", "fake-key", job_output_dir=self.out,
                            until=until))
        prompt, content = [(sp, c) for sp, c in FAKE.calls if "answer a reader's question" in sp][-1]
        overview = content.split("</OVERVIEW>")[0]
        self.assertIn("chapters read so far", prompt)
        self.assertIn(f"## {rows[1]['n']}.", overview)
        for later in rows[2:]:
            if later["last"] > until:
                self.assertNotIn(f"## {later['n']}.", overview, "a chapter that ends later is left out")

    def test_the_earlier_kinds_keep_their_stored_results(self):
        rec = self.make("blurb")
        pages, _ = im.extract_pages(str(self.book), "txt")
        full = "\n\n".join(t for _, t in pages)
        self.assertEqual(rec["source_hash"], bi._text_hash(f"blurb|None|{full}"),
                         "the same source hash as before these features: stored results are still reused")
        FAKE.calls.clear()
        self.assertTrue(self.make("blurb").get("reused"))
        self.assertEqual(FAKE.calls, [])


# ---------------------------------------------------------------------------
# 2. The relationship map
# ---------------------------------------------------------------------------

class RelationsTests(_Module):
    def test_a_map_from_the_characters_list(self):
        rec = self.make("relations")
        self.assertTrue(bi.load_insight(self.out, "characters", "greek"), "the characters list is made and kept")
        nodes, links = rec["data"]["nodes"], rec["data"]["links"]
        self.assertEqual(rec["data"]["base"], "characters")
        ids = {n["id"] for n in nodes}
        self.assertTrue(all(link["a"] in ids and link["b"] in ids and link["a"] != link["b"] for link in links))
        self.assertEqual(len(links), 1, "the same pair twice, a link to oneself and one out of the list: left out")
        self.assertEqual(links[0]["label"], "αδελφή")
        self.assertEqual(sum(n["degree"] for n in nodes), 2 * len(links))
        self.assertIn("## Σχέσεις", rec["text"])
        self.assertIn(f"**{nodes[0]['name']}** — **{nodes[1]['name']}**: αδελφή", rec["text"])
        FAKE.calls.clear()
        self.assertTrue(self.make("relations").get("reused"))
        self.assertEqual(FAKE.calls, [], "a stored map is reused without requests")

    def test_a_label_in_another_language(self):
        FAKE.mode = "wrong_label"
        rec = self.make("relations")
        self.assertEqual(rec["data"]["links"][0]["label"], "", "the label is left out, the link stays")
        self.assertTrue(any("label" in w for w in rec["warnings"]))
        self.assertNotIn("sister", rec["text"])

    def test_a_map_up_to_a_page(self):
        rec = self.make("relations", until=2)
        self.assertEqual(rec["data"]["base"], "characters_so_far")
        self.assertEqual(rec["label"], "Χάρτης σχέσεων (σ. 2)")
        self.assertEqual(bi.load_insight(self.out, "characters_so_far", "greek")["until"], 2)
        self.assertIsNone(bi.load_insight(self.out, "characters", "greek"), "the whole book is not read")

    def test_a_map_needs_two_people_and_a_link(self):
        FAKE.mode = "no_links"
        with self.assertRaises(bi.InsightsError) as ctx:
            self.make("relations")
        self.assertIn("no relations found", str(ctx.exception))
        ctx2 = im._Ctx(pages=[], unit="page", full="", lang="greek", src_lang="english", api_key="k", session=None,
                       title="t", words=0, base={"data": {"people": [{"name": "Elena"}]}})
        with self.assertRaises(bi.InsightsError) as ctx:
            run(im._relations(ctx2))
        self.assertIn("not enough people", str(ctx.exception))
        # trying again would not help (live finding: The Black Cat names no one but its cat): said plainly, not as a
        # rejected answer to try again
        self.assertEqual((ctx.exception.code, ctx.exception.http_status), ("too_few_people", 422))
        self.assertIn("τουλάχιστον δύο πρόσωπα με όνομα", ctx.exception.to_dict()["message"])
        self.assertEqual(bi.rejection_reasons("not enough people for a map"),
                         ["Ο κατάλογος προσώπων έχει λιγότερα από δύο πρόσωπα."])


# ---------------------------------------------------------------------------
# 3. The vocabulary
# ---------------------------------------------------------------------------

class VocabularyTests(_Module):
    def test_words_of_the_book_with_their_sentence(self):
        rec = self.make("vocabulary")
        words = rec["data"]["words"]
        found = {w["word"] for w in words}
        self.assertEqual(found, {"lighthouse", "harbour"},
                         "an invented word, a name and a meaning in the wrong language are left out; one per lemma")
        pages, _ = im.extract_pages(str(self.book), "txt")
        text_of = dict(pages)
        for w in words:
            self.assertRegex(text_of[w["page"]].lower(), rf"\b{w['word']}\b", "the page really has the word")
            self.assertIn(w["word"], w["example"].lower())
            self.assertIn(w["example"].strip("…"), " ".join(text_of[w["page"]].split()))
        light = next(w for w in words if w["word"] == "lighthouse")
        first_with = next(n for n, t in pages if re.search(r"\blighthouse\b", t.lower()))
        self.assertLessEqual(light["page"], pages[-1][0])
        self.assertTrue(any("not found in the book" in w for w in rec["warnings"]))
        self.assertTrue(any("another language" in w for w in rec["warnings"]))
        self.assertIn("**lighthouse** — φάρος (σ.", rec["text"])
        self.assertFalse(rec["data"]["translation"])
        self.assertGreaterEqual(first_with, 1)

    def test_the_words_of_the_book_translation(self):
        pages, _ = im.extract_pages(str(self.book), "txt")
        translated = self.dir / "lighthouse_translated_greek.txt"
        translated.write_text("\n\n".join(f"=== PAGE {n} ===\nΗ Ελένη φυλάει τον φάρος στο λιμάνι." for n, _ in pages),
                              encoding="utf-8")
        rec = self.make("vocabulary", translations={"greek": str(translated)})
        self.assertTrue(FAKE.translated_given, "the translation goes with its pages")
        self.assertTrue(rec["data"]["translation"])
        self.assertTrue(all(w["in_translation"] for w in rec["data"]["words"]))
        self.assertTrue(any("meanings are the words the book's translation uses" in w for w in rec["warnings"]))
        plain = self.make("vocabulary")  # another source: made again, not the stored one
        self.assertFalse(plain.get("reused"))
        self.assertTrue(im.in_translation("φάρος, πύργος", "Ο ΦΑΡΟΣ έλαμπε"))
        self.assertFalse(im.in_translation("λιμάνι", "Ο φάρος έλαμπε"))
        self.assertEqual(im.translation_pages(None), {})

    def test_the_csv_for_anki(self):
        rec = self.make("vocabulary")
        path = im.export_vocabulary_csv(rec, self.out)
        self.assertEqual(path.suffix, ".csv")
        import csv
        rows = list(csv.reader(path.read_text(encoding="utf-8").splitlines()))
        self.assertEqual(len(rows), len(rec["data"]["words"]))
        self.assertTrue(all(len(r) == 4 for r in rows))
        self.assertEqual(rows[0][1], rec["data"]["words"][0]["meaning"])
        self.assertTrue(rows[0][3].startswith("σ. "))
        with self.assertRaises(bi.InsightsError):
            im.export_vocabulary_csv(self.make("blurb"), self.out)

    def test_sentence_with(self):
        text = "The sea was calm. Then the gloaming came over the harbour, slowly! Night fell."
        self.assertEqual(im.sentence_with("gloaming", text), "Then the gloaming came over the harbour, slowly!")
        self.assertEqual(im.sentence_with("absent", text), "")
        long = "word " * 200 + "gloaming " + "word " * 200 + "."
        cut = im.sentence_with("gloaming", long, limit=120)
        self.assertIn("gloaming", cut)
        self.assertLessEqual(len(cut), 125)


# ---------------------------------------------------------------------------
# 4. Previously in the series
# ---------------------------------------------------------------------------

class SeriesRecapTests(_Module):
    def setUp(self):
        super().setUp()
        self.books = []
        for i, name in enumerate(("Book One", "Book Two", "Comic Three"), 1):
            out_dir = self.dir / f"book{i}"
            out_dir.mkdir()
            src = self.dir / f"book{i}.{'cbz' if i == 3 else 'txt'}"
            src.write_text(more.book_text(), encoding="utf-8")
            self.books.append({"job_id": f"job{i}", "title": name, "out_dir": str(out_dir), "file_path": str(src),
                               "file_type": "cbz" if i == 3 else "txt"})
        bi.save_insight(Path(self.books[0]["out_dir"]), {
            "insight_type": "standard_synopsis", "language": "greek", "text": " ".join(more.GR_LINES * 4)})
        self.made = []

        async def fake_generate(text, kind, language, api_key, title="", job_output_dir=None, progress=None,
                                session=None):
            self.made.append((kind, title, str(job_output_dir)))
            rec = {"insight_type": kind, "language": language or "greek", "text": " ".join(more.GR_LINES * 3)}
            bi.save_insight(job_output_dir, rec)
            return rec

        self.gen = mock.patch.object(bi, "generate_insight", fake_generate)
        self.gen.start()

    def tearDown(self):
        self.gen.stop()
        super().tearDown()

    def recap(self, **kw):
        return run(im.generate_series_recap(self.books, "greek", "english", "fake-key", title="Book Four",
                                            series_name="The Lighthouse", position=4, job_output_dir=self.out, **kw))

    def test_the_earlier_books_in_order(self):
        rec = self.recap()
        self.assertEqual(self.made, [("standard_synopsis", "Book Two", self.books[1]["out_dir"])],
                         "a book without a summary gets a synopsis of its own first, kept with it")
        self.assertTrue(bi.load_insight(Path(self.books[1]["out_dir"]), "standard_synopsis", "greek"))
        content = self.given("PREVIOUSLY IN THE SERIES")[0]
        self.assertLess(content.index("<<BOOK 1: Book One>>"), content.index("<<BOOK 2: Book Two>>"))
        self.assertNotIn("Comic Three", content, "a comic has no text to recap")
        self.assertTrue(any("Comic Three" in w for w in rec["warnings"]))
        self.assertEqual([b["job_id"] for b in rec["data"]["books"]], ["job1", "job2"])
        self.assertEqual(rec["label"], "Τα προηγούμενα της σειράς: The Lighthouse")
        self.assertIn("## Book One", rec["text"])
        FAKE.calls.clear()
        self.assertTrue(self.recap().get("reused"))
        self.assertEqual(FAKE.calls, [], "a stored recap is reused without requests")
        self.assertEqual(len(self.made), 1, "the synopsis made is now the book's own")

    def test_a_section_for_each_book(self):
        FAKE.mode = "one_heading"
        with self.assertRaises(bi.InsightsError) as ctx:
            self.recap()
        self.assertIn("a section for each book", ctx.exception.detail)
        with self.assertRaises(bi.InsightsError):
            run(im.generate_series_recap([], "greek", None, "fake-key"))


# ---------------------------------------------------------------------------
# 5. The book at a glance
# ---------------------------------------------------------------------------

class StatsTests(unittest.TestCase):
    def test_english_figures(self):
        text = ("Elena opened the door. \"Where were you?\" asked Nikos. Elena laughed.\n\n"
                "The council met at noon and Elena spoke; Nikos listened to Elena.\n\n"
                "— I will stay, said Nikos.\n\nThe Harbour was quiet. Nikos slept.")
        pages = [(1, text), (2, text)]
        chapters = [{"n": 1, "title": "One", "first": 1, "last": 1, "text": text},
                    {"n": 2, "title": "Two", "first": 2, "last": 2, "text": text + " more words here"}]
        s = book_stats.book_stats(pages, "page", chapters)
        self.assertTrue(s["available"])
        self.assertEqual(s["words"], bi.count_words("\n\n".join([text, text])))
        self.assertEqual(s["pages"], 2)
        self.assertGreater(s["dialogue"], 0)
        names = [n["name"] for n in s["names"]]
        self.assertEqual(names[:2], ["Elena", "Nikos"])
        self.assertNotIn("The", names)
        self.assertNotIn("Harbour", names, "a word seen only twice in the middle of a sentence is no name")
        self.assertEqual(s["reading"]["minutes"], max(1, round(s["words"] / 230)))
        flesch = s["difficulty"]["flesch"]
        self.assertEqual(s["difficulty"]["level"], "easy" if flesch >= 80 else "medium" if flesch >= 50 else "demanding",
                         "the Flesch scale's own bands")
        simple = "The cat sat on the mat. It was red. The dog ran to it. They had fun. " * 5
        self.assertEqual(book_stats.book_stats([(1, simple)], "page")["difficulty"]["level"], "easy")
        hard = ("Notwithstanding considerable epistemological uncertainty, contemporary neurophysiological investigations "
                "consistently demonstrate extraordinarily sophisticated computational representations. ") * 5
        self.assertEqual(book_stats.book_stats([(1, hard)], "page")["difficulty"]["level"], "demanding")
        # "I'm" and "I'd" are the capital of "I", never a name (live finding, Blindsight)
        talk = "Then I'm sure, he said. Later I'd go. So I'm here. Now I'd know it. Yes I'm fine."
        self.assertNotIn("I'm", [n["name"] for n in book_stats.book_stats([(1, talk)], "page")["names"]])
        # a quotation over the lines of a PDF paragraph is dialogue too (live finding: 7% instead of 23%)
        pdf = 'He looked up. "Where were\nyou all night?" she\nasked him quietly.'
        self.assertGreater(book_stats.dialogue_share(pdf), 0.3)
        self.assertEqual([c["words"] for c in s["chapters"]], [bi.count_words(c["text"]) for c in chapters])
        self.assertEqual(s["chapter_words"]["max"], max(c["words"] for c in s["chapters"]))
        self.assertFalse(s["equal_parts"])
        self.assertEqual(book_stats.book_stats([(1, "")], "page"), {"available": False})

    def test_greek_names_and_difficulty(self):
        text = ("Η Ελένη άνοιξε την πόρτα. Ο φίλος της Ελένης περίμενε. Είδε την Ελένη και χαμογέλασε. "
                "Ο Νίκος ήρθε αργά. Με τον Νίκο μίλησαν. Ο Νίκος έφυγε.")
        s = book_stats.book_stats([(1, text)], "chapter", [])
        names = {n["name"]: n["count"] for n in s["names"]}
        self.assertEqual(names.get("Ελένη"), 3, "Ελένη, Ελένης: one name")
        self.assertEqual(names.get("Νίκος"), 3)
        self.assertEqual(s["difficulty"]["level"], "easy")
        self.assertNotIn("flesch", s["difficulty"])
        long_sentence = " ".join(["καθημερινότητας αντιμετωπίζοντας προβλήματα"] * 12) + "."
        self.assertEqual(book_stats.book_stats([(1, long_sentence * 3)], "page")["difficulty"]["level"], "demanding")
        self.assertAlmostEqual(book_stats.dialogue_share("— Ναι, είπε.\nΚαι έφυγε."), 7 / 15)

    def test_stats_for_a_file_are_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            book = more.write_book(more.book_text(), Path(tmp))
            first = book_stats.stats_for(str(book), "txt")
            self.assertTrue(first["available"])
            self.assertEqual([c["title"] for c in first["chapters"]],
                             ["Chapter One", "Chapter Two", "Chapter Three", "Chapter Four"])
            self.assertIs(book_stats.stats_for(str(book), "txt"), first, "kept for the same file version")
            later = time.time() + 5
            os.utime(book, (later, later))
            self.assertIsNot(book_stats.stats_for(str(book), "txt"), first, "a changed file is counted again")


# ---------------------------------------------------------------------------
# 6. Search in every book
# ---------------------------------------------------------------------------

class SearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.outputs = self.dir / "outputs"
        self.outputs.mkdir()
        self.patches = [mock.patch.object(ls, "DB_PATH", self.dir / "search.db"),
                        mock.patch("backend.api.common.OUTPUT_DIR", self.outputs),
                        mock.patch("backend.job_manager.job_owner", side_effect=lambda jid: "" if jid in self.alive
                                   else None)]
        for p in self.patches:
            p.start()
        self.alive = set()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def job(self, job_id, original, translated=None, comic=False):
        out = self.outputs / job_id
        out.mkdir()
        (out / f"{job_id}_original.txt").write_text(original, encoding="utf-8")
        if translated is not None:
            (out / f"{job_id}_translated_greek.txt").write_text(translated, encoding="utf-8")
        self.alive.add(job_id)
        return types.SimpleNamespace(job_id=job_id, file_name=f"{job_id}.pdf", file_path="", file_type="pdf",
                                     status="done", layout_mode="comic" if comic else "standard", target_lang="greek")

    def test_fold_and_query(self):
        self.assertEqual(ls.fold("ΕΛΈΝΗΣ Φάρος ΐ"), "ελενησ φαροσ ι")
        self.assertEqual(ls.parse_query('Ελένη "τον Φάρο" «Port» x'), (["ελενη"], [["τον", "φαρο"], ["port"]]))
        parts = ls.snippet("Η Ελένη φυλάει τον φάρο.", ["φαρ"], [])
        self.assertEqual([t for t, m in parts if m], ["φάρο"], "the page's own text and accents, marked")

    def test_index_and_search(self):
        a = self.job("a", "=== PAGE 1 ===\nElena keeps the old lighthouse.\n\n=== PAGE 2 ===\nThe storm came at night.",
                     "=== PAGE 1 ===\nΗ Ελένη φυλάει τον παλιό ΦΆΡΟ.\n\n=== PAGE 2 ===\nΗ καταιγίδα ήρθε τη νύχτα.")
        b = self.job("b", "=== PAGE 5 ===\nA lighthouse keeper's diary.")
        comic = self.job("c", "=== PAGE 1 ===\nlighthouse", comic=True)
        self.assertEqual({j.job_id for j in ls.stale_jobs([a, b, comic])}, {"a", "b"}, "comics are not indexed")
        self.assertEqual(ls.index_jobs([a, b]), 2)
        self.assertEqual(ls.stale_jobs([a, b, comic]), [])
        found = ls.search("φαρο", ["a", "b"])
        self.assertEqual([(r["job_id"], r["kind"], r["page"]) for r in found["results"]], [("a", "translation", 1)])
        self.assertEqual([t for t, m in found["results"][0]["snippet"] if m], ["ΦΆΡΟ"])
        self.assertEqual(ls.search("ελενη φυλα", ["a"])["total"], 1, "every word, each as the start of a word")
        light = ls.search("lighthouse", ["a", "b"])
        self.assertEqual(light["books"], {"a": 1, "b": 1})
        self.assertEqual(ls.search("lighthouse", ["b"])["books"], {"b": 1}, "only the books asked for")
        self.assertEqual(ls.search('"old lighthouse"', ["a", "b"])["total"], 1)
        self.assertEqual(ls.search('"lighthouse old"', ["a", "b"])["total"], 0)
        self.assertEqual(ls.search("x", ["a"])["total"], 0)
        # a changed translation is indexed again; a deleted book leaves the index
        time.sleep(0.01)
        (self.outputs / "a" / "a_translated_greek.txt").write_text("=== PAGE 1 ===\nΟ φάρος έσβησε.", encoding="utf-8")
        self.assertEqual([j.job_id for j in ls.stale_jobs([a, b])], ["a"])
        ls.index_jobs([a])
        self.assertEqual(ls.search("εσβησε", ["a"])["total"], 1)
        self.assertEqual(ls.search("καταιγιδα", ["a"])["total"], 0, "the old translation is gone from the index")
        self.alive.discard("b")
        ls.index_jobs([])
        self.assertEqual(ls.search("lighthouse", ["a", "b"])["books"], {"a": 1})
        self.assertEqual(ls.indexed_count(["a", "b"]), 1)

    def test_without_full_text_search_the_same_pages(self):
        a = self.job("a", "=== PAGE 1 ===\nElena keeps the old lighthouse.\n\n=== PAGE 2 ===\nThe storm came.",
                     "=== PAGE 1 ===\nΗ Ελένη φυλάει τον ΦΆΡΟ.")
        ls.index_jobs([a])
        fts = {q: [(r["kind"], r["page"]) for r in ls.search(q, ["a"])["results"]]
               for q in ("φαρο", "lighthouse", '"old lighthouse"', "storm")}
        with mock.patch.object(ls, "DB_PATH", self.dir / "plain.db"), \
                mock.patch.object(ls, "_engine", return_value="plain"):
            ls.index_jobs([a])
            plain = {q: [(r["kind"], r["page"]) for r in ls.search(q, ["a"])["results"]] for q in fts}
        self.assertEqual(plain, fts)


# ---------------------------------------------------------------------------
# 7. The e-reader catalogue's folders
# ---------------------------------------------------------------------------

class CatalogueFolderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _job(self, job_id, updated=None):
        (self.out / job_id).mkdir()
        (self.out / job_id / f"{job_id}_translated_greek.txt").write_text("Κείμενο.", encoding="utf-8")
        return types.SimpleNamespace(job_id=job_id, owner="", mode="translate", status="done", target_lang="greek",
                                     source_lang="english", file_name=f"{job_id}.pdf", file_type="pdf",
                                     layout_mode="standard", updated_at=updated or time.time(), sample_range=None)

    def _feed(self, jobs, series_list=(), positions=None, which="root", series_id=None):
        from backend.api import connections as api
        from backend.request_context import reset_current_user
        with mock.patch.object(api, "OUTPUT_DIR", self.out), \
                mock.patch("backend.connections.owner_for_opds_token", return_value=""), \
                mock.patch("backend.job_manager.list_jobs", return_value=jobs), \
                mock.patch("backend.series.list_series", return_value=list(series_list)), \
                mock.patch("backend.reading_sync.book_positions", return_value=positions or {}):
            ctx, own = api._catalogue_user("token")
            try:
                body = {"root": lambda: api._feed("token", own), "series": lambda: api._series_feed("token", own),
                        "one": lambda: api._one_series_feed("token", own, series_id),
                        "reading": lambda: api._reading_feed("token", own),
                        "recent": lambda: api._recent_feed("token", own)}[which]()
            finally:
                reset_current_user(ctx)
        return body if body is None else ET.fromstring(body)

    @staticmethod
    def titles(root):
        return [e.findtext(f"{ATOM}title") for e in root.findall(f"{ATOM}entry")]

    @staticmethod
    def folders(root):
        return {e.findtext(f"{ATOM}title"): l.get("href") for e in root.findall(f"{ATOM}entry")
                for l in e.findall(f"{ATOM}link") if l.get("rel") == "subsection"}

    def test_the_first_page_as_before_without_folders(self):
        jobs = [self._job("one"), self._job("two")]
        root = self._feed(jobs)
        self.assertEqual(self.titles(root), ["one", "two"])
        self.assertEqual(self.folders(root), {})

    def test_series_reading_now_and_recent(self):
        jobs = [self._job(f"b{i:02d}", updated=1000 + i) for i in range(35)]
        series_list = [{"id": "a" * 12, "name": "The Lighthouse", "books": ["b03", "gone", "b01"]},
                       {"id": "b" * 12, "name": "Empty", "books": ["gone"]}]
        positions = {"b05": {"percentage": 0.37, "timestamp": 10}, "b06": {"percentage": 0.5, "timestamp": 20},
                     "b07": {"percentage": 0.99, "timestamp": 30}}
        root = self._feed(jobs, series_list, positions)
        self.assertEqual(self.folders(root), {"Σειρές · Series": "/opds/token/series/",
                                              "Διαβάζω τώρα · Reading now": "/opds/token/reading/",
                                              "Πρόσφατα · Recent": "/opds/token/recent/"})
        self.assertEqual(len(self.titles(root)), 3 + 35, "every book is still listed")
        series = self._feed(jobs, series_list, which="series")
        self.assertEqual(self.folders(series), {"The Lighthouse": f"/opds/token/series/{'a' * 12}/"},
                         "a series without catalogue books is left out")
        one = self._feed(jobs, series_list, which="one", series_id="a" * 12)
        self.assertEqual(self.titles(one), ["1. b03", "2. b01"], "the series' order")
        links = [l.get("href") for l in one.iter(f"{ATOM}link") if l.get("rel") == "http://opds-spec.org/acquisition"]
        self.assertIn("/opds/token/book/b03/epub/b03.epub", links, "the same download links as the first page")
        self.assertIsNone(self._feed(jobs, series_list, which="one", series_id="c" * 12))
        reading = self._feed(jobs, positions=positions, which="reading")
        self.assertEqual(self.titles(reading), ["b06", "b05"], "last read first; a finished book left out")
        self.assertTrue(reading.find(f"{ATOM}entry").findtext(f"{ATOM}content").startswith("50% · "))
        recent = self._feed(jobs, which="recent")
        self.assertEqual(len(self.titles(recent)), 30)
        self.assertEqual(self.titles(recent)[0], "b34")


# ---------------------------------------------------------------------------
# 8. Through the API
# ---------------------------------------------------------------------------

class InterfaceTests(unittest.TestCase):
    def test_a_short_book_of_a_series_has_its_recap_button(self):
        """Live finding: a book of a series too short to summarise (56 words) had every button off, the recap of the
        books before it too. The recap reads the earlier books: it needs only the key."""
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js not available in PATH")
        harness = r"""
const fs = require('fs'); const vm = require('vm');
const els = new Map();
const el = (id) => { if (!els.has(id)) els.set(id, { id, disabled: false, style: {}, textContent: '', classList: { add() {}, remove() {} } }); return els.get(id); };
const ctx = vm.createContext({ console, document: { getElementById: el } });
vm.runInContext(fs.readFileSync('frontend/insights.js', 'utf8') + ';globalThis.insState = insState;', ctx);
ctx.insState.jobId = 'job';
ctx.insState.analysis = { has_api_key: true, can_summary: false, can_synopsis: false, chapters: [], reasons: {} };
ctx.updateInsightsButtons();
const short = [el('ins-more-series_recap').disabled, el('ins-more-characters').disabled, el('ins-more-vocabulary').disabled];
ctx.insState.analysis.has_api_key = false;
ctx.updateInsightsButtons();
process.stdout.write(JSON.stringify([short, el('ins-more-series_recap').disabled]));
"""
        res = subprocess.run([node, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(json.loads(res.stdout or "null"), [[False, True, True], True], res.stderr)


    def test_pages_open_the_reader_the_quiz_keeps_its_answers_and_follow_ups(self):
        import shutil
        import subprocess
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js not available in PATH")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
const el = (id) => { if (!els.has(id)) els.set(id, { id, value: '', checked: false, hidden: true, disabled: false,
  style: {}, textContent: '', innerHTML: '', classList: { add() {}, remove() {}, toggle() {} }, focus() {},
  scrollIntoView() {} }); return els.get(id); };
const opened = [];
const ctx = vm.createContext({ console, setTimeout: () => 0, clearTimeout() {}, requestAnimationFrame: (f) => f(),
  document: { getElementById: el, querySelector: () => null, querySelectorAll: () => [] },
  escHtml: (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'),
  openReaderModal: (job, opts) => opened.push([job, opts]), toast() {}, getClientApiKey: () => null });
vm.runInContext(fs.readFileSync('frontend/insights.js', 'utf8') + ';globalThis.insState = insState;', ctx);
ctx.insState.jobId = 'job1';
ctx.insState.fileName = 'book.pdf';
(async () => {
  // a page cited in a result: every number opens the reader there
  const html = ctx.linkInsightPages(ctx.renderInsightMarkdown(
    'As told (σ. 12) and (p. 11–36), (σ. 179, 209 και 223), (κεφ. 3); 2020 (not a page).'));
  assert.deepStrictEqual([...html.matchAll(/openInsightPage\((\d+)\)/g)].map((m) => Number(m[1])),
    [12, 11, 36, 179, 209, 223, 3]);
  assert.ok(html.includes('(σ. <a ') && html.includes('2020 (not a page)'), html);
  assert.strictEqual(ctx.openInsightPage(42), false);
  assert.strictEqual(JSON.stringify(opened.pop()), JSON.stringify(['job1', { page: 42, kind: 'original', title: 'book.pdf' }]));
  // the study guide: each answer under its question, and all of them, hidden until asked for
  const guide = '## Themes\n- Sea: the sea.\n\n## Discussion questions\n- Why?\n\n## Quiz\n1. Who keeps the light?\n'
    + '2. What is the boat called?\n\n## Answers\n1. Elena (σ. 2).\n2. Gannet.';
  const g = ctx.renderStudyGuide(guide);
  const shown = g.replace(/<details[\s\S]*?<\/details>/g, '');
  assert.ok(shown.includes('Who keeps the light?') && shown.includes('Sea') && !shown.includes('Elena')
    && !shown.includes('Gannet'), shown);
  assert.ok(g.indexOf('Who keeps the light?') < g.indexOf('Elena') && g.indexOf('Elena') < g.indexOf('boat'), g);
  assert.ok(g.includes('<summary>Απάντηση</summary>') && g.includes('👁️ Όλες οι απαντήσεις'));
  assert.strictEqual(ctx.renderStudyGuide('## Themes\n- Sea.'), ctx.renderInsightMarkdown('## Themes\n- Sea.'));
  // ↪ a follow-up: shown, sent with the question, then gone
  ctx.renderInsightQuestions([
    { question: 'Who is Nikos?', answer: 'Her brother (p. 2).', until: 3 },
    { question: 'Why?', answer: 'Because.', follow_up_of: 'Who is Nikos?', follow_up_until: 3 }]);
  const box = el('ins-answers').innerHTML;
  assert.ok(box.includes('followUpInsightQuestion(0)') && box.includes('openInsightPage(2)')
    && box.includes('συνέχεια της ερώτησης'), box);
  ctx.followUpInsightQuestion(0);
  assert.strictEqual(el('ins-followup').hidden, false);
  assert.strictEqual(el('ins-followup-text').textContent, 'Who is Nikos?');
  const sent = [];
  ctx._insRunTask = async (path, body) => { sent.push([path, body]); return {}; };
  ctx.loadInsightQuestions = async () => {};
  el('ins-ask-input').value = 'And what does he want?';
  await ctx.askBook();
  assert.strictEqual(sent[0][0], '/insights/ask');
  assert.strictEqual(sent[0][1].follow_up_of, 'Who is Nikos?');
  assert.strictEqual(sent[0][1].follow_up_until, 3);
  assert.strictEqual(el('ins-followup').hidden, true, 'asked: the follow-up goes');
  ctx.followUpInsightQuestion(0);
  ctx.renderInsightQuestions([]);
  assert.strictEqual(ctx.insState.followUp, null, 'the question deleted: no follow-up of it');
  console.log('ok');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        res = subprocess.run([node, "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=30)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("ok", res.stdout)
        html = (Path(__file__).resolve().parent.parent / "frontend" / "index.html").read_text(encoding="utf-8")
        for needed in ('id="ins-more-key_ideas"', 'id="ins-followup" hidden', 'id="ins-followup-text" translate="no"'):
            self.assertIn(needed, html)


def _get(path, method="GET"):
    req = urllib.request.Request(f"http://127.0.0.1:{more._PORT}{path}", method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = mock.patch("backend.ai_polisher._call_gemini_api", FAKE)
        cls.patch.start()
        more._start_server()
        cls.job = more.new_job(more.book_text(), name="test_reader_features.txt")

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()
        more.cleanup_test_jobs()

    def setUp(self):
        FAKE.reset()

    def generate(self, insight_type, language="greek", **extra):
        st, data = more.api("POST", "/insights/generate", {"job_id": self.job, "insight_type": insight_type,
                                                            "language": language, "api_key": "fake-key", **extra})
        self.assertEqual(st, 200, data)
        return more.wait_task(data["task_id"])

    def test_characters_so_far_and_relations(self):
        st, err = more.api("POST", "/insights/generate", {"job_id": self.job, "insight_type": "characters_so_far",
                                                           "language": "greek", "api_key": "fake-key"})
        self.assertEqual(st, 400, err)
        t = self.generate("characters_so_far", until=2)
        self.assertEqual(t["status"], "done", t.get("error"))
        self.assertEqual((t["result"]["insight_type"], t["result"]["until"]), ("characters_so_far", 2))
        t = self.generate("relations")
        self.assertEqual(t["status"], "done", t.get("error"))
        self.assertTrue(t["result"]["data"]["links"])
        t = self.generate("relations", until=2)
        self.assertEqual(t["status"], "done", t.get("error"))
        self.assertEqual(t["result"]["data"]["base"], "characters_so_far")
        st, data = more.api("POST", "/insights/export", {"job_id": self.job, "insight_type": "relations",
                                                          "language": "greek", "format": "txt"})
        self.assertEqual(st, 200, data)

    def test_key_ideas_and_a_follow_up_through_the_api(self):
        t = self.generate("key_ideas", "english")
        self.assertEqual(t["status"], "done", t.get("error"))
        self.assertEqual((t["result"]["insight_type"], t["result"]["label"]), ("key_ideas", "Key ideas"))
        ask = {"job_id": self.job, "language": "english", "api_key": "fake-key"}
        st, data = more.api("POST", "/insights/ask", {**ask, "question": "Who is Nikos?"})
        self.assertEqual(st, 200, data)
        self.assertEqual(more.wait_task(data["task_id"])["status"], "done")
        st, data = more.api("POST", "/insights/ask", {**ask, "question": "And what does he want?",
                                                       "follow_up_of": "Who is Nikos?"})
        self.assertEqual(st, 200, data)
        t = more.wait_task(data["task_id"])
        self.assertEqual((t["status"], t["result"].get("follow_up_of")), ("done", "Who is Nikos?"), t.get("error"))
        self.assertTrue(any("<EARLIER>" in c for s, c in FAKE.calls if "answer a reader's question" in s))
        st, listing = more.api("GET", f"/insights/{self.job}/questions")
        self.assertEqual(listing["questions"][0]["follow_up_of"], "Who is Nikos?")

    def test_vocabulary_and_its_csv(self):
        t = self.generate("vocabulary")
        self.assertEqual(t["status"], "done", t.get("error"))
        st, data = more.api("POST", "/insights/export", {"job_id": self.job, "insight_type": "vocabulary",
                                                          "language": "greek", "format": "csv"})
        self.assertEqual(st, 200, data)
        self.assertTrue(data["url"].endswith(".csv"))
        st, headers, body = _get(data["url"])
        self.assertEqual(st, 200)
        self.assertIn("text/csv", headers.get("content-type", ""))
        self.assertIn("φάρος", body.decode("utf-8"))
        self.assertEqual(self.generate("blurb")["status"], "done")
        st, err = more.api("POST", "/insights/export", {"job_id": self.job, "insight_type": "blurb",
                                                         "language": "greek", "format": "csv"})
        self.assertEqual(st, 400, err)

    def test_questions_up_to_a_page(self):
        q = "Who is Nikos?"
        st, data = more.api("POST", "/insights/ask", {"job_id": self.job, "question": q, "until": 2,
                                                       "api_key": "fake-key"})
        self.assertEqual(st, 200, data)
        self.assertEqual(more.wait_task(data["task_id"])["status"], "done")
        st, data = more.api("POST", "/insights/ask", {"job_id": self.job, "question": q, "api_key": "fake-key"})
        self.assertEqual(more.wait_task(data["task_id"])["status"], "done")
        st, listing = more.api("GET", f"/insights/{self.job}/questions")
        self.assertEqual(sorted(str(r.get("until")) for r in listing["questions"] if r["question"] == q), ["2", "None"])
        st, left = more.api("DELETE", f"/insights/{self.job}/questions?question={urllib.parse.quote(q)}&until=2")
        self.assertEqual((st, left["deleted"]), (200, 1))
        st, left = more.api("DELETE", f"/insights/{self.job}/questions?question={urllib.parse.quote(q)}")
        self.assertEqual((st, left["deleted"]), (200, 1))
        st, err = more.api("POST", "/insights/ask", {"job_id": self.job, "question": q, "until": 0,
                                                      "api_key": "fake-key"})
        self.assertEqual(st, 400, err)

    def test_previously_in_the_series(self):
        st, err = more.api("POST", "/insights/generate", {"job_id": self.job, "insight_type": "series_recap",
                                                           "language": "greek", "api_key": "fake-key"})
        self.assertEqual(st, 422, err)
        first = more.new_job(more.book_text(), name="test_series_one.txt")
        second = more.new_job(more.book_text(), name="test_series_two.txt")
        from backend.api.common import OUTPUT_DIR
        bi.save_insight(OUTPUT_DIR / first, {"insight_type": "standard_synopsis", "language": "greek",
                                             "text": " ".join(more.GR_LINES * 4)})
        st, made = more.api("POST", "/series", {"name": "Reader features test series"})
        self.assertEqual(st, 200, made)
        for jid in (first, second):
            self.assertEqual(more.api("PUT", f"/jobs/{jid}/series", {"series_id": made["id"]})[0], 200)
        st, data = more.api("POST", "/insights/generate", {"job_id": second, "insight_type": "series_recap",
                                                            "language": "greek", "api_key": "fake-key"})
        self.assertEqual(st, 200, data)
        t = more.wait_task(data["task_id"])
        self.assertEqual(t["status"], "done", t.get("error"))
        self.assertEqual([b["title"] for b in t["result"]["data"]["books"]], ["test_series_one"])
        more.api("DELETE", f"/series/{made['id']}")

    def test_the_book_at_a_glance(self):
        st, s = more.api("GET", f"/insights/{self.job}/stats")
        self.assertEqual(st, 200, s)
        self.assertTrue(s["available"])
        self.assertGreater(s["words"], 100)
        self.assertEqual(len(s["chapters"]), 4)
        comic = more.new_job("x", name="test_comic_stats.txt", layout="comic")
        self.assertEqual(more.api("GET", f"/insights/{comic}/stats"), (200, {"available": False}))

    def test_search_in_every_book(self):
        word = "Zanzibarquux"
        jid = more.new_job(more.book_text() + f"\n\nThe keeper wrote {word} in the logbook.", name="test_search_me.txt")
        st, err = more.api("GET", "/library/search?q=a")
        self.assertEqual(st, 400, err)
        end = time.time() + 180
        while time.time() < end:  # the books of the sandbox are indexed in the background
            st, index = more.api("GET", "/library/search/status")
            self.assertEqual(st, 200, index)
            if not index["active"] and not index["waiting"]:
                break
            time.sleep(0.5)
        self.assertGreaterEqual(index["indexed"], 1)
        st, found = more.api("GET", f"/library/search?q={word.lower()}")
        self.assertEqual(st, 200, found)
        self.assertEqual([(r["job_id"], r["title"], r["kind"]) for r in found["results"]],
                         [(jid, "test_search_me", "original")])
        self.assertEqual(found["books"], [{"job_id": jid, "title": "test_search_me", "pages": 1}])
        self.assertIn(word, "".join(t for t, m in found["results"][0]["snippet"] if m))

    def test_the_catalogue_folders(self):
        st, data = more.api("POST", "/connections/opds", {})
        self.assertEqual(st, 200, data)
        base = data["path"]
        for page in ("series/", "reading/", "recent/", "series", "reading", "recent"):
            st, headers, body = _get(base + page)
            self.assertEqual(st, 200, page)
            self.assertIn("application/atom+xml", headers.get("content-type", ""))
            ET.fromstring(body)
            self.assertEqual(_get(base + page, "HEAD")[0], 200, "HEAD too")
        self.assertEqual(_get(base + "series/" + "f" * 12 + "/")[0], 404, "a series that is not there")
        self.assertEqual(_get(base + "series/not-an-id/")[0], 404)
        self.assertEqual(_get("/opds/not-a-real-token/series/")[0], 404)
        more.api("DELETE", "/connections/opds")
        self.assertEqual(_get(base + "recent/")[0], 404, "a removed link stops working")


if __name__ == "__main__":
    unittest.main()
