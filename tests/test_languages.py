"""
test_languages.py - Translation and audiobooks in French, German, Spanish, Italian, Portuguese and Russian, from and
into each other, English and Greek (backend/languages.py), with the languages each user turns on (frontend/languages.js).

Covers: the registry (codes, names, aliases, alphabets); recognising each language in a text, and English kept for a
short or mixed one; the upload's detected language, and its warning for a book in a language BookApp does not support
(Dutch, Polish, Swedish, Turkish, Ukrainian, Bulgarian, Arabic, Chinese: yes; the eight, English full of Polish names, a
parts list, Russian before 1918, program code: never); the languages a user turned on (English and Greek until they
choose, at least two, per user with accounts, deleted with the account, through the settings endpoint for every user);
English and Greek prompts byte for byte as before, the new languages' own (fidelity, natural target syntax, their book
typography, narration and poetry scripts kept in their language, the 2nd-pass reviser); the AI pipeline: a French or
Russian answer accepted (a Russian one never taken for a cut or for stray Cyrillic), an answer left in the source
language or alphabet refused (the free engine translates instead), English <-> Greek checks unchanged; the Glossary,
its learning and the series' names for English <-> Greek only; the free engine's language codes and its check of an
untranslated answer; voices of every language, their substitutes and preview phrases, a French and a Russian audiobook;
the files' language (EPUB, bilingual, OPDS) and the contents page's title; and in Node the page: the choices with the
languages turned on, a book's own language offered, the same language on both sides swapped, the audiobook's limited
choice kept, the voices' labels and the 🌍 window's save.
"""
try:
    import _sandbox_guard  # noqa: F401  (never run against the real jobs, keys or port 8000)
except ImportError:
    from tests import _sandbox_guard  # noqa: F401

import asyncio
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from backend import ai_polisher, auth, job_manager, languages  # noqa: E402
from backend import translation_prompts as tp  # noqa: E402
from backend import tts_engine as tts  # noqa: E402
from backend.database import db_delete_job  # noqa: E402
from backend.settings_manager import load_settings, save_settings  # noqa: E402
from test_auth import PW, _start, fresh_auth_store, login, req  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
KEY = "key-for-offline-tests"
TAGS = re.compile(r"<(TEXT_TO_POLISH|DRAFT_TO_POLISH|TEXT_TO_TRANSLATE)>\n(.*?)\n</\1>", re.S)
LINE = re.compile(r"On morning (\S+) the captain counted the boats in the quiet harbour before breakfast\.")

SAMPLES = {
    "english": "FOR the most wild yet most homely narrative which I am about to pen, I neither expect nor solicit "
               "belief. Mad indeed would I be to expect it, in a case where my very senses reject their own evidence.",
    "greek": "Για την πιο αλλόκοτη και συνάμα πιο απλή ιστορία που πρόκειται να γράψω, ούτε περιμένω ούτε ζητώ να "
             "με πιστέψουν.",
    "french": "Pour le récit le plus sauvage et le plus familier que je vais écrire, je ne demande ni n'attends qu'on "
              "me croie. Je serais vraiment fou de m'y attendre, dans un cas où mes sens eux-mêmes rejettent leur "
              "propre témoignage. Pourtant je ne suis pas fou, et très certainement je ne rêve pas.",
    "german": "Für die höchst wilde und doch höchst alltägliche Geschichte, die ich niederzuschreiben im Begriff bin, "
              "erwarte ich keinen Glauben und ich bitte nicht darum. Ich wäre wahrhaftig verrückt, wenn ich es "
              "erwartete, in einem Fall, in dem meine Sinne ihr eigenes Zeugnis verwerfen.",
    "spanish": "No espero ni solicito que nadie crea el extraño aunque simple relato que me dispongo a escribir. Loco "
               "estaría si lo esperara, cuando mis sentidos rechazan su propia evidencia. Pero no estoy loco y sé muy "
               "bien que esto no es un sueño.",
    "italian": "Per il racconto più selvaggio eppure più semplice che sto per scrivere non mi aspetto né chiedo di "
               "essere creduto. Pazzo sarei ad aspettarmelo, in un caso in cui i miei stessi sensi respingono la loro "
               "testimonianza. Eppure non sono pazzo e certamente non sto sognando.",
    "portuguese": "Não espero nem peço que se dê crédito à história sumamente extraordinária e no entanto bastante "
                  "doméstica que vou narrar. Louco seria eu se esperasse tal coisa, tratando-se de um caso que os meus "
                  "próprios sentidos se negam a aceitar. Não estou louco e com toda a certeza não sonho.",
    "russian": "Я не жду и не прошу, чтобы кто-нибудь поверил чудовищной и вместе с тем самой обыденной истории, "
               "которую я намерен рассказать.",
}


def body(content):
    found = TAGS.search(content)
    return found.group(2) if found else content


def english(n, size=14):
    return "\n\n".join(f"On morning {n}-{i} the captain counted the boats in the quiet harbour before breakfast."
                       for i in range(size))


def to_french(text):
    return LINE.sub(r"Le matin \1, le capitaine compta les bateaux dans le port tranquille avant le petit déjeuner.",
                    text)


def to_russian(text):
    return LINE.sub(r"Утром \1 капитан пересчитал лодки в тихой гавани перед завтраком.", text)


def translate_direct(answer, source="english", target="french", free=None, glossary=None):
    """A page-based AI translation of three pages with a stand-in Gemini; returns (text, system prompts)."""
    pages = [{"page": n, "text": english(n), "total": 3} for n in range(1, 4)]
    systems = []

    async def call(content, _key, system, *_a, **_k):
        systems.append(system)
        return answer(body(content))

    async def free_engine(text, *_a, **_k):
        return (free or (lambda t: "FREE " + t))(text)

    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "book.txt"
        job = job_manager.create_job("", "book.docx", "docx")
        try:
            with mock.patch.object(ai_polisher, "_call_gemini_api", call), \
                    mock.patch("backend.parsers.parse_document", return_value=pages), \
                    mock.patch("backend.translator._translate_with_retry", free_engine), \
                    mock.patch("backend.glossary.load_glossary", return_value=glossary or {}):
                asyncio.run(ai_polisher.translate_and_polish_direct_with_gemini(
                    job_id=job.job_id, file_path=str(Path(td) / "book.docx"), file_type="docx",
                    source_lang=source, target_lang=target, output_path=str(out), api_key=KEY,
                    quota_behavior="fallback"))
            return out.read_text(encoding="utf-8"), systems
        finally:
            job_manager._jobs.pop(job.job_id, None)
            db_delete_job(job.job_id)


class Base(unittest.TestCase):
    def setUp(self):
        self._settings = load_settings()
        save_settings({k: v for k, v in self._settings.items() if k != "enabled_languages"})
        self._env = mock.patch.dict(os.environ)
        self._env.start()
        os.environ.pop("BOOKAPP_AUTH", None)
        ai_polisher.set_language_pair(None, None)

    def tearDown(self):
        ai_polisher.set_language_pair(None, None)
        self._env.stop()
        save_settings(self._settings)


# ===========================================================================
# The registry and recognising a language
# ===========================================================================

class TestRegistry(Base):

    def test_the_languages(self):
        self.assertEqual(list(languages.LANGUAGES), ["english", "greek", "french", "german", "spanish", "italian",
                                                     "portuguese", "russian"])
        self.assertEqual([languages.code(k) for k in languages.LANGUAGES], ["en", "el", "fr", "de", "es", "it", "pt", "ru"])
        for alias, key in (("fr", "french"), ("Français", "french"), ("DE", "german"), ("gr", "greek"), ("pt-BR", "portuguese"),
                           ("русский", "russian"), ("Spanish", "spanish")):
            self.assertEqual(languages.normalize(alias), key, alias)
        self.assertIsNone(languages.normalize("klingon"))
        self.assertEqual(languages.script("russian"), "cyrillic")
        self.assertEqual((languages.name("pt"), languages.greek_name("russian")), ("Portuguese", "Ρωσικά"))
        self.assertTrue(languages.glossary_pair("english", "greek"))
        self.assertTrue(languages.glossary_pair("greek", "english"))
        for pair in (("english", "french"), ("french", "greek"), ("russian", "english")):
            self.assertFalse(languages.glossary_pair(*pair), pair)
        self.assertEqual([l["key"] for l in languages.catalogue()], list(languages.LANGUAGES))

    def test_each_language_is_recognised(self):
        for lang, text in SAMPLES.items():
            self.assertEqual(languages.detect(text), lang, lang)
        self.assertEqual(languages.detect("Chapter One. The keeper."), "english", "a short text stays English")
        self.assertEqual(languages.detect(SAMPLES["english"] * 3 + " Il était une fois, à Paris."), "english",
                         "an English book with a French phrase")
        self.assertIsNone(languages.detect("1234 — 5678"))

    def test_ai_polish_knows_the_text_s_language(self):
        """Live finding: AI Polish took a French translation for English (its prompt said so)."""
        from backend.main import _text_language
        for lang, text in SAMPLES.items():
            self.assertEqual(_text_language(text * 3), lang, lang)
        self.assertEqual(_text_language("Ο server τρέχει Linux kernel 6.1 με systemd, nginx και PostgreSQL 16 για το API."),
                         "greek", "Greek technical prose, as before")

    def test_the_upload_says_which_language(self):
        from backend.main import _document_languages
        with tempfile.TemporaryDirectory() as td:
            for lang, text in SAMPLES.items():
                path = Path(td) / f"{lang}.txt"
                path.write_text((text + "\n\n") * 8, encoding="utf-8")
                self.assertEqual(_document_languages(str(path), "txt"), (lang, False), lang)
            path = Path(td) / "dutch.txt"
            path.write_text((FOREIGN["dutch"] + "\n\n") * 8, encoding="utf-8")
            self.assertEqual(_document_languages(str(path), "txt"), ("english", True),
                             "the closest of the eight, as before, and the warning")


# Texts in languages BookApp does not support (the opening of The Black Cat)
FOREIGN = {
    "dutch": "Voor het meest wilde en toch meest huiselijke verhaal dat ik nu ga opschrijven, verwacht noch vraag ik "
             "dat men mij gelooft. Ik zou werkelijk gek zijn als ik het verwachtte, in een geval waarin mijn eigen "
             "zintuigen hun bewijs verwerpen. Toch ben ik niet gek, en ik droom zeker niet. Maar morgen sterf ik, en "
             "vandaag wil ik mijn ziel ontlasten.",
    "polish": "Nie oczekuję ani nie proszę, by ktokolwiek uwierzył w tę najdzikszą, a zarazem najzwyklejszą opowieść, "
              "którą zamierzam spisać. Byłbym szalony, gdybym tego oczekiwał, skoro moje własne zmysły odrzucają swoje "
              "świadectwo. A jednak nie jestem szalony i z pewnością nie śnię. Ale jutro umrę, a dziś chcę ulżyć "
              "swojej duszy.",
    "swedish": "För den mest vilda och ändå mest vardagliga berättelse som jag nu ska skriva ned väntar jag mig inte "
               "att någon ska tro på mig, och jag ber inte om det heller. Jag vore verkligen galen om jag väntade mig "
               "det, i ett fall där mina egna sinnen förkastar sitt vittnesbörd. Men jag är inte galen, och jag "
               "drömmer inte. Men i morgon dör jag, och i dag vill jag lätta min själ.",
    "turkish": "Yazmak üzere olduğum bu çok tuhaf ama bir o kadar da sıradan hikâyeye kimsenin inanmasını ne "
               "bekliyorum ne de istiyorum. Kendi duyularımın bile kendi tanıklıklarını reddettiği bir durumda bunu "
               "beklesem gerçekten deli olurdum. Ama ben deli değilim ve kesinlikle rüya görmüyorum. Yarın öleceğim "
               "ve bugün ruhumu hafifletmek istiyorum.",
    "ukrainian": "Я не чекаю і не прошу, щоб хтось повірив у найдивнішу і водночас найбуденнішу історію, яку я "
                 "збираюся розповісти. Я був би справді божевільним, якби чекав цього, коли навіть мої власні чуття "
                 "відкидають своє свідчення. Але я не божевільний і напевно не сплю. Завтра я помру, і сьогодні хочу "
                 "полегшити свою душу.",
    "bulgarian": "Не очаквам и не моля някой да повярва на най-странната и същевременно най-обикновена история, "
                 "която съм се заел да разкажа. Бих бил наистина луд, ако го очаквах, тъй като дори собствените ми "
                 "сетива отхвърлят своето свидетелство. Но аз не съм луд и със сигурност не сънувам. Утре ще умра, а "
                 "днес искам да облекча душата си. Целта ми е да покажа пред света, ясно и кратко, поредица от "
                 "обикновени домашни събития, които ме ужасиха, измъчиха и съсипаха.",
    "arabic": "لا أتوقع ولا أطلب من أحد أن يصدق القصة الأكثر غرابة والأكثر بساطة في آن واحد التي أنا على وشك "
              "كتابتها. سأكون مجنونا حقا لو توقعت ذلك، في حالة ترفض فيها حواسي نفسها شهادتها. ومع ذلك لست مجنونا، "
              "وبالتأكيد لا أحلم.",
    "chinese": "对于我即将写下的这个最离奇却又最平常的故事，我既不期待也不请求任何人相信。如果我期待别人相信，"
               "那我真是疯了，因为连我自己的感官都拒绝相信它们所见证的一切。然而我并没有疯，而且我确实不是在做梦。"
               "但是明天我就要死了，今天我想卸下灵魂的重担。",
}


def unsupported(text: str) -> bool:
    """Whether languages.unsupported_reason finds any evidence (the upload refuses only on CLEAR_EVIDENCE)."""
    return languages.unsupported_reason(text) is not None


class TestUnsupported(Base):
    """A book in a language BookApp does not support: a warning at upload (languages.unsupported_reason)."""

    def test_the_eight_languages_never_get_the_warning(self):
        for lang, text in SAMPLES.items():
            self.assertFalse(unsupported((text + " ") * 6), lang)
        names = ("Łódź Wrocław Gdańsk Kraków Poznań Szczecin Częstochowa Białystok Bydgoszcz Toruń Przemyśl "
                 "Świnoujście Kołobrzeg Zakopane").split()
        self.assertFalse(unsupported(" ".join(
            f"From {a} we took the slow train to {b}, where the old market square was full of people and the bells "
            f"of the church rang all afternoon." for a, b in zip(names, names[1:]))), "English full of Polish names")
        self.assertFalse(unsupported(" ".join(
            f"Item {i:04d} Stainless steel hex bolt M{8 + i % 4} x {20 + i % 5 * 10}mm zinc plated DIN 933 box qty "
            f"{50 * (1 + i % 3)} price EUR {1.2 + i / 10:.2f}" for i in range(60))), "a parts list ('DIN', 'din')")
        self.assertFalse(unsupported(
            ("Въ началѣ іюля, въ чрезвычайно жаркое время, подъ вечеръ, одинъ молодой человѣкъ вышелъ изъ своей "
             "каморки, которую нанималъ отъ жильцовъ въ С—мъ переулкѣ, на улицу и медленно, какъ бы въ нерѣшимости, "
             "отправился къ К—ну мосту. ") * 8), "Russian in its spelling before 1918 (і, ѣ)")
        self.assertFalse(unsupported(
            ("def load(path):\n    with open(path) as f:\n        data = json.load(f)\n    return [x for x in data if "
             "x['id'] > 0]\n\nclass Cache:\n    def get(self, key):\n        return self.items.get(key)\n") * 8
            + "The function above reads the file and returns every record with a positive id."), "program code")
        self.assertFalse(unsupported(FOREIGN["dutch"][:200]), "too short to tell")
        self.assertFalse(unsupported(""))

    def test_other_languages_get_it(self):
        for lang, text in FOREIGN.items():
            self.assertTrue(unsupported((text + " ") * 4), lang)
        self.assertEqual(languages.detect(FOREIGN["dutch"] * 4), "english", "detect() keeps its closest guess")
        self.assertEqual(languages.detect(FOREIGN["ukrainian"] * 4), "russian")


# ===========================================================================
# The languages a user turned on
# ===========================================================================

class TestEnabled(Base):

    def test_english_and_greek_until_the_user_chooses(self):
        self.assertEqual(languages.enabled_languages(), ["english", "greek"])
        self.assertEqual(languages.set_enabled_languages(["russian", "English", "fr"]), ["english", "french", "russian"],
                         "the registry's order")
        self.assertEqual(load_settings()["enabled_languages"], ["english", "french", "russian"])
        self.assertEqual(languages.enabled_languages(), ["english", "french", "russian"])
        for wrong in (["french"], [], ["french", "klingon"]):
            with self.assertRaises(ValueError):
                languages.set_enabled_languages(wrong)
        self.assertEqual(languages.enabled_languages(), ["english", "french", "russian"], "a refused choice changes nothing")

    def test_each_user_chooses_their_own(self):
        os.environ["BOOKAPP_AUTH"] = "1"
        fresh_auth_store()
        _start()
        try:
            auth.create_user("boss", PW, role="admin")
            anna = auth.create_user("anna", PW, role="user")["id"]
            auth.create_user("ben", PW, role="user")
            _, c_anna, _, _ = login("anna")
            _, c_ben, _, _ = login("ben")
            st, _, js = req("GET", "/api/settings", cookie=c_anna)
            self.assertEqual(js["enabled_languages"], ["english", "greek"])
            self.assertEqual([l["key"] for l in js["languages"]], list(languages.LANGUAGES))
            st, _, js = req("POST", "/api/settings", cookie=c_anna, body={"enabled_languages": ["greek", "german", "italian"]})
            self.assertEqual(st, 200, js)
            self.assertEqual(js["enabled_languages"], ["greek", "german", "italian"], "a user (not an administrator) may")
            st, _, js = req("GET", "/api/settings", cookie=c_ben)
            self.assertEqual(js["enabled_languages"], ["english", "greek"], "Anna's choice is hers")
            st, _, js = req("POST", "/api/settings", cookie=c_ben, body={"enabled_languages": ["spanish"]})
            self.assertEqual(st, 400)
            self.assertIn("τουλάχιστον δύο", js["detail"])
            self.assertNotIn("enabled_languages", load_settings(), "nothing in the shared settings")
            boss = auth.get_user_by_name("boss")
            auth.delete_user({"id": boss["id"], "username": "boss", "role": "admin"}, anna)
            with auth._db() as c:
                self.assertEqual(c.execute("SELECT COUNT(*) FROM user_languages").fetchone()[0], 0, "deleted with the account")
        finally:
            fresh_auth_store()


class TestServer(Base):

    def test_a_book_s_text_says_its_language(self):
        """Live finding: a French translation opened from History in the Audiobook tab took English voices (the page
        knew Greek and English only); the text endpoint names each text's language."""
        import docx
        _start()
        fresh_auth_store()
        d = docx.Document()
        for _ in range(6):
            d.add_paragraph(SAMPLES["french"])
        buf = __import__("io").BytesIO()
        d.save(buf)
        b = "----lang"
        crlf = "\r\n"
        body = (f"--{b}{crlf}Content-Disposition: form-data; name=\"file\"; filename=\"chat.docx\"{crlf}"
                f"Content-Type: application/octet-stream{crlf}{crlf}").encode() + buf.getvalue() + \
            f"{crlf}--{b}--{crlf}".encode()
        st, _, js = req("POST", "/api/upload", raw=body, content_type=f"multipart/form-data; boundary={b}")
        self.assertEqual((st, js.get("detected_language")), (200, "french"), js)
        job = js["job_id"]
        try:
            st, _, js = req("GET", f"/api/jobs/{job}/text")
            self.assertEqual((js["original_language"], js["translated_language"]), ("french", "french"),
                             "not translated yet: its own text")
        finally:
            req("DELETE", f"/api/jobs/{job}")

    def upload_docx(self, name, text):
        import docx
        b = "----lang"
        crlf = "\r\n"
        d = docx.Document()
        for _ in range(6):
            d.add_paragraph(text)
        buf = __import__("io").BytesIO()
        d.save(buf)
        body = (f"--{b}{crlf}Content-Disposition: form-data; name=\"file\"; filename=\"{name}\"{crlf}"
                f"Content-Type: application/octet-stream{crlf}{crlf}").encode() + buf.getvalue() + \
            f"{crlf}--{b}--{crlf}".encode()
        return req("POST", "/api/upload", raw=body, content_type=f"multipart/form-data; boundary={b}")

    def test_an_upload_in_a_language_bookapp_does_not_support_is_refused(self):
        """The user's request: a book in a language BookApp does not support is not loaded, in every tab (Book
        Insights too), with a message; a book of the eight is loaded as before."""
        from backend.api.common import UPLOAD_DIR
        _start()
        fresh_auth_store()
        before = {d.name for d in UPLOAD_DIR.iterdir() if d.is_dir()}
        jobs_before = {j["job_id"] for j in req("GET", "/api/jobs")[2]}
        for name, text in (("kat.docx", FOREIGN["dutch"]), ("kot.docx", FOREIGN["ukrainian"])):
            st, _, js = self.upload_docx(name, text)
            self.assertEqual(st, 422, js)
            self.assertTrue(js["unsupported_language"])
            self.assertEqual(js["detail"], f"Το «{name}» είναι σε γλώσσα που δεν υποστηρίζει το BookApp και δεν "
                                           f"φορτώθηκε. Το BookApp μεταφράζει και αφηγείται Αγγλικά, Ελληνικά, "
                                           f"Γαλλικά, Γερμανικά, Ισπανικά, Ιταλικά, Πορτογαλικά και Ρωσικά.")
            self.assertNotIn("job_id", js)
        self.assertEqual({j["job_id"] for j in req("GET", "/api/jobs")[2]}, jobs_before, "no book was loaded")
        self.assertEqual({d.name for d in UPLOAD_DIR.iterdir() if d.is_dir()} - before - {"tmp"}, set(),
                         "nothing left on the disk")
        for name, text, lang in (("cat.docx", SAMPLES["english"], "english"), ("chat.docx", SAMPLES["french"], "french"),
                                 # only weak evidence (no frequent word of the eight): what an unreadable text layer
                                 # also looks like; loaded, as before
                                 ("digital.docx", "Plain digital text. " * 20, "english")):
            st, _, js = self.upload_docx(name, text)
            try:
                self.assertEqual((st, js["detected_language"]), (200, lang), name)
            finally:
                req("DELETE", f"/api/jobs/{js.get('job_id')}")
        self.assertEqual(languages.unsupported_reason("Plain digital text. " * 80), "prose")
        self.assertNotIn("prose", languages.CLEAR_EVIDENCE, "weak evidence never refuses a book")
        self.assertEqual(languages.unsupported_reason((FOREIGN["dutch"] + " ") * 6), "words")
        self.assertEqual(languages.unsupported_reason((FOREIGN["ukrainian"] + " ") * 6), "cyrillic")

    def test_an_audiobook_is_read_in_its_texts_language(self):
        """The user's report: a Russian voice once read a book although Russian was turned off and not chosen (a
        language left chosen on the page). The server refuses a voice language that is not the text's, names the
        text's language for the page, and judges only a text long enough to tell."""
        _start()
        fresh_auth_store()
        st, _, js = self.upload_docx("cat.docx", SAMPLES["english"])
        job = js["job_id"]
        try:
            for wrong in ("russian", "greek", "french"):
                st, _, refused = req("POST", "/api/audiobook", body={"job_id": job, "language": wrong,
                                                                     "voice_name": "Svetlana (Female)"})
                self.assertEqual(st, 409, refused)
                self.assertEqual(refused["text_language"], "english")
                self.assertTrue(refused["detail"].startswith("Το κείμενο είναι στα Αγγλικά, αλλά για το audiobook"),
                                refused["detail"])
            st, _, status = req("GET", f"/api/status/{job}")
            self.assertNotEqual(status["status"], "running", "nothing started")
            from backend import main
            short = main.NARRATION_CHECK_LETTERS
            with mock.patch.object(main, "NARRATION_CHECK_LETTERS", 10 ** 6):
                st, _, started = req("POST", "/api/audiobook", body={"job_id": job, "language": "french",
                                                                     "voice_name": "Denise (Female)"})
            self.assertEqual(st, 200, "a text too short to judge is read as asked")
            self.assertGreater(short, 0)
        finally:
            req("POST", f"/api/jobs/{job}/cancel")
            req("DELETE", f"/api/jobs/{job}")

    def test_an_upload_in_a_language_turned_off_says_so(self):
        """The user's request: a book in one of the eight languages that the user has not turned on asks whether to
        turn it on (the page asks; the upload says which language)."""
        _start()
        fresh_auth_store()
        settings = load_settings()
        try:
            save_settings({k: v for k, v in settings.items() if k != "enabled_languages"})  # English and Greek
            st, _, js = self.upload_docx("chat.docx", SAMPLES["french"])
            req("DELETE", f"/api/jobs/{js.get('job_id')}")
            self.assertEqual((st, js["language_disabled"]), (200, "french"))
            st, _, js = self.upload_docx("cat.docx", SAMPLES["english"])
            req("DELETE", f"/api/jobs/{js.get('job_id')}")
            self.assertEqual(js["language_disabled"], "", "turned on: nothing to ask")
            self.assertEqual(req("POST", "/api/settings", body={"enabled_languages": ["english", "greek", "french"]})[0],
                             200)
            st, _, js = self.upload_docx("chat.docx", SAMPLES["french"])
            req("DELETE", f"/api/jobs/{js.get('job_id')}")
            self.assertEqual(js["language_disabled"], "", "turned on now")
        finally:
            save_settings(settings)


# ===========================================================================
# The prompts
# ===========================================================================

# English and Greek prompts, byte for byte as before the new languages (every style, both ways, dossiers, revision).
# Changed on purpose? Bump PROMPT_VERSION and put the new fingerprint here.
ENGLISH_GREEK_PROMPTS = "389b3b28f94f67c5b21121daa5810b40da416cef6695c21494debc63875f2787"


class TestPrompts(Base):

    def test_english_and_greek_prompts_are_unchanged(self):
        out = {}
        for tgt in ("greek", "english", "el", "en"):
            for style in ("literature", "natural", "formal", "technical", "audiobook", "poetry", "xyz"):
                out[f"polish:{style}:{tgt}"] = tp.build_polish_prompt(style, tgt)
            for src in ("english", "greek", "en", "el"):
                for style in ("literature", "natural", "formal", "technical", "xyz"):
                    out[f"direct:{src}:{tgt}:{style}"] = tp.build_direct_translation_prompt(src, tgt, style)
            for mode in ("translation", "pronunciation"):
                out[f"dossier:{tgt}:{mode}"] = tp.build_dossier_prompt(tgt, mode)
                out[f"header:{tgt}:{mode}"] = tp.dossier_header(mode, tgt)
            out[f"revision:{tgt}"] = tp.build_revision_prompt(tgt)
        hashes = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in out.items()}
        combined = hashlib.sha256("\n".join(f"{k}={hashes[k]}" for k in sorted(hashes)).encode()).hexdigest()
        self.assertEqual(combined, ENGLISH_GREEK_PROMPTS)

    def test_the_new_languages_prompts(self):
        greek = re.compile("[Ͱ-Ͽ]")
        p = tp.build_direct_translation_prompt("english", "french", "literature")
        self.assertIn("from English into French", p)
        self.assertIn("« guillemets »", p)
        self.assertIn("NATURAL FRENCH", p)
        self.assertNotIn("Greek", p)
        self.assertIsNone(greek.search(p))
        p = tp.build_direct_translation_prompt("french", "english", "natural")
        self.assertIn("from French into English", p)
        self.assertIn("“double quotes”", p, "English typography")
        self.assertNotIn("rebuild Greek syntax", p)
        p = tp.build_direct_translation_prompt("russian", "greek")
        self.assertIn("από τα Ρωσικά", p, "into Greek: the Greek prompt, from Russian")
        for lang in languages.NEW:
            n = languages.name(lang)
            for style in ("audiobook", "poetry"):
                script = tp.build_polish_prompt(style, lang)
                self.assertIn(f"the text is {n} and stays {n}", script, (lang, style))
                self.assertIsNone(greek.search(script), (lang, style))
            polish = tp.build_polish_prompt("literature", lang)
            self.assertIn(f"Copy-edit the following {n} translation", polish)
            self.assertIn(languages.info(lang).typography, polish)
            self.assertIn(f"NATURAL {n.upper()}", tp.build_revision_prompt(lang))
            self.assertIn(f"into {n}", tp.build_dossier_prompt(lang))


# ===========================================================================
# The AI pipeline
# ===========================================================================

class TestPipeline(Base):

    def test_a_french_translation_is_taken(self):
        text, systems = translate_direct(to_french, glossary={"captain": "καπετάνιος"})
        self.assertNotIn("FREE", text, "the AI's French, not the free engine")
        self.assertIn("le capitaine compta les bateaux", text)
        for n in range(1, 4):
            for i in range(14):
                self.assertIn(f"{n}-{i}", text)
        batches = [s for s in systems if "<TEXT_TO_TRANSLATE>" in s or "TEXT_TO_TRANSLATE" in s]
        self.assertTrue(batches and all("into French" in s for s in batches))
        self.assertFalse(any("καπετάνιος" in s or "GLOSSARY" in s for s in systems), "the Glossary is English <-> Greek")

    def test_a_russian_translation_is_taken(self):
        text, _ = translate_direct(to_russian, target="russian")
        self.assertNotIn("FREE", text, "a Russian answer is neither a cut nor stray Cyrillic")
        self.assertIn("капитан пересчитал лодки", text)
        self.assertTrue(all(f"{n}-{i}" in text for n in range(1, 4) for i in range(14)))

    def test_an_answer_left_in_the_source_language_is_refused(self):
        for target, answer in (("french", lambda t: t), ("russian", lambda t: t), ("russian", to_french)):
            text, _ = translate_direct(answer, target=target, free=lambda t: "FREE " + to_french(t))
            self.assertIn("FREE", text, (target, "the free engine translates instead"))
            self.assertTrue(all(f"{n}-{i}" in text for n in range(1, 4) for i in range(14)), target)

    def test_an_answer_left_in_the_source_language_never_takes_a_correct_one_with_it(self):
        """The check of an answer still in the source language (English -> French, Spanish -> Portuguese): it says so of
        text clearly in the source language only (60 words, twice the other's common words): never of a correct
        translation, also between close languages."""
        es, pt, it, fr = (" ".join([SAMPLES[k]] * 2) for k in ("spanish", "portuguese", "italian", "french"))
        for text, source, target in ((pt, "spanish", "portuguese"), (es, "portuguese", "spanish"), (it, "spanish", "italian"),
                                     (fr, "english", "french"), (es, "italian", "spanish")):
            self.assertFalse(languages.reads_as(text, source, target), (source, target))
            ai_polisher.set_language_pair(source, target)
            self.assertEqual(ai_polisher._answer_problem(text, text[::-1], False, translating=True), "", (source, target))
        self.assertTrue(languages.reads_as(es, "spanish", "portuguese"))
        self.assertTrue(languages.reads_as(" ".join([SAMPLES["english"]] * 2), "english", "french"))
        self.assertFalse(languages.reads_as(SAMPLES["spanish"][:120], "spanish", "portuguese"), "too short to tell")
        ai_polisher.set_language_pair("spanish", "portuguese")
        self.assertEqual(ai_polisher._answer_problem(es, pt, False, translating=True), "wrong_language(spanish)")
        ai_polisher.set_language_pair("english", "french")
        other_english = " ".join([SAMPLES["english"].replace("narrative", "story")] * 2)
        self.assertEqual(ai_polisher._answer_problem(other_english, fr, False, translating=True), "wrong_language(english)",
                         "English text that is not a copy of the source")

    def test_the_checks(self):
        en, fr, ru = english(1), to_french(english(1)), to_russian(english(1))
        ai_polisher.set_language_pair("english", "russian")
        self.assertEqual(ai_polisher._answer_problem(ru, en, False, translating=True), "")
        self.assertEqual(ai_polisher.detect_greek_output_issues(ru, source_text=en, greek_target=False), [])
        self.assertTrue(ai_polisher._answer_problem(en, en, False, translating=True).startswith(("wrong_language", "untranslated")))
        ai_polisher.set_language_pair("english", "french")
        self.assertEqual(ai_polisher._answer_problem(fr, en, False, translating=True), "")
        self.assertTrue(ai_polisher._answer_problem(en, en, False, translating=True))
        ai_polisher.set_language_pair("french", "greek")
        self.assertTrue(ai_polisher._answer_problem(fr, fr, True, translating=True).startswith("wrong_language"))
        ai_polisher.set_language_pair(None, None)  # English <-> Greek, as always: Cyrillic is a stray script there
        self.assertTrue(any(i.startswith("mixed_script") for i in
                            ai_polisher.detect_greek_output_issues(ru, source_text=en, greek_target=False)))

    def test_polishing_a_french_text(self):
        systems = []

        async def call(content, _key, system, *_a, **_k):
            systems.append(system)
            return body(content)

        text = to_french(english(1, 30))
        with mock.patch.object(ai_polisher, "_call_gemini_api", call), \
                mock.patch("backend.glossary.load_glossary", return_value={"captain": "καπετάνιος"}):
            out = asyncio.run(ai_polisher.polish_text_with_gemini(text, api_key=KEY, style="natural",
                                                                    target_lang="french", quota_behavior="fallback"))
        self.assertEqual(out.split(), text.split())
        self.assertTrue(systems and all("Copy-edit the following French translation" in s for s in systems))
        self.assertFalse(any("καπετάνιος" in s for s in systems))


# ===========================================================================
# The Glossary, the free engine, voices, files
# ===========================================================================

class TestGlossaryAndNames(Base):

    def test_a_translation_from_another_language_into_greek_goes_without_the_glossary(self):
        """French -> Greek: the Glossary's English terms neither in the register, nor explained in the finished text."""
        def to_greek(text):
            return LINE.sub(r"Το πρωί  ο captain μέτρησε τις βάρκες στο ήσυχο λιμάνι πριν από το πρωινό.", text)
        with mock.patch("backend.glossary.load_glossary", return_value={"captain": "καπετάνιος"}):
            fr_el, systems = translate_direct(to_greek, source="french", target="greek", glossary={"captain": "καπετάνιος"})
            en_el, _ = translate_direct(to_greek, source="english", target="greek", glossary={"captain": "καπετάνιος"})
        self.assertNotIn("καπετάνιος", fr_el)
        self.assertFalse(any("καπετάνιος" in s for s in systems))
        self.assertIn("καπετάνιος", en_el, "English -> Greek: the Glossary as always")
        from backend.format_preserver import _postprocess_translated_fragment
        with mock.patch("backend.glossary.load_glossary", return_value={"captain": "καπετάνιος"}):
            self.assertNotIn("καπετάνιος", _postprocess_translated_fragment("Ο captain ήρθε.", "greek", glossary=False))

    def test_russian_books_and_texts(self):
        from backend import ai_engines, book_insights
        self.assertEqual(book_insights.detect_language(SAMPLES["russian"] * 3), "other",
                         "a Russian book: written in its own language when 'auto', not unknown")
        self.assertEqual(book_insights.detect_language(SAMPLES["english"] * 3), "english", "as before")
        self.assertEqual(book_insights.detect_language(SAMPLES["greek"] * 3), "greek", "as before")
        self.assertEqual([ai_engines.text_script(SAMPLES[k]) for k in ("russian", "greek", "english", "french")],
                         ["cyrillic", "greek", "latin", "latin"], "paid engines measure Russian apart")

    def test_the_glossary_belongs_to_english_and_greek(self):
        from backend import glossary
        with mock.patch("backend.glossary.load_glossary", return_value={"captain": "καπετάνιος"}):
            self.assertEqual(glossary.apply_glossary("Le capitaine et the captain.", "french", translated=True),
                             "Le capitaine et the captain.")
            dossier = "- Captain -> Capitaine (personnage)"
            self.assertEqual(glossary.align_dossier(dossier, None, "french"), dossier)

    def test_names_are_learnt_from_english_and_greek_translations_only(self):
        from backend import main
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)
            (out / "book_translated_french.txt").write_text("Le capitaine.", encoding="utf-8")
            (out / "book_translated_greek.txt").write_text("Ο καπετάνιος.", encoding="utf-8")
            job = job_manager.create_job("", "book.txt", "txt")
            try:
                for target, learnt in (("french", False), ("greek", True)):
                    job_manager.update_job(job.job_id, source_lang="english", target_lang=target)
                    with mock.patch("backend.glossary_learning.learn_from_translation") as learn:
                        main._learn_from_translation(job.job_id, out, comic=False)
                    self.assertEqual(learn.called, learnt, target)
                with mock.patch("backend.glossary_learning.learn_from_edit") as learn:
                    job_manager.update_job(job.job_id, target_lang="russian")
                    self.assertEqual(main._learn_from_edit(job_manager.get_job(job.job_id), out, "a", "b"), [])
                    self.assertFalse(learn.called)
            finally:
                job_manager._jobs.pop(job.job_id, None)
                db_delete_job(job.job_id)


class TestSeriesNames(Base):
    """A series in another direction (French -> Greek, English -> French ...): the names go on from book to book, with
    the user's corrections, told to the AI (never put into the finished text, never into the Glossary)."""

    def setUp(self):
        super().setUp()
        from backend import series
        self.series = series
        self.td = tempfile.TemporaryDirectory()
        self.out = Path(self.td.name)
        self.sid = series.create("", f"Tales {os.urandom(4).hex()}")["id"]

    def tearDown(self):
        self.series.delete("", self.sid)
        self.td.cleanup()
        super().tearDown()

    def book(self, names, source, target):
        from backend import book_names
        jid = os.urandom(8).hex()
        book_names.save(self.out / jid, [{"source": s, "target": t, "origin": "translation"} for s, t in names.items()],
                        source, target)
        self.series.place("", jid, self.sid)
        return jid

    def test_the_names_of_the_same_direction(self):
        from backend import main
        self.book({"Pluton": "Πλούτων", "Montrésor": "Μοντρεζόρ"}, "french", "greek")
        self.book({"Pluto": "Πλούτων"}, "english", "greek")
        self.book({"Pluton": "Πλούτωνας"}, "french", "greek")  # the book nearest before wins
        self.series.place("", "current", self.sid)
        wanted = {"Montrésor": "Μοντρεζόρ", "Pluton": "Πλούτωνας"}
        self.assertEqual(self.series.series_names("current", self.out, "french", "greek"), wanted)
        self.assertEqual(self.series.series_names("current", self.out, "fr", "el"), wanted)
        self.assertEqual(self.series.series_names("current", self.out, "english", "french"), {}, "another direction")
        self.assertEqual(self.series.series_terms("current", self.out), {"Pluto": "Πλούτων"}, "English -> Greek as before")
        with mock.patch.object(main, "OUTPUT_DIR", self.out):
            self.assertEqual(main._series_names("current", "french", "greek"), wanted)

    def test_told_to_the_ai_and_its_register_follows(self):
        from backend import book_names
        self.assertEqual(book_names.align_with_series("- Pluto -> Pluton (the cat)\n- the cellar -> la cave",
                                                      {"Pluto": "Plouton"}),
                         "- Pluto -> Plouton (the cat)\n- the cellar -> la cave")
        pages = [{"page": 1, "text": "Pluto slept by the fire, and the black cat was always with me. " * 6, "total": 1}]
        french = "Pluton dormait près du feu, et le chat noir était toujours avec moi. " * 6

        def run(target, answer):
            systems = []

            async def call(_content, _key, system, *_a, **_k):
                systems.append(system)
                return answer
            token = book_names.use_series_names({"Pluto": "Plouton", "Montresor": "Montrésor"})
            try:
                with tempfile.TemporaryDirectory() as td:
                    job = job_manager.create_job("", "book.docx", "docx")
                    try:
                        with mock.patch.object(ai_polisher, "_call_gemini_api", call), \
                                mock.patch("backend.parsers.parse_document", return_value=pages), \
                                mock.patch("backend.glossary.load_glossary", return_value={}):
                            asyncio.run(ai_polisher.translate_and_polish_direct_with_gemini(
                                job_id=job.job_id, file_path=str(Path(td) / "book.docx"), file_type="docx",
                                source_lang="english", target_lang=target, output_path=str(Path(td) / "out.txt"),
                                api_key=KEY, quota_behavior="fallback"))
                    finally:
                        job_manager._jobs.pop(job.job_id, None)
                        db_delete_job(job.job_id)
            finally:
                book_names.reset_series_names(token)
            return "\n".join(systems)
        told = run("french", french)
        self.assertIn("NAMES OF THIS SERIES", told)
        self.assertIn("- Pluto -> Plouton", told)
        self.assertNotIn("Montresor", told, "only the names this book has")
        greek = run("greek", "Ο Πλούτων κοιμόταν δίπλα στη φωτιά, και η μαύρη γάτα ήταν πάντα μαζί μου. " * 6)
        self.assertNotIn("NAMES OF THIS SERIES", greek, "English -> Greek: the Glossary carries them, as before")

    def test_a_book_keeps_its_names_and_your_corrections(self):
        from backend import book_names, main
        out = self.out / "book1"
        out.mkdir()
        (out / "book_original.txt").write_text("Pluto slept. Pluto ate. Pluto played by the fire.", encoding="utf-8")
        translated = "Pluton dormait. Pluton mangeait. Pluton jouait près du feu."
        (out / "book_translated_french.txt").write_text(translated, encoding="utf-8")
        book_names.record_dossier("- Pluto -> Pluton (the cat)\n- Montresor -> Montrésor", out)
        job = job_manager.create_job("", "book.txt", "txt")
        try:
            job_manager.update_job(job.job_id, source_lang="english", target_lang="french")
            with mock.patch("backend.glossary_learning.add") as suggest:
                main._learn_from_translation(job.job_id, out, comic=False)
                self.assertEqual([(n["source"], n["target"]) for n in book_names.load(out)["names"]],
                                 [("Pluto", "Pluton")], "the names the translation used (Montresor is not in it)")
                changes = main._learn_from_edit(job_manager.get_job(job.job_id), out, translated,
                                                translated.replace("Pluton", "Plouton"))
            self.assertFalse(suggest.called, "no Glossary suggestion: the Glossary is English <-> Greek")
            self.assertEqual(changes, [{"source": "Pluto", "before": "Pluton", "after": "Plouton"}])
            self.assertEqual(book_names.load(out)["names"], [{"source": "Pluto", "target": "Plouton", "origin": "edit"}])
            self.series.place("", job.job_id, self.sid)
            self.series.place("", "next", self.sid)
            with mock.patch.object(main, "OUTPUT_DIR", self.out):
                (self.out / job.job_id).mkdir()
                for f in out.iterdir():
                    shutil.copy(f, self.out / job.job_id / f.name)
                self.assertEqual(main._series_names("next", "english", "french"), {"Pluto": "Plouton"},
                                 "the next book of the series writes it as corrected")
        finally:
            job_manager._jobs.pop(job.job_id, None)
            db_delete_job(job.job_id)

    def test_names_of_any_direction(self):
        from backend.book_names import fits
        for src, dst, pair in (("Pluto", "Плутон", ("english", "russian")), ("Pluto", "Pluton", ("english", "french")),
                               ("Pluton", "Πλούτων", ("french", "greek")), ("Плутон", "Pluto", ("russian", "english"))):
            self.assertTrue(fits(src, dst, *pair), (src, dst, pair))
        for src, dst, pair in (("Edgar", "Edgar", ("english", "french")), ("Pluto", "Pluto", ("english", "russian")),
                               ("Πλούτων", "Pluton", ("french", "greek"))):
            self.assertFalse(fits(src, dst, *pair), (src, dst, pair))
        self.assertTrue(fits("Pluto", "Πλούτων", "english", "greek"), "English -> Greek as before")

    def test_a_french_comic_into_greek_goes_without_the_glossary(self):
        import pymupdf
        from backend import comic_translator as ct
        for source, used in (("french", False), ("english", True)):
            with pymupdf.open() as doc:
                page = doc.new_page(width=300, height=300)
                page.insert_text((40, 80), "Bonjour Pluton", fontsize=11)
                blocks = [b for b in page.get_text("blocks") if b[4].strip()]
                with mock.patch.object(ct, "_translate_with_retry", mock.AsyncMock(return_value="Γεια σου Πλούτων")), \
                        mock.patch.object(ct, "apply_glossary", side_effect=lambda t, *_a, **_k: t) as glossary:
                    asyncio.run(ct._translate_page_vector(page, ct._cluster_text_into_balloons(blocks), source, "greek",
                                                          ct._get_comic_font_path()))
            self.assertEqual(glossary.called, used, source)


class TestFreeEngine(Base):

    def test_codes_and_untranslated_answers(self):
        from backend import translator
        for lang, code in (("french", "fr"), ("de", "de"), ("Español", "es"), ("italian", "it"), ("portuguese", "pt"),
                           ("russian", "ru"), ("greek", "el"), ("english", "en"), ("klingon", "en")):
            self.assertEqual(translator._resolve_lang_code(lang, "en"), code, lang)
        self.assertTrue(translator._untranslated(english(1, 2), "x", "russian"))
        self.assertFalse(translator._untranslated(to_russian(english(1, 2)), "x", "russian"))
        self.assertFalse(translator._untranslated(to_french(english(1, 2)), "x", "french"))
        self.assertTrue(translator._untranslated("Ο καπετάνιος μέτρησε τις βάρκες στο λιμάνι.", "x", "french"))


FRAME = b"\xff\xf3\x64\xc4" + b"\x00" * 140


class TestVoices(Base):

    def test_every_language_has_voices_of_its_own(self):
        self.assertEqual(set(tts.VOICES), set(languages.LANGUAGES))
        for lang, voices in tts.VOICES.items():
            code = languages.code(lang)
            self.assertTrue(voices, lang)
            for label, voice in voices.items():
                self.assertTrue(voice.lower().startswith(code + "-"), (lang, voice))
                self.assertRegex(label, r"^\S+ \((Male|Female)(, \w+)?\)$")
                substitute = tts._FALLBACK_VOICES.get(voice)
                if substitute:
                    self.assertTrue(substitute.lower().startswith(code + "-"), (voice, substitute))
            if lang in languages.NEW:
                self.assertIn(code, tts._PREVIEW_TEXTS)
        self.assertEqual(tts._resolve_voice_code("fr", None), "fr-FR-DeniseNeural")
        self.assertEqual(tts._resolve_voice_code("russian", "Dmitry (Male)"), "ru-RU-DmitryNeural")
        self.assertEqual(tts._resolve_voice_code("greek", "Nestoras (Male)"), "el-GR-NestorasNeural", "as before")

    def narrate(self, text, language, voice_name, dialogue=None):
        spoken = []

        class Communicate:
            def __init__(self, text, voice, **_kw):
                self.text, self.voice = text, voice

            async def save(self, path):
                spoken.append((self.voice, self.text))
                Path(path).write_bytes(FRAME * 2)

        async def no_wait(*_a, **_k):
            await _sleep(0.002)

        with tempfile.TemporaryDirectory() as td:
            src, out = Path(td) / "book.txt", Path(td) / "book.mp3"
            src.write_text(text, encoding="utf-8")
            job = job_manager.create_job(str(src), "book.txt", "txt")
            try:
                with mock.patch.object(tts.edge_tts, "Communicate", Communicate), \
                        mock.patch.object(tts.asyncio, "sleep", no_wait):
                    asyncio.run(tts.generate_audiobook(
                        job_id=job.job_id, file_path=str(src), file_type="txt", language=language,
                        voice_name=voice_name, output_path=str(out), translated_text_path=str(src),
                        dialogue_voice=dialogue))
                return job_manager.get_job(job.job_id), spoken, out.exists()
            finally:
                job_manager._jobs.pop(job.job_id, None)
                db_delete_job(job.job_id)

    def test_dialogue_in_every_language_s_quotation_marks(self):
        for line in ("“Hello,” she said.", "„Hallo“, sagte sie.", "« Bonjour », dit-elle.", "— Hola, dijo ella.",
                     '"Hello," she said.'):
            segments = tts.split_into_voice_segments(f"The sea was calm.\n{line}\nThe boats came home.", "N", "D")
            self.assertEqual([v for _, v in segments], ["N", "D", "N"], line)

    def test_a_french_and_a_russian_audiobook(self):
        story = to_french(english(1, 12)) + "\n\n« Bonjour, capitaine », dit-elle.\n\n" + to_french(english(2, 12))
        job, spoken, made = self.narrate(story, "french", "Henri (Male)", dialogue="Denise (Female)")
        self.assertEqual((job.status, made), ("done", True), job.error)
        self.assertEqual({v for v, _ in spoken}, {"fr-FR-HenriNeural", "fr-FR-DeniseNeural"}, "narrator and dialogue")
        self.assertIn("le capitaine compta", " ".join(t for _, t in spoken))
        russian = "\n\n".join([SAMPLES["russian"]] * 12)  # no digits: every part is Cyrillic only
        job, spoken, made = self.narrate(russian, "ru", None)
        self.assertEqual((job.status, made), ("done", True), job.error)
        self.assertEqual({v for v, _ in spoken}, {"ru-RU-SvetlanaNeural"}, "the language's first voice")
        self.assertEqual(" ".join(t for _, t in spoken).count("чудовищной"), 12,
                         "every part read (live finding: a Russian voice was taken not to read Cyrillic)")
        self.assertNotIn("skipped", job.current_step or "")
        self.assertTrue(tts.is_speakable("Я не жду", "ru-RU-DmitryNeural"))
        self.assertFalse(tts.is_speakable("Я не жду", "en-US-AriaNeural"), "as before for the other voices")


_sleep = asyncio.sleep


class TestFiles(Base):

    def test_the_language_of_the_files(self):
        from backend import bilingual, epub_extras, exporter
        self.assertEqual([bilingual._lang_code(l) for l in ("french", "greek", "english", "russian", "x")],
                         ["fr", "el", "en", "ru", "en"])
        self.assertIsNone(epub_extras.entries(Path(tempfile.gettempdir()), "french"), "characters lists: Greek, English")
        with tempfile.TemporaryDirectory() as td:
            for lang, code, text in (("french", "fr", SAMPLES["french"]), ("russian", "ru", SAMPLES["russian"]),
                                     ("english", "en", SAMPLES["english"]), ("greek", "el", SAMPLES["greek"])):
                out = Path(td) / f"{lang}.epub"
                exporter.export_epub("\n\n".join([text] * 20), out, title=lang)
                opf = next(zipfile.ZipFile(out).read(n).decode("utf-8") for n in zipfile.ZipFile(out).namelist()
                           if n.endswith(".opf"))
                self.assertIn(f">{code}</dc:language>", opf, lang)
        self.assertEqual(exporter._contents_label(["Chapitre premier : le chat noir et la maison", "Chapitre deux : "
                                                   "le feu dans la maison et le mur qui reste debout", "Chapitre trois : "
                                                   "la cave et le mur de la maison qui est très vieille"] * 3),
                         "Table des matières")
        self.assertEqual(exporter._contents_label(["Глава первая", "Глава вторая"]), "Содержание")
        self.assertEqual(exporter._contents_label(["Chapter One", "Chapter Two"]), "Contents", "as before")
        self.assertEqual(exporter._contents_label(["Κεφάλαιο πρώτο", "Κεφάλαιο δεύτερο"]), "Περιεχόμενα", "as before")
        from backend.main import _bilingual_subtitle
        self.assertEqual(_bilingual_subtitle("french", "greek"), "Γαλλικά → Ελληνικά · δίγλωσση έκδοση")
        self.assertEqual(_bilingual_subtitle("russian", "english"), "Russian → English · bilingual edition")
        self.assertEqual(_bilingual_subtitle("english", "greek"), "Αγγλικά → Ελληνικά · δίγλωσση έκδοση", "as before")


# ===========================================================================
# Short lines left in the original language; French and Russian typography
# ===========================================================================

HEADING = "Copyright and Terms of Use for This Edition"
HEADING_FR = "Droits d'auteur et conditions d'utilisation de cette édition"


def direct_with_heading(call, source="english", target="french", heading=HEADING):
    """A page-based AI translation of two pages, the first opening with a heading; returns the text."""
    pages = [{"page": 1, "text": heading + "\n\n" + english(1, 3), "total": 2},
             {"page": 2, "text": english(2, 3), "total": 2}]
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "book.txt"
        job = job_manager.create_job("", "book.docx", "docx")
        try:
            with mock.patch.object(ai_polisher, "_call_gemini_api", call), \
                    mock.patch("backend.parsers.parse_document", return_value=pages), \
                    mock.patch("backend.glossary.load_glossary", return_value={}):
                asyncio.run(ai_polisher.translate_and_polish_direct_with_gemini(
                    job_id=job.job_id, file_path=str(Path(td) / "book.docx"), file_type="docx",
                    source_lang=source, target_lang=target, output_path=str(out), api_key=KEY,
                    quota_behavior="fallback"))
            return out.read_text(encoding="utf-8")
        finally:
            job_manager._jobs.pop(job.job_id, None)
            db_delete_job(job.job_id)


class TestCopiedLines(Base):
    """Live finding: a German copyright heading stayed in English; the batch checks catch passages of 25 words."""

    def test_finding_them(self):
        original = (f"=== PAGE 1 ===\nTHE BLACK CAT AND OTHER TALES\n{HEADING}\nEdgar Allan Poe\n"
                    f"{SAMPLES['english']}\nThe Black Cat and Other Tales")
        translated = (f"=== PAGE 1 ===\nLE CHAT NOIR ET AUTRES CONTES\n{HEADING}\nEdgar Allan Poe\n"
                      f"{SAMPLES['french']}\nTitre original : The Black Cat and Other Tales")
        self.assertEqual(ai_polisher.find_copied_lines(translated, original),
                         [HEADING, "Titre original : The Black Cat and Other Tales"],
                         "the heading, and a title kept on purpose (the repair keeps it); not the names")
        self.assertEqual(ai_polisher.find_copied_lines(
            "a casa de campo ficava perto do rio e as crianças brincavam no jardim a tarde toda",
            "la casa de campo estaba cerca del río y los niños jugaban en el jardín toda la tarde"), [],
            "Spanish -> Portuguese: shared words are no copy")
        self.assertTrue(ai_polisher.copied_segment(HEADING, HEADING))
        self.assertFalse(ai_polisher.copied_segment(HEADING_FR, HEADING))
        self.assertFalse(ai_polisher.copied_segment("Edgar Allan Poe", "Edgar Allan Poe"), "a name")

    def test_translated_again_in_place(self):
        asked = []

        async def call(content, _key, system, *_a, **_k):
            asked.append(system)
            if "was left in English" in system:
                return f"1. {HEADING_FR}"
            return to_french(body(content))  # the heading comes back as it was
        text = direct_with_heading(call)
        self.assertIn(HEADING_FR, text)
        self.assertNotIn(HEADING, text)
        self.assertEqual(sum(1 for s in asked if "was left in English" in s), 1, "one small request")

    def test_a_line_kept_on_purpose_stays(self):
        async def call(content, _key, system, *_a, **_k):
            if "was left in English" in system:
                return f"1. {HEADING}"
            return to_french(body(content))
        self.assertIn(HEADING, direct_with_heading(call))

    def test_english_to_greek_too(self):
        """Asked for after the new languages: English -> Greek gets the repair as well, before the Greek typography,
        which then applies to the repaired line too (straight quotation marks become «»)."""
        asked = []

        async def call(content, _key, system, *_a, **_k):
            asked.append(system)
            if "was left in English" in system:
                self.assertIn("Greek translation", system)
                return '1. Πνευματικά "δικαιώματα" και όροι χρήσης αυτής της έκδοσης'
            return LINE.sub(r"Το πρωί \1 ο καπετάνιος μέτρησε τις βάρκες στο ήσυχο λιμάνι πριν από το πρωινό.",
                            body(content))
        text = direct_with_heading(call, "english", "greek")
        self.assertEqual(sum(1 for s in asked if "was left in English" in s), 1, "one small request")
        self.assertNotIn(HEADING, text)
        self.assertIn("Πνευματικά «δικαιώματα» και όροι χρήσης αυτής της έκδοσης", text, "with the Greek typography")

    def test_greek_to_english_too(self):
        heading_el = "Πνευματικά δικαιώματα και όροι χρήσης αυτής της έκδοσης"
        asked = []

        async def call(content, _key, system, *_a, **_k):
            asked.append(system)
            if "was left in Greek" in system:
                return f"1. {HEADING}"
            return body(content)  # the English body stands for the translation; the Greek heading stays
        text = direct_with_heading(call, "greek", "english", heading=heading_el)
        self.assertEqual(sum(1 for s in asked if "was left in Greek" in s), 1, "one small request")
        self.assertNotIn(heading_el, text)
        self.assertIn(HEADING, text)

    def test_english_and_greek_kept_lines_stay(self):
        """A line the AI keeps on purpose (a title, a reference) stays, English -> Greek too; no further request."""
        asked = []

        async def call(content, _key, system, *_a, **_k):
            asked.append(system)
            if "was left in English" in system:
                return f"1. {HEADING}"
            return LINE.sub(r"Το πρωί \1 ο καπετάνιος μέτρησε τις βάρκες στο ήσυχο λιμάνι πριν από το πρωινό.",
                            body(content))
        self.assertIn(HEADING, direct_with_heading(call, "english", "greek"))
        self.assertEqual(sum(1 for s in asked if "was left in" in s), 1)

    def test_in_place_documents_too(self):
        from backend.ai_segment_translator import translate_segments_with_gemini
        sentence = SAMPLES["english"]

        async def call(content, _key, system, *_a, **_k):
            if "was left in English" in system:
                return f"1. {HEADING_FR}"
            return f"⟦1⟧ {HEADING}\n\n⟦2⟧ {SAMPLES['french']}"

        async def free(_t):
            raise AssertionError("the free engine is not needed")
        with mock.patch.object(ai_polisher, "_call_gemini_api", call):
            got = asyncio.run(translate_segments_with_gemini([HEADING, sentence], "english", "french", KEY,
                                                             fallback_translate=free))
        self.assertEqual(got[0], HEADING_FR)
        self.assertIn("récit", got[1])

    def test_in_place_documents_english_to_greek(self):
        from backend.ai_segment_translator import translate_segments_with_gemini
        heading_el = "Πνευματικά δικαιώματα και όροι χρήσης αυτής της έκδοσης"

        async def call(content, _key, system, *_a, **_k):
            if "was left in English" in system:
                return f"1. {heading_el}"
            return f"⟦1⟧ {HEADING}\n\n⟦2⟧ {SAMPLES['greek']}"

        async def free(_t):
            raise AssertionError("the free engine is not needed")
        with mock.patch.object(ai_polisher, "_call_gemini_api", call), \
                mock.patch("backend.glossary.load_glossary", return_value={}):
            got = asyncio.run(translate_segments_with_gemini([HEADING, SAMPLES["english"]], "english", "greek", KEY,
                                                             fallback_translate=free))
        self.assertEqual(got, [heading_el, SAMPLES["greek"]])


class TestTypography(Base):

    def test_french_spacing(self):
        from backend.typography import format_french_typography as fr
        nb = " "
        cases = {
            "Vraiment? Oui! Mais; non: si.": f"Vraiment{nb}? Oui{nb}! Mais{nb}; non{nb}: si.",
            "Il dit : « Bonjour » puis «Adieu».": f"Il dit{nb}: «{nb}Bonjour{nb}» puis «{nb}Adieu{nb}».",
            "« Vraiment ? »": f"«{nb}Vraiment{nb}?{nb}»",
            "Quoi ?! Fin :": f"Quoi{nb}?! Fin{nb}:",
            # never inside times, addresses, code, parentheses or emoticons
            "À 10:30, voir http://ex.fr?id=3 ou a=b;c (!) :)": "À 10:30, voir http://ex.fr?id=3 ou a=b;c (!) :)",
        }
        for given, wanted in cases.items():
            self.assertEqual(fr(given), wanted, given)
            self.assertEqual(fr(wanted), wanted, "idempotent")

    def test_russian_quotation_marks(self):
        from backend.typography import format_russian_quotes as ru
        self.assertEqual(ru('Он сказал: "Да", и ушёл.'), "Он сказал: «Да», и ушёл.")
        self.assertEqual(ru("Это “книга “в книге” внутри”."), "Это «книга „в книге“ внутри».")
        for left in ('Рост 5" и 7" дюймов', 'Уже «так» "и" так', '"Нет"сказал', 'Один "раз'):
            self.assertEqual(ru(left), left, "not unambiguous: as it is")

    def test_only_french_and_russian(self):
        from backend.typography import format_target_typography as typo
        for lang in ("english", "greek", "german", "spanish"):
            self.assertEqual(typo('He said: "Yes"? No!', lang), 'He said: "Yes"? No!', lang)
        self.assertIn(" ?", typo("Oui?", "fr"))
        self.assertEqual(typo('"Да"', "russian"), "«Да»")

    def test_applied_to_translations(self):
        text, _ = translate_direct(lambda t: to_french(t).replace("petit déjeuner.", "petit déjeuner ? « Oui ! »"))
        self.assertIn("déjeuner ? « Oui ! »", text)
        from backend.format_preserver import _postprocess_translated_fragment
        self.assertEqual(_postprocess_translated_fragment("Oui?", "french", glossary=False), "Oui ?")
        self.assertEqual(_postprocess_translated_fragment("Yes?", "english", glossary=False), "Yes?")
        from backend.comic_translator import sanitize_comic_dialogue
        self.assertEqual(sanitize_comic_dialogue("Quoi? Non!", "french"), "Quoi ? Non !")
        self.assertEqual(sanitize_comic_dialogue('"Нет!"', "russian"), "«Нет!»")


# ===========================================================================
# The page (Node)
# ===========================================================================

class TestPage(unittest.TestCase):

    def test_the_choices(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js not available in PATH")
        harness = r"""
const fs = require('fs'); const vm = require('vm'); const assert = require('assert');
class Select {
  constructor(id, keys) { this.id = id; this.options = []; this._value = ''; this.style = {}; this.dataset = {};
    keys.forEach((k) => this.appendChild({ value: k, textContent: k, disabled: false, hidden: false })); }
  get value() { return this._value; }
  set value(v) { this._value = this.options.some((o) => o.value === v) ? v : ''; }
  appendChild(o) { this.options.push(o); if (this.options.length === 1) this._value = o.value; }
  set innerHTML(_v) { this.options = []; this._value = ''; }
  get innerHTML() { return ''; }
  get selectedIndex() { return this.options.findIndex((o) => o.value === this._value); }
  set selectedIndex(i) { this._value = this.options[i] ? this.options[i].value : ''; }
  addEventListener() {}
}
const els = new Map();
function makeEl(id) {
  const el = { id, value: '', textContent: '', innerHTML: '', checked: false, disabled: false, dataset: {}, style: { display: '' },
    children: [], setAttribute() {}, getAttribute() {}, removeAttribute() {}, click() {}, remove() {},
    appendChild(c) { this.children.push(c); }, classList: { add() {}, remove() {}, contains: () => false, toggle() {} },
    closest: () => null, addEventListener() {}, querySelector: () => null, querySelectorAll: () => [] };
  return el;
}
for (const [id, keys] of [['tr-source-lang', ['english', 'greek']], ['tr-target-lang', ['english', 'greek']],
                          ['ab-lang-select', ['english', 'greek']], ['tr-audio-lang', ['english', 'greek']]]) {
  els.set(id, new Select(id, keys));
}
els.get('tr-target-lang').value = 'greek';
const getEl = (id) => { if (!els.has(id)) els.set(id, makeEl(id)); return els.get(id); };
let checked = []; const posted = []; let answer = {};
const toasts = [];
const ctx = vm.createContext({ console, setTimeout: () => 1, clearTimeout() {}, setInterval: () => 1, clearInterval() {},
  EventSource: class { close() {} }, FormData: class { append() {} }, Audio: class {}, URLSearchParams,
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} }, navigator: {},
  fetch: async (url, opts) => { posted.push([url, JSON.parse(opts.body)]); return { ok: answer.ok !== false,
    status: answer.ok === false ? 400 : 200, json: async () => answer.body || {} }; },
  window: { location: { origin: 'http://127.0.0.1:8000', protocol: 'http:', href: '' }, addEventListener() {} },
  document: { documentElement: { lang: 'el' }, getElementById: getEl, querySelector: () => null, hidden: false,
    querySelectorAll: (sel) => (sel === '#languages-checks input:checked' ? checked : []), addEventListener() {},
    createElement: (tag) => (tag === 'option' ? { value: '', textContent: '', disabled: false, hidden: false } : makeEl(tag)),
    body: { appendChild() {} } } });
vm.runInContext(fs.readFileSync('frontend/app.js', 'utf8'), ctx);
vm.runInContext(fs.readFileSync('frontend/languages.js', 'utf8'), ctx);
ctx.toast = (m, kind) => toasts.push([m, kind]);
const keys = (id) => els.get(id).options.map((o) => o.value);
(async () => {
  // English and Greek until the user chooses
  ctx.refreshLanguageSelects();
  assert.deepStrictEqual(keys('tr-source-lang'), ['english', 'greek']);
  assert.deepStrictEqual([els.get('tr-source-lang').value, els.get('tr-target-lang').value], ['english', 'greek']);
  // the settings name the user's languages: every choice offers them, in the registry's order
  ctx.applyGeminiKeyState({ enabled_languages: ['russian', 'english', 'greek', 'french'], has_gemini_key: true, gemini_api_keys: [] });
  for (const id of ['tr-source-lang', 'tr-target-lang', 'ab-lang-select']) {
    assert.deepStrictEqual(keys(id), ['english', 'greek', 'french', 'russian'], id);
  }
  assert.deepStrictEqual([els.get('tr-source-lang').value, els.get('tr-target-lang').value], ['english', 'greek'], 'kept');
  // a book in a language the user has not turned on: offered for it
  ctx.setLangs('german', 'greek');
  assert.ok(keys('tr-source-lang').includes('german'));
  assert.strictEqual(els.get('tr-source-lang').value, 'german');
  assert.ok(!keys('tr-target-lang').includes('german'), 'only where the book needs it');
  // the same language on both sides swaps them
  ctx.setLangs('french', 'greek');
  els.get('tr-target-lang').value = 'french';
  ctx.onTranslationLangChange('target');
  assert.deepStrictEqual([els.get('tr-source-lang').value, els.get('tr-target-lang').value], ['greek', 'french']);
  // an audiobook of a document in Spanish (not turned on): only Spanish, also after the settings arrive again
  vm.runInContext("state.voices = { spanish: { 'Dalia (Female, Mexico)': 'es-MX-DaliaNeural', 'Alvaro (Male)': 'es-ES-AlvaroNeural' } }", ctx);
  ctx.restrictAudiobookLanguage('spanish');
  assert.strictEqual(els.get('ab-lang-select').value, 'spanish');
  ctx.applyLanguageSettings({ enabled_languages: ['english', 'greek', 'french'] });
  const ab = els.get('ab-lang-select');
  assert.deepStrictEqual(ab.options.filter((o) => !o.disabled).map((o) => o.value), ['spanish']);
  // the voices' cards: from their labels
  const cards = getEl('ab-voice-grid').children.map((c) => c.innerHTML).join(' ');
  assert.ok(cards.includes('Dalia ♀ · Mexico') && cards.includes('👩'), cards);
  assert.ok(cards.includes('Alvaro ♂') && cards.includes('👨'), cards);
  // the 🌍 window: at least two
  checked = [{ value: 'french' }];
  await ctx.saveEnabledLanguages();
  assert.strictEqual(posted.length, 0);
  assert.strictEqual(toasts.pop()[1], 'error');
  checked = [{ value: 'english' }, { value: 'italian' }];
  answer = { body: { enabled_languages: ['english', 'italian'] } };
  await ctx.saveEnabledLanguages();
  const [url, sent] = posted.pop();
  assert.ok(url.endsWith('/api/settings'), url);
  assert.deepStrictEqual(sent, { enabled_languages: ['english', 'italian'] });
  assert.ok(keys('tr-target-lang').includes('italian'));
  assert.ok(toasts.pop()[0].includes('Αγγλικά, Ιταλικά'));
  // after a translation French -> Greek, the audiobook's choice: the book's two languages only
  const audio = els.get('tr-audio-lang');
  audio.value = 'english';
  ctx.setSelectLanguages(audio, ['greek', 'french'], false);
  assert.deepStrictEqual(audio.options.map((o) => o.value), ['greek', 'french']);
  // the user's request: a book in a language turned off asks; yes turns it on and keeps the book, no deletes it
  ctx.applyLanguageSettings({ enabled_languages: ['english', 'greek'] });
  const asked = []; const requests = [];
  ctx.fetch = async (url, opts = {}) => {
    const body = opts.body ? JSON.parse(opts.body) : null;
    requests.push([opts.method || 'GET', url, body]);
    return { ok: true, status: 200, json: async () => (body && body.enabled_languages ? { enabled_languages: body.enabled_languages } : {}) };
  };
  ctx.window.confirm = (q) => { asked.push(q); return true; };
  assert.strictEqual(await ctx.confirmBookLanguage({ job_id: 'j0', file_name: 'cat.docx', language_disabled: '' }), true);
  assert.strictEqual(asked.length, 0, 'a language turned on: nothing to ask');
  assert.ok(!requests.some(([m]) => m !== 'GET'), 'and nothing sent');
  assert.strictEqual(await ctx.confirmBookLanguage({ job_id: 'j1', file_name: 'chat.docx', language_disabled: 'french' }), true);
  assert.strictEqual(asked[0], 'Το «chat.docx» είναι στα Γαλλικά, που δεν είναι ενεργοποιημένα στις γλώσσες σας. '
    + 'Να ενεργοποιηθούν τα Γαλλικά και να φορτωθεί το βιβλίο;');
  const find = (m, end) => requests.filter(([rm, ru]) => rm === m && ru.endsWith(end)).pop() || [];
  const [postMethod, postUrl, postBody] = find('POST', '/api/settings');
  assert.ok(postMethod === 'POST' && postUrl.endsWith('/api/settings'), postUrl);
  assert.deepStrictEqual(postBody, { enabled_languages: ['english', 'greek', 'french'] });
  assert.ok(keys('tr-source-lang').includes('french'), 'offered from now on');
  ctx.window.confirm = (q) => { asked.push(q); return false; };
  assert.strictEqual(await ctx.confirmBookLanguage({ job_id: 'j2', file_name: 'hund.docx', language_disabled: 'german' }), false);
  const [delMethod, delUrl] = find('DELETE', '/api/jobs/j2');
  assert.ok(delMethod === 'DELETE' && delUrl.endsWith('/api/jobs/j2'), delUrl);
  assert.strictEqual(toasts.pop()[0], 'Το «hund.docx» δεν φορτώθηκε: τα Γερμανικά δεν ενεργοποιήθηκαν.');
  assert.ok(!keys('tr-source-lang').includes('german'));
  // a batch: asked once per language
  const answers = {};
  const n = asked.length;
  assert.strictEqual(await ctx.confirmBookLanguage({ job_id: 'j3', file_name: 'a.docx', language_disabled: 'italian' }, answers), false);
  assert.strictEqual(await ctx.confirmBookLanguage({ job_id: 'j4', file_name: 'b.docx', language_disabled: 'italian' }, answers), false);
  assert.strictEqual(asked.length, n + 1, 'once for the whole batch');
  assert.ok(find('DELETE', '/api/jobs/j3').length && find('DELETE', '/api/jobs/j4').length, 'both books deleted');
  // a batch: the books not loaded listed under the queue (refused by the server, or their language not turned on)
  ctx.finishBatchUpload(1, 3, [['kat.epub', 'Το «kat.epub» είναι σε γλώσσα που δεν υποστηρίζει το BookApp'],
                                ['a.docx', 'η γλώσσα του δεν ενεργοποιήθηκε']]);
  assert.strictEqual(getEl('tr-batch-upload').style.display, '');
  const listed = getEl('tr-batch-upload-text').innerHTML;
  assert.ok(listed.includes('Δεν ανέβηκαν') && listed.includes('<strong>kat.epub</strong>') && listed.includes('a.docx'), listed);
  ctx.finishBatchUpload(2, 2, []);
  assert.strictEqual(getEl('tr-batch-upload').style.display, 'none', 'nothing to say: hidden, as before');
  // the user's report: Russian, turned off, stayed chosen and a Russian voice read the book. Turned off: not kept
  ctx.applyLanguageSettings({ enabled_languages: ['english', 'greek', 'russian'] });
  ctx.setLangs('english', 'russian');
  vm.runInContext("state.tr.jobId = null;", ctx); vm.runInContext("state.ab.jobId = null;", ctx);
  ctx.restrictAudiobookLanguage(null);  // no book's language holds it
  els.get('ab-lang-select').value = 'russian';
  assert.strictEqual(els.get('ab-lang-select').value, 'russian');
  ctx.applyLanguageSettings({ enabled_languages: ['english', 'greek'] });
  assert.strictEqual(els.get('tr-target-lang').value, 'greek', 'the target goes back to Greek');
  assert.ok(!keys('tr-target-lang').includes('russian'), 'and Russian is no longer offered');
  assert.strictEqual(els.get('ab-lang-select').value, 'greek', 'no book in the Audiobook tab: Greek');
  // a loaded book keeps its own language as the source (and the audiobook its text's, which the server checks)
  vm.runInContext("state.tr.jobId = \'book-1\';", ctx);
  ctx.setLangs('french', 'greek');
  ctx.applyLanguageSettings({ enabled_languages: ['english', 'greek'] });
  assert.strictEqual(els.get('tr-source-lang').value, 'french', "the book's language stays its source");
  vm.runInContext("state.tr.jobId = null;", ctx);
  ctx.applyLanguageSettings({ enabled_languages: ['english', 'greek'] });
  assert.strictEqual(els.get('tr-source-lang').value, 'english', 'no book: English');
  // the server refuses an audiobook in another language than its text: the choice follows the text
  vm.runInContext("state.ab.jobId = \'book-2\';", ctx);
  getEl('ab-voice-selected').value = 'Svetlana (Female)';
  els.get('ab-lang-select').value = 'greek';
  ctx.fetch = async (url) => (url.endsWith('/api/audiobook')
    ? { ok: false, status: 409, json: async () => ({ detail: 'Το κείμενο είναι στα Αγγλικά, αλλά για το audiobook είχαν επιλεγεί τα Ελληνικά. Η γλώσσα άλλαξε στα Αγγλικά: διαλέξτε φωνή και πατήστε ξανά δημιουργία.', text_language: 'english' }) }
    : { ok: true, status: 200, json: async () => ({}) });
  ctx.showError = (prefix, msg) => toasts.push([msg, 'shown']);
  await ctx.startAudiobook();
  assert.strictEqual(els.get('ab-lang-select').value, 'english', "the choice follows the text's language");
  assert.ok(toasts.pop()[0].startsWith('Το κείμενο είναι στα Αγγλικά'), 'and the reason is shown');
  // their English
  const i18 = vm.createContext({ console, MutationObserver: class { observe() {} }, CustomEvent: class {},
    localStorage: { getItem: () => null, setItem() {} }, navigator: { language: 'el-GR' },
    document: { documentElement: {}, addEventListener() {}, querySelectorAll: () => [], dispatchEvent() {} },
    window: { alert() {}, confirm() { return true; }, prompt() {} }, NodeFilter: {} });
  vm.runInContext(fs.readFileSync('frontend/i18n.js', 'utf8') + ';globalThis.I18N = I18N;', i18);
  const en = (t) => i18.I18N.text(t, 'en');
  assert.strictEqual(en('Το «kat.epub» είναι σε γλώσσα που δεν υποστηρίζει το BookApp και δεν φορτώθηκε. Το BookApp '
    + 'μεταφράζει και αφηγείται Αγγλικά, Ελληνικά, Γαλλικά, Γερμανικά, Ισπανικά, Ιταλικά, Πορτογαλικά και Ρωσικά.'),
    '“kat.epub” is in a language BookApp does not support and was not loaded. BookApp translates and narrates '
    + 'English, Greek, French, German, Spanish, Italian, Portuguese and Russian.');
  assert.strictEqual(en('Το «chat.docx» είναι στα French, που δεν είναι ενεργοποιημένα στις γλώσσες σας. Να ενεργοποιηθούν τα French και να φορτωθεί το βιβλίο;'),
    '“chat.docx” is in French, which is not turned on among your languages. Turn on French and load the book?');
  assert.strictEqual(en('Το «hund.docx» δεν φορτώθηκε: τα German δεν ενεργοποιήθηκαν.'), '“hund.docx” was not loaded: German was not turned on.');
  assert.strictEqual(en('✅ Ενεργοποιήθηκαν τα French.'), '✅ French turned on.');
  assert.strictEqual(en('η γλώσσα του δεν ενεργοποιήθηκε'), 'its language was not turned on');
  assert.strictEqual(en('Το κείμενο είναι στα English, αλλά για το audiobook είχαν επιλεγεί τα Russian. Η γλώσσα άλλαξε στα English: διαλέξτε φωνή και πατήστε ξανά δημιουργία.'),
    'The text is in English, but Russian was chosen for the audiobook. The language was changed to English: choose a voice and press create again.');
  console.log('page ok');
})().catch((e) => { console.error(e); process.exit(1); });
"""
        with tempfile.TemporaryDirectory() as td:
            script = Path(td) / "page.js"
            script.write_text(harness, encoding="utf-8")
            res = subprocess.run([node, str(script)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", timeout=60)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("page ok", res.stdout)

    def test_the_page_has_the_choices_and_the_window(self):
        html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
        for needed in ('<select class="lang-select" id="tr-source-lang"', '<select class="lang-select" id="tr-target-lang"',
                       'id="languages-modal"', 'onclick="openLanguagesModal()"', 'src="languages.js?v='):
            self.assertIn(needed, html)
        self.assertNotIn("lang-warning", html, "a book in another language is refused now: no note under a file")
        self.assertLess(html.index('src="app.js?v='), html.index('src="languages.js?v='), "after app.js (langConfig)")
        i18n = (ROOT / "frontend" / "i18n.js").read_text(encoding="utf-8")
        for pair in ("['🇫🇷 Γαλλικά', '🇫🇷 French']", "['🌍 Γλώσσες', '🌍 Languages']", "['🇷🇺 Ρωσικά', '🇷🇺 Russian']"):
            self.assertIn(pair, i18n)


if __name__ == "__main__":
    unittest.main()
