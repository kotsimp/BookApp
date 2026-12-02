"""
languages.py - The languages BookApp translates and narrates, in one place: their codes and names, how a text in
each is recognised, and which of them a user has turned on.

English and Greek were the app's two languages and keep every rule made for them (prompts, checks, the Glossary,
names, typography). French, German, Spanish, Italian, Portuguese and Russian (`NEW`) go both ways with any of the
others, in translation and audiobooks, with prompts and checks of their own. The Glossary, the names it learns and
the series' names stay English <-> Greek (`glossary_pair`).

Which languages the page offers is each user's choice (`enabled_languages`): with user accounts their own, kept in
data/auth.db; without, the server's one setting. English and Greek are on by default, so nothing changes until a
user turns another language on.
"""
import logging
import re
import time
from dataclasses import dataclass
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Language:
    key: str            # what the app stores and sends ("french")
    code: str           # ISO 639-1, for Google, MyMemory, EPUB and OPDS ("fr")
    name: str           # in English ("French")
    greek_name: str     # in Greek ("Γαλλικά")
    native: str         # in itself ("Français")
    flag: str
    script: str         # "latin", "greek" or "cyrillic"
    contents: str       # an e-book's table of contents
    typography: str     # the book conventions a translation into it follows (prompts of the new languages)


LANGUAGES: Dict[str, Language] = {l.key: l for l in (
    Language("english", "en", "English", "Αγγλικά", "English", "🇬🇧", "latin", "Contents", ""),
    Language("greek", "el", "Greek", "Ελληνικά", "Ελληνικά", "🇬🇷", "greek", "Περιεχόμενα", ""),
    Language("french", "fr", "French", "Γαλλικά", "Français", "🇫🇷", "latin", "Table des matières",
             "French book typography: « guillemets » with a non-breaking space inside them and before ; : ! ?; dialogue "
             "opened with « or with the em dash (—) as French novels do, one convention throughout; correct accents and "
             "cedillas, also on capitals (À, É, Ç)."),
    Language("german", "de", "German", "Γερμανικά", "Deutsch", "🇩🇪", "latin", "Inhalt",
             "German book typography: „Anführungszeichen“ (inner ‚…‘) for dialogue, one convention throughout; nouns "
             "capitalised; ß and umlauts; the comma rules of German (before dass, weil, der/die/das relative clauses)."),
    Language("spanish", "es", "Spanish", "Ισπανικά", "Español", "🇪🇸", "latin", "Índice",
             "Spanish book typography: dialogue with the em dash (—) as Spanish novels do, comillas « » (inner “ ”) for "
             "quotations; opening ¿ and ¡; correct accents and ñ."),
    Language("italian", "it", "Italian", "Ιταλικά", "Italiano", "🇮🇹", "latin", "Indice",
             "Italian book typography: dialogue in « » or with the em dash (—), one convention throughout; correct "
             "accents (è/é, perché, più, città)."),
    Language("portuguese", "pt", "Portuguese", "Πορτογαλικά", "Português", "🇵🇹", "latin", "Índice",
             "European Portuguese (Acordo Ortográfico de 1990) unless the book is Brazilian; dialogue with the em dash "
             "(—) as Portuguese novels do, « » for quotations; correct accents, cedillas and tildes."),
    Language("russian", "ru", "Russian", "Ρωσικά", "Русский", "🇷🇺", "cyrillic", "Содержание",
             "Russian book typography: «ёлочки» quotes (inner „…“), dialogue with the em dash (—) as Russian novels do; "
             "correct cases, verb aspect and agreement; names transcribed into Cyrillic by the established rules."),
)}
ORIGINAL = ("english", "greek")
NEW = tuple(k for k in LANGUAGES if k not in ORIGINAL)
DEFAULT_ENABLED = ORIGINAL
_ALIASES = {
    "en": "english", "eng": "english", "el": "greek", "ell": "greek", "gr": "greek", "gre": "greek",
    "fr": "french", "fra": "french", "fre": "french", "français": "french", "francais": "french",
    "de": "german", "deu": "german", "ger": "german", "deutsch": "german",
    "es": "spanish", "spa": "spanish", "español": "spanish", "espanol": "spanish", "castellano": "spanish",
    "it": "italian", "ita": "italian", "italiano": "italian",
    "pt": "portuguese", "por": "portuguese", "português": "portuguese", "portugues": "portuguese",
    "pt-pt": "portuguese", "pt-br": "portuguese",
    "ru": "russian", "rus": "russian", "русский": "russian",
    "ελληνικά": "greek", "αγγλικά": "english",
}


def normalize(lang: Optional[str]) -> Optional[str]:
    """The registry's key for a key, code or name ("fr", "Français", "french" -> "french"), or None."""
    v = (lang or "").strip().lower()
    return v if v in LANGUAGES else _ALIASES.get(v)


def info(lang: Optional[str]) -> Optional[Language]:
    key = normalize(lang)
    return LANGUAGES.get(key) if key else None


def code(lang: Optional[str], default: str = "en") -> str:
    found = info(lang)
    return found.code if found else default


def name(lang: Optional[str]) -> str:
    """In English ("French"); an unknown one as given."""
    found = info(lang)
    return found.name if found else (lang or "").strip().title()


def greek_name(lang: Optional[str]) -> str:
    found = info(lang)
    return found.greek_name if found else (lang or "").strip().title()


def script(lang: Optional[str]) -> str:
    found = info(lang)
    return found.script if found else "latin"


def is_new(lang: Optional[str]) -> bool:
    """French, German, Spanish, Italian, Portuguese or Russian: the prompts and checks made for them, not English's."""
    return normalize(lang) in NEW


def involves_new(*langs: Optional[str]) -> bool:
    return any(is_new(l) for l in langs)


def glossary_pair(source_lang: Optional[str], target_lang: Optional[str]) -> bool:
    """The Glossary (English -> Greek), the names it learns and the series' names belong to English <-> Greek work:
    never to a translation from or into another language."""
    return not involves_new(source_lang, target_lang)


def catalogue() -> List[Dict[str, str]]:
    """The languages for the page, in the order it lists them."""
    return [{"key": l.key, "code": l.code, "name": l.name, "greek_name": l.greek_name, "native": l.native,
             "flag": l.flag} for l in LANGUAGES.values()]


# ---------------------------------------------------------------------------
# Which language a text is in
# ---------------------------------------------------------------------------

_GREEK_RE = re.compile(r"[Ͱ-Ͽἀ-῿]")
_CYRILLIC_RE = re.compile(r"[Ѐ-ӿ]")
_LATIN_RE = re.compile(r"[A-Za-zÀ-ɏ]")
_WORD_RE = re.compile(r"[a-zà-öø-ÿœæ]+(?:['’][a-zà-öø-ÿ]+)?")

# The most frequent words of each Latin-script language, chosen to tell them apart
_STOPWORDS: Dict[str, frozenset] = {k: frozenset(v.split()) for k, v in {
    "english": "the and of to in that is was he it for with as his on be at by had not are but from or have an "
               "they which you were her she there been all we their this would what when him my me",
    "french": "le la les des du et est une que qui dans pas pour sur ce il elle je ne au aux avec son sa ses se plus "
              "mais nous vous était lui cette tout comme été ont sont leur cela où même",
    "german": "der die das und ist nicht ich sie es ein eine zu den mit von dem auf für sich auch war wie aber dass er "
              "wir ihr noch nach bei aus wenn nur hat sind wurde einen über",
    "spanish": "el los las que y en un una es por con no para del lo como su al pero más ya fue era le sus muy sin sobre "
               "también este esta hay está todo cuando él",
    "italian": "il lo gli di che è un una per non con del della si sono ma come anche più nel nella questo questa era ha "
               "ho alla dei delle gli loro aveva essere",
    "portuguese": "os as que do da em um uma para com não é por na no mais como mas ao dos das ele ela foi era seu sua "
                  "também já nos às pelo pela está",
}.items()}


def _word_scores(text: str) -> tuple:
    words = _WORD_RE.findall((text or "").lower())
    n = max(len(words), 1)
    return {lang: sum(1 for w in words if w in stop) / n for lang, stop in _STOPWORDS.items()}, len(words)


def reads_as(text: str, lang: Optional[str], other: Optional[str]) -> bool:
    """Whether a text is clearly in `lang` and not in `other` (two Latin-script languages): 60 words or more, and the
    most frequent words of `lang` at least 4 % of them and twice as common as `other`'s. For the checks that refuse an
    answer left in the source language: on The Black Cat in six languages it never said so of a correct translation
    (0 of 6,000 passages of 60 words, also Spanish / Portuguese / Italian) and missed about one passage in 70 left
    untranslated (the copied-prose check catches most of those). detect() takes its best guess instead, and defaults to
    English: right for a whole text, too eager for a short answer (Portuguese taken for Spanish in 8 % of 25 words)."""
    a, b = normalize(lang), normalize(other)
    if a not in _STOPWORDS or b not in _STOPWORDS or a == b:
        return False
    scores, n = _word_scores(text)
    return n >= 60 and scores[a] >= 0.04 and scores[a] >= 2 * scores[b]


def script_counts(text: str) -> Dict[str, int]:
    body = re.sub(r"={3,}\s*PAGE\s+\d+\s*={3,}", " ", text or "")
    return {"greek": len(_GREEK_RE.findall(body)), "latin": len(_LATIN_RE.findall(body)),
            "cyrillic": len(_CYRILLIC_RE.findall(body))}


def detect(text: str) -> Optional[str]:
    """The language of a text: Greek and Russian by their alphabets, the Latin-script languages by their most
    frequent words. English unless another language is clearly ahead (a short or mixed text stays English, as the app
    always took it); None when there are no letters."""
    sample = (text or "")[:20000]
    counts = script_counts(sample)
    if not any(counts.values()):
        return None
    if counts["greek"] >= max(counts["latin"], counts["cyrillic"]):
        return "greek"
    if counts["cyrillic"] > counts["latin"]:
        return "russian"
    words = _WORD_RE.findall(sample.lower())
    if len(words) < 20:
        return "english"
    scores = {lang: sum(1 for w in words if w in stop) / len(words) for lang, stop in _STOPWORDS.items()}
    best = max(scores, key=scores.get)
    if best != "english" and scores[best] >= 0.08 and scores[best] >= 1.5 * scores["english"]:
        return best
    return "english"


# ---------------------------------------------------------------------------
# A text in a language BookApp does not support (a warning at upload)
# ---------------------------------------------------------------------------

# The most frequent words of languages BookApp does not translate, only to recognise them; words that are also frequent
# in the eight languages ("de", "la", "in", "per", "su", "din" ...) are left out
_OTHER_STOPWORDS: Dict[str, frozenset] = {k: frozenset(v.split()) for k, v in {
    "dutch": "het een van ik je dat niet zijn op aan met voor maar hij zij ook als er wat nog bij uit naar heeft hebben "
             "worden werd zou kan geen dan wel deze dit mijn ze wordt tot door",
    "afrikaans": "het nie ek om te wat op hy sy vir maar ons hulle word kan sal aan ook",
    "frisian": "fan yn mei foar wurde binne hawwe syn ek wêze net hy",
    "luxembourgish": "vun fir ass huet wéi eng engem awer gëtt sinn dës kënnen net och mat",
    "swedish": "och att det som är på av med till inte har jag var om så han hon ett vi kan sig från vid eller när "
               "efter skulle också",
    "danish_norwegian": "og det som er på af av med til ikke har jeg var om så han hun vi kan sig fra ved eller når "
                        "efter skulle også",
    "finnish": "ja ei että oli hän mutta kun niin ole tai kuin sitä nyt mitä vain ovat olen minä sen hänen myös joka "
               "kanssa sitten vielä jos tämä",
    "estonian": "ja ei see oli ta kui aga ka mis või siis nii oma tema nagu veel kes mida pole olen seda selle",
    "hungarian": "az és hogy nem egy meg van csak már mint ez még volt mert vagy azt sem lesz itt minden pedig nagyon "
                 "után amit aki",
    "catalan": "els dels als amb és són però més hi seva seu seus seves aquest aquesta aquests aquestes aquell aquella "
               "també fins pel pels molt mateix perquè quan jo ells elles sóc som tots totes segons després encara "
               "doncs sense cap res",
    "galician": "unha unhas coa coas polo pola polos polas tamén xa moi isto iso aquilo cando dende ningún ningunha "
                "algunha facer teñen hai",
    "indonesian_malay": "yang dan ini itu dengan untuk tidak dari dalam akan pada ke ada saya ia mereka kami kita sudah "
                        "juga atau bisa lebih karena oleh seperti telah",
    "tagalog": "ang ng mga ay ko ako niya siya hindi ito kung kay naman lang nang mo kanyang kaniyang",
    "swahili": "ya wa kwa ni katika za kuwa hiyo hii huo yake alikuwa sana lakini pia kama mimi wewe yeye",
    "haitian": "ak nan pou yo nou mwen gen yon lè kote konsa tankou",
    "albanian": "të në dhe një për është nga që ka nuk por kjo ky ishte janë kur edhe tij saj atë",
    "latin": "cum quod sed ut ex quae esse sunt enim autem etiam atque nec erat hoc ab quam neque vel eius ad omnes "
             "omnibus ac aut ita sive quoque",
    "irish": "agus ag bhí ní ina aon ach chun nach seo atá dó uirthi air orthu acu",
    "polish": "nie się że jest jak ale tak już jego przez od był była dla mnie tylko jej może",
    "czech_slovak": "je že ve jsem ale jak tak jeho jako pro už jen bylo byl když které který není jsou",
    "south_slavic": "je za od kao što ali sam ga ili iz kad nije bio bila jer samo",
    "romanian": "și în cu nu că pe din este mai sau fost care lui fi acest această sunt foarte",
    "turkish": "ve bir bu için ile çok gibi daha olan ama sonra kadar her şey ben sen onun değil diye",
    "basque": "eta ez bat ere zen dira baina hori izan zuen bere dute",
    "welsh": "yn ac mae wedi bod fel gan ond hefyd roedd",
}.items()}
# Latin letters none of the eight languages writes (Polish, Czech, Turkish, Romanian, Hungarian, Nordic, Baltic,
# Maltese, Esperanto; Vietnamese: U+1EA0-U+1EF9), and Cyrillic letters Russian does not (Ukrainian, Belarusian,
# Serbian, Macedonian, Kazakh ...)
_OTHER_LATIN = frozenset("ąćęłńśźżčďěňřšťůžğışţșțăőűåøāēīūģķļņėįųðþđơưĉĝĥĵŝŭľĺŕħġċ")
_OTHER_CYRILLIC = frozenset("іїєґўјљњћђџѓќѕәғқңөұүһ")
_ANY_WORD_RE = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)?")
_SENTENCE_MARK_RE = re.compile(r"[.,;:!?»”)](?=\s)")


def unsupported(text: str) -> bool:
    """Whether a text is in a language BookApp does not support (unsupported_reason says on which evidence)."""
    return unsupported_reason(text) is not None


# The evidence an upload is refused on. The last kind ("prose": almost none of the eight's frequent words) is also what
# a PDF with an unreadable text layer looks like, or English made of short phrases ("Plain digital text." again and
# again): such a book is loaded, as before (an unreadable layer is read from the page images by the AI translation).
CLEAR_EVIDENCE = ("script", "cyrillic", "words", "letters")


def unsupported_reason(text: str) -> Optional[str]:
    """Whether a text is clearly in a language BookApp does not support (Dutch, Polish, Ukrainian, Arabic, Chinese
    ...), and on which evidence ("script", "cyrillic", "words", "letters", "prose"), or None. detect() still names the
    closest of the eight (Dutch -> English, Ukrainian -> Russian). Only on clear evidence:
    another alphabet; Cyrillic with letters Russian does not write (or Bulgarian's ъ without ы); Latin letters none of
    the eight writes; another language's most frequent words (at least 4 of them, and at least half as common as the
    closest of the eight's); or prose with almost none of the eight's frequent words. Measured on the Universal
    Declaration of Human Rights in 300 languages and the European Parliament's proceedings: never said of a text in
    the eight (0 of 4,100 passages of 1,000 to 12,000 characters, also English full of Polish names, program code, a
    parts list and Russian in its spelling before 1918); said of 51 of 59 major other languages (not of a few close
    to the eight: Galician, Occitan, Corsican, Asturian, Sardinian, Friulian, Walloon, Breton) and of Danish, Dutch,
    Finnish and Swedish in 198 of 200 passages of 1,000 characters. Also said of a PDF whose text is unreadable."""
    text = (text or "")[:20000]
    latin = greek = cyrillic = other = latin_other = cyr_other = cyr_y = cyr_hard = cyr_old = 0
    for ch in text:
        if not ch.isalpha():
            continue
        c, o = ch.lower(), ord(ch)
        if ch.isascii() or 0xC0 <= o <= 0x24F or 0x1E00 <= o <= 0x1EFF:
            latin += 1
            if c in _OTHER_LATIN or "ạ" <= c <= "ỹ":
                latin_other += 1
        elif 0x370 <= o <= 0x3FF or 0x1F00 <= o <= 0x1FFF:
            greek += 1
        elif 0x400 <= o <= 0x52F:
            cyrillic += 1
            if c in _OTHER_CYRILLIC:
                cyr_other += 1
            elif c == "ы":
                cyr_y += 1
            elif c == "ъ":
                cyr_hard += 1
            elif c in "ѣѳѵ":
                cyr_old += 1
        else:
            other += 1  # Arabic, Hebrew, Chinese, Japanese, Korean, Devanagari, Armenian, Georgian ...
    letters = latin + greek + cyrillic + other
    if letters < 300:
        return None
    if other >= 0.5 * letters:
        return "script"
    if greek >= max(latin, cyrillic):
        return None
    if cyrillic > latin:
        if cyr_old >= 0.001 * cyrillic:  # Russian in its spelling before 1918 (ѣ, і)
            return None
        other_cyrillic = cyr_other >= 0.005 * cyrillic or \
            (cyrillic >= 500 and cyr_y < 0.002 * cyrillic and cyr_hard >= 0.008 * cyrillic)  # Bulgarian
        return "cyrillic" if other_cyrillic else None
    words = [w.lower() for w in _ANY_WORD_RE.findall(text)]
    n = len(words)
    if n < 60:
        return None
    ours = max(sum(1 for w in words if w in stop) for stop in _STOPWORDS.values()) / n
    unique = set(words)
    theirs = max((sum(1 for w in words if w in stop) / n for stop in _OTHER_STOPWORDS.values()
                  if len(unique & stop) >= 4), default=0.0)
    if (theirs >= 0.08 and theirs >= 2 * ours) or (theirs >= 0.045 and theirs >= 0.5 * ours):
        return "words"
    if latin_other >= 0.015 * latin and ours < 0.10:
        return "letters"
    if n >= 150 and ours < 0.03 and len(_SENTENCE_MARK_RE.findall(text)) >= n / 40:
        return "prose"
    return None


# ---------------------------------------------------------------------------
# The languages a user turned on
# ---------------------------------------------------------------------------

_SETTING = "enabled_languages"


def _owner() -> Optional[str]:
    """None: the server's one setting (accounts off). Otherwise the signed-in user ("" when nobody is)."""
    from backend import auth
    if not auth.is_enabled():
        return None
    from backend.request_context import current_user_id
    return current_user_id() or ""


def _clean(langs) -> List[str]:
    wanted = {normalize(str(l)) for l in (langs or [])}
    return [k for k in LANGUAGES if k in wanted]  # the registry's order


def enabled_languages() -> List[str]:
    """The languages the page offers this user: English and Greek until they choose."""
    owner = _owner()
    try:
        if owner is None:
            from backend.settings_manager import load_settings
            stored = load_settings().get(_SETTING)
        elif not owner:
            stored = None
        else:
            from backend import auth
            with auth._db() as c:
                row = c.execute("SELECT enabled FROM user_languages WHERE user_id = ?", (owner,)).fetchone()
            stored = row["enabled"].split(",") if row else None
    except Exception as e:  # never stops the page: the defaults
        logger.warning(f"Enabled languages not read: {e}")
        stored = None
    chosen = _clean(stored) if isinstance(stored, (list, tuple)) else []
    return chosen if len(chosen) >= 2 else list(DEFAULT_ENABLED)


def set_enabled_languages(langs) -> List[str]:
    """Saves the user's choice: at least two languages of the registry (a translation needs two)."""
    unknown = [l for l in (langs or []) if not normalize(str(l))]
    if unknown:
        raise ValueError(f"Άγνωστη γλώσσα: {unknown[0]}.")
    chosen = _clean(langs)
    if len(chosen) < 2:
        raise ValueError("Ενεργοποιήστε τουλάχιστον δύο γλώσσες: μια μετάφραση χρειάζεται δύο.")
    owner = _owner()
    if owner is None:
        from backend.settings_manager import _settings_lock, load_settings, save_settings
        with _settings_lock:
            s = load_settings()
            s[_SETTING] = chosen
            save_settings(s)
        return chosen
    if not owner:
        raise ValueError("Οι γλώσσες είναι ρύθμιση του χρήστη που έχει συνδεθεί.")
    from backend import auth
    with auth._db() as c:
        c.execute("INSERT INTO user_languages (user_id, enabled, updated_at) VALUES (?, ?, ?) "
                  "ON CONFLICT(user_id) DO UPDATE SET enabled = excluded.enabled, updated_at = excluded.updated_at",
                  (owner, ",".join(chosen), time.time()))
    return chosen
