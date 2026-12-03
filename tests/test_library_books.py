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


def epub_bytes(title="Ο Φάρος", author="Ελένη Μάρκου", lang="el", extra="", body=""):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/epub+zip")
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container><rootfiles><rootfile '
                   'full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        z.writestr("OEBPS/content.opf", f'<?xml version="1.0"?>{extra}<package><metadata '
                   f'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>{title}</dc:title>'
                   f'<dc:creator opf:role="aut">{author}</dc:creator><dc:language>{lang}</dc:language></metadata>'
                   '</package>')
        z.writestr("OEBPS/ch1.xhtml", f"<html><body><p>{body or uuid.uuid4().hex}</p></body></html>")
    return buf.getvalue()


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
        self.patches = [mock.patch.object(lb, "STORE_DIR", self.dir / "library"),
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
  assert.ok(row(2).includes('disabled title="Μεταφράζονται PDF, DOCX, EPUB, CBZ και CBR">🌐 Αποστολή για μετάφραση'), 'a MOBI is not translated');
  assert.ok(row(2).includes('disabled title="Audiobook γίνεται από PDF, DOCX και EPUB">🎧 Δημιουργία audiobook'));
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

  // edit, delete, the limit, a translation
  ctx.window.prompt = (q, d) => (q.startsWith('Τίτλος') ? 'Νέος' : 'Συγγραφέας Χ');
  await ctx.editLibraryBook(book(1).id);
  assert.deepStrictEqual(JSON.parse(last(`/library/books/${book(1).id}`).opts.body), { title: 'Νέος', author: 'Συγγραφέας Χ' });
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
    'Περιμένετε να ανέβει το αρχείο.']) english(s);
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
        res = subprocess.run([node, "-e", PAGE_HARNESS], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(res.stdout.strip(), "OK", res.stdout + res.stderr)

    def test_the_page_has_the_library(self):
        index = Path("frontend/index.html").read_text(encoding="utf-8")
        for needle in ('id="btn-library" onclick="switchTab(\'library\')"', '<span class="tab-label">Βιβλιοθήκη</span>',
                       'id="tab-library" class="tab-content"', 'id="lib-file-input" multiple hidden',
                       'onclick="addTranslationToLibrary()" id="tr-library-btn"', 'id="lib-pager"',
                       'id="lib-from-history" hidden', 'id="tr-file-library-btn" onclick="addLoadedFileToLibrary()"', "onclick=\"addHistoryJobToLibrary('original')\""):
            self.assertIn(needle, index)
        self.assertLess(index.index('<script src="library.js'), index.index('<script src="library_books.js'))
        app = Path("frontend/app.js").read_text(encoding="utf-8")
        self.assertIn("if (tab === 'library' && typeof refreshLibraryBooks === 'function') refreshLibraryBooks();", app)
        from backend import rate_limit
        self.assertEqual(rate_limit.group_of("POST", "/api/library/books"), "upload")
        self.assertEqual(rate_limit.group_of("POST", "/api/library/books/from-job"), "upload")
        self.assertTrue(auth.is_admin_path("PUT", "/api/library/quota"))
        self.assertFalse(auth.is_admin_path("GET", "/api/library/books"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
