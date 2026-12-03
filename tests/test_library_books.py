"""
test_library_books.py - 🏛️ Βιβλιοθήκη: each user's own e-books (backend/library_books.py, backend/api/library_books.py,
frontend/library_books.js), the e-reader catalogue's Library and the backup's.

1. The store: a book kept as it is with what it says of itself (EPUB, DOCX, FB2, PDF; a file that states nothing or
   a damaged one keeps its name; entities never expanded), its format (one the Library keeps, translatable and
   narratable or not), the same file twice refused per user, the storage limit, names made safe, edits, deletion, the
   newest first, the limit's own checks.
2. The server, with accounts: a user's books are theirs alone (another user gets "not found" everywhere); an
   administrator sees and deletes everyone's (or only their own), sets the limit (users cannot), has none; the
   limit refuses what does not fit; formats, empty files and the same file twice refused; a finished translation put
   in on request in the format asked (not before it is finished, not another user's).
3. The e-reader catalogue: the Library's folder, the uploaded books on the first page after the translations (a
   translation put in the Library only in its folder), downloads and HEAD, another user's link never reaching them.
4. The backup: the Library's books in it (version 2), none: version 1 as before; restored into the user's Library,
   the same file twice left out.
5. The page (Node): the list and its pages, search, the buttons each format allows, owners for an administrator,
   uploads one by one with their messages, 🌐 / 🎧 sending a copy to the tab's own upload, edit, delete, the limit,
   a translation put in, and the English of the texts.
6. The Library's series (📚 Σειρές: the same names): what EPUB (Calibre, EPUB 3) and FB2 files say of their series;
   a book recognized as it comes in (from a job: its series exactly; the very file of a job in a series; a series
   of the owner's the file names) or only suggested (a series the file names that does not exist yet; a name much
   like a book's of a series, never with other numbers); never another user's series; set, cleared, numbered,
   suggestions taken or dismissed; a deleted series leaves its books in none; on the server (the owner's series
   only, an administrator's edit makes the series the book owner's), in the e-reader catalogue's Library (a folder
   per series, its books by number), in a backup (by name), and on the page (the tag, the suggestion, the series
   list, the details form, 🌐 / 🎧 carrying the series to the new job).
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import sys
sys.path.insert(0, ".")
sys.path.insert(0, "tests")
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
import uuid
import zipfile
from pathlib import Path
from unittest import mock

from backend import auth
from backend import library_books as lb

import test_auth as ta


def epub_bytes(title="Ο Φάρος", author="Ελένη Μάρκου", lang="el", extra="", body="", meta=""):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container><rootfiles><rootfile '
                   'full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("OEBPS/content.opf", f'<?xml version="1.0"?>{extra}<package><metadata '
                   f'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{title}</dc:title>'
                   f'<dc:creator opf:role="aut">{author}</dc:creator><dc:language>{lang}</dc:language>{meta}</metadata>'
                   '</package>')
        z.writestr("OEBPS/ch1.xhtml", f"<html><body><p>{body or uuid.uuid4().hex}</p></body></html>")
    return buf.getvalue()


def calibre(name, index=""):
    """Calibre's series tags, as an EPUB 2 it wrote has them."""
    return (f'<meta name="calibre:series" content="{name}"/>'
            + (f'<meta name="calibre:series_index" content="{index}"/>' if index != "" else ""))


def docx_bytes(title, author):
    import docx
    d = docx.Document()
    d.core_properties.title = title
    d.core_properties.author = author
    d.add_paragraph("The keeper climbed the stairs. " + uuid.uuid4().hex)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def pdf_bytes(title, author):
    import fitz
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Lighthouse " + uuid.uuid4().hex)
    doc.set_metadata({"title": title, "author": author})
    data = doc.tobytes()
    doc.close()
    return data


class _Store(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.store = mock.patch.object(lb, "STORE_DIR", self.dir / "library")
        self.store.start()

    def tearDown(self):
        self.store.stop()
        self.tmp.cleanup()

    def file(self, name, data):
        path = self.dir / f"src-{uuid.uuid4().hex[:6]}-{name}"
        path.write_bytes(data)
        return path


# ---------------------------------------------------------------------------
# 1. The store
# ---------------------------------------------------------------------------

class StoreTests(_Store):
    def test_a_book_kept_as_it_is_with_what_it_says(self):
        data = epub_bytes()
        book = lb.add_file("u1", self.file("lighthouse.epub", data), "lighthouse.epub")
        self.assertEqual((book["title"], book["author"], book["language"], book["format"]),
                         ("Ο Φάρος", "Ελένη Μάρκου", "el", "epub"))
        self.assertEqual(lb.book_path(book).read_bytes(), data, "kept byte for byte")
        self.assertEqual((book["source"], book["job_id"], book["owner"], book["size"]), ("upload", None, "u1", len(data)))
        pub = lb.public(book)
        self.assertNotIn("sha256", pub)
        self.assertEqual((pub["translatable"], pub["narratable"], pub["media_type"]),
                         (True, True, "application/epub+zip"))
        given = lb.add_file("u1", self.file("b.epub", epub_bytes()), "b.epub", title="  Δικός  μου ", author="Εγώ",
                            language="fr-FR")
        self.assertEqual((given["title"], given["author"], given["language"]), ("Δικός μου", "Εγώ", "fr"),
                         "what is given wins")

    def test_what_other_formats_say(self):
        d = lb.add_file("u1", self.file("x.docx", docx_bytes("Τυφλή όραση", "Peter Watts")), "x.docx")
        self.assertEqual((d["title"], d["author"]), ("Τυφλή όραση", "Peter Watts"))
        p = lb.add_file("u1", self.file("x.pdf", pdf_bytes("Blindsight", "Peter Watts")), "x.pdf")
        self.assertEqual((p["title"], p["author"]), ("Blindsight", "Peter Watts"))
        fb2 = ('<?xml version="1.0" encoding="utf-8"?><FictionBook><description><title-info><author><first-name>'
               'Лев</first-name><last-name>Толстой</last-name></author><book-title>Война и мир</book-title><lang>ru'
               '</lang></title-info></description><body><p>Текст.</p></body></FictionBook>')
        f = lb.add_file("u1", self.file("w.fb2", fb2.encode("utf-8")), "w.fb2")
        self.assertEqual((f["title"], f["author"], f["language"]), ("Война и мир", "Лев Толстой", "ru"))
        m = lb.add_file("u1", self.file("Dune_Messiah.mobi", b"BOOKMOBI" + os.urandom(64)), "Dune_Messiah.mobi")
        self.assertEqual((m["title"], m["format"]), ("Dune Messiah", "mobi"), "no metadata read: its name")
        self.assertEqual((lb.public(m)["translatable"], lb.public(m)["narratable"]), (False, False))
        cbz = lb.public(lb.add_file("u1", self.file("c.cbz", b"PK" + os.urandom(32)), "c.cbz"))
        self.assertEqual((cbz["translatable"], cbz["narratable"]), (True, False))
        broken = lb.add_file("u1", self.file("Broken_Book.epub", b"not a zip " + os.urandom(16)), "Broken_Book.epub")
        self.assertEqual(broken["title"], "Broken Book", "a damaged file keeps its name")

    def test_entities_are_never_expanded(self):
        bomb = ('<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">'
                '<!ENTITY c "&b;&b;&b;&b;&b;&b;&b;&b;&b;&b;">]>')
        book = lb.add_file("u1", self.file("bomb.epub", epub_bytes(title="&c;", extra=bomb)), "bomb.epub")
        self.assertEqual(book["title"], "&c;", "the tag's text as written, nothing expanded")

    def test_refused(self):
        with self.assertRaises(lb.LibraryError):
            lb.add_file("u1", self.file("x.exe", b"MZ" * 10), "x.exe")
        with self.assertRaises(lb.LibraryError):
            lb.add_file("u1", self.file("e.epub", b""), "e.epub")
        data = epub_bytes()
        lb.add_file("u1", self.file("a.epub", data), "a.epub")
        with self.assertRaises(lb.LibraryError) as ctx:
            lb.add_file("u1", self.file("again.epub", data), "again.epub")
        self.assertEqual(ctx.exception.status, 409, "the same file twice")
        lb.add_file("u2", self.file("a.epub", data), "a.epub")  # another user may have it too
        with self.assertRaises(lb.LibraryError) as ctx:
            lb.add_file("u3", self.file("big.pdf", os.urandom(3000)), "big.pdf", limit_bytes=2000)
        self.assertEqual(ctx.exception.status, 413)
        self.assertEqual(lb.used_bytes("u3"), 0)
        self.assertFalse([p for p in (self.dir / "library").iterdir() if p.is_dir() and p.name != ".incoming"
                          and not lb.get_book(p.name)], "nothing left of a refused book")
        with mock.patch.object(lb, "MAX_FILE_BYTES", 10):
            with self.assertRaises(lb.LibraryError) as ctx:
                lb.add_file("u1", self.file("long.txt", b"x" * 11), "long.txt")
            self.assertEqual(ctx.exception.status, 413)

    def test_names_edits_deletion_and_order(self):
        self.assertEqual(lb.safe_file_name("../../etc/pass<wd>.EPUB"), "pass_wd_.epub")
        self.assertEqual(lb.safe_file_name("C:\\books\\a?.pdf"), "a_.pdf")
        first = lb.add_file("u1", self.file("1.txt", b"one"), "1.txt")
        time.sleep(0.01)
        second = lb.add_file("u1", self.file("2.txt", b"two"), "2.txt")
        self.assertEqual([b["id"] for b in lb.list_books()], [second["id"], first["id"]], "the newest first")
        self.assertEqual(lb.list_books(lambda o: o == "u2"), [])
        edited = lb.update_book(first["id"], title=" Νέος τίτλος ", author="")
        self.assertEqual((edited["title"], edited["author"]), ("Νέος τίτλος", ""))
        with self.assertRaises(lb.LibraryError):
            lb.update_book(first["id"], title="  ")
        lb.delete_book(first["id"])
        self.assertIsNone(lb.get_book(first["id"]))
        self.assertFalse((self.dir / "library" / first["id"]).exists(), "its file goes with it")
        with self.assertRaises(lb.LibraryError):
            lb.delete_book(first["id"])
        self.assertFalse(lb.valid_id("../x"))
        with self.assertRaises(lb.LibraryError):
            lb.book_dir("../x")

    def test_the_limit(self):
        self.assertEqual(lb.get_quota_mb(), lb.DEFAULT_QUOTA_MB)
        self.assertEqual(lb.set_quota_mb("250"), 250)
        self.assertEqual(lb.get_quota_mb(), 250)
        for bad in (0, -5, "x", lb.MAX_QUOTA_MB + 1):
            with self.assertRaises(lb.LibraryError):
                lb.set_quota_mb(bad)
        (self.dir / "library" / "index.json").write_text("{not json", encoding="utf-8")
        self.assertEqual(lb.list_books(), [], "an unreadable index is an empty Library...")
        self.assertTrue((self.dir / "library" / "index.json.corrupt").is_file(), "...its content kept aside")


class SeriesStoreTests(_Store):
    """6. The Library's series, in the store."""

    def setUp(self):
        super().setUp()
        from backend import series
        self.series = series
        self.sstore = mock.patch.object(series, "STORE", self.dir / "series.json")
        self.sstore.start()
        self.jobs = []
        self.jobs_patch = mock.patch.object(lb, "_owner_jobs", lambda owner: [j for j in self.jobs
                                                                             if (j.owner or "") == (owner or "")])
        self.jobs_patch.start()

    def tearDown(self):
        self.jobs_patch.stop()
        self.sstore.stop()
        super().tearDown()

    def job(self, owner, job_id, file_name, data=None):
        from types import SimpleNamespace
        path = self.file(file_name, data) if data is not None else self.dir / "gone" / file_name
        self.jobs.append(SimpleNamespace(job_id=job_id, owner=owner, file_name=file_name, file_path=str(path)))
        return path

    def test_what_the_files_say_of_their_series(self):
        meta = lambda name, data: lb.read_metadata(self.file(name, data), name.rsplit(".", 1)[1])  # noqa: E731
        m = meta("a.epub", epub_bytes(meta=calibre("Discworld &amp; more", "7")))
        self.assertEqual((m["series"], m["series_index"]), ("Discworld & more", "7"), "Calibre's tags")
        epub3 = ('<meta property="belongs-to-collection" id="c01">Ο Φάρος</meta>'
                 '<meta refines="#c01" property="collection-type">series</meta>'
                 '<meta refines="#c01" property="group-position">2.5</meta>')
        m = meta("b.epub", epub_bytes(meta=epub3))
        self.assertEqual((m["series"], m["series_index"]), ("Ο Φάρος", "2.5"), "EPUB 3's collection")
        m = meta("c.epub", epub_bytes(meta=calibre("Πρώτη") + epub3))
        self.assertEqual((m["series"], m["series_index"]), ("Πρώτη", ""), "Calibre's first, no number")
        fb2 = ('<?xml version="1.0" encoding="utf-8"?><FictionBook><description><title-info><book-title>Мир</book-title>'
               '<sequence name="Война и мир" number="3"/></title-info></description><body><p>Т.</p></body></FictionBook>')
        m = meta("w.fb2", fb2.encode("utf-8"))
        self.assertEqual((m["series"], m["series_index"]), ("Война и мир", "3"), "FB2's sequence")
        m = meta("d.epub", epub_bytes())
        self.assertEqual((m["series"], m["series_index"]), ("", ""), "none")
        for value, number in (("3", 3), ("2,5", 2.5), (" 4.0 ", 4), (2.333, 2.33), ("0", 0), ("x", None), ("", None),
                              (None, None), (-1, None), (lb.MAX_SERIES_NUMBER + 1, None), ("nan", None)):
            self.assertEqual(lb.series_number(value), number, value)
        self.assertTrue(lb.similar_names("Harry Potter 3.epub", "harry_potter_3_translated_greek.epub"))
        self.assertFalse(lb.similar_names("Harry Potter 3.epub", "Harry Potter 4.epub"), "never other numbers")
        self.assertFalse(lb.similar_names("Dune.epub", "Dune Messiah.epub"), "half the words: no")
        self.assertFalse(lb.similar_names("", "x.epub"))

    def test_recognized_as_it_comes_in(self):
        sid = self.series.create("u1", "Harry Potter")["id"]
        first = epub_bytes(title="HP1")
        self.job("u1", "job-1", "Harry Potter 1.epub", first)
        self.job("u1", "job-2", "Harry Potter 2.epub")
        for jid in ("job-1", "job-2"):
            self.series.place("u1", jid, sid)
        # from a job: its series and place, exactly
        b = lb.add_file("u1", self.file("t.txt", b"translated"), "t.txt", source="translation", job_id="job-2")
        self.assertEqual((b["series_id"], b["series_number"], b["series_hint"]), (sid, 2, None))
        b = lb.add_file("u1", self.file("o.epub", epub_bytes()), "o.epub", series_from="job-1")
        self.assertEqual((b["series_id"], b["series_number"]), (sid, 1), "a job's original: the job's series")
        # the very file a job of a series was uploaded with
        b = lb.add_file("u1", self.file("renamed.epub", first), "renamed.epub")
        self.assertEqual((b["series_id"], b["series_number"], b["series_hint"]), (sid, 1, None))
        # a series of the owner's the file names (any case), with its number
        b = lb.add_file("u1", self.file("x.epub", epub_bytes(meta=calibre("harry potter", "4"))), "x.epub")
        self.assertEqual((b["series_id"], b["series_number"], b["series_hint"]), (sid, 4, None))
        # only suggested: a series the file names that is not there yet
        b = lb.add_file("u1", self.file("d.epub", epub_bytes(meta=calibre("Discworld", "7"))), "d.epub")
        self.assertEqual((b["series_id"], b["series_hint"]),
                         (None, {"series_id": None, "name": "Discworld", "number": 7, "why": "metadata"}))
        # only suggested: a name much like a book's of a series (its place there)
        b = lb.add_file("u1", self.file("p.epub", epub_bytes()), "Harry_Potter_2.epub")
        self.assertEqual((b["series_id"], b["series_hint"]),
                         (None, {"series_id": sid, "name": "Harry Potter", "number": 2, "why": "name"}))
        b = lb.add_file("u1", self.file("q.epub", epub_bytes()), "Harry Potter 5.epub")
        self.assertEqual((b["series_id"], b["series_hint"]), (None, None), "another number: nothing")
        # never another user's series
        b = lb.add_file("u2", self.file("same.epub", first), "same.epub")
        self.assertEqual((b["series_id"], b["series_hint"]), (None, None), "the same file as u1's job")
        b = lb.add_file("u2", self.file("t2.txt", b"translated 2"), "t2.txt", source="translation", job_id="job-2")
        self.assertIsNone(b["series_id"], "another user's job")
        b = lb.add_file("u2", self.file("h.epub", epub_bytes()), "Harry Potter 2.epub")
        self.assertIsNone(b["series_hint"])
        # nothing readable is no series, never a refusal
        with mock.patch.object(self.series, "list_series", side_effect=RuntimeError("broken")):
            b = lb.add_file("u1", self.file("z.epub", epub_bytes(meta=calibre("Z"))), "z.epub")
        self.assertEqual((b["series_id"], b["series_hint"]), (None, None))

    def test_set_numbered_cleared_and_a_deleted_series(self):
        sid = self.series.create("u1", "Ο Φάρος")["id"]
        other = self.series.create("u2", "Ο Φάρος")["id"]
        hinted = lb.add_file("u1", self.file("a.epub", epub_bytes(meta=calibre("Νέα"))), "a.epub")
        self.assertTrue(hinted["series_hint"])
        b = lb.set_series(hinted["id"], sid, "2,5")
        self.assertEqual((b["series_id"], b["series_number"], b["series_hint"]), (sid, 2.5, None), "a suggestion done")
        with self.assertRaises(lb.LibraryError) as ctx:
            lb.set_series(hinted["id"], other)
        self.assertEqual(ctx.exception.status, 404, "never another user's series")
        b = lb.set_series(hinted["id"], None, 3)
        self.assertEqual((b["series_id"], b["series_number"]), (None, None))
        second = lb.add_file("u1", self.file("b.epub", epub_bytes(meta=calibre("Άλλη"))), "b.epub")
        self.assertIsNone(lb.dismiss_hint(second["id"])["series_hint"])
        with self.assertRaises(lb.LibraryError):
            lb.dismiss_hint("0123456789ab")
        # a deleted series: its books stay, in none, and no suggestion points at it
        lb.set_series(hinted["id"], sid, 1)
        third = lb.add_file("u1", self.file("c.epub", epub_bytes()), "c.epub")
        with lb._lock:
            data = lb._load()
            data["books"][third["id"]]["series_hint"] = {"series_id": sid, "name": "Ο Φάρος", "number": 2, "why": "name"}
            lb._save(data)
        self.series.delete("u1", sid)
        self.assertEqual((lb.get_book(hinted["id"])["series_id"], lb.get_book(hinted["id"])["series_number"]),
                         (None, None))
        self.assertIsNone(lb.get_book(third["id"])["series_hint"])
        self.assertTrue(lb.get_book(hinted["id"]), "the book stays")
        self.assertEqual(lb.forget_series(other), 0)


# ---------------------------------------------------------------------------
# 2-4. The server, the e-reader catalogue, the backup
# ---------------------------------------------------------------------------

def raw_req(method, path, cookie=None, body=None, json_body=None, content_type=None):
    c = http.client.HTTPConnection("127.0.0.1", ta._PORT, timeout=60)
    h = {"User-Agent": "Mozilla/5.0 (test)"}
    if cookie:
        h["Cookie"] = f"{auth.SESSION_COOKIE}={cookie}"
    if json_body is not None:
        body = json.dumps(json_body).encode("utf-8")
        h["Content-Type"] = "application/json"
    elif content_type:
        h["Content-Type"] = content_type
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    data = r.read()
    c.close()
    try:
        js = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        js = None
    return r.status, {k.lower(): v for k, v in r.getheaders()}, js, data


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ta._start()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        from backend import series
        self.patches = [mock.patch.object(lb, "STORE_DIR", self.dir / "library"),
                        mock.patch.object(series, "STORE", self.dir / "series.json"),
                        mock.patch.dict(os.environ, {"BOOKAPP_AUTH": "1", "BOOKAPP_RATE_LIMIT": "0"})]
        for p in self.patches:
            p.start()
        ta.fresh_auth_store()
        self.ids = {name: auth.create_user(name, ta.PW, role=role)["id"]
                    for name, role in (("boss", "admin"), ("anna", "user"), ("ben", "user"))}
        self.cookie = {name: ta.login(name)[1] for name in self.ids}
        self.jobs = []

    def tearDown(self):
        from backend.api.common import purge_job
        for jid in self.jobs:
            try:
                purge_job(jid)
            except Exception:
                pass
        ta.fresh_auth_store()
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def upload(self, who, name, data):
        boundary = "----lib" + uuid.uuid4().hex
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n").encode("utf-8") + data + \
            f"\r\n--{boundary}--\r\n".encode("utf-8")
        return raw_req("POST", "/api/library/books", self.cookie[who], body=body,
                       content_type=f"multipart/form-data; boundary={boundary}")

    def listing(self, who, scope="all"):
        st, _, js, _ = raw_req("GET", f"/api/library/books?scope={scope}", self.cookie[who])
        self.assertEqual(st, 200, js)
        return js

    def translated_job(self, who):
        """A finished English -> Greek translation of `who`, as a translation leaves it on disk."""
        from backend.api.common import OUTPUT_DIR
        from backend.job_manager import create_job, update_job
        job = create_job("", "The Keeper.docx", "docx", owner=self.ids[who])
        self.jobs.append(job.job_id)
        out = OUTPUT_DIR / job.job_id
        out.mkdir(parents=True, exist_ok=True)
        (out / "The Keeper_translated_greek.txt").write_text(
            "Ο φύλακας ανέβηκε τη σκάλα του φάρου.\n\nΗ καταιγίδα ήρθε τη νύχτα.", encoding="utf-8")
        update_job(job.job_id, status="done", mode="translate", source_lang="english", target_lang="greek",
                   progress=100)
        return job.job_id

    def test_a_users_books_are_theirs_alone(self):
        uploaded = epub_bytes()
        st, _, js, _ = self.upload("anna", "lighthouse.epub", uploaded)
        self.assertEqual(st, 200, js)
        book = js["book"]
        self.assertEqual((book["title"], book["source"], book["translatable"]), ("Ο Φάρος", "upload", True))
        mine = self.listing("anna")
        self.assertEqual([b["id"] for b in mine["books"]], [book["id"]])
        self.assertEqual((mine["admin"], mine["accounts"], mine["quota_bytes"], mine["quota_mb"]),
                         (False, True, lb.DEFAULT_QUOTA_MB * 2**20, None))
        self.assertEqual(mine["used_bytes"], book["size"])
        self.assertEqual(self.listing("ben")["books"], [], "never another user's")
        for method, path, body in (("GET", f"/api/library/books/{book['id']}/file", None),
                                   ("PUT", f"/api/library/books/{book['id']}", {"title": "x"}),
                                   ("DELETE", f"/api/library/books/{book['id']}", None)):
            st, _, _, _ = raw_req(method, path, self.cookie["ben"], json_body=body)
            self.assertEqual(st, 404, (method, path))
        st, h, _, data = raw_req("GET", f"/api/library/books/{book['id']}/file", self.cookie["anna"])
        self.assertEqual((st, data), (200, uploaded), "the file as it was put in")
        self.assertEqual(h["content-type"], "application/epub+zip")
        self.assertIn("attachment", h.get("content-disposition", ""))
        st, _, js, _ = raw_req("PUT", f"/api/library/books/{book['id']}", self.cookie["anna"],
                               json_body={"title": "Ο φάρος της Αύρας", "author": "Μάρκου"})
        self.assertEqual((st, js["book"]["title"], js["book"]["author"]), (200, "Ο φάρος της Αύρας", "Μάρκου"))
        self.assertEqual(raw_req("GET", "/api/library/books/zzz/file", self.cookie["anna"])[0], 404)
        self.assertEqual(raw_req("GET", "/api/library/books", None)[0], 401, "signed in only")

    def test_refusals(self):
        st, _, js, _ = self.upload("anna", "virus.exe", b"MZ" * 50)
        self.assertEqual(st, 400, js)
        self.assertEqual(self.upload("anna", "empty.epub", b"")[0], 400)
        data = epub_bytes()
        self.assertEqual(self.upload("anna", "a.epub", data)[0], 200)
        st, _, js, _ = self.upload("anna", "copy.epub", data)
        self.assertEqual(st, 409, js)
        self.assertIn("υπάρχει ήδη", js["detail"])
        self.assertFalse(list((self.dir / "library" / ".incoming").iterdir()), "no upload left behind")

    def test_the_administrator_and_the_limit(self):
        st, _, js, _ = self.upload("anna", "anna.epub", epub_bytes(title="Της Άννας"))
        anna_book = js["book"]
        self.upload("boss", "boss.epub", epub_bytes(title="Του διαχειριστή"))
        every = self.listing("boss")
        titles = {b["title"]: b for b in every["books"]}
        self.assertEqual(set(titles), {"Της Άννας", "Του διαχειριστή"}, "an administrator sees everyone's books")
        self.assertEqual((titles["Της Άννας"]["owner_name"], titles["Της Άννας"]["mine"]), ("anna", False))
        self.assertEqual((every["admin"], every["quota_bytes"], every["quota_mb"]), (True, None, lb.DEFAULT_QUOTA_MB))
        self.assertEqual([b["title"] for b in self.listing("boss", "mine")["books"]], ["Του διαχειριστή"])
        # the limit: set by an administrator only, never theirs
        st, _, js, _ = raw_req("PUT", "/api/library/quota", self.cookie["anna"], json_body={"quota_mb": 5000})
        self.assertEqual(st, 403, js)
        self.assertEqual(raw_req("PUT", "/api/library/quota", self.cookie["boss"], json_body={"quota_mb": 0})[0], 400)
        st, _, js, _ = raw_req("PUT", "/api/library/quota", self.cookie["boss"], json_body={"quota_mb": 1})
        self.assertEqual((st, js), (200, {"quota_mb": 1}))
        big = b"%PDF-1.4\n" + os.urandom(1500 * 1024)
        st, _, js, _ = self.upload("anna", "big.pdf", big)
        self.assertEqual(st, 413, js)
        self.assertIn("όριο 1 MB", js["detail"])
        self.assertEqual(self.upload("boss", "big.pdf", big)[0], 200, "no limit for an administrator")
        # an administrator deletes any book
        self.assertEqual(raw_req("GET", f"/api/library/books/{anna_book['id']}/file", self.cookie["boss"])[0], 200)
        st, _, js, _ = raw_req("DELETE", f"/api/library/books/{anna_book['id']}", self.cookie["boss"])
        self.assertEqual(st, 200, js)
        self.assertEqual(self.listing("anna")["books"], [])

    def test_a_translation_on_request(self):
        job_id = self.translated_job("anna")
        self.assertEqual(self.listing("anna")["books"], [], "never on its own")
        st, _, js, _ = raw_req("POST", "/api/library/books/from-job", self.cookie["ben"],
                               json_body={"job_id": job_id, "format": "txt"})
        self.assertEqual(st, 404, "not another user's translation")
        st, _, js, _ = raw_req("POST", "/api/library/books/from-job", self.cookie["anna"],
                               json_body={"job_id": job_id, "format": "exe"})
        self.assertEqual(st, 400, js)
        st, _, js, _ = raw_req("POST", "/api/library/books/from-job", self.cookie["anna"],
                               json_body={"job_id": job_id, "format": "txt"})
        self.assertEqual(st, 200, js)
        book = js["book"]
        self.assertEqual((book["title"], book["format"], book["source"], book["job_id"], book["language"]),
                         ("The Keeper (Ελληνικά)", "txt", "translation", job_id, "el"))
        _, _, _, data = raw_req("GET", f"/api/library/books/{book['id']}/file", self.cookie["anna"])
        self.assertIn("Ο φύλακας ανέβηκε", data.decode("utf-8"), "the translation's own text")
        st, _, js, _ = raw_req("POST", "/api/library/books/from-job", self.cookie["anna"],
                               json_body={"job_id": job_id, "format": "txt"})
        self.assertEqual(st, 409, "the same file twice")
        st, _, js, _ = raw_req("POST", "/api/library/books/from-job", self.cookie["anna"],
                               json_body={"job_id": job_id, "format": "epub"})
        self.assertEqual((st, js["book"]["format"] if st == 200 else js), (200, "epub"))
        from backend.job_manager import create_job
        unfinished = create_job("", "Unfinished.docx", "docx", owner=self.ids["anna"])
        self.jobs.append(unfinished.job_id)
        st, _, js, _ = raw_req("POST", "/api/library/books/from-job", self.cookie["anna"],
                               json_body={"job_id": unfinished.job_id})
        self.assertEqual(st, 409, js)

    def test_from_session_history(self):
        """A book of Session History clicked while the Library is open: its original as it is, or its translation."""
        from backend.job_manager import update_job
        job_id = self.translated_job("anna")
        original = self.dir / "The Keeper.docx"
        original.write_bytes(docx_bytes("Ο φύλακας", "Ελένη Μάρκου"))
        update_job(job_id, file_path=str(original))
        st, _, info, _ = raw_req("GET", f"/api/library/jobs/{job_id}", self.cookie["anna"])
        self.assertEqual(st, 200, info)
        self.assertEqual((info["original"], info["original_format"], info["translated"], info["formats"]),
                         (True, "docx", True, ["epub", "pdf", "docx", "txt"]))
        self.assertEqual(raw_req("GET", f"/api/library/jobs/{job_id}", self.cookie["ben"])[0], 404, "not another user's")
        st, _, js, _ = raw_req("POST", "/api/library/books/from-job", self.cookie["anna"],
                               json_body={"job_id": job_id, "kind": "original"})
        self.assertEqual(st, 200, js)
        self.assertEqual((js["book"]["title"], js["book"]["author"], js["book"]["format"], js["book"]["source"]),
                         ("Ο φύλακας", "Ελένη Μάρκου", "docx", "upload"), "the original as it is, with what it says")
        _, _, _, data = raw_req("GET", f"/api/library/books/{js['book']['id']}/file", self.cookie["anna"])
        self.assertEqual(data, original.read_bytes())
        st, _, js, _ = raw_req("POST", "/api/library/books/from-job", self.cookie["anna"],
                               json_body={"job_id": job_id, "kind": "translation", "format": "txt"})
        self.assertEqual((st, js["book"]["source"] if st == 200 else js), (200, "translation"))
        self.assertEqual(raw_req("POST", "/api/library/books/from-job", self.cookie["anna"],
                                 json_body={"job_id": job_id, "kind": "other"})[0], 400)
        self.assertEqual(raw_req("POST", "/api/library/books/from-job", self.cookie["ben"],
                                 json_body={"job_id": job_id, "kind": "original"})[0], 404)
        original.unlink()
        st, _, info, _ = raw_req("GET", f"/api/library/jobs/{job_id}", self.cookie["anna"])
        self.assertFalse(info["original"], "its file gone: nothing to put in")
        self.assertEqual(raw_req("POST", "/api/library/books/from-job", self.cookie["anna"],
                                 json_body={"job_id": job_id, "kind": "original"})[0], 404)
        self.assertEqual(raw_req("GET", "/api/library/jobs/not-a-job", self.cookie["anna"])[0], 404)

    def test_the_e_reader_catalogue(self):
        job_id = self.translated_job("anna")
        _, _, js, _ = self.upload("anna", "uploaded.epub", epub_bytes(title="Ανεβασμένο"))
        uploaded = js["book"]
        _, _, js, _ = raw_req("POST", "/api/library/books/from-job", self.cookie["anna"],
                              json_body={"job_id": job_id, "format": "txt"})
        added = js["book"]
        token_path = raw_req("POST", "/api/connections/opds", self.cookie["anna"])[2]["path"]
        st, _, _, first = raw_req("GET", token_path)
        first = first.decode("utf-8")
        self.assertEqual(st, 200)
        self.assertIn("Βιβλιοθήκη · Library", first, "the Library's folder")
        self.assertIn(f"library/{uploaded['id']}/uploaded.epub", first, "an uploaded book on the first page")
        self.assertNotIn(f"library/{added['id']}/", first, "a translation is there as a translation already")
        self.assertIn(f"urn:uuid:{job_id}", first, "the translations as before")
        self.assertLess(first.index(f"urn:uuid:{job_id}"), first.index(f"urn:bookapp:library:{uploaded['id']}"),
                        "after the translations")
        st, h, _, folder = raw_req("GET", f"{token_path}library/")
        folder = folder.decode("utf-8")
        self.assertEqual(st, 200)
        self.assertIn("kind=acquisition", h["content-type"])
        self.assertIn(f"library/{added['id']}/", folder)
        self.assertIn(f"library/{uploaded['id']}/", folder)
        self.assertIn("<dc:language>el</dc:language>", folder)
        st, h, _, data = raw_req("GET", f"{token_path}library/{uploaded['id']}/uploaded.epub")
        self.assertEqual((st, h["content-type"], data[:2]), (200, "application/epub+zip", b"PK"))
        st, h, _, data = raw_req("HEAD", f"{token_path}library/{uploaded['id']}/uploaded.epub")
        self.assertEqual((st, data), (200, b""))
        self.assertEqual(int(h["content-length"]), uploaded["size"])
        ben_path = raw_req("POST", "/api/connections/opds", self.cookie["ben"])[2]["path"]
        self.assertEqual(raw_req("GET", f"{ben_path}library/{uploaded['id']}/uploaded.epub")[0], 404)
        self.assertNotIn("Βιβλιοθήκη · Library", raw_req("GET", ben_path)[3].decode("utf-8"), "no folder when empty")
        self.assertEqual(raw_req("GET", "/opds/not-a-token/library/")[0], 404)
        self.assertEqual(raw_req("GET", f"{token_path}library/zzzzzz/x.epub")[0], 404)

    def test_backup_and_restore(self):
        self.translated_job("anna")
        data = epub_bytes(title="Στο αντίγραφο")
        _, _, js, _ = self.upload("anna", "kept.epub", data)
        book = js["book"]
        st, _, js, _ = raw_req("POST", "/api/backup", self.cookie["anna"], json_body={"include_audio": False})
        self.assertEqual((st, js.get("library")), (200, 1), js)
        task = self.wait(js["task_id"])
        self.assertEqual((task["state"], task["result"]["library"]), ("done", 1), task)
        _, _, _, zipped = raw_req("GET", f"/api/backup/{js['task_id']}/download", self.cookie["anna"])
        with zipfile.ZipFile(io.BytesIO(zipped)) as z:
            manifest = json.loads(z.read("bookapp-backup.json"))
            self.assertEqual(manifest["version"], 2)
            self.assertEqual([b["title"] for b in manifest["library"]], ["Στο αντίγραφο"])
            self.assertNotIn("sha256", manifest["library"][0])
            self.assertEqual(z.read(f"library/{book['id']}/kept.epub"), data)
        raw_req("DELETE", f"/api/library/books/{book['id']}", self.cookie["anna"])
        st, _, js, _ = raw_req("POST", "/api/backup/restore", self.cookie["anna"], body=zipped,
                               content_type="application/zip")
        task = self.wait(js["task_id"])
        self.assertEqual((task["state"], task["result"]["library"], task["result"]["library_left"]), ("done", 1, []),
                         task)
        back = self.listing("anna")["books"]
        self.assertEqual([(b["title"], b["source"]) for b in back], [("Στο αντίγραφο", "upload")])
        st, _, js, _ = raw_req("POST", "/api/backup/restore", self.cookie["anna"], body=zipped,
                               content_type="application/zip")
        task = self.wait(js["task_id"])
        self.assertEqual((task["result"]["library"], task["result"]["library_left"]), (0, ["Στο αντίγραφο"]),
                         "the same file twice is left out")
        st, _, js, _ = raw_req("POST", "/api/backup", self.cookie["ben"], json_body={"include_audio": False})
        self.assertEqual(st, 404, "nothing to back up")

    def test_the_series_of_the_library(self):
        from backend import series
        anna, ben = self.ids["anna"], self.ids["ben"]
        sid = series.create(anna, "Ο Φάρος")["id"]
        bens = series.create(ben, "Του Μπεν")["id"]
        _, _, js, _ = self.upload("anna", "two.epub", epub_bytes(title="Δεύτερο", meta=calibre("ο φάρος", "2")))
        two = js["book"]
        self.assertEqual((two["series_id"], two["series_number"]), (sid, 2), "recognized by the name it states")
        _, _, js, _ = self.upload("anna", "new.epub", epub_bytes(title="Νέο", meta=calibre("Discworld", "7")))
        new = js["book"]
        self.assertEqual(new["series_hint"]["name"], "Discworld")
        listing = self.listing("anna")
        rows = {b["title"]: b for b in listing["books"]}
        self.assertEqual((rows["Δεύτερο"]["series_name"], rows["Νέο"]["series_name"]), ("Ο Φάρος", None))
        self.assertEqual(listing["series"], {anna: [{"id": sid, "name": "Ο Φάρος"}]}, "the series a book may go in")
        # the suggestion taken: the series made by name, for the book's owner
        st, _, js, _ = raw_req("PUT", f"/api/library/books/{new['id']}", self.cookie["anna"],
                               json_body={"series_name": "Discworld", "series_number": 7})
        self.assertEqual(st, 200, js)
        made = next(x for x in series.list_series(anna) if x["name"] == "Discworld")
        self.assertEqual((js["book"]["series_id"], js["book"]["series_number"], js["book"]["series_hint"]),
                         (made["id"], 7, None))
        # the number alone keeps the series; the title alone keeps both
        st, _, js, _ = raw_req("PUT", f"/api/library/books/{two['id']}", self.cookie["anna"], json_body={"series_number": 3})
        self.assertEqual((js["book"]["series_id"], js["book"]["series_number"]), (sid, 3))
        st, _, js, _ = raw_req("PUT", f"/api/library/books/{two['id']}", self.cookie["anna"], json_body={"title": "Τρίτο"})
        self.assertEqual((js["book"]["title"], js["book"]["series_id"], js["book"]["series_number"]), ("Τρίτο", sid, 3))
        # never another user's series; out of a series
        st, _, js, _ = raw_req("PUT", f"/api/library/books/{two['id']}", self.cookie["anna"], json_body={"series_id": bens})
        self.assertEqual(st, 404, js)
        st, _, js, _ = raw_req("PUT", f"/api/library/books/{two['id']}", self.cookie["anna"], json_body={"series_id": None})
        self.assertEqual((st, js["book"]["series_id"], js["book"]["series_number"]), (200, None, None))
        self.assertEqual(raw_req("PUT", f"/api/library/books/{two['id']}", self.cookie["anna"],
                                 json_body={"series_name": "  "})[0], 200, "no name: nothing made")
        self.assertEqual(len(series.list_series(anna)), 2)
        # a suggestion dismissed
        _, _, js, _ = self.upload("anna", "hint.epub", epub_bytes(title="Πρόταση", meta=calibre("Άλλη")))
        st, _, js, _ = raw_req("PUT", f"/api/library/books/{js['book']['id']}", self.cookie["anna"],
                               json_body={"dismiss_hint": True})
        self.assertEqual((st, js["book"]["series_hint"]), (200, None))
        # an administrator's edit: the series is the book owner's, never theirs
        st, _, js, _ = raw_req("PUT", f"/api/library/books/{two['id']}", self.cookie["boss"],
                               json_body={"series_name": "Από τον διαχειριστή", "series_number": 1})
        self.assertEqual(st, 200, js)
        self.assertIn("Από τον διαχειριστή", [x["name"] for x in series.list_series(anna)])
        self.assertEqual(series.list_series(self.ids["boss"]), [])
        every = self.listing("boss")
        self.assertIn(anna, every["series"], "an administrator gets each owner's series")
        st, _, js, _ = raw_req("PUT", f"/api/library/books/{two['id']}", self.cookie["boss"], json_body={"series_id": bens})
        self.assertEqual(st, 404, "not another user's series for anna's book")
        # a series deleted: its books in none
        series.delete(anna, made["id"])
        row = next(b for b in self.listing("anna")["books"] if b["id"] == new["id"])
        self.assertEqual((row["series_id"], row["series_name"]), (None, None))

    def test_a_jobs_series_and_the_catalogue(self):
        from backend import series
        from backend.job_manager import update_job
        anna = self.ids["anna"]
        sid = series.create(anna, "Ο Φάρος")["id"]
        job_id = self.translated_job("anna")
        original = self.dir / "The Keeper.docx"
        original.write_bytes(docx_bytes("Ο φύλακας", "Ελένη Μάρκου"))
        update_job(job_id, file_path=str(original))
        other = self.translated_job("anna")
        series.place(anna, other, sid)
        series.place(anna, job_id, sid)  # the second book
        for body in ({"job_id": job_id, "kind": "original"}, {"job_id": job_id, "kind": "translation", "format": "txt"}):
            st, _, js, _ = raw_req("POST", "/api/library/books/from-job", self.cookie["anna"], json_body=body)
            self.assertEqual((st, js["book"]["series_id"], js["book"]["series_number"]), (200, sid, 2), body)
        _, _, js, _ = self.upload("anna", "first.epub", epub_bytes(title="Το πρώτο", meta=calibre("Ο Φάρος", "1")))
        self.upload("anna", "loose.epub", epub_bytes(title="Χωρίς σειρά"))
        token_path = raw_req("POST", "/api/connections/opds", self.cookie["anna"])[2]["path"]
        st, _, _, folder = raw_req("GET", f"{token_path}library/")
        folder = folder.decode("utf-8")
        self.assertEqual(st, 200)
        self.assertIn(f'href="{token_path}library/series/{sid}/"', folder, "a folder for the series")
        self.assertLess(folder.index(f"library/series/{sid}/"), folder.index("urn:bookapp:library:"), "above the books")
        self.assertIn("Χωρίς σειρά", folder, "every book still listed")
        st, h, _, shelf = raw_req("GET", f"{token_path}library/series/{sid}/")
        shelf = shelf.decode("utf-8")
        self.assertEqual(st, 200)
        self.assertIn("kind=acquisition", h["content-type"])
        titles = re.findall(r"<entry><title>([^<]+)</title>", shelf)
        self.assertEqual(titles, ["1. Το πρώτο", "2. The Keeper (Ελληνικά)", "2. Ο φύλακας"],
                         "by number, one number's books by title")
        self.assertNotIn("Χωρίς σειρά", shelf)
        self.assertEqual(raw_req("GET", f"{token_path}library/series/{sid}")[0], 200, "without the slash too")
        self.assertEqual(raw_req("HEAD", f"{token_path}library/series/{sid}/")[0], 200)
        self.assertEqual(raw_req("GET", f"{token_path}library/series/zzzz/")[0], 404)
        self.assertEqual(raw_req("GET", f"{token_path}library/series/0123456789ab/")[0], 404, "no such series")
        ben_path = raw_req("POST", "/api/connections/opds", self.cookie["ben"])[2]["path"]
        self.assertEqual(raw_req("GET", f"{ben_path}library/series/{sid}/")[0], 404, "never another user's")
        st, _, _, data = raw_req("GET", f"{token_path}library/{js['book']['id']}/first.epub")
        self.assertEqual((st, data[:2]), (200, b"PK"), "a book's link as before")

    def test_a_backup_keeps_the_series_by_name(self):
        from backend import series
        anna = self.ids["anna"]
        sid = series.create(anna, "Ο Φάρος")["id"]
        self.translated_job("anna")
        _, _, js, _ = self.upload("anna", "kept.epub", epub_bytes(title="Στη σειρά", meta=calibre("Ο Φάρος", "2.5")))
        book = js["book"]
        self.assertEqual(book["series_id"], sid)
        st, _, js, _ = raw_req("POST", "/api/backup", self.cookie["anna"], json_body={"include_audio": False})
        task = self.wait(js["task_id"])
        self.assertEqual(task["state"], "done", task)
        _, _, _, zipped = raw_req("GET", f"/api/backup/{js['task_id']}/download", self.cookie["anna"])
        with zipfile.ZipFile(io.BytesIO(zipped)) as z:
            kept = json.loads(z.read("bookapp-backup.json"))["library"][0]
        self.assertEqual((kept["series_name"], kept["series_number"]), ("Ο Φάρος", 2.5))
        self.assertNotIn("series_id", kept, "ids are this server's own")
        raw_req("DELETE", f"/api/library/books/{book['id']}", self.cookie["anna"])
        series.delete(anna, sid)
        st, _, js, _ = raw_req("POST", "/api/backup/restore", self.cookie["anna"], body=zipped,
                               content_type="application/zip")
        task = self.wait(js["task_id"])
        self.assertEqual((task["state"], task["result"]["library"]), ("done", 1), task)
        back = self.listing("anna")["books"][0]
        self.assertEqual((back["series_name"], back["series_number"]), ("Ο Φάρος", 2.5), "the series made again by name")

    def wait(self, task_id):
        for _ in range(300):
            st, _, js, _ = raw_req("GET", f"/api/backup/{task_id}", self.cookie["anna"])
            if js and js.get("state") in ("done", "error"):
                return js
            time.sleep(0.1)
        raise AssertionError("backup task timed out")


class BackupVersionTests(_Store):
    def test_a_backup_without_the_library_stays_version_1(self):
        from backend import backup
        task = {"id": uuid.uuid4().hex}
        result = backup.build_backup(task, "nobody-" + uuid.uuid4().hex[:6], [], False)
        with zipfile.ZipFile(task["file"]) as z:
            manifest = json.loads(z.read("bookapp-backup.json"))
        Path(task["file"]).unlink(missing_ok=True)
        self.assertEqual((manifest["version"], "library" in manifest, result["library"]), (1, False, 0))

    def test_a_backup_entry_outside_the_library_is_still_refused(self):
        from backend import backup
        self.assertEqual(backup._library_member("library/0123456789ab/book.epub"), ("0123456789ab", "book.epub"))
        for bad in ("library/0123456789ab/../x", "library/xyz/book.epub", "library/0123456789ab/a/b.epub",
                    "library/0123456789ab/CON.epub", "other/0123456789ab/b.epub"):
            self.assertIsNone(backup._library_member(bad), bad)


# ---------------------------------------------------------------------------
# 5. The page
# ---------------------------------------------------------------------------

PAGE_HARNESS = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
function makeEl(id) {
  const cls = new Set();
  return { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, hidden: false, title: '',
    dataset: {}, style: { display: '' }, attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, getAttribute(k) { return this.attrs[k]; },
    removeAttribute() {}, appendChild() {}, click() {}, remove() {}, children: [], scrollIntoView() {}, focus() {},
    getBoundingClientRect: () => ({ top: 10 }), append() {}, replaceChildren() {},
    classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c), toggle() {} },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
}
const els = new Map();
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
const calls = [];
const responses = {};
const toasts = [];
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, Notification: undefined, URLSearchParams, Audio: class { play() { return Promise.resolve(); } },
  navigator: {}, localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  FormData: class { constructor() { this.parts = []; } append(k, v, n) { this.parts.push([k, v.name || v, n]); } },
  File: class { constructor(parts, name, opts) { this.parts = parts; this.name = name; this.type = (opts || {}).type; } },
  fetch: async (url, opts) => { calls.push({ url, opts: opts || {} });
    const r = Object.entries(responses).sort((a, b) => b[0].length - a[0].length).find(([k]) => url.includes(k));
    const v = r ? r[1] : {};
    const status = v && v.__status ? v.__status : 200;
    return { ok: status < 400, status, json: async () => v, blob: async () => ({ type: 'application/epub+zip', size: 9 }) }; },
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {},
    confirm: () => true, prompt: (q, d) => d },
  document: { documentElement: makeEl('html'), getElementById: getEl, querySelector: () => null, hidden: false,
    querySelectorAll: () => [], addEventListener() {}, createElement: makeEl, createTextNode: (data) => ({ data }),
    body: { appendChild() {} }, activeElement: null } });
for (const f of ['app.js', 'insights.js', 'library.js', 'library_books.js']) vm.runInContext(fs.readFileSync('frontend/' + f, 'utf8'), ctx);
ctx.toast = (m) => toasts.push(m);
const sent = [];
ctx.processFile = async (file, prefix) => { sent.push([file, prefix]); };
const tabs = [];
const realSwitch = ctx.switchTab;
ctx.switchTab = (t) => tabs.push(t);
ctx.saveFile = (url, name) => { sent.push(['save', url, name]); };
const book = (i, extra = {}) => ({ id: `b${String(i).padStart(11, '0')}`, owner: 'u1', title: `Βιβλίο ${i}`, author: i === 1 ? 'Μάρκου' : '',
  language: 'el', format: 'epub', file_name: `book${i}.epub`, size: 1536 * 1024, source: 'upload', job_id: null,
  added_at: 1767225600 - i, translatable: true, narratable: true, media_type: 'application/epub+zip', owner_name: 'anna', mine: true, ...extra });
const summary = (books, extra = {}) => ({ books, used_bytes: 3 * 1024 * 1024, quota_bytes: 1024 * 1024 * 1024, admin: false,
  accounts: true, quota_mb: null, formats: ['epub'], max_file_bytes: 262144000, ...extra });
const ids = () => [...getEl('lib-list').innerHTML.matchAll(/class="lib-book" data-id="([^"]+)"/g)].map((m) => m[1]);
const last = (part) => calls.filter((c) => c.url.includes(part)).pop();

(async () => {
  // the tab refreshes the list when shown
  responses['/library/books?scope'] = summary([book(1), book(2, { format: 'mobi', translatable: false, narratable: false, file_name: 'b.mobi' }),
    book(3, { format: 'cbz', narratable: false, source: 'translation' })]);
  realSwitch('library');
  await new Promise((r) => setImmediate(r));
  assert.ok(last('/library/books?scope=all'), 'switchTab(library) loads the Library');
  const html = getEl('lib-list').innerHTML;
  assert.deepStrictEqual(ids(), [book(1).id, book(2).id, book(3).id]);
  assert.ok(html.includes('<div class="lib-book-title" translate="no">Βιβλίο 1</div><div class="lib-book-author" translate="no">Μάρκου</div>'));
  const row = (i) => html.split('class="lib-book" data-id=')[i];
  assert.ok(!row(1).includes('disabled'), 'an EPUB: every button');
  assert.ok(row(2).includes('disabled title="Μεταφράζονται PDF, DOCX, EPUB, CBZ και CBR"><span class="lib-wide">🌐 Αποστολή για μετάφραση</span><span class="lib-narrow">🌐 Μετάφραση</span>'), 'a MOBI is not translated');
  assert.ok(row(2).includes('disabled title="Audiobook γίνεται από PDF, DOCX και EPUB"><span class="lib-wide">🎧 Δημιουργία audiobook</span><span class="lib-narrow">🎧 Audiobook</span>'),
    'a long label, and a short one for a phone');
  assert.ok(row(3).includes("onclick=\"sendLibraryBook(this.dataset.id, 'tr')\""), 'a comic is translated...');
  assert.ok(row(3).includes('disabled title="Audiobook γίνεται'), '...not narrated');
  assert.ok(row(3).includes('<span>από μετάφραση</span>'));
  assert.ok(!html.includes('👤'), 'a user sees no owners');
  assert.strictEqual(getEl('lib-usage-text').textContent, 'Χρησιμοποιείτε 3 MB από 1 GB');
  assert.strictEqual(getEl('lib-usage-track').hidden, false);
  assert.strictEqual(getEl('lib-admin').hidden, true, 'the limit is the administrators');
  assert.strictEqual(getEl('lib-count').textContent, '3 βιβλία');
  assert.strictEqual(getEl('lib-pager').hidden, true);

  // an administrator: owners, the limit, no bar
  vm.runInContext("libBooksState.data = null", ctx);
  responses['/library/books?scope'] = summary([book(1, { mine: false, owner: 'u2' }), book(2, { mine: false, owner: 'gone', owner_name: '' }), book(3)],
    { admin: true, quota_bytes: null, quota_mb: 512 });
  await ctx.refreshLibraryBooks();
  const admin = getEl('lib-list').innerHTML;
  assert.ok(admin.includes('👤 <span translate="no">anna</span>'));
  assert.ok(admin.includes('👤 <span>(διαγραμμένος χρήστης)</span>'));
  assert.strictEqual((admin.match(/👤/g) || []).length, 2, 'not on their own book');
  assert.strictEqual(getEl('lib-admin').hidden, false);
  assert.strictEqual(getEl('lib-quota-mb').value, '512');
  assert.strictEqual(getEl('lib-usage-text').textContent, 'Χρησιμοποιείτε 3 MB · χωρίς όριο');
  assert.strictEqual(getEl('lib-usage-track').hidden, true);
  ctx.libraryScopeChanged('mine');
  assert.ok(last('/library/books?scope=mine'));
  // without accounts: everything, no limit to set
  responses['/library/books?scope'] = summary([book(1)], { admin: true, accounts: false, quota_bytes: null, quota_mb: 1024 });
  await ctx.refreshLibraryBooks();
  assert.strictEqual(getEl('lib-admin').hidden, true);

  // pages of 10, search
  responses['/library/books?scope'] = summary(Array.from({ length: 23 }, (_, i) => book(i + 1)));
  await ctx.refreshLibraryBooks();
  assert.strictEqual(ids().length, 10);
  assert.ok(getEl('lib-pager').innerHTML.includes('Σελίδα 1 από 3 · 23 βιβλία'));
  ctx.goLibraryPage(1); ctx.goLibraryPage(1);
  assert.strictEqual(ids().length, 3);
  ctx.libraryFilterChanged('βιβλίο 2');
  assert.deepStrictEqual(ids().map((x) => Number(x.slice(1))), [2, 12, 20, 21, 22, 23], 'search over all the pages, parts of words too');
  ctx.libraryFilterChanged('μάρκου');
  assert.deepStrictEqual(ids().map((x) => Number(x.slice(1))), [1], 'the author too');
  ctx.libraryFilterChanged('δεν υπάρχει');
  assert.ok(getEl('lib-list').innerHTML.includes('Κανένα βιβλίο δεν ταιριάζει στην αναζήτηση.'));
  ctx.libraryFilterChanged('');
  responses['/library/books?scope'] = summary([]);
  await ctx.refreshLibraryBooks();
  assert.ok(getEl('lib-list').innerHTML.includes('Η Βιβλιοθήκη είναι άδεια.'));

  // uploads: one request per book, what is not kept said and not sent
  responses['/library/books?scope'] = summary([book(1)]);
  responses['/api/library/books'] = { book: book(1) };
  const before = calls.filter((c) => c.opts.method === 'POST').length;
  await ctx.uploadLibraryFiles([{ name: 'a.epub', size: 100 }, { name: 'virus.exe', size: 10 }, { name: 'huge.pdf', size: 300 * 1024 * 1024 },
    { name: 'b.MOBI', size: 100 }]);
  const posts = calls.filter((c) => c.opts.method === 'POST').slice(before);
  assert.deepStrictEqual(posts.map((c) => c.opts.body.parts[0][1]), ['a.epub', 'b.MOBI']);
  assert.ok(posts.every((c) => c.url.endsWith('/api/library/books')));
  assert.ok(toasts.includes('✅ 2 βιβλία μπήκαν στη Βιβλιοθήκη.'), toasts.join(' | '));
  const status = getEl('lib-upload-status').textContent;
  assert.ok(status.includes('Η μορφή «exe» του «virus.exe» δεν μπαίνει στη Βιβλιοθήκη.') && status.includes('Το «huge.pdf» είναι μεγαλύτερο από 250 MB.'), status);
  responses['/api/library/books'] = { __status: 409, detail: 'Το «a.epub» υπάρχει ήδη στη Βιβλιοθήκη ως «Βιβλίο 1».' };
  await ctx.uploadLibraryFiles([{ name: 'a.epub', size: 100 }]);
  assert.ok(toasts.includes('❌ Το «a.epub» υπάρχει ήδη στη Βιβλιοθήκη ως «Βιβλίο 1».'), 'the reason the server gives is said');
  responses['/api/library/books'] = { book: book(1) };

  // 🌐 / 🎧: a copy into the tab's own upload
  responses['/library/books?scope'] = summary([book(1), book(2, { format: 'mobi', translatable: false, narratable: false })]);
  await ctx.refreshLibraryBooks();
  await ctx.sendLibraryBook(book(1).id, 'tr');
  assert.deepStrictEqual(tabs.slice(-1), ['translate']);
  const [file, prefix] = sent.filter((s) => s[0] !== 'save').pop();
  assert.deepStrictEqual([file.name, file.type, prefix], ['book1.epub', 'application/epub+zip', 'tr']);
  assert.ok(last('/file').url.endsWith(`/library/books/${book(1).id}/file`));
  await ctx.sendLibraryBook(book(1).id, 'ab');
  assert.deepStrictEqual(tabs.slice(-1), ['audiobook']);
  assert.strictEqual(sent.filter((s) => s[0] !== 'save').pop()[1], 'ab');
  const n = sent.length;
  await ctx.sendLibraryBook(book(2).id, 'tr');
  assert.strictEqual(sent.length, n, 'a MOBI is never sent');
  ctx.downloadLibraryBook(book(1).id);
  assert.deepStrictEqual(sent.pop(), ['save', `http://127.0.0.1:8000/api/library/books/${book(1).id}/file`, 'book1.epub']);

  // 📚 the series: the tag, the suggestions, the series list (its books by number)
  const shelves = { u1: [{ id: 'aaaaaaaaaaaa', name: 'Ο Φάρος' }, { id: 'bbbbbbbbbbbb', name: 'Discworld' }] };
  const inSeries = (n) => ({ series_id: 'aaaaaaaaaaaa', series_name: 'Ο Φάρος', series_number: n });
  responses['/library/books?scope'] = summary([book(1, inSeries(3)),
    book(2, { series_hint: { series_id: null, name: 'Disc <world>', number: 7, why: 'metadata' } }),
    book(3, inSeries(1)), book(4, { series_hint: { series_id: 'aaaaaaaaaaaa', name: 'Ο Φάρος', number: 2, why: 'name' } }),
    book(5, inSeries(2.5))], { series: shelves });
  await ctx.refreshLibraryBooks();
  const sh = getEl('lib-list').innerHTML;
  const srow = (i) => sh.split('class="lib-book" data-id=')[i];
  assert.ok(srow(1).includes('<div class="lib-book-series">📚 <span translate="no">Ο Φάρος</span> #3</div>'), srow(1));
  assert.ok(srow(5).includes('<span translate="no">Ο Φάρος</span> #2,5</div>'), 'a decimal comma');
  assert.ok(srow(2).includes('💡 <span>Προτεινόμενη σειρά:</span> «<span translate="no">Disc &lt;world&gt;</span>» #7 <span>(νέα σειρά)</span>'), srow(2));
  assert.ok(srow(2).includes('onclick="acceptLibraryHint(this.dataset.id)"') && srow(2).includes('onclick="dismissLibraryHint(this.dataset.id)"'));
  assert.ok(srow(4).includes('«<span translate="no">Ο Φάρος</span>» #2</span> <button') && !srow(4).includes('(νέα σειρά)'), srow(4));
  assert.ok(srow(2).includes('<div class="lib-book-hint"><span class="lib-hint-text">💡 '), 'the text in one span, apart from the buttons');
  assert.ok(!srow(3).includes('lib-book-hint') && !srow(2).includes('lib-book-series'));
  const sf = getEl('lib-series-filter');
  assert.strictEqual(sf.hidden, false);
  assert.strictEqual(sf.innerHTML, '<option value="">Όλα τα βιβλία</option><option value="-">Χωρίς σειρά</option>'
    + '<option value="aaaaaaaaaaaa" translate="no">📚 Ο Φάρος</option>', 'each series its books are in, once');
  ctx.librarySeriesFilterChanged('aaaaaaaaaaaa');
  assert.deepStrictEqual(ids(), [book(3).id, book(5).id, book(1).id], 'a series: its books by number');
  ctx.libraryFilterChanged('βιβλίο 5');
  assert.deepStrictEqual(ids(), [book(5).id], 'with the search too');
  ctx.libraryFilterChanged('');
  ctx.librarySeriesFilterChanged('-');
  assert.deepStrictEqual(ids(), [book(2).id, book(4).id], 'the books in no series');
  ctx.librarySeriesFilterChanged('');
  assert.strictEqual(ids().length, 5);
  await ctx.acceptLibraryHint(book(2).id);
  assert.deepStrictEqual(JSON.parse(last(`/library/books/${book(2).id}`).opts.body), { series_name: 'Disc <world>', series_number: 7 },
    'a new series: made by its name');
  await ctx.acceptLibraryHint(book(4).id);
  assert.deepStrictEqual(JSON.parse(last(`/library/books/${book(4).id}`).opts.body), { series_id: 'aaaaaaaaaaaa', series_number: 2 });
  await ctx.dismissLibraryHint(book(2).id);
  assert.deepStrictEqual(JSON.parse(last(`/library/books/${book(2).id}`).opts.body), { dismiss_hint: true });
  // a series gone from the list: every book again
  vm.runInContext("libBooksState.seriesFilter = 'cccccccccccc'", ctx);
  responses['/library/books?scope'] = summary([book(1), book(2)]);
  await ctx.refreshLibraryBooks();
  assert.strictEqual(ids().length, 2);
  assert.strictEqual(getEl('lib-series-filter').hidden, true, 'no series: no list');
  // an administrator: two users' series of one name, each with its owner
  responses['/library/books?scope'] = summary([book(1, { ...inSeries(1), mine: false, owner: 'u2', owner_name: 'anna' }),
    book(2, { series_id: 'dddddddddddd', series_name: 'Ο Φάρος', series_number: 1, mine: false, owner: 'u3', owner_name: 'ben' })],
  { admin: true, quota_bytes: null, quota_mb: 512 });
  await ctx.refreshLibraryBooks();
  assert.ok(getEl('lib-series-filter').innerHTML.includes('📚 Ο Φάρος · anna</option>') && getEl('lib-series-filter').innerHTML.includes('📚 Ο Φάρος · ben</option>'));

  // ✏️ the details: title, author, series (the book owner's, or a new one) and its number
  responses['/library/books?scope'] = summary([book(1, inSeries(2)), book(2), book(3, inSeries(1.5))], { series: shelves });
  await ctx.refreshLibraryBooks();
  ctx.editLibraryBook(book(3).id);
  assert.strictEqual(getEl('lib-edit-number').value, '1,5', 'with the Greek decimal comma');
  ctx.editLibraryBook(book(1).id);
  assert.strictEqual(getEl('lib-edit').hidden, false);
  assert.deepStrictEqual([getEl('lib-edit-name').textContent, getEl('lib-edit-title').value, getEl('lib-edit-author').value],
    ['book1.epub', 'Βιβλίο 1', 'Μάρκου']);
  assert.strictEqual(getEl('lib-edit-series').innerHTML, '<option value="">— Καμία σειρά —</option>'
    + '<option value="aaaaaaaaaaaa" translate="no">Ο Φάρος</option><option value="bbbbbbbbbbbb" translate="no">Discworld</option>'
    + '<option value="__new">➕ Νέα σειρά…</option>');
  assert.deepStrictEqual([getEl('lib-edit-series').value, getEl('lib-edit-number').value, getEl('lib-edit-number').disabled,
    getEl('lib-edit-series-new').hidden], ['aaaaaaaaaaaa', '2', false, true]);
  getEl('lib-edit-title').value = ' Νέος '; getEl('lib-edit-author').value = 'Συγγραφέας Χ'; getEl('lib-edit-number').value = '2,5';
  await ctx.saveLibraryEdit();
  assert.deepStrictEqual(JSON.parse(last(`/library/books/${book(1).id}`).opts.body),
    { title: 'Νέος', author: 'Συγγραφέας Χ', series_id: 'aaaaaaaaaaaa', series_number: 2.5 });
  assert.strictEqual(last(`/library/books/${book(1).id}`).opts.method, 'PUT');
  assert.strictEqual(getEl('lib-edit').hidden, true, 'saved: the form closes');
  ctx.editLibraryBook(book(2).id);
  assert.deepStrictEqual([getEl('lib-edit-series').value, getEl('lib-edit-number').value, getEl('lib-edit-number').disabled],
    ['', '', true], 'no series: no number');
  getEl('lib-edit-series').value = '__new'; ctx.libraryEditSeriesChanged();
  assert.strictEqual(getEl('lib-edit-series-new').hidden, false);
  let k0 = calls.length;
  await ctx.saveLibraryEdit();
  assert.strictEqual(calls.length, k0, 'a new series without a name: nothing sent');
  assert.strictEqual(toasts[toasts.length - 1], 'Γράψτε το όνομα της νέας σειράς.');
  getEl('lib-edit-series-new').value = ' Νέα Χ ';
  await ctx.saveLibraryEdit();
  assert.deepStrictEqual(JSON.parse(last(`/library/books/${book(2).id}`).opts.body),
    { title: 'Βιβλίο 2', author: '', series_name: 'Νέα Χ', series_number: null });
  ctx.editLibraryBook(book(1).id);
  assert.strictEqual(getEl('lib-edit-number').value, '2', 'its number');
  k0 = calls.length;
  for (const bad of ['-3', 'τρία', '10000', '2,5,1']) {
    getEl('lib-edit-number').value = bad;
    await ctx.saveLibraryEdit();
    assert.strictEqual(calls.length, k0, 'a wrong number, nothing sent: ' + bad);
    assert.strictEqual(toasts[toasts.length - 1], 'Γράψτε τον αριθμό του βιβλίου στη σειρά (από 0 έως 9999, π.χ. 3 ή 2,5).');
  }
  getEl('lib-edit-number').value = '2'; getEl('lib-edit-title').value = '  ';
  await ctx.saveLibraryEdit();
  assert.strictEqual(calls.length, k0, 'no title: nothing sent');
  assert.strictEqual(toasts[toasts.length - 1], 'Γράψτε έναν τίτλο.');
  getEl('lib-edit-title').value = 'Βιβλίο 1'; getEl('lib-edit-series').value = ''; ctx.libraryEditSeriesChanged();
  await ctx.saveLibraryEdit();
  assert.deepStrictEqual(JSON.parse(last(`/library/books/${book(1).id}`).opts.body),
    { title: 'Βιβλίο 1', author: 'Μάρκου', series_id: null, series_number: null }, 'out of the series');
  ctx.editLibraryBook(book(1).id);
  ctx.closeLibraryEdit();
  assert.strictEqual(getEl('lib-edit').hidden, true);
  k0 = calls.length;
  await ctx.saveLibraryEdit();
  assert.strictEqual(calls.length, k0, 'closed: nothing to save');

  // 🌐 / 🎧 carry the book's series to the new job (theirs only; switched off: never)
  const store = {};
  ctx.localStorage = { getItem: (k) => (k in store ? store[k] : null), setItem: (k, v) => { store[k] = String(v); }, removeItem: (k) => { delete store[k]; } };
  ctx.processFile = async (file, p) => { sent.push([file, p]); ctx.__file = file; vm.runInContext(`state.${p}.file = __file; state.${p}.jobId = 'job-new';`, ctx); };
  let refreshed = 0;
  ctx.refreshBookSeries = async () => { refreshed++; };
  responses['/jobs/job-new/series'] = { id: 'aaaaaaaaaaaa' };
  responses['/library/books?scope'] = summary([book(1, inSeries(2.5)), book(2, inSeries(0)), book(3, { ...inSeries(4), mine: false }), book(4)],
    { series: shelves });
  await ctx.refreshLibraryBooks();
  assert.strictEqual(getEl('lib-carry-series').checked, true, 'on unless switched off');
  const puts = () => calls.filter((c) => c.url.includes('/jobs/job-new/series'));
  await ctx.sendLibraryBook(book(1).id, 'tr');
  assert.deepStrictEqual([puts().length, puts()[0].opts.method, JSON.parse(puts()[0].opts.body)],
    [1, 'PUT', { series_id: 'aaaaaaaaaaaa', position: 3 }]);
  assert.ok(toasts.includes('📚 Και στη σειρά «Ο Φάρος».'));
  assert.strictEqual(refreshed, 1, 'the Translation tab shows it');
  await ctx.sendLibraryBook(book(2).id, 'ab');
  assert.deepStrictEqual(JSON.parse(puts()[1].opts.body), { series_id: 'aaaaaaaaaaaa', position: null }, 'no number: at the end');
  assert.strictEqual(refreshed, 1);
  await ctx.sendLibraryBook(book(3).id, 'tr');
  await ctx.sendLibraryBook(book(4).id, 'tr');
  assert.strictEqual(puts().length, 2, "another user's book, a book in no series: never");
  ctx.setLibraryCarrySeries(false);
  assert.strictEqual(store.bookapp_library_carry_series, '0');
  await ctx.sendLibraryBook(book(1).id, 'tr');
  assert.strictEqual(puts().length, 2, 'switched off');
  await ctx.refreshLibraryBooks();
  assert.strictEqual(getEl('lib-carry-series').checked, false);
  ctx.setLibraryCarrySeries(true);
  assert.ok(!('bookapp_library_carry_series' in store));
  ctx.processFile = async (file, p) => { sent.push([file, p]); };  // the upload refused: no job of this file
  vm.runInContext("state.tr.file = null;", ctx);
  await ctx.sendLibraryBook(book(1).id, 'tr');
  assert.strictEqual(puts().length, 2, 'no new job: nothing placed');
  ctx.processFile = async (file, p) => { sent.push([file, p]); ctx.__file = file; vm.runInContext(`state.${p}.file = __file; state.${p}.jobId = 'job-new';`, ctx); };
  responses['/jobs/job-new/series'] = { __status: 409, detail: 'Η σειρά έχει ήδη πάρα πολλά βιβλία.' };
  await ctx.sendLibraryBook(book(1).id, 'tr');
  assert.strictEqual(toasts[toasts.length - 1], '❌ Η σειρά έχει ήδη πάρα πολλά βιβλία.', 'the reason said');
  ctx.processFile = async (file, p) => { sent.push([file, p]); };
  vm.runInContext("state.tr.file = null; state.tr.jobId = null; state.ab.file = null; state.ab.jobId = null;", ctx);
  responses['/library/books?scope'] = summary([book(1), book(2, { format: 'mobi', translatable: false, narratable: false })]);
  await ctx.refreshLibraryBooks();

  // the page size: 10, or 20, 50, 100 as the user picks (kept in the browser), the book at the top kept in view
  responses['/library/books?scope'] = summary(Array.from({ length: 23 }, (_, i) => book(i + 1)));
  await ctx.refreshLibraryBooks();
  ctx.goLibraryPage(1);
  assert.deepStrictEqual([ids().length, ids()[0]], [10, book(11).id], 'pages of 10');
  const sizes = getEl('lib-pager').innerHTML;
  assert.ok(sizes.includes('<select class="form-select-sm lib-page-size" onchange="libraryPageSizeChanged(this.value)" aria-label="Βιβλία ανά σελίδα">'), sizes);
  assert.deepStrictEqual([...sizes.matchAll(/<option value="(\d+)"( selected)?>(\d+) ανά σελίδα<\/option>/g)].map((m) => [m[1], Boolean(m[2])]),
    [['10', true], ['20', false], ['50', false], ['100', false]]);
  ctx.libraryPageSizeChanged('20');
  assert.strictEqual(store.bookapp_library_page_size, '20');
  assert.deepStrictEqual([ids().length, ids()[0]], [20, book(1).id], 'book 11 still on the page shown');
  assert.ok(getEl('lib-pager').innerHTML.includes('Σελίδα 1 από 2 · 23 βιβλία'));
  ctx.libraryPageSizeChanged('50');
  assert.strictEqual(ids().length, 23);
  const one = getEl('lib-pager').innerHTML;
  assert.strictEqual(getEl('lib-pager').hidden, false, 'one page: the size can still be changed back');
  assert.ok(one.includes('<span class="history-page-info">23 βιβλία</span>') && !one.includes('goLibraryPage'), one);
  ctx.libraryPageSizeChanged('7');
  assert.strictEqual(store.bookapp_library_page_size, '50', 'only the sizes offered');
  ctx.libraryPageSizeChanged('10');
  assert.ok(!('bookapp_library_page_size' in store), 'back to the default');
  responses['/library/books?scope'] = summary(Array.from({ length: 10 }, (_, i) => book(i + 1)));
  await ctx.refreshLibraryBooks();
  assert.strictEqual(getEl('lib-pager').hidden, true, '10 books or fewer: nothing to page');
  store.bookapp_library_page_size = '100';
  responses['/library/books?scope'] = summary(Array.from({ length: 11 }, (_, i) => book(i + 1)));
  await ctx.refreshLibraryBooks();
  assert.deepStrictEqual([ids().length, getEl('lib-pager').hidden], [11, false], 'the size kept, its choice shown');
  delete store.bookapp_library_page_size;
  responses['/library/books?scope'] = summary([book(1), book(2, { format: 'mobi', translatable: false, narratable: false })]);
  await ctx.refreshLibraryBooks();

  // 📚 the series window from the Library (a user: "how do I delete a series? I see no button"): the button beside the
  // series filter; a series made in the Library shows its books there (it has no jobs: "No books yet" was wrong); a
  // series deleted or renamed there shows in the Library's cards once the window closes
  const pageHtml = fs.readFileSync('frontend/index.html', 'utf8');
  const filters = pageHtml.slice(pageHtml.indexOf('<div class="lib-filters">'),
    pageHtml.indexOf('</div>', pageHtml.indexOf('<div class="lib-filters">')));
  assert.ok(filters.includes('<button type="button" class="btn-sm btn-outline lib-series-btn" onclick="openSeriesModal()"')
    && filters.includes('>📚 Σειρές</button>'), filters);
  responses['/api/series'] = { series: [{ id: 'aaaaaaaaaaaa', name: 'Ο Φάρος', books: [] }, { id: 'bbbbbbbbbbbb', name: 'Discworld', books: [] }] };
  responses['/api/jobs'] = [];
  responses['/library/books?scope=mine'] = summary([book(1, { series_id: 'aaaaaaaaaaaa' }), book(2, { series_id: 'aaaaaaaaaaaa' }), book(3)]);
  await ctx.openSeriesModal();
  const win = getEl('series-list').innerHTML;
  const lighthouse = win.slice(win.indexOf('Ο Φάρος'), win.indexOf('Discworld'));
  assert.ok(lighthouse.includes('<p class="devices-note">🏛️ 2 βιβλία στη Βιβλιοθήκη</p>') && !lighthouse.includes('Κανένα βιβλίο ακόμη.'), lighthouse);
  assert.ok(win.slice(win.indexOf('Discworld')).includes('Κανένα βιβλίο ακόμη.'), 'a series with no book anywhere');
  assert.ok(lighthouse.includes('onclick="deleteSeries(this.dataset.seriesId)">🗑️ Διαγραφή</button>'), 'deleted from there');
  delete responses['/library/books?scope=mine'];
  const callsBeforeClose = calls.length;
  ctx.closeSeriesModal();
  await new Promise((r) => setImmediate(r));
  assert.ok(calls.slice(callsBeforeClose).some((c) => c.url.includes('/library/books?scope')), 'the Library list asked again');
  delete responses['/api/series'];
  delete responses['/api/jobs'];

  // delete, the limit, a translation
  const asked = [];
  ctx.window.confirm = (m) => { asked.push(m); return false; };
  const k = calls.length;
  await ctx.deleteLibraryBook(book(1).id);
  assert.strictEqual(calls.length, k, 'declined: nothing deleted');
  assert.strictEqual(asked[0], 'Να διαγραφεί το «Βιβλίο 1» από τη Βιβλιοθήκη; Δεν αναιρείται.');
  ctx.window.confirm = () => true;
  await ctx.deleteLibraryBook(book(1).id);
  assert.strictEqual(calls.find((c) => c.opts.method === 'DELETE' && c.url.endsWith(`/library/books/${book(1).id}`)) !== undefined, true);
  getEl('lib-quota-mb').value = '2048';
  responses['/library/quota'] = { quota_mb: 2048 };
  await ctx.saveLibraryQuota();
  assert.deepStrictEqual(JSON.parse(last('/library/quota').opts.body), { quota_mb: 2048 });
  assert.ok(toasts.includes('💾 Το όριο αποθηκεύτηκε: 2048 MB ανά χρήστη.'));
  vm.runInContext("state.tr.jobId = 'job-7'; state.tr.status = 'done';", ctx);
  getEl('tr-output-format').value = 'epub';
  getEl('tr-layout-mode').value = 'literature';
  responses['/library/books/from-job'] = { book: book(9, { title: 'The Keeper (Ελληνικά)' }) };
  await ctx.addTranslationToLibrary();
  assert.deepStrictEqual(JSON.parse(last('/from-job').opts.body), { job_id: 'job-7', format: 'epub', layout: 'literature' });
  assert.ok(toasts.includes('🏛️ Μπήκε στη Βιβλιοθήκη: «The Keeper (Ελληνικά)».'));

  // a book of Session History clicked while the Library is open: the panel, never another tab
  const opened = [];
  ctx.loadHistoryJob = (...a) => { opened.push(a); };
  ctx.loadHistoryJobIntoInsights = (...a) => { opened.push(a); };
  getEl('tab-library').classList.add('active');
  responses['/library/jobs/job-9'] = { job_id: 'job-9', file_name: 'Old <Book>.pdf', original: true, original_format: 'pdf',
    translated: true, target_lang: 'greek', formats: ['epub', 'pdf', 'docx', 'txt'] };
  await ctx.openHistoryJob('job-9', 'translate', 'Old <Book>.pdf');
  assert.deepStrictEqual(opened, [], 'the Library keeps the click');
  assert.strictEqual(getEl('lib-from-history').hidden, false);
  assert.strictEqual(getEl('lib-from-history-name').textContent, 'Old <Book>.pdf', 'as text, never markup');
  assert.strictEqual(getEl('lib-from-history-tr').hidden, false);
  assert.strictEqual(getEl('lib-history-format').innerHTML,
    '<option value="epub">EPUB</option><option value="pdf">PDF</option><option value="docx">DOCX</option><option value="txt">TXT</option>');
  assert.strictEqual(getEl('lib-add-original').disabled, false);
  responses['/library/books/from-job'] = { book: book(10, { title: 'Old Book' }) };
  await ctx.addHistoryJobToLibrary('original');
  assert.deepStrictEqual(JSON.parse(last('/from-job').opts.body), { job_id: 'job-9', kind: 'original' });
  assert.strictEqual(getEl('lib-from-history').hidden, true, 'done: the panel closes');
  await ctx.openHistoryJob('job-9', 'translate', 'Old <Book>.pdf');
  getEl('lib-history-format').value = 'pdf';
  await ctx.addHistoryJobToLibrary('translation');
  assert.deepStrictEqual(JSON.parse(last('/from-job').opts.body), { job_id: 'job-9', kind: 'translation', format: 'pdf' });
  responses['/library/jobs/job-8'] = { job_id: 'job-8', file_name: 'New.epub', original: true, original_format: 'epub',
    translated: false, formats: ['epub', 'pdf', 'docx', 'txt'] };
  await ctx.openHistoryJob('job-8', '', 'New.epub');
  assert.strictEqual(getEl('lib-from-history-tr').hidden, true, 'no translation: only the original');
  assert.strictEqual(getEl('lib-from-history-note').textContent, 'Το βιβλίο δεν έχει ακόμη μετάφραση: μπαίνει το πρωτότυπο.');
  ctx.closeLibraryFromHistory();
  assert.strictEqual(getEl('lib-from-history').hidden, true);
  getEl('tab-library').classList.remove('active');
  await ctx.openHistoryJob('job-9', 'translate', 'Old.pdf');
  assert.strictEqual(opened.length, 1, 'another tab open: as before');

  // the Translation tab's file card: the loaded book's original, once uploaded
  vm.runInContext("state.tr.jobId = null;", ctx);
  const before2 = calls.length;
  await ctx.addLoadedFileToLibrary();
  assert.strictEqual(calls.length, before2, 'still uploading: nothing asked');
  assert.strictEqual(toasts[toasts.length - 1], 'Περιμένετε να ανέβει το αρχείο.');
  vm.runInContext("state.tr.jobId = 'job-5';", ctx);
  responses['/library/books/from-job'] = { book: book(11, { title: 'Loaded' }) };
  await ctx.addLoadedFileToLibrary();
  assert.deepStrictEqual(JSON.parse(last('/from-job').opts.body), { job_id: 'job-5', kind: 'original' });
  assert.ok(toasts.includes('🏛️ Μπήκε στη Βιβλιοθήκη: «Loaded».'));
  assert.strictEqual(getEl('tr-file-library-btn').disabled, false, 'the button works again');

  // in English
  const i18n = vm.createContext({ console, MutationObserver: class { observe() {} }, CustomEvent: class {},
    localStorage: { getItem: () => null, setItem() {} }, navigator: { language: 'el-GR' },
    document: { documentElement: {}, addEventListener() {}, querySelectorAll: () => [], dispatchEvent() {} },
    window: { alert() {}, confirm() { return true; }, prompt() {} }, NodeFilter: {} });
  vm.runInContext(fs.readFileSync('frontend/i18n.js', 'utf8') + ';globalThis.I18N = I18N;', i18n);
  const english = (s) => { const t = i18n.I18N.text(s, 'en'); assert.notStrictEqual(t, s, 'no English for: ' + s); return t; };
  for (const s of ['Βιβλιοθήκη', 'Χρησιμοποιείτε 3 MB από 1 GB', 'Χρησιμοποιείτε 3 MB · χωρίς όριο', '3 βιβλία', '1 βιβλίο',
    'Σελίδα 1 από 3 · 23 βιβλία', '🌐 Αποστολή για μετάφραση', '🎧 Δημιουργία audiobook', '✏️ Στοιχεία', 'από μετάφραση',
    '(διαγραμμένος χρήστης)', '✅ 2 βιβλία μπήκαν στη Βιβλιοθήκη.', 'Ανέβασμα 1 από 4: a.epub…', '🏛️ Στη Βιβλιοθήκη',
    'Να διαγραφεί το «Βιβλίο 1» από τη Βιβλιοθήκη; Δεν αναιρείται.', '💾 Το όριο αποθηκεύτηκε: 2048 MB ανά χρήστη.',
    '🏛️ Μπήκε στη Βιβλιοθήκη: «The Keeper».', 'Η Βιβλιοθήκη είναι άδεια. Ρίξτε εδώ πάνω βιβλία για να τα κρατήσετε.',
    'Το «a.epub» υπάρχει ήδη στη Βιβλιοθήκη ως «Βιβλίο 1».', 'Δεν χωράει το «b.pdf»: η Βιβλιοθήκη σας έχει όριο 1 MB.',
    '2 βιβλία μπήκαν στη Βιβλιοθήκη.', 'Το βιβλίο δεν έχει ολοκληρωμένη μετάφραση ακόμη.', '🕑 Από το Ιστορικό:',
    '📄 Το πρωτότυπο', '🌐 Η μετάφραση', 'Μορφή της μετάφρασης', 'Το βιβλίο δεν έχει ακόμη μετάφραση: μπαίνει το πρωτότυπο.',
    'Διαλέξτε τι μπαίνει στη Βιβλιοθήκη: το πρωτότυπο ή η μετάφρασή του.', 'Το πρωτότυπο αρχείο δεν βρέθηκε.',
    'Περιμένετε να ανέβει το αρχείο.', 'Προτεινόμενη σειρά:', '(νέα σειρά)', '✓ Ναι', '✕ Όχι', 'Όλα τα βιβλία', 'Χωρίς σειρά',
    'Το βιβλίο μπαίνει σε αυτή τη σειρά', 'Η πρόταση ξεχνιέται', '✏️ Στοιχεία:', 'Τίτλος', 'Συγγραφέας', 'Σειρά', '— Καμία σειρά —',
    '➕ Νέα σειρά…', 'Όνομα νέας σειράς', 'Αριθμός στη σειρά', 'Γράψτε το όνομα της νέας σειράς.', 'Γράψτε έναν τίτλο.',
    'Γράψτε τον αριθμό του βιβλίου στη σειρά (από 0 έως 9999, π.χ. 3 ή 2,5).', '📚 Και στη σειρά «Ο Φάρος».', 'Η σειρά δεν αποθηκεύτηκε',
    'Τίτλος, συγγραφέας και σειρά, όπως τα δείχνουν οι εφαρμογές e-reader', '💾 Αποθήκευση', 'Άκυρο',
    '📚 Ένα βιβλίο σειράς που στέλνεται για μετάφραση ή audiobook μπαίνει και η νέα εργασία στη σειρά του',
    '20 ανά σελίδα', 'Βιβλία ανά σελίδα', '🔎 Τίτλος ή συγγραφέας', '🌐 Μετάφραση', '🏛️ 2 βιβλία στη Βιβλιοθήκη',
    '🏛️ 1 βιβλίο στη Βιβλιοθήκη', 'Οι σειρές σας: νέα, μετονομασία, η σειρά των βιβλίων, διαγραφή (τα βιβλία μένουν)']) english(s);
  assert.strictEqual(i18n.I18N.text('🏛️ 2 βιβλία στη Βιβλιοθήκη', 'en'), '🏛️ 2 books in the Library');
  assert.strictEqual(i18n.I18N.text('50 ανά σελίδα', 'en'), '50 per page');
  assert.strictEqual(i18n.I18N.text('🌐 Αποστολή για μετάφραση', 'en'), '🌐 Send to translation');
  assert.strictEqual(i18n.I18N.text('🎧 Δημιουργία audiobook', 'en'), '🎧 Generate Audiobook', 'as the Audiobook tab’s own button');
  process.stdout.write('OK');
})().catch((e) => { console.error(e); process.exit(1); });
"""


class PageTests(unittest.TestCase):
    def test_the_library_in_the_page(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js not available in PATH")
        # on standard input: the script outgrew the command line Windows allows (WinError 206)
        res = subprocess.run([node, "-"], input=PAGE_HARNESS, capture_output=True, text=True, encoding="utf-8",
                             timeout=60)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)

    def test_the_page_has_the_library(self):
        index = Path("frontend/index.html").read_text(encoding="utf-8")
        for needle in ('id="btn-library" onclick="switchTab(\'library\')"', '<span class="tab-label">Βιβλιοθήκη</span>',
                       'id="tab-library" class="tab-content"', 'id="lib-file-input" multiple hidden',
                       'onclick="addTranslationToLibrary()" id="tr-library-btn"', 'id="lib-pager"',
                       'id="lib-from-history" hidden', 'id="tr-file-library-btn" onclick="addLoadedFileToLibrary()"', "onclick=\"addHistoryJobToLibrary('original')\"",
                       'id="lib-series-filter"', 'id="lib-edit" hidden', 'onclick="saveLibraryEdit()"', 'id="lib-carry-series" checked'):
            self.assertIn(needle, index)
        self.assertLess(index.index('<script src="library.js'), index.index('<script src="library_books.js'))
        app = Path("frontend/app.js").read_text(encoding="utf-8")
        self.assertIn("if (tab === 'library' && typeof refreshLibraryBooks === 'function') refreshLibraryBooks();", app)
        from backend import rate_limit
        self.assertEqual(rate_limit.group_of("POST", "/api/library/books"), "upload")
        self.assertEqual(rate_limit.group_of("POST", "/api/library/books/from-job"), "upload")
        self.assertTrue(auth.is_admin_path("PUT", "/api/library/quota"))
        self.assertFalse(auth.is_admin_path("GET", "/api/library/books"))
        self.assertNotIn("window.prompt", Path("frontend/library_books.js").read_text(encoding="utf-8"),
                         "the details in a form of the page")
        from backend.api import connections
        paths = [r.path for r in connections.router.routes]
        self.assertLess(paths.index("/opds/{token}/library/series/{series_id}"),
                        paths.index("/opds/{token}/library/{book_id}/{filename}"), "series before a book's link")


if __name__ == "__main__":
    unittest.main(verbosity=2)
