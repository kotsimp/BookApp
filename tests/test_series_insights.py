"""
test_series_insights.py - 📚 A whole series in Book Insights (backend/series_insights.py, backend/api/series_insights.py,
frontend/insights_series.js). Gemini is the stand-in of test_book_insights_more, with answers for the series' tasks.

1. Words and references: "(Βιβλίο 2, σ. 45)", a book's own page references in a series text, the pages an answer
   cites (only pages the book has), the prompt's page marks tidied.
2. Merging without a request: each book's characters as one list (a name met again is one entry, its description as
   the latest book has it, its Greek spelling as the first book wrote it, a short form folded into the full name, a
   name given both ways a term, the books and the first appearance of each); each book's map as one map (a person
   once, a relation once with the books it is in, at most MAX_NODES people).
3. The series' texts: summary and synopsis from what Book Insights keeps of each book (a synopsis made and kept with a
   book that has none, a book without text left out and said so, one section per book or rejected), stored and
   reused without requests; characters, timeline and map from each book's own (made and kept with the book), merged;
   the series so far up to a book and a page (the earlier books, then that book up to the page, its references made
   the book's); the series' language when "auto".
4. Questions to the series: every book with its number, the answer's book and page references kept; a limit reads
   only the books up to there and that book up to its page; a long series by its related parts, with the accounts of
   the books read in full only; follow-ups never read an answer from further on; one answer per question and limit,
   deleted one at a time or all.
5. The server: the series' analysis (books in order, a comic left out, page ranges, language), its glance, results,
   generation, questions, export and download, audio, the Glossary; another user's series and tasks are not found;
   a series task's files are the series'; the costly requests count against the "ai" limit; deleting a series
   deletes what was made of it.
6. The page (Node): the series list, loading a series (the book's cards give way, the ask box asks the series), its
   buttons, each kind asked with its choices, questions with a limit and follow-ups, page links opening the right
   book, deleting questions, export/audio/Glossary to the series, leaving the series for a book, the series box of a
   book, the glance, and the English of every new text.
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
import re
import shutil
import subprocess
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

from backend import book_insights as bi
from backend import insights_more as im
from backend import series
from backend import series_insights as si

import test_book_insights_more as more


# ---------------------------------------------------------------------------
# The stand-in Gemini, with answers for the series' tasks
# ---------------------------------------------------------------------------

class Fake(more.FakeGemini):
    async def __call__(self, content, api_key, system_prompt, session=None, temperature=0.25, exclude_models=None,
                       bypass_cache=False, meta_out=None, cache_gate=None, prefer_models=None):
        sp = system_prompt
        greek = "Modern Greek" in sp
        titles = re.findall(r"<<BOOK (\d+): ([^>]+)>>", content)
        if "SUMMARY OF THE WHOLE SERIES" in sp:
            self.calls.append((sp, content))
            return self.lines(greek, 18)
        if "SYNOPSIS OF THE WHOLE SERIES" in sp:
            self.calls.append((sp, content))
            shown = titles[:1] if self.mode == "one_heading" else titles
            body = "\n\n".join(f"## {n}. {t}\n{self.lines(greek, 7)}" for n, t in shown)
            return body + f"\n\n## {'Η σειρά συνολικά' if greek else 'The series as a whole'}\n{self.lines(greek, 5)}"
        if "THE SERIES SO FAR" in sp:
            self.calls.append((sp, content))
            body = "\n\n".join(f"## {n}. {t}\n{self.lines(greek, 6)}" for n, t in titles)
            if "Where things stand" in sp:
                body += f"\n\n## {'Πού βρίσκεται η ιστορία' if greek else 'Where things stand'}\n{self.lines(greek, 3)}"
            return body
        if "List the RELATIONS" in sp:  # each book's map
            self.calls.append((sp, content))
            return json.dumps({"links": [{"a": 0, "b": 1, "label": "αδελφή" if greek else "sister"}]},
                              ensure_ascii=False)
        if "answer a reader's question about the series" in sp:
            self.calls.append((sp, content))
            word = "Βιβλίο" if greek else "Book"
            unit = "σ." if greek else "p."
            refs = []
            for n, title in titles[:2]:
                block = content.split(f"<<BOOK {n}: {title}>>", 1)[1]
                page = re.search(r"\[\[(\d+)\]\]", block)
                if page:
                    refs.append((n, page.group(1)))
            if self.mode == "raw_marks":  # the prompt's own marks, as a model writes them at times
                cites = " ".join(f"({word} {n}, [[{p}]])" for n, p in refs)
            else:
                cites = " ".join(f"({word} {n}, {unit} {p})" for n, p in refs) + f" ({word} 9, {unit} 1)"
            body = more.GR_LINES[0] if greek else more.EN_LINES[0]
            return f"{body} {cites}"
        return await super().__call__(content, api_key, system_prompt, session=session, temperature=temperature,
                                      exclude_models=exclude_models, bypass_cache=bypass_cache, meta_out=meta_out,
                                      cache_gate=cache_gate, prefer_models=prefer_models)


FAKE = Fake()


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# 1. Words and references
# ---------------------------------------------------------------------------

class ReferenceTests(unittest.TestCase):
    def test_book_references(self):
        self.assertEqual(si.book_ref("greek", 2, "page", 45), "(Βιβλίο 2, σ. 45)")
        self.assertEqual(si.book_ref("english", 3, "chapter", "4–6"), "(Book 3, ch. 4–6)")
        self.assertEqual(si.books_label("greek", [3, 1, 1]), "Βιβλία 1, 3")
        self.assertEqual(si.books_label("english", [2]), "Book 2")
        self.assertEqual(si.in_book("Φεύγει (σ. 12) και γυρίζει (σ. 14, 15).", 2, "greek"),
                         "Φεύγει (Βιβλίο 2, σ. 12) και γυρίζει (Βιβλίο 2, σ. 14, 15).")
        self.assertEqual(si.in_book("He leaves (ch. 3).", 1, "english"), "He leaves (Book 1, ch. 3).")
        self.assertEqual(si.up_to("greek", "chapter", 4), "ως το κεφάλαιο 4")

    def test_the_pages_an_answer_cites(self):
        answer = "Α (Βιβλίο 1, σ. 3, 5 και 99) Β (Βιβλίο 2, σ. 7–8) Γ (Βιβλίο 4, σ. 1) (Book 2, p. 9)"
        self.assertEqual(si.cited(answer, {1: {3, 5}, 2: {7, 8, 9}}),
                         [{"n": 1, "pages": [3, 5]}, {"n": 2, "pages": [7, 8, 9]}],
                         "only the books asked and the pages each has")

    def test_the_prompts_marks_read_as_references(self):
        self.assertEqual(si._tidy_answer("Ναι (Βιβλίο 2, [[45]]) και [[3]].", "greek", {2: "chapter"}),
                         "Ναι (Βιβλίο 2, κεφ. 45) και (σ. 3).")


# ---------------------------------------------------------------------------
# 2. Merging without a request
# ---------------------------------------------------------------------------

class MergeTests(unittest.TestCase):
    def test_characters_of_the_series(self):
        one = {"people": [
            {"name": "Siri Keeton", "name_out": "Σίρι Κίτον", "role": "Ο αφηγητής.", "relations": "",
             "first": 3, "aka": [["Siri", "Σίρι"]]},
            {"name": "Theseus", "name_out": "Θησέας", "role": "Ένα πρόσωπο;", "relations": "", "first": 5}],
            "terms": [{"term": "Theseus", "term_out": "Θησέας", "definition": "Το σκάφος.", "first": 5}]}
        two = {"people": [
            {"name": "Siri", "name_out": "Σιρί", "role": "Ο αφηγητής, πια μόνος.", "relations": "Φίλος της Μπέιτς.",
             "first": 2},
            {"name": "Amanda Bates", "name_out": "Αμάντα Μπέιτς", "role": "Η ταγματάρχης.", "relations": "",
             "first": 4}], "terms": []}
        three = {"people": [{"name": "Bates", "name_out": "Μπέιτς", "role": "", "relations": "", "first": 1}],
                 "terms": []}
        people, terms = si.merge_characters([(1, "page", one), (2, "page", two), (3, "chapter", three)], "greek")
        names = [p["name"] for p in people]
        self.assertEqual(names, ["Siri Keeton", "Amanda Bates"], "a short form is one person; a ship is a term")
        siri, bates = people
        self.assertEqual(siri["books"], [1, 2])
        self.assertEqual((siri["name_out"], siri["role"]), ("Σίρι Κίτον", "Ο αφηγητής, πια μόνος."),
                         "the first book's spelling, the latest book's description")
        self.assertEqual((siri["first_book"], siri["first"]), (1, 3))
        self.assertEqual(bates["books"], [2, 3], "'Bates' of book 3 is Amanda Bates")
        self.assertEqual([t["term"] for t in terms], ["Theseus"])
        text = si.characters_text(people, terms, "greek")
        self.assertIn("**Σίρι Κίτον** (Siri Keeton) — Ο αφηγητής, πια μόνος. Σχέσεις: Φίλος της Μπέιτς. · "
                      "Βιβλία 1, 2 · (Βιβλίο 1, σ. 3)", text)
        self.assertIn("## Όροι", text)
        pairs = im.glossary_items({"data": {"people": people, "terms": terms}})
        self.assertIn(("Siri Keeton", "Σίρι Κίτον"), pairs)
        self.assertIn(("Siri", "Σίρι"), pairs, "short forms go to the Glossary too")

    def test_relations_of_the_series(self):
        one = {"nodes": [{"id": 0, "name": "Σίρι Κίτον", "source": "Siri Keeton", "role": "Ο αφηγητής."},
                         {"id": 1, "name": "Σούζαν Τζέιμς", "source": "Susan James", "role": "Γλωσσολόγος."}],
               "links": [{"a": 0, "b": 1, "label": "συνάδελφος"}]}
        two = {"nodes": [{"id": 0, "name": "Σίρι", "source": "Siri", "role": ""},
                         {"id": 1, "name": "Αμάντα Μπέιτς", "source": "Amanda Bates", "role": "Ταγματάρχης."},
                         {"id": 2, "name": "Σούζαν Τζέιμς", "source": "Susan James", "role": "Η γλωσσολόγος."}],
               "links": [{"a": 0, "b": 1, "label": "υφιστάμενος"}, {"a": 2, "b": 0, "label": "φίλη"},
                         {"a": 0, "b": 0, "label": "self"}, {"a": 0, "b": 7, "label": "nobody"}]}
        nodes, links = si.merge_relations([(1, one), (2, two)])
        by_id = {n["id"]: n for n in nodes}
        self.assertEqual(sorted(n["source"] for n in nodes), ["Amanda Bates", "Siri Keeton", "Susan James"])
        siri = next(n for n in nodes if n["source"] == "Siri Keeton")
        self.assertEqual((siri["books"], siri["degree"]), ([1, 2], 2))
        pairs = {frozenset((by_id[l["a"]]["source"], by_id[l["b"]]["source"])): l for l in links}
        self.assertEqual(len(links), 2, "one line per pair, never to oneself or to nobody")
        susan = pairs[frozenset(("Siri Keeton", "Susan James"))]
        self.assertEqual((susan["label"], susan["books"]), ("φίλη", [1, 2]), "the latest book's words")
        self.assertEqual(by_id[susan["a"]]["source"], "Susan James", "a as it is to b, as the latest book says it")
        with mock.patch.object(si, "MAX_NODES", 2):
            few, kept = si.merge_relations([(1, one), (2, two)])
        self.assertEqual(len(few), 2)
        self.assertTrue(all(l["a"] < 2 and l["b"] < 2 for l in kept))


# ---------------------------------------------------------------------------
# 3. The series' texts, and 4. questions to the series
# ---------------------------------------------------------------------------

class _Series(unittest.TestCase):
    def setUp(self):
        FAKE.reset()
        self.patch = mock.patch("backend.ai_polisher._call_gemini_api", FAKE)
        self.patch.start()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.series = {"id": "abcdef012345", "name": "The Lighthouse"}
        self.books = []
        for n, name in enumerate(("Book One", "Book Two"), 1):
            out_dir = self.dir / f"book{n}"
            out_dir.mkdir()
            src = more.write_book(more.book_text(), self.dir, f"book{n}.txt")
            self.books.append({"n": n, "job_id": f"job{n}", "title": name, "out_dir": str(out_dir),
                               "file_path": str(src), "file_type": "txt"})
        self.series_dir = self.dir / "series"
        self.made = []

        async def fake_generate(text, kind, language, api_key, title="", job_output_dir=None, progress=None,
                                session=None):
            self.made.append((kind, title))
            rec = {"insight_type": kind, "language": language or "greek", "text": " ".join(more.GR_LINES * 3)}
            bi.save_insight(job_output_dir, rec)
            return rec

        self.gen = mock.patch.object(bi, "generate_insight", fake_generate)
        self.gen.start()

    def tearDown(self):
        self.gen.stop()
        self.patch.stop()
        self.tmp.cleanup()

    def make(self, insight_type, language="greek", books=None, **kw):
        return run(si.generate_series(self.series, books or self.books, insight_type, language, "fake-key",
                                      series_dir=self.series_dir, **kw))

    def ask(self, question="Ποιος είναι ο Νίκος;", **kw):
        return run(si.ask_series(self.series, self.books, question, "greek", "fake-key", series_dir=self.series_dir,
                                 **kw))

    def given(self, marker):
        return [c for sp, c in FAKE.calls if marker in sp]


class SeriesTextTests(_Series):
    def test_summary_from_each_book(self):
        bi.save_insight(Path(self.books[0]["out_dir"]), {"insight_type": "standard_synopsis", "language": "greek",
                                                         "text": " ".join(more.GR_LINES * 4)})
        comic = {**self.books[1], "n": 3, "job_id": "job3", "title": "Comic Three", "file_type": "cbz",
                 "file_path": str(more.write_book("x", self.dir, "c.cbz")), "out_dir": str(self.dir / "book3")}
        Path(comic["out_dir"]).mkdir()
        rec = self.make("series_summary", books=self.books + [comic])
        self.assertEqual(self.made, [("standard_synopsis", "Book Two")],
                         "a book without a summary gets a synopsis of its own, kept with it")
        content = self.given("SUMMARY OF THE WHOLE SERIES")[0]
        self.assertLess(content.index("<<BOOK 1: Book One>>"), content.index("<<BOOK 2: Book Two>>"))
        self.assertNotIn("Comic Three", content)
        self.assertTrue(any("Comic Three" in w for w in rec["warnings"]), rec["warnings"])
        self.assertEqual((rec["insight_type"], rec["series_id"], rec["title"], rec["label"]),
                         ("series_summary", "abcdef012345", "The Lighthouse", "Περίληψη της σειράς"))
        self.assertEqual([b["n"] for b in rec["data"]["books"]], [1, 2])
        self.assertTrue(bi.load_insight(self.series_dir, "series_summary", "greek"))
        FAKE.calls.clear()
        self.assertTrue(self.make("series_summary", books=self.books + [comic]).get("reused"))
        self.assertEqual(FAKE.calls, [], "stored, reused without requests")

    def test_synopsis_a_section_for_each_book(self):
        rec = self.make("series_synopsis")
        self.assertIn("## 1. Book One", rec["text"])
        self.assertIn("## Η σειρά συνολικά", rec["text"])
        FAKE.mode = "one_heading"
        self.series_dir = self.dir / "other"
        with self.assertRaises(bi.InsightsError) as ctx:
            self.make("series_synopsis")
        self.assertIn("a section for each book", ctx.exception.detail)
        self.assertIn("Η σύνοψη της σειράς δεν είχε ενότητα για κάθε βιβλίο.",
                      bi.rejection_reasons(ctx.exception.detail))

    def test_characters_timeline_and_map_from_each_book(self):
        rec = self.make("series_characters")
        for book in self.books:
            self.assertTrue(bi.load_insight(Path(book["out_dir"]), "characters", "greek"), "kept with each book")
        people = {p["name"]: p for p in rec["data"]["people"]}
        self.assertEqual(people["Elena Markou"]["books"], [1, 2])
        self.assertIn("**Ελένη Μάρκου** (Elena Markou)", rec["text"])
        self.assertRegex(rec["text"], r"Βιβλία 1, 2 · \(Βιβλίο 1, σ\. \d+\)")
        self.assertTrue(im.glossary_items(rec))
        FAKE.calls.clear()
        self.assertTrue(self.make("series_characters").get("reused"))
        self.assertEqual(FAKE.calls, [], "each book's list and the series' are reused")

        rec = self.make("series_timeline")
        self.assertIn("## 1. Book One", rec["text"])
        self.assertIn("## 2. Book Two", rec["text"])
        self.assertRegex(rec["text"], r"\(Βιβλίο 2, σ\. \d+\)")
        self.assertEqual([e["n"] for e in rec["data"]["events"]], [1, 2])

        rec = self.make("series_relations")
        self.assertTrue(rec["data"]["links"])
        self.assertTrue(all(n["books"] == [1, 2] for n in rec["data"]["nodes"]))
        self.assertIn("Βιβλία 1, 2", rec["text"])

    def test_a_book_without_people_is_left_out(self):
        empty = {**self.books[1], "file_path": str(more.write_book("Hi.", self.dir, "empty.txt"))}
        rec = self.make("series_characters", books=[self.books[0], empty])
        self.assertEqual([b["n"] for b in rec["data"]["books"]], [1])
        self.assertTrue(any("Book Two" in w for w in rec["warnings"]), rec["warnings"])
        with self.assertRaises(bi.InsightsError) as ctx:
            self.make("series_characters", books=[empty])
        self.assertEqual(ctx.exception.code, "series_empty")

    def test_the_series_so_far(self):
        pages, _ = im.extract_pages(self.books[1]["file_path"], "txt")
        until = pages[1][0]
        rec = self.make("series_so_far", until_book=2, until=until)
        content = self.given("THE SERIES SO FAR")[0]
        self.assertIn("<<BOOK 1: Book One>>", content)
        self.assertNotIn("Book Two", content, "the book being read is recapped up to its page only")
        self.assertNotIn("Where things stand", [s for s, c in FAKE.calls if "THE SERIES SO FAR" in s][0],
                         "the book being read follows: no 'where things stand' before it")
        recap = bi.load_insight(Path(self.books[1]["out_dir"]), "recap", "greek")
        self.assertEqual(recap["until"], until, "book 2's own story so far, kept with it")
        self.assertIn(f"## 2. Book Two (ως τη σελίδα {until})", rec["text"])
        self.assertEqual((rec["until_book"], rec["until"]), (2, until))
        self.assertEqual(rec["label"], f"Η σειρά ως τώρα (Βιβλίο 2, σ. {until})")
        FAKE.calls.clear()
        rec = self.make("series_so_far", until_book=2)
        sp = [s for s, c in FAKE.calls if "THE SERIES SO FAR" in s][0]
        self.assertIn("Where things stand", sp, "the whole of book 2: books 1 and 2, then where things stand")
        self.assertIn("## 2. Book Two", rec["text"])
        self.assertEqual(rec["label"], "Η σειρά ως τώρα (Βιβλίο 2)")
        rec = self.make("series_so_far", until_book=1, until=until)
        self.assertTrue(rec["text"].startswith(f"## 1. Book One (ως τη σελίδα {until})"))
        with self.assertRaises(bi.InsightsError):
            self.make("series_so_far")
        with self.assertRaises(bi.InsightsError):
            self.make("series_so_far", until_book=5)

    def test_the_series_language(self):
        rec = self.make("series_timeline", language="auto")
        self.assertEqual(rec["language"], "english", "the first book's language")
        self.assertIn("(Book 1, p.", rec["text"])
        with self.assertRaises(bi.InsightsError):
            self.make("unknown_kind")
        with self.assertRaises(bi.InsightsError):
            run(si.generate_series(self.series, self.books, "series_summary", "greek", ""))


class SeriesQuestionTests(_Series):
    def test_every_book_with_its_number(self):
        rec = self.ask()
        content = self.given("about the series")[0]
        self.assertLess(content.index("<<BOOK 1: Book One>>"), content.index("<<BOOK 2: Book Two>>"))
        self.assertEqual([c["n"] for c in rec["books"]], [1, 2], "book 9 does not exist: left out")
        self.assertEqual(rec["books"][0]["title"], "Book One")
        self.assertTrue(rec["whole_series"])
        self.assertNotIn("until_book", rec)
        self.assertEqual(im.list_questions(self.series_dir)[0]["question"], "Ποιος είναι ο Νίκος;")
        FAKE.mode = "raw_marks"
        rec = self.ask("Πού μένει η Ελένη;")
        self.assertRegex(rec["answer"], r"\(Βιβλίο 1, σ\. \d+\)")

    def test_a_limit_reads_only_up_to_there(self):
        pages, _ = im.extract_pages(self.books[1]["file_path"], "txt")
        rec = self.ask(until_book=1)
        content = self.given("about the series")[-1]
        self.assertNotIn("Book Two", content)
        self.assertIn("never reveal", [s for s, c in FAKE.calls if "about the series" in s][-1])
        self.assertEqual(rec["until_book"], 1)
        rec = self.ask(until_book=2, until=pages[1][0])
        content = self.given("about the series")[-1]
        book_two = content.split("<<BOOK 2: Book Two>>")[1]
        self.assertEqual([int(p) for p in re.findall(r"\[\[(\d+)\]\]", book_two)], [n for n, _ in pages[:2]])
        self.assertEqual((rec["until_book"], rec["until"]), (2, pages[1][0]))
        self.assertEqual(len(im.list_questions(self.series_dir)), 2, "one answer per question and limit")
        with self.assertRaises(bi.InsightsError):
            self.ask(until=3)
        with self.assertRaises(bi.InsightsError):
            self.ask(until_book=7)
        with self.assertRaises(bi.InsightsError):
            self.ask("Ε;")

    def test_a_long_series_by_its_parts(self):
        bi.save_insight(Path(self.books[0]["out_dir"]), {"insight_type": "standard_synopsis", "language": "greek",
                                                         "text": "ACCOUNT-ONE " + " ".join(more.GR_LINES)})
        bi.save_insight(Path(self.books[1]["out_dir"]), {"insight_type": "standard_synopsis", "language": "greek",
                                                         "text": "ACCOUNT-TWO " + " ".join(more.GR_LINES)})
        whole = sum(len(t) for b in self.books for _, t in im.extract_pages(b["file_path"], "txt")[0])
        with mock.patch.object(im, "ASK_FULL_CHARS", whole // 2):
            rec = self.ask("Who keeps the lighthouse?")
            content = self.given("about the series")[-1]
            self.assertFalse(rec["whole_series"])
            self.assertIn("<OVERVIEW>", content)
            self.assertIn("ACCOUNT-ONE", content)
            self.assertIn("ACCOUNT-TWO", content)
            self.assertTrue(self.given("List the words to look for"), "search words in the books' language")
            pages, _ = im.extract_pages(self.books[1]["file_path"], "txt")
            self.ask("Who keeps the lighthouse?", until_book=2, until=pages[2][0])
            content = self.given("about the series")[-1]
            self.assertIn("ACCOUNT-ONE", content)
            self.assertNotIn("ACCOUNT-TWO", content, "the account of the book being read would give its end away")

    def test_follow_ups_never_read_further_on(self):
        self.ask("Ποιος είναι ο Νίκος;")
        self.ask("Τι θέλει;", follow_up_of="Ποιος είναι ο Νίκος;")
        self.assertIn("<EARLIER>", self.given("about the series")[-1])
        last = im.list_questions(self.series_dir)[0]
        self.assertEqual(last["follow_up_of"], "Ποιος είναι ο Νίκος;")
        self.ask("Και μετά;", follow_up_of="Ποιος είναι ο Νίκος;", until_book=1)
        self.assertNotIn("<EARLIER>", self.given("about the series")[-1],
                         "an answer of the whole series is never read by a question up to book 1")
        self.ask("Ποια είναι η Ελένη;", until_book=1)
        chain = si.earlier_exchange(self.series_dir, "Ποια είναι η Ελένη;", 1, None, 2, None)
        self.assertEqual([r["question"] for r in chain], ["Ποια είναι η Ελένη;"], "an earlier limit is fine")
        self.assertEqual(si.earlier_exchange(self.series_dir, "Ποια είναι η Ελένη;", 1, None, 1, 2), [],
                         "book 1 whole is further on than its page 2")

    def test_deleting_questions(self):
        self.ask("Ποιος είναι ο Νίκος;")
        self.ask("Ποιος είναι ο Νίκος;", until_book=1)
        self.assertEqual(si.delete_questions(self.series_dir, "Ποιος είναι ο Νίκος;", 1, None), 1)
        self.assertEqual([r.get("until_book") for r in im.list_questions(self.series_dir)], [None])
        self.assertEqual(si.delete_questions(self.series_dir), 1)
        self.assertEqual(im.list_questions(self.series_dir), [])


# ---------------------------------------------------------------------------
# 5. The server
# ---------------------------------------------------------------------------

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = mock.patch.object(series, "STORE", Path(self.tmp.name) / "series.json")
        self.store.start()

    def tearDown(self):
        self.store.stop()
        self.tmp.cleanup()

    def test_one_series_and_its_folder(self):
        made = series.create("u1", "Saga")
        series.place("u1", "job-a", made["id"])
        series.place("u1", "job-b", made["id"])
        self.assertEqual(series.get("u1", made["id"], alive=lambda j: j != "job-b")["books"], ["job-a"])
        with self.assertRaises(series.SeriesError) as ctx:
            series.get("u2", made["id"])
        self.assertEqual(ctx.exception.status, 404, "another user's series is not found")
        folder = series.insights_dir(made["id"])
        self.assertEqual(folder, Path(self.tmp.name) / "series_insights" / made["id"])
        with self.assertRaises(series.SeriesError):
            series.insights_dir("../x")
        (folder / "insights").mkdir(parents=True)
        (folder / "insights" / "series_summary_greek.json").write_text("{}", encoding="utf-8")
        series.delete("u1", made["id"])
        self.assertFalse(folder.exists(), "what was made of the series goes with it")

    def test_tasks_of_another_users_series(self):
        from backend.api import series_insights as api
        from backend.api import insights as ins_api
        made = series.create("u1", "Saga")
        task = api.TASK_PREFIX + made["id"]
        with mock.patch("backend.request_context.current_user", return_value={"id": "u2", "role": "user"}), \
                mock.patch("backend.request_context.current_user_id", return_value="u2"):
            self.assertTrue(api.hidden_task(task))
            self.assertTrue(ins_api._hidden_task(task))
        with mock.patch("backend.request_context.current_user", return_value={"id": "u1", "role": "user"}), \
                mock.patch("backend.request_context.current_user_id", return_value="u1"):
            self.assertFalse(api.hidden_task(task))
        with mock.patch("backend.request_context.current_user", return_value={"id": "a", "role": "admin"}):
            self.assertFalse(api.hidden_task(task), "administrators see every task, as every job")
        self.assertEqual(ins_api._task_output_dir(task), series.insights_dir(made["id"]),
                         "a series task's results are the series', never a job folder named after it")
        rec = {"audio_file": "x.mp3", "source_hash": "h", "text": "t"}
        self.assertEqual(ins_api._insights_public_record(task, rec)["audio_url"],
                         f"/api/insights/series/{made['id']}/files/x.mp3")
        self.assertNotIn("source_hash", ins_api._insights_public_record(task, rec))

    def test_costly_requests_are_limited(self):
        from backend import rate_limit
        for path in ("generate", "ask", "glossary", "export", "audio"):
            self.assertEqual(rate_limit.group_of("POST", f"/api/insights/series/{path}"), "ai", path)
        self.assertIsNone(rate_limit.group_of("GET", "/api/insights/series/abcdef012345"))


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = mock.patch("backend.ai_polisher._call_gemini_api", FAKE)
        cls.patch.start()
        more._start_server()
        from backend.api.common import OUTPUT_DIR
        cls.one = more.new_job(more.book_text(), name="test_series_insights_one.txt")
        cls.two = more.new_job(more.book_text(), name="test_series_insights_two.txt")
        cls.comic = more.new_job("x", name="test_series_insights_comic.txt", layout="comic")
        for jid in (cls.one, cls.two):
            bi.save_insight(OUTPUT_DIR / jid, {"insight_type": "standard_synopsis", "language": "greek",
                                               "text": " ".join(more.GR_LINES * 4)})
        st, made = more.api("POST", "/series", {"name": "Series insights test"})
        assert st == 200, made
        cls.sid = made["id"]
        for jid in (cls.one, cls.comic, cls.two):
            assert more.api("PUT", f"/jobs/{jid}/series", {"series_id": cls.sid})[0] == 200

    @classmethod
    def tearDownClass(cls):
        more.api("DELETE", f"/series/{cls.sid}")
        cls.patch.stop()
        more.cleanup_test_jobs()

    def setUp(self):
        FAKE.reset()

    def generate(self, insight_type, language="greek", **extra):
        st, data = more.api("POST", "/insights/series/generate", {
            "series_id": self.sid, "insight_type": insight_type, "language": language, "api_key": "fake-key", **extra})
        self.assertEqual(st, 200, data)
        return more.wait_task(data["task_id"])

    def test_the_series_as_book_insights_sees_it(self):
        st, a = more.api("GET", f"/insights/series/{self.sid}")
        self.assertEqual(st, 200, a)
        self.assertEqual(a["series"], {"id": self.sid, "name": "Series insights test"})
        self.assertEqual([(b["n"], b["title"], b["usable"]) for b in a["books"]],
                         [(1, "test_series_insights_one", True), (2, "test_series_insights_comic", False),
                          (3, "test_series_insights_two", True)])
        self.assertEqual(a["books"][1]["reason"], "comic")
        self.assertEqual(a["language"], "english")
        self.assertTrue(a["can_ask"])
        self.assertGreater(a["books"][0]["last_page"], a["books"][0]["first_page"] - 1)
        st, s = more.api("GET", f"/insights/series/{self.sid}/stats")
        self.assertEqual(st, 200, s)
        self.assertTrue(s["available"])
        self.assertEqual([b["n"] for b in s["books"]], [1, 3], "a comic has no words to count")
        self.assertEqual(more.api("GET", "/insights/series/000000000000")[0], 404)
        self.assertEqual(more.api("GET", "/insights/series/not-an-id")[0], 404)

    def test_generation_results_export_and_glossary(self):
        st, err = more.api("POST", "/insights/series/generate", {"series_id": self.sid, "insight_type": "blurb",
                                                                  "api_key": "fake-key"})
        self.assertEqual(st, 400, err)
        st, err = more.api("POST", "/insights/series/generate", {"series_id": self.sid,
                                                                  "insight_type": "series_so_far",
                                                                  "api_key": "fake-key"})
        self.assertEqual(st, 400, err)
        st, err = more.api("POST", "/insights/series/generate", {"series_id": self.sid,
                                                                  "insight_type": "series_so_far",
                                                                  "until_book": 2, "api_key": "fake-key"})
        self.assertEqual(st, 400, ("book 2 is the comic: no book to read up to", err))
        st, data = more.api("POST", "/insights/series/generate", {"series_id": self.sid,
                                                                   "insight_type": "series_so_far",
                                                                   "until_book": 3, "api_key": "fake-key"})
        self.assertEqual(st, 200, data)
        t = more.wait_task(data["task_id"])
        self.assertEqual(t["status"], "done", t.get("error"))
        self.assertEqual((t["result"]["until_book"], t["result"]["until"]), (3, None))
        t = self.generate("series_summary")
        self.assertEqual(t["status"], "done", t.get("error"))
        self.assertEqual(t["result"]["series_id"], self.sid)
        self.assertEqual([b["n"] for b in t["result"]["data"]["books"]], [1, 3], "numbered as the series lists them")
        t = self.generate("series_characters")
        self.assertEqual(t["status"], "done", t.get("error"))
        st, res = more.api("GET", f"/insights/series/{self.sid}/results")
        self.assertEqual(st, 200, res)
        self.assertIn("series_characters", [r["insight_type"] for r in res["insights"]])
        self.assertTrue(all("source_hash" not in r for r in res["insights"]))
        st, data = more.api("POST", "/insights/series/export", {"series_id": self.sid,
                                                                 "insight_type": "series_summary",
                                                                 "language": "greek", "format": "txt"})
        self.assertEqual(st, 200, data)
        self.assertTrue(data["url"].startswith(f"/api/insights/series/{self.sid}/files/"))
        st, raw = more.api("GET", data["url"][len("/api"):], raw=True)
        self.assertEqual(st, 200)
        self.assertIn("Περίληψη της σειράς", raw.decode("utf-8"))
        self.assertEqual(more.api("GET", f"/insights/series/{self.sid}/files/..%2Fx.txt")[0] in (400, 404), True)
        self.assertEqual(more.api("GET", f"/insights/series/{self.sid}/files/missing.txt")[0], 404)
        st, err = more.api("POST", "/insights/series/export", {"series_id": self.sid, "insight_type": "series_timeline",
                                                                "language": "greek", "format": "txt"})
        self.assertEqual(st, 404, err)
        st, err = more.api("POST", "/insights/series/audio", {"series_id": self.sid, "insight_type": "series_timeline",
                                                               "language": "greek"})
        self.assertEqual(st, 404, ("nothing to narrate yet", err))
        with mock.patch("backend.book_insights.synthesize_insight_audio") as narrate:
            async def fake_narrate(record, out_dir, voice_name=None, progress=None):
                record["audio_file"] = "x.mp3"
                return out_dir / "x.mp3"
            narrate.side_effect = fake_narrate
            st, data = more.api("POST", "/insights/series/audio", {"series_id": self.sid,
                                                                    "insight_type": "series_summary",
                                                                    "language": "greek"})
            self.assertEqual(st, 200, data)
            t = more.wait_task(data["task_id"])
        self.assertEqual(t["status"], "done", t.get("error"))
        self.assertEqual(t["result"]["audio_url"], f"/api/insights/series/{self.sid}/files/x.mp3")
        with mock.patch("backend.glossary.set_term") as set_term:
            st, data = more.api("POST", "/insights/series/glossary", {"series_id": self.sid, "language": "greek"})
        self.assertEqual(st, 200, data)
        self.assertGreater(data["added"], 0)
        self.assertIn(("Elena Markou", "Ελένη Μάρκου"), [(c.args[0], c.args[1]) for c in set_term.call_args_list])

    def test_questions(self):
        ask = {"series_id": self.sid, "language": "greek", "api_key": "fake-key"}
        st, data = more.api("POST", "/insights/series/ask", {**ask, "question": "Ποιος είναι ο Νίκος;"})
        self.assertEqual(st, 200, data)
        t = more.wait_task(data["task_id"])
        self.assertEqual(t["status"], "done", t.get("error"))
        self.assertEqual([c["n"] for c in t["result"]["books"]], [1, 3])
        st, data = more.api("POST", "/insights/series/ask", {**ask, "question": "Ποιος είναι ο Νίκος;",
                                                              "until_book": 1})
        self.assertEqual(more.wait_task(data["task_id"])["status"], "done")
        st, listing = more.api("GET", f"/insights/series/{self.sid}/questions")
        self.assertEqual(st, 200, listing)
        self.assertEqual(sorted(str(r.get("until_book")) for r in listing["questions"]), ["1", "None"])
        q = urllib.parse.quote("Ποιος είναι ο Νίκος;")
        st, left = more.api("DELETE", f"/insights/series/{self.sid}/questions?question={q}&until_book=1")
        self.assertEqual((st, left["deleted"]), (200, 1))
        st, left = more.api("DELETE", f"/insights/series/{self.sid}/questions?all=true")
        self.assertEqual((st, left["deleted"], left["questions"]), (200, 1, []))
        self.assertEqual(more.api("DELETE", f"/insights/series/{self.sid}/questions")[0], 400)
        for bad in ({"question": "Ε;"}, {"question": "Ποιος;", "until": 3}, {"question": "Ποιος;", "until_book": 9},
                    {"question": "Ποιος;", "until_book": 1, "until": 0}):
            st, err = more.api("POST", "/insights/series/ask", {**ask, **bad})
            self.assertEqual(st, 400, (bad, err))


# ---------------------------------------------------------------------------
# 6. The page
# ---------------------------------------------------------------------------

PAGE_HARNESS = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
const els = new Map();
function makeEl(id) {
  const cls = new Set();
  return { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, title: '', placeholder: '',
    dataset: {}, style: { display: '' }, attrs: {}, min: '', max: '', children: [],
    setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; },
    removeAttribute(k) { delete this.attrs[k]; if (k === 'max') this.max = ''; }, scrollIntoView() {},
    appendChild() {}, click() {}, remove() {}, focus() {},
    replaceChildren(...nodes) { this.children = []; this.textContent = ''; this.append(...nodes); },
    append(...nodes) { this.children.push(...nodes); this.textContent += nodes.map((n) => n.data ?? n.textContent).join(''); },
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c), toggle() {} },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const calls = [];
const responses = {};
const opened = [];
const ctx = vm.createContext({ console, setTimeout: (fn) => { Promise.resolve().then(fn); return 1; }, clearTimeout() {},
  setInterval: () => 1, clearInterval() {}, EventSource: class { close() {} }, FormData: class { append() {} },
  Notification: undefined, Audio: class { play() { return Promise.resolve(); } }, URLSearchParams,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, navigator: {},
  fetch: async (url, opts) => { calls.push({ url, opts: opts || {} });
    const r = Object.entries(responses).sort((a, b) => b[0].length - a[0].length).find(([k]) => url.includes(k));
    return { ok: true, status: 200, json: async () => (r ? r[1] : {}) }; },
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {},
    confirm: () => true },
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null, hidden: false,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, createTextNode: (data) => ({ data }),
    body: { appendChild() {} } } });
for (const f of ['app.js', 'insights.js', 'library.js', 'insights_series.js']) {
  vm.runInContext(fs.readFileSync('frontend/' + f, 'utf8'), ctx);
}
ctx.toast = () => {};
ctx.openReaderModal = (jobId, opts) => { opened.push([jobId, opts.page]); };
const i18n = vm.createContext({ console, MutationObserver: class { observe() {} }, CustomEvent: class {},
  localStorage: { getItem: () => null, setItem() {} }, navigator: { language: 'el-GR' },
  document: { documentElement: {}, addEventListener() {}, querySelectorAll: () => [], dispatchEvent() {} },
  window: { alert() {}, confirm() { return true; }, prompt() {} }, NodeFilter: {} });
vm.runInContext(fs.readFileSync('frontend/i18n.js', 'utf8') + ';globalThis.I18N = I18N;', i18n);
const english = (s) => { const t = i18n.I18N.text(s, 'en'); assert.notStrictEqual(t, s, 'no English for: ' + s); return t; };
const last = (part) => calls.filter((c) => c.url.includes(part)).pop();
const settle = async () => { for (let i = 0; i < 5; i++) await new Promise((r) => setImmediate(r)); };
const body = (part) => JSON.parse(last(part).opts.body);
const S = 'abcdef012345';
const ANALYSIS = { series: { id: S, name: 'Saga <i>' }, language: 'greek', has_api_key: true, can_ask: true, existing: [],
  books: [{ n: 1, job_id: 'J1', title: 'One', usable: true, words: 50000, unit: 'page', first_page: 1, last_page: 300 },
    { n: 2, job_id: 'J2', title: 'Comic', usable: false, comic: true, reason: 'comic' },
    { n: 3, job_id: 'J3', title: 'Three', usable: true, words: 70000, unit: 'chapter', first_page: 2, last_page: 40,
      needs_scan_reading: true }] };

(async () => {
  vm.runInContext("currentAppMode = 'advanced'", ctx);
  // the series list under the upload: only series with books
  responses['/series'] = { series: [{ id: S, name: 'Saga <i>', books: [{ job_id: 'J1' }] }, { id: 'ffffffffffff', name: 'Empty', books: [] }] };
  await ctx.refreshInsightsSeriesChoice();
  assert.strictEqual(getEl('ins-series-pick').style.display, '');
  assert.ok(getEl('ins-series-select').innerHTML.includes(`<option value="${S}" translate="no">Saga &lt;i&gt; (1)</option>`));
  assert.ok(!getEl('ins-series-select').innerHTML.includes('Empty'));
  responses['/series'] = { series: [] };
  await ctx.refreshInsightsSeriesChoice();
  assert.strictEqual(getEl('ins-series-pick').style.display, 'none', 'no series: no list');

  // a book first: loading the series puts it aside
  vm.runInContext("insState.jobId = 'B1'; insState.analysis = { has_api_key: true, can_summary: true };", ctx);
  responses[`/insights/series/${S}/questions`] = { questions: [
    { question: 'Q <1>', answer: 'A (Βιβλίο 3, κεφ. 4, 6).', until_book: 3, until: 5, unit: 'chapter' },
    { question: 'Q2', answer: 'B (Βιβλίο 1, σ. 9).', until_book: 1 }] };
  responses[`/insights/series/${S}/stats`] = { available: true, series: true, words: 120000, pages: 340, dialogue: 30,
    reading: { hours: 8, rest: 41 }, listening: { hours: 12, rest: 54 }, names: [{ name: 'Elena', count: 40 }],
    books: [{ n: 1, title: 'One', words: 50000, available: true }, { n: 2, title: 'Comic', words: 0, available: false },
      { n: 3, title: 'Three', words: 70000, available: true }] };
  responses[`/insights/series/${S}/results`] = { insights: [{ insight_type: 'series_summary', series_id: S, language: 'greek',
    label: 'Περίληψη της σειράς', title: 'Saga', text: 'Κείμενο (Βιβλίο 1, σ. 2).', word_count: 2 }] };
  responses[`/insights/series/${S}`] = ANALYSIS;
  await ctx.chooseInsightsSeries(S);
  await settle();
  assert.strictEqual(vm.runInContext('insState.seriesId', ctx), S);
  assert.strictEqual(vm.runInContext('insState.jobId', ctx), null, 'the book is put aside');
  assert.ok(getEl('tab-insights').classList.contains('ins-series-mode'), "the book's cards give way to the series'");
  assert.strictEqual(getEl('ins-ask-title').textContent, 'Ρωτήστε τη σειρά');
  assert.strictEqual(getEl('ins-file-icon').textContent, '📚');
  assert.strictEqual(getEl('ins-file-name').textContent, 'Saga <i>');
  assert.strictEqual(getEl('ins-file-meta').textContent, '📚 2 βιβλία · ~120.000 λέξεις · Ελληνικά');
  english(getEl('ins-file-meta').textContent);
  const list = getEl('ins-series-list').innerHTML;
  assert.ok(list.includes('2. <span translate="no">Comic</span> <span class="sample-hint">εκτός: κόμικ</span>'), list);
  assert.ok(list.includes('📖 σαρωμένο: οι σελίδες του διαβάζονται πρώτα'));
  assert.ok(list.includes('data-job-id="J3"') && list.includes('loadHistoryJobIntoInsights'), 'each book opens on its own');
  const until = getEl('ins-series-until-book').innerHTML;
  assert.ok(until.includes('<option value="1"') && until.includes('<option value="3"') && !until.includes('value="2"'));
  assert.strictEqual(getEl('ins-series-until-book').value, '3', 'the latest book');
  assert.strictEqual(getEl('ins-series-until-unit').textContent, 'κεφάλαιο', "book 3 is counted in chapters");
  assert.deepStrictEqual([getEl('ins-ask-until').min, getEl('ins-ask-until').max, getEl('ins-ask-until').value], ['2', '40', '']);
  assert.ok(getEl('ins-answers').innerHTML.includes('🛡️ ως το κεφάλαιο 5 του βιβλίου 3'));
  assert.ok(getEl('ins-answers').innerHTML.includes('🛡️ ως το τέλος του βιβλίου 1'));
  assert.ok(getEl('ins-answers').innerHTML.includes('onclick="return openSeriesPage(3, 6)"'), 'pages open their book');
  assert.ok(getEl('ins-glance-tiles').innerHTML.includes('Βιβλία'));
  assert.strictEqual(getEl('ins-glance-chapters-title').textContent, 'Μήκος βιβλίων (2)');
  assert.ok(getEl('ins-result-body').innerHTML.includes('openSeriesPage(1, 2)'), 'the latest result shows');
  ctx.openSeriesPage(3, 6);
  assert.deepStrictEqual(opened.pop(), ['J3', 6]);

  // the buttons follow the series' readiness
  for (const t of ['series_summary', 'series_synopsis', 'series_characters', 'series_timeline', 'series_relations', 'series_so_far']) {
    assert.strictEqual(getEl(`ins-series-${t}`).disabled, false, t);
  }
  assert.strictEqual(getEl('ins-ask-btn').disabled, false);
  vm.runInContext('insState.series = { ...insState.series, has_api_key: false }', ctx);
  ctx.updateInsightsButtons();
  assert.strictEqual(getEl('ins-series-series_summary').disabled, true, 'no key, no request');
  assert.strictEqual(getEl('ins-key-warning').style.display, '');
  vm.runInContext('insState.series = { ...insState.series, has_api_key: true }', ctx);
  ctx.updateInsightsButtons();

  // each kind with its choices
  responses['/insights/series/generate'] = { task_id: 'T1' };
  responses['/insights/tasks/T1'] = { status: 'done', progress: 100, result: { insight_type: 'series_characters',
    series_id: S, language: 'greek', source_language: 'english', label: 'Πρόσωπα & όροι της σειράς', title: 'Saga',
    text: '- **Ελένη** · Βιβλία 1, 3 · (Βιβλίο 1, σ. 4)', word_count: 3, data: { people: [{ name: 'Elena' }], terms: [] } } };
  getEl('ins-series-lang').value = 'greek';
  await ctx.runSeriesInsight('series_characters');
  assert.deepStrictEqual(body('/insights/series/generate'), { series_id: S, insight_type: 'series_characters',
    language: 'greek', api_key: vm.runInContext('getClientApiKey()', ctx) });
  assert.strictEqual(getEl('ins-result-card').style.display, '');
  assert.ok(getEl('ins-result-body').innerHTML.includes('openSeriesPage(1, 4)'));
  assert.strictEqual(getEl('ins-glossary-btn').style.display, '', "the series' Greek names go to the Glossary");
  responses['/insights/series/glossary'] = { added: 2 };
  await ctx.addInsightNamesToGlossary();
  assert.deepStrictEqual(body('/insights/series/glossary'), { series_id: S, language: 'greek' });
  responses['/insights/series/export'] = { url: `/api/insights/series/${S}/files/x.txt`, file_name: 'x.txt' };
  await ctx.exportInsight('txt');
  assert.deepStrictEqual(body('/insights/series/export'), { series_id: S, insight_type: 'series_characters',
    language: 'greek', format: 'txt' });
  responses['/insights/series/audio'] = { task_id: 'A1' };
  responses['/insights/tasks/A1'] = { status: 'done', progress: 100, result: { audio_url: `/api/insights/series/${S}/files/x.mp3` } };
  await ctx.generateInsightAudio();
  assert.deepStrictEqual(body('/insights/series/audio'), { series_id: S, insight_type: 'series_characters', language: 'greek' });
  assert.ok(getEl('ins-audio-player').src.endsWith(`/api/insights/series/${S}/files/x.mp3`));
  // the series so far: the book, and its page or none
  getEl('ins-series-until-book').value = '3';
  getEl('ins-series-until').value = '';
  await ctx.runSeriesInsight('series_so_far');
  let sent = body('/insights/series/generate');
  assert.deepStrictEqual([sent.insight_type, sent.until_book, sent.until], ['series_so_far', 3, undefined]);
  getEl('ins-series-until').value = '12';
  await ctx.runSeriesInsight('series_so_far');
  sent = body('/insights/series/generate');
  assert.deepStrictEqual([sent.until_book, sent.until], [3, 12]);
  const before = calls.length;
  getEl('ins-series-until').value = 'abc';
  await ctx.runSeriesInsight('series_so_far');
  assert.strictEqual(calls.length, before, 'no request for a page that is no number');
  english(getEl('ins-error').textContent.replace(/^❌ /, ''));
  getEl('ins-series-until').value = '';
  // Basic Mode: the series' language list is Advanced only
  vm.runInContext("currentAppMode = 'basic'", ctx);
  await ctx.runSeriesInsight('series_summary');
  assert.strictEqual(body('/insights/series/generate').language, 'auto');
  vm.runInContext("currentAppMode = 'advanced'", ctx);

  // questions to the series: a limit, a follow-up
  responses['/insights/series/ask'] = { task_id: 'Q1' };
  responses['/insights/tasks/Q1'] = { status: 'done', progress: 100, result: {} };
  getEl('ins-ask-input').value = 'Who is Nikos?';
  getEl('ins-ask-limit').checked = true;
  ctx.updateAskLimit();
  assert.strictEqual(getEl('ins-ask-book').disabled, false);
  getEl('ins-ask-book').value = '3';
  getEl('ins-ask-until').value = '5';
  ctx.followUpInsightQuestion(0);
  await ctx.askBook();
  sent = body('/insights/series/ask');
  assert.deepStrictEqual([sent.series_id, sent.question, sent.until_book, sent.until, sent.follow_up_of,
    sent.follow_up_until_book, sent.follow_up_until], [S, 'Who is Nikos?', 3, 5, 'Q <1>', 3, 5]);
  assert.ok(!calls.some((c) => c.url.endsWith('/insights/ask')), 'never asked of a book');
  getEl('ins-ask-limit').checked = false;
  ctx.updateAskLimit();
  assert.strictEqual(getEl('ins-ask-book').disabled, true);
  getEl('ins-ask-input').value = 'Again?';
  await ctx.askBook();
  sent = body('/insights/series/ask');
  assert.deepStrictEqual([sent.until_book, sent.follow_up_of], [undefined, undefined]);

  // deleting: one answer with its limit, or all after a question about the series
  responses[`/insights/series/${S}/questions?`] = { deleted: 1, questions: [] };
  await ctx.loadSeriesQuestions(S);
  await ctx.deleteInsightQuestion(0);
  const del = last(`/insights/series/${S}/questions?`);
  assert.strictEqual(del.opts.method, 'DELETE');
  assert.ok(del.url.endsWith(`/insights/series/${S}/questions?question=Q%20%3C1%3E&until_book=3&until=5`), del.url);
  await ctx.loadSeriesQuestions(S);
  const asked = [];
  ctx.window.confirm = (m) => { asked.push(m); return true; };
  await ctx.deleteAllInsightQuestions();
  assert.strictEqual(asked.pop(), 'Να διαγραφούν όλες οι ερωτήσεις και οι απαντήσεις αυτής της σειράς;');
  assert.ok(last(`/insights/series/${S}/questions?`).url.endsWith('?all=true'));

  // a book again: the series is put aside
  responses['/insights/B2/analysis'] = { has_api_key: true, can_summary: true, meaningful_words: 900, estimated_pages: 4, detected_language: 'english' };
  await ctx.loadHistoryJobIntoInsights('B2', 'Two.pdf');
  await settle();
  assert.strictEqual(vm.runInContext('insState.seriesId', ctx), null);
  assert.ok(!getEl('tab-insights').classList.contains('ins-series-mode'));
  assert.strictEqual(getEl('ins-ask-title').textContent, 'Ρωτήστε το βιβλίο');
  assert.strictEqual(getEl('ins-series-select').value, '');
  getEl('ins-ask-input').value = 'Who?';
  responses['/insights/ask'] = { task_id: 'Q2' };
  responses['/insights/tasks/Q2'] = { status: 'done', progress: 100, result: {} };
  await ctx.askBook();
  assert.ok(last('/insights/ask').url.endsWith('/insights/ask'), 'asked of the book again');
  assert.strictEqual(JSON.parse(last('/insights/ask').opts.body).job_id, 'B2');
  // and the ✕ leaves a series too
  await ctx.loadSeriesIntoInsights(S);
  await settle();
  // while a text is being made, another choice in the list is refused and the list shows the series again
  vm.runInContext('insState.busy = true', ctx);
  getEl('ins-series-select').value = 'ffffffffffff';
  assert.strictEqual(await ctx.chooseInsightsSeries('ffffffffffff'), false);
  assert.strictEqual(vm.runInContext('insState.seriesId', ctx), S, 'busy: the series stays');
  assert.strictEqual(getEl('ins-series-select').value, S, 'and the list shows it again');
  getEl('ins-series-select').value = '';
  await ctx.chooseInsightsSeries('');
  assert.strictEqual(getEl('ins-series-select').value, S, 'nor is it left by choosing none');
  vm.runInContext('insState.busy = false', ctx);
  ctx.removeInsightsDocument();
  assert.strictEqual(vm.runInContext('insState.seriesId', ctx), null);
  assert.ok(!getEl('tab-insights').classList.contains('ins-series-mode'));

  // the book's series box: the first book of a series opens the whole series too
  ctx.renderInsightsSeries({ series: { id: S, name: 'Saga' }, position: 1, earlier: [] });
  assert.strictEqual(getEl('ins-series').style.display, '');
  assert.strictEqual(getEl('ins-series-whole').dataset.seriesId, S);
  assert.strictEqual(getEl('ins-series-title').textContent, '📚 Σειρά');
  assert.strictEqual(getEl('ins-series-recap-row').style.display, 'none');
  ctx.renderInsightsSeries({ series: { id: S, name: 'Saga' }, position: 2, earlier: [{ job_id: 'J1', title: 'One', summary: null }] });
  assert.strictEqual(getEl('ins-series-title').textContent, '📚 Πριν από αυτό το βιβλίο');
  assert.strictEqual(getEl('ins-series-recap-row').style.display, '');
  ctx.renderInsightsSeries({ series: null });
  assert.strictEqual(getEl('ins-series').style.display, 'none');

  // the English of every new text
  for (const s of ['Ρωτήστε τη σειρά', 'Μήκος βιβλίων (2)', '🛡️ ως τη σελίδα 120 του βιβλίου 2', '🛡️ ως το κεφάλαιο 4 του βιβλίου 3',
    '🛡️ ως το τέλος του βιβλίου 1', 'εκτός: κόμικ', 'εκτός: χωρίς κείμενο', '📖 σαρωμένο: οι σελίδες του διαβάζονται πρώτα',
    'Βιβλία', 'Διαλέξτε πρώτα μια σειρά.', 'Η ανάλυση της σειράς απέτυχε', 'Η σειρά δεν έχει βιβλία με κείμενο για Book Insights.',
    'Να διαγραφούν όλες οι ερωτήσεις και οι απαντήσεις αυτής της σειράς;', '📚 Σειρά', 'Σειρά', 'Διαλέξτε σειρά…',
    'Για τα Book Insights απαιτείται κλειδί Google Gemini API (δωρεάν).', '~70.000 λέξεις',
    'Συγγραφή κειμένου για τη σειρά…', 'Ένωση των βιβλίων της σειράς…', 'Αναζήτηση της απάντησης στα βιβλία της σειράς…',
    'Κανένα βιβλίο της σειράς δεν έδωσε κείμενο για αυτό (τα κόμικ και τα αρχεία χωρίς κείμενο μένουν έξω).',
    'Η σύνοψη της σειράς δεν είχε ενότητα για κάθε βιβλίο.', 'Περίληψη της σειράς', 'Σύνοψη της σειράς, βιβλίο προς βιβλίο',
    'Πρόσωπα & όροι της σειράς', 'Χρονολόγιο της σειράς', 'Χάρτης σχέσεων της σειράς', 'Η σειρά ως τώρα']) english(s);
  assert.strictEqual(i18n.I18N.text('📖 Book One · Γεγονότα: ενότητα 2/5…', 'en'), '📖 Book One · Events: section 2/5…',
    "a book's step in the progress of a series");
  process.stdout.write('OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""


class PageTests(unittest.TestCase):
    def test_the_series_in_the_page(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js not available in PATH")
        res = subprocess.run([node, "-e", PAGE_HARNESS], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)

    def test_the_page_has_the_series_parts(self):
        index = Path("frontend/index.html").read_text(encoding="utf-8")
        for needle in ('id="ins-series-pick"', 'onchange="chooseInsightsSeries(this.value)"', 'id="ins-series-card"',
                       'class="card animate-in ins-series-only" id="ins-series-card"', 'id="ins-ask-book"',
                       "onclick=\"runSeriesInsight('series_so_far')\"", 'id="ins-series-whole"',
                       'onclick="loadSeriesIntoInsights(this.dataset.seriesId)"', 'class="sample-hint ins-book-only"',
                       '<script src="insights_series.js'):
            self.assertIn(needle, index)
        self.assertLess(index.index('<script src="library.js'), index.index('<script src="insights_series.js'))
        css = Path("frontend/style.css").read_text(encoding="utf-8")
        self.assertIn("#tab-insights.ins-series-mode #ins-more-card", css)
        self.assertIn("#tab-insights:not(.ins-series-mode) .ins-series-only", css)
        # a long book title never widens the page on a phone (live finding: Harry Potter's titles, one long line):
        # the book lists sit in labels that may shrink, and the lists fill them and cut the title
        for select_id in ("ins-series-until-book", "ins-ask-book"):
            label = index.split(f'id="{select_id}"', 1)[0].rsplit("<label", 1)[1]
            self.assertIn("ins-book-field", label, select_id)
        self.assertIn(".ins-book-field { flex: 1 1 220px; min-width: 0; max-width: 100%; }", css)
        self.assertIn(".ins-book-field .ins-chapter-select { flex: 1 1 auto; width: 100%; min-width: 0;", css)
        self.assertIn(".ins-series-pick .form-select { flex: 1 1 220px; min-width: 0;", css)


if __name__ == "__main__":
    unittest.main(verbosity=2)
