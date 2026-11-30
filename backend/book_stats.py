"""
book_stats.py - 📊 The book at a glance: figures counted from the book's own text, on the server, with no Gemini
request (so they show as soon as a book is opened in Book Insights).

* how long it is: words, pages (an EPUB: chapters), different words;
* how long it takes: to read (about 230 words a minute) and to listen to (about 155 words a minute, the narration's
  normal pace);
* how much of it is dialogue: the lines that open with a dash and the text in quotation marks;
* the names that come back most often: words written with a capital in the middle of a sentence and never in lower
  case (a Greek name's forms, Ελένη / Ελένης, counted as one);
* how long each chapter is (the chapters of 📑 Chapter by chapter);
* a rough level of difficulty from the length of its sentences and words (for English also the Flesch reading ease).
"""

import re
import time
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

READING_WPM = 230    # silent reading of an adult
LISTENING_WPM = 155  # the narration's normal pace (Edge voices, "standard" style)
MAX_NAMES = 12
MAX_CHAPTERS = 120

_WORD_RE = re.compile(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*")
_DASH_LINE_RE = re.compile(r"^\s*[—–―]\s*\S|^\s*-\s+\S")
_QUOTED_RE = re.compile(r"“[^”\n]{1,600}”|\"[^\"\n]{1,600}\"|«[^»\n]{1,600}»")
_VOWELS_RE = re.compile(r"[aeiouy]+")

# common capitalised words that are no names (sentence openers after a quote or a dash, titles, days, months)
_NOT_NAMES = {
    "the", "and", "but", "then", "when", "what", "who", "why", "how", "where", "this", "that", "there", "they", "she",
    "his", "her", "you", "yes", "not", "now", "mr", "mrs", "miss", "sir", "lord", "lady", "god", "chapter", "part",
    "book", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday", "january", "february",
    "march", "april", "may", "june", "july", "august", "september", "october", "november", "december", "english",
    "και", "αλλά", "όταν", "τότε", "ναι", "όχι", "κεφάλαιο", "μέρος", "θεέ", "θεός", "κύριε", "κυρία", "κύριος",
}


def _strip_accents(s: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFD", s) if unicodedata.category(ch) != "Mn")


def _greek(text: str) -> bool:
    letters = [ch for ch in text[:20000] if ch.isalpha()]
    return sum(1 for ch in letters if "Ͱ" <= ch <= "Ͽ" or "ἀ" <= ch <= "῿") > 0.5 * max(len(letters), 1)


def _sentences(text: str, greek: bool) -> List[str]:
    """Sentences: they end with . ! ? … (and the Greek question mark ;) or at a paragraph's end."""
    ends = r"[.!?…;]" if greek else r"[.!?…]"
    out: List[str] = []
    for part in re.split(rf"(?<={ends})[\"'”»’)]*\s+|\n\s*\n", text):
        if not _WORD_RE.search(part):
            continue
        first = _WORD_RE.search(part).group(0)
        if out and first[:1].islower() and part.lstrip()[:1].isalpha():
            out[-1] += " " + part  # «"Where were you?" asked Nikos.» is one sentence
        else:
            out.append(part)
    return out


def _syllables(word: str) -> int:
    """English syllables, roughly: groups of vowels; a silent final e and a silent -ed not counted."""
    w = word.lower()
    count = len(_VOWELS_RE.findall(w))
    if count > 1 and w.endswith("e") and not w.endswith(("le", "ee")):
        count -= 1
    elif count > 1 and w.endswith("ed") and not w.endswith(("ted", "ded")):
        count -= 1
    return max(1, count)


def _duration(words: int, wpm: int) -> Dict[str, int]:
    minutes = max(1, round(words / wpm)) if words else 0
    return {"minutes": minutes, "hours": minutes // 60, "rest": minutes % 60}


def _letters(text: str) -> int:
    return sum(1 for ch in text if ch.isalpha())


def dialogue_share(text: str) -> float:
    """The share of the text's letters that are dialogue: lines that open with a dash, text in quotation marks. A
    quotation is looked for across the lines of its paragraph: a PDF breaks its lines inside a sentence."""
    total = _letters(text)
    if not total:
        return 0.0
    spoken = 0
    for para in re.split(r"\n\s*\n", text):
        rest = []
        for line in para.split("\n"):
            if _DASH_LINE_RE.match(line):
                spoken += _letters(line)
            else:
                rest.append(line)
        spoken += sum(_letters(q) for q in _QUOTED_RE.findall(" ".join(rest)))
    return min(1.0, spoken / total)


def frequent_names(text: str, greek: bool, limit: int = MAX_NAMES) -> List[Dict[str, Any]]:
    """[{name, count}] of the words written with a capital in the middle of a sentence and never in lower case, the
    most frequent first; the forms of one Greek name (Ελένη, Ελένης) are counted together under the most frequent."""
    from backend.book_insights import _name_key
    capital_mid: Dict[str, int] = {}
    total: Dict[str, int] = {}
    lower_seen: set = set()
    for sentence in _sentences(text, greek):
        words = _WORD_RE.findall(sentence)
        for k, w in enumerate(words):
            key = w.casefold()
            total[key] = total.get(key, 0) + 1
            if w[:1].islower():
                lower_seen.add(key)
            elif k > 0 and len(w) >= 3 and not w.isupper():
                capital_mid[w] = capital_mid.get(w, 0) + 1
    groups: Dict[str, Dict[str, int]] = {}
    mid: Dict[str, int] = {}
    for w, n in capital_mid.items():
        key = w.casefold()
        if key in lower_seen or _strip_accents(key) in _NOT_NAMES or key in _NOT_NAMES or re.match(r"i['’]", key):
            continue  # "I'm", "I'd", "I've": the capital of "I", not a name
        stem = _name_key(w)  # without accents, case ending or 's: one name in all its forms
        groups.setdefault(stem, {})[w] = total.get(key, n)
        mid[stem] = mid.get(stem, 0) + n
    found = []
    for stem, forms in groups.items():
        count = sum(forms.values())
        if count >= 3 and mid[stem] >= 2:
            found.append({"name": max(forms, key=forms.get), "count": count})
    found.sort(key=lambda f: (-f["count"], f["name"]))
    return found[:limit]


def difficulty(words: List[str], sentences: int, greek: bool) -> Dict[str, Any]:
    """A rough level: 'easy', 'medium' or 'demanding', from how long the sentences and words are. English gets its
    Flesch reading ease (higher is easier), in the scale's own bands: 80 and more is easy, 50 to 80 is "fairly easy"
    to "fairly difficult" (medium), below 50 difficult. Greek has no such standard formula, so only the lengths
    count there."""
    n = len(words)
    if not n or not sentences:
        return {"level": None}
    per_sentence = n / sentences
    letters = sum(len(w) for w in words) / n
    long_share = sum(1 for w in words if len(w) >= (9 if greek else 7)) / n
    out: Dict[str, Any] = {"words_per_sentence": round(per_sentence, 1), "letters_per_word": round(letters, 1),
                           "long_words": round(long_share * 100)}
    if greek:
        score = (per_sentence > 14) + (per_sentence > 22) + (long_share > 0.2)
        out["level"] = ("easy", "medium", "demanding", "demanding")[score]
    else:
        syllables = sum(_syllables(w) for w in words) / n
        flesch = 206.835 - 1.015 * per_sentence - 84.6 * syllables
        out["flesch"] = round(flesch)
        out["level"] = "easy" if flesch >= 80 else ("medium" if flesch >= 50 else "demanding")
    return out


def book_stats(pages: List[Tuple[int, str]], unit: str,
               chapters: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """The figures of a book from its pages (insights_more.extract_pages) and chapters (detect_chapters)."""
    from backend.book_insights import count_words, detect_language
    text = "\n\n".join(t for _, t in pages)
    words_found = _WORD_RE.findall(text)
    if not words_found:
        return {"available": False}
    greek = _greek(text)
    sentences = _sentences(text, greek)
    words = count_words(text)
    rows = []
    for c in (chapters or [])[:MAX_CHAPTERS]:
        piece = c.get("piece")
        rows.append({"n": c["n"], "title": c.get("title"), "first": c["first"], "last": c["last"],
                     "piece": list(piece) if piece else None, "words": count_words(c.get("text") or "")})
    lengths = [r["words"] for r in rows]
    return {
        "available": True,
        "language": detect_language(text),
        "unit": unit,
        "words": words,
        "pages": len(pages),
        "first_page": pages[0][0],
        "last_page": pages[-1][0],
        "different_words": len({w.casefold() for w in words_found}),
        "sentences": len(sentences),
        "reading": _duration(words, READING_WPM),
        "listening": _duration(words, LISTENING_WPM),
        "dialogue": round(dialogue_share(text) * 100),
        "names": frequent_names(text, greek),
        "difficulty": difficulty(words_found, len(sentences), greek),
        "chapters": rows,
        "chapters_total": len(chapters or []),
        "equal_parts": bool(rows) and all(r["title"] is None for r in rows),
        "chapter_words": {"min": min(lengths), "max": max(lengths), "average": round(sum(lengths) / len(lengths))}
        if lengths else None,
    }


_CACHE: Dict[str, Tuple[tuple, Dict[str, Any]]] = {}
_CACHE_MAX = 20


def stats_for(file_path: str, file_type: str) -> Dict[str, Any]:
    """book_stats of a document (pages and chapters as Book Insights reads them), kept per file version."""
    from pathlib import Path
    from backend.insights_more import detect_chapters, extract_pages, pdf_outline
    from backend.scan_reader import sidecar_path
    p = Path(file_path or "")
    side = sidecar_path(str(p))
    version = (p.stat().st_mtime if p.is_file() else 0, side.stat().st_mtime if side.exists() else 0)
    key = str(p.resolve()) if p.is_file() else str(p)
    cached = _CACHE.get(key)
    if cached and cached[0] == version:
        return cached[1]
    pages, unit = extract_pages(file_path, file_type)
    if not pages:
        result = {"available": False}
    else:
        result = book_stats(pages, unit, detect_chapters(pages, unit, pdf_outline(file_path, file_type)))
    result["made_at"] = time.time()
    if len(_CACHE) >= _CACHE_MAX:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[key] = (version, result)
    return result
