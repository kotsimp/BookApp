"""
glossary.py - Custom Terminology and Categorized Glossary Manager.
Provides regex-based boundary replacements for domain-specific terminology
with distinct categorization (Technical, Literary, General).
"""

import os
import json
import re
import time
import logging
import threading
import contextvars
from pathlib import Path
from typing import Dict, Any, Optional, List

logger = logging.getLogger(__name__)

CONFIG_DIR = Path(__file__).parent.parent / "config"
GLOSSARY_FILE = CONFIG_DIR / "glossary.json"
_glossary_lock = threading.RLock()

# Names one translation run adds to the Glossary while it runs: those of the earlier books of its series
# (backend/series.py). The user's own Glossary wins over them. English -> Greek, as the Glossary.
_JOB_TERMS: contextvars.ContextVar[Dict[str, str]] = contextvars.ContextVar("bookapp_job_terms", default={})


def use_job_terms(terms: Dict[str, str]) -> contextvars.Token:
    """For the translation running in this context (its tasks and threads inherit it)."""
    return _JOB_TERMS.set({k: v for k, v in (terms or {}).items() if isinstance(k, str) and isinstance(v, str)
                           and k.strip() and v.strip()})


def reset_job_terms(token: contextvars.Token) -> None:
    _JOB_TERMS.reset(token)

CATEGORIES_META: Dict[str, Dict[str, str]] = {
    "technical": {
        "name": "Τεχνικοί Όροι (Technical)",
        "icon": "💻",
        "description": "Πληροφορική, AI, Machine Learning, Data Science, Software Engineering",
    },
    "literary": {
        "name": "Λογοτεχνικοί Όροι (Literary)",
        "icon": "📚",
        "description": "Ποίηση, Πεζογραφία, Αφηγηματολογία, Ρητορικά Σχήματα, Δράμα",
    },
    "general": {
        "name": "Γενικοί / Προσαρμοσμένοι Όροι (General)",
        "icon": "⚙️",
        "description": "Υποδομές, Γενική Ορολογία, Προσαρμοσμένοι όροι χρήστη",
    },
}

DEFAULT_GENERAL_GLOSSARY: Dict[str, str] = {
    "Server Room": "Αίθουσα Διακομιστών (Server Room)",
    "server room": "αίθουσα διακομιστών",
    "File Server": "Διακομιστής Αρχείων (File Server)",
    "file server": "διακομιστής αρχείων",
    "in-house applications": "εσωτερικές εφαρμογές (in-house applications)",
    "In-house applications": "Εσωτερικές εφαρμογές (in-house applications)",
    "in house applications": "εσωτερικές εφαρμογές",
    "UPS": "Σύστημα Αδιάλειπτης Τροφοδοσίας (UPS)",
    "online double conversion": "online διπλής μετατροπής",
    "double conversion": "διπλής μετατροπής",
    "backup": "αντίγραφο ασφαλείας (backup)",
    "data loss": "απώλεια δεδομένων",
    "power outage": "διακοπή ρεύματος",
    "voltage fluctuations": "διακυμάνσεις τάσης",
}


def _read_raw_file() -> Dict[str, Any]:
    """Reads glossary file from disk, migrating legacy flat format if needed."""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not GLOSSARY_FILE.exists():
        raw = {
            "_version": 2,
            "categories": CATEGORIES_META,
            "terms": {
                "technical": {},
                "literary": {},
                "general": dict(DEFAULT_GENERAL_GLOSSARY),
            },
        }
        _write_raw_file(raw)
        return raw

    try:
        data = json.loads(GLOSSARY_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            # Check if this is the categorized v2 format
            if "terms" in data and isinstance(data["terms"], dict):
                return data

            # Legacy flat format: migrate into categorized structure
            logger.info("Migrating legacy flat glossary format to categorized v2 structure.")
            tech = {}
            lit = {}
            gen = {}
            for k, v in data.items():
                if k.startswith("_"):
                    continue
                # Simple heuristic if migrating old custom entries
                gen[k] = v

            migrated = {
                "_version": 2,
                "categories": CATEGORIES_META,
                "terms": {
                    "technical": tech,
                    "literary": lit,
                    "general": gen,
                },
            }
            _write_raw_file(migrated)
            return migrated
    except Exception as e:
        logger.warning(f"Could not read glossary file: {e}")
        try:  # the next saved term replaces the file: keep the user's copy first (as settings_manager does)
            GLOSSARY_FILE.with_name("glossary.json.corrupt").write_bytes(GLOSSARY_FILE.read_bytes())
        except OSError as copy_error:
            logger.warning(f"Could not back up the unreadable glossary: {copy_error}")

    return {
        "_version": 2,
        "categories": CATEGORIES_META,
        "terms": {
            "technical": {},
            "literary": {},
            "general": dict(DEFAULT_GENERAL_GLOSSARY),
        },
    }


def _write_raw_file(data: Dict[str, Any]) -> None:
    """Atomically writes categorized glossary structure to JSON file under lock."""
    with _glossary_lock:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        tmp_file = CONFIG_DIR / f"glossary_{os.getpid()}_{threading.get_ident()}.tmp"
        try:
            tmp_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            for attempt in range(4):
                try:
                    os.replace(tmp_file, GLOSSARY_FILE)
                    break
                except PermissionError:
                    if attempt == 3:
                        raise
                    time.sleep(0.05 * (attempt + 1))
        finally:
            if tmp_file.exists():
                try:
                    tmp_file.unlink(missing_ok=True)
                except Exception:
                    pass


# IT / infrastructure terms that must NEVER be auto-substituted into literary fiction, poetry, or comics
_IT_GENERAL_BLOCKLIST = frozenset({
    "server room", "file server", "in-house applications", "in house applications",
    "ups", "online double conversion", "double conversion", "backup", "data loss",
    "power outage", "voltage fluctuations",
})


def load_glossary(category: Optional[str] = None, style: Optional[str] = None) -> Dict[str, str]:
    """
    Loads glossary terms as a flat source->target dictionary.
    If category is specified ('technical', 'literary', 'general'), returns only that subset.
    If style is specified ('literature', 'poetry', 'audiobook', 'comic'), excludes technical/IT terms
    so DevOps/Kubernetes vocabulary cannot corrupt literary prose or dialogue.
    If neither is specified (or category is 'all'), merges all categories.
    """
    data = _read_raw_file()
    raw_terms = data.get("terms")
    terms_by_cat = raw_terms if isinstance(raw_terms, dict) else {}

    def _safe_cat(name: str) -> Dict[str, str]:
        val = terms_by_cat.get(name)
        return val if isinstance(val, dict) else {}

    if category and category.lower() not in ("all", "*"):
        cat_key = category.lower()
        if cat_key == "literature":
            cat_key = "literary"
        return dict(_safe_cat(cat_key))

    style_low = (style or "").lower()
    if style_low in ("literature", "audiobook", "poetry", "comic", "graphic_novel"):
        merged: Dict[str, str] = {}
        for k, v in _safe_cat("general").items():
            if k.lower() not in _IT_GENERAL_BLOCKLIST:
                merged[k] = v
        merged.update(_safe_cat("literary"))
        return _with_job_terms(merged)

    # Merge all categories (literary, general, technical)
    merged = {}
    for cat_name in ("literary", "general", "technical"):
        merged.update(_safe_cat(cat_name))
    return _with_job_terms(merged)


def _with_job_terms(merged: Dict[str, str]) -> Dict[str, str]:
    """The running translation's series names after the user's terms (which win, also against other capitals)."""
    extra = _JOB_TERMS.get()
    if not extra:
        return merged
    taken = {k.casefold() for k in merged}
    for k, v in extra.items():
        if k.casefold() not in taken:
            merged[k] = v
            taken.add(k.casefold())
    return merged


_DOSSIER_LINE_RE = re.compile(r"^(\s*(?:[-*•–]\s*|\d+[.)]\s+)?)(.+?)(\s*(?:->|→|=>)\s*)(.+?)\s*$")


def align_dossier(dossier: str, style: Optional[str] = None, target_lang: str = "greek") -> str:
    """The AI's register of names, with the Glossary's spelling (and the series') wherever they name the same
    thing: two rules for one name would leave the choice to the model. English -> Greek terms; for a translation into
    English the register runs Greek -> English, so the term is looked up by its Greek."""
    if not dossier:
        return dossier
    from backend import languages
    if languages.is_new(target_lang):  # the Glossary is English <-> Greek: no spelling of it for another language
        return dossier
    terms = load_glossary(style=style)
    if not terms:
        return dossier
    greek = (target_lang or "").lower() in ("greek", "el")
    by_source = ({k.casefold(): v for k, v in terms.items()} if greek
                 else {v.casefold(): k for k, v in terms.items()})
    lines = []
    for line in dossier.split("\n"):
        m = _DOSSIER_LINE_RE.match(line)
        if m:
            source = re.split(r"\s*[(\[]", m.group(2).strip().strip("*_`\"'«»“”‘’ "), maxsplit=1)[0].strip()
            wanted = by_source.get(source.casefold())
            if wanted:
                rest = m.group(4)
                old = re.split(r"\s*[(\[]|\s+[—–-]\s|[,;:/]", rest, maxsplit=1)[0].strip().strip("*_`\"'«»“”‘’ ")
                if old and old.casefold() != wanted.casefold():
                    line = m.group(1) + m.group(2) + m.group(3) + rest.replace(old, wanted)
        lines.append(line)
    return "\n".join(lines)


def load_categorized_glossary() -> Dict[str, Any]:
    """
    Returns full categorized glossary metadata, category list with item counts,
    and a structured list of terms for the UI table.
    """
    data = _read_raw_file()
    raw_terms = data.get("terms")
    terms_by_cat = raw_terms if isinstance(raw_terms, dict) else {}

    tech_terms = terms_by_cat.get("technical") if isinstance(terms_by_cat.get("technical"), dict) else {}
    lit_terms = terms_by_cat.get("literary") if isinstance(terms_by_cat.get("literary"), dict) else {}
    gen_terms = terms_by_cat.get("general") if isinstance(terms_by_cat.get("general"), dict) else {}

    total_count = len(tech_terms) + len(lit_terms) + len(gen_terms)

    categories_list = [
        {"id": "all", "name": "Όλοι οι Όροι (All)", "icon": "🌐", "count": total_count},
        {"id": "technical", "name": "Τεχνικοί Όροι (Technical)", "icon": "💻", "count": len(tech_terms)},
        {"id": "literary", "name": "Λογοτεχνικοί Όροι (Literary)", "icon": "📚", "count": len(lit_terms)},
        {"id": "general", "name": "Γενικοί / Προσαρμοσμένοι (General)", "icon": "⚙️", "count": len(gen_terms)},
    ]

    items: List[Dict[str, str]] = []
    # Add technical terms
    for src, tgt in tech_terms.items():
        items.append({"source": src, "target": tgt, "category": "technical"})
    # Add literary terms
    for src, tgt in lit_terms.items():
        items.append({"source": src, "target": tgt, "category": "literary"})
    # Add general terms
    for src, tgt in gen_terms.items():
        items.append({"source": src, "target": tgt, "category": "general"})

    return {
        "categories": categories_list,
        "counts": {
            "all": total_count,
            "technical": len(tech_terms),
            "literary": len(lit_terms),
            "general": len(gen_terms),
        },
        "terms": items,
        "flat": load_glossary(),
    }


def set_term(source: str, target: str, category: str = "general") -> Dict[str, str]:
    """
    Adds or updates a glossary term under the specified category.
    Removes the term from other categories to avoid conflicts.
    Returns the full updated flat glossary.
    """
    if not isinstance(source, str) or not source.strip():
        raise ValueError("Source term cannot be empty.")
    if not isinstance(target, str) or not target.strip():
        raise ValueError("Target term cannot be empty.")
    source = source.strip()
    target = target.strip()

    cat = (category or "general").lower()
    if cat not in CATEGORIES_META:
        cat = "general"

    with _glossary_lock:
        data = _read_raw_file()
        terms = data.get("terms")
        if not isinstance(terms, dict):
            terms = {}
            data["terms"] = terms
        for c_name in ("technical", "literary", "general"):
            if not isinstance(terms.get(c_name), dict):
                terms[c_name] = {}
            # If term existed elsewhere, remove it first
            if source in terms[c_name] and c_name != cat:
                del terms[c_name][source]

        terms[cat][source] = target
        _write_raw_file(data)
        return load_glossary()


def delete_term(source: str) -> Dict[str, str]:
    """
    Deletes a glossary term from whichever category it belongs to.
    Returns the full updated flat glossary.
    """
    if not isinstance(source, str) or not source.strip():
        return load_glossary()
    source = source.strip()
    with _glossary_lock:
        data = _read_raw_file()
        terms = data.get("terms")
        if not isinstance(terms, dict):
            return load_glossary()
        modified = False

        for c_name in ("technical", "literary", "general"):
            cat_dict = terms.get(c_name)
            if isinstance(cat_dict, dict) and source in cat_dict:
                del cat_dict[source]
                modified = True

        if modified:
            _write_raw_file(data)

        return load_glossary()


def _build_term_regex(term: str) -> re.Pattern:
    """
    Builds regex pattern supporting terms with leading/trailing non-word symbols (e.g. C++, .NET)
    including inside parentheses/quotes like '(.NET)', while refusing to match fragments inside
    hyphenated compounds (e.g. 'pod' inside 'pod-man', 'royalty' inside 'royalty-free').
    """
    escaped = re.escape(term)
    prefix = r"(?<![\w-])" if bool(re.search(r"^\w", term)) else r"(?<![\w.-])"
    suffix = r"(?![\w-])" if bool(re.search(r"\w$", term)) else r"(?![\w+#-])"
    flags = re.IGNORECASE if term.islower() else 0
    return re.compile(rf"{prefix}{escaped}{suffix}", flags)


def _is_english_citation_line(line: str) -> bool:
    """Detects English-language academic citation/bibliography lines that should not be partially glossary-patched."""
    s = line.strip()
    if len(s) < 25:
        return False
    latin_cnt = len(re.findall(r"[A-Za-z]", s))
    greek_cnt = len(re.findall(r"[\u0370-\u03ff]", s))
    if latin_cnt < 15 or latin_cnt < greek_cnt * 3:
        return False
    # Typical citation cues: year (1998) / 2004. / Journal / pp. / Vol. / et al. / doi / ISBN
    return bool(re.search(r"\b(?:19\d{2}|20\d{2})\b|\bet al\.|\bJournal\b|\bpp\.\s*\d|\bdoi:|:\s*\d+\s*[-–]\s*\d+", s))


def _apply_terms_single_pass(text: str, active_terms: list[tuple[str, str, re.Pattern]]) -> str:
    """
    Applies glossary terms idempotently without recursive double-substitution or regex-escape crashes:
    1. Protects already-substituted target phrases (e.g. 'Αίθουσα Διακομιστών (Server Room)') so
       repeated calls to apply_glossary() never nest parentheses.
    2. Replaces each match with an inert placeholder token first, then expands placeholders once at the end.
    3. Uses a lambda replacement so backslashes in target strings (e.g. 'C:\\temp', '\\1') never raise re.error.
    """
    placeholders: list[str] = []

    def _stash(value: str) -> str:
        idx = len(placeholders)
        placeholders.append(value)
        return f"\x00GLOSS_{idx}\x00"

    # Protect already-present parenthetical target strings so re-applying glossary is 100% idempotent
    for _, replacement, _ in active_terms:
        if "(" in replacement and replacement in text:
            text = text.replace(replacement, _stash(replacement))

    text_lower = text.lower()
    for term, replacement, pattern in active_terms:
        if term.lower() not in text_lower:
            continue
        def _repl(_, _rep=replacement):
            return _stash(_rep)
        new_text = pattern.sub(_repl, text)
        if new_text != text:
            text = new_text
            text_lower = text.lower()

    if placeholders:
        for idx in range(len(placeholders) - 1, -1, -1):
            text = text.replace(f"\x00GLOSS_{idx}\x00", placeholders[idx])
    return text


_GREEK_RE = re.compile(r"[Ͱ-Ͽἀ-῿]")
_TOKEN_SIGNS = ("://", "@", "www.", "/", "\\", "_", "`", "=", "<", ">", "#", "$")  # links, paths, code
_QUOTE_PAIRS = (("«", "»"), ("“", "”"), ("‘", "’"), ('"', '"'), ("`", "`"), ("*", "*"), ("(", ")"), ("[", "]"))


def _enclosed(line: str, start: int, end: int) -> bool:
    """Inside quotation marks, code, emphasis or brackets: a title, a quotation or an existing explanation."""
    before, after = line[:start], line[end:]
    for left, right in _QUOTE_PAIRS:
        if left == right:
            if before.count(left) % 2 and right in after:
                return True
        elif before.rfind(left) > before.rfind(right) and right in after:
            return True
    return False


def _gloss_of(replacement: str) -> str:
    """'πυρήνας λειτουργικού συστήματος (kernel)' -> 'πυρήνας λειτουργικού συστήματος'."""
    bare = re.sub(r"\s*\([^()]*\)\s*$", "", replacement).strip()
    if not bare or not _GREEK_RE.search(bare):
        return ""
    return bare.replace("(", "[").replace(")", "]")


def _in_translation(text: str, start: int, end: int, term: str, replacement: str, explained: set) -> Optional[str]:
    """
    What an English term left inside a finished translation becomes; None leaves it as it is.

    A Greek noun cannot take its place: its case and gender are unknown ("το kernel" is not "το πυρήνας"). So the
    word stays and its translation follows it once, in parentheses. Alone on its line it is replaced.
    """
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line = text[line_start:len(text) if line_end < 0 else line_end]
    a, b = start - line_start, end - line_start
    before, found, after = line[:a], line[a:b], line[b:]

    left_token = re.search(r"\S*$", before).group()
    right_token = re.match(r"\S*", after).group()
    if any(sign in left_token or sign in right_token for sign in _TOKEN_SIGNS):
        return None
    if re.search(r"\w[.:]$", before) or re.match(r"[.:]\w", after):
        return None  # kernel.org, report.backup, localhost:backup
    if not _GREEK_RE.search(before + after):
        alone = not re.search(r"[^\W\d_]", before + after) and not _enclosed(line, a, b)
        if not alone:
            return None  # an English sentence: a quotation, a citation, code
        return replacement[:1].upper() + replacement[1:] if found[:1].isupper() else replacement

    note = re.match(r"\s*\(([^()]*)\)", after)
    gloss = _gloss_of(replacement)
    key = term.lower()
    if note and gloss and note.group(1).strip() == gloss:
        explained.add(key)
    if note or _enclosed(line, a, b):
        return None
    if re.search(r"[A-Za-z][\w'’-]*[ \t]+$", before) or re.match(r"[ \t]+[A-Za-z]", after):
        return None  # part of a longer English phrase or name
    if term.islower():
        sentence_start = not before.strip(" \t-–—•") or re.search(r"[.!?;:][ \t]+$", before)
        capitals = re.findall(r"(?:^|\s)([A-Z])", found)
        if capitals and (len(capitals) > 1 or not sentence_start):
            return None  # capitals make it a name or a title
    elif " " not in replacement and not term.isupper() and term[:1].isupper():
        return replacement  # a name the user spells in Greek (Frodo -> Φρόντο): the article is already chosen
    if key in explained or not gloss or re.search(rf"(?<!\w){re.escape(term)}(?!\w)", gloss, re.IGNORECASE):
        return None
    explained.add(key)
    return f"{found} ({gloss})"


def _apply_to_translation(
    text: str, active_terms: list[tuple[str, str, re.Pattern]], explained: Optional[set] = None
) -> str:
    found = sorted(
        ((m.start(), m.end(), term, replacement)
         for term, replacement, pattern in active_terms for m in pattern.finditer(text) if m.end() > m.start()),
        key=lambda item: (item[0], -item[1]),
    )
    explained = set() if explained is None else explained
    out, done = [], 0
    for start, end, term, replacement in found:
        if start < done:
            continue  # inside a longer term
        changed = _in_translation(text, start, end, term, replacement, explained)
        out.append(text[done:start])
        out.append(text[start:end] if changed is None else changed)
        done = end
    out.append(text[done:])
    return "".join(out)


def apply_glossary(
    text: str,
    target_lang: str = "greek",
    category: Optional[str] = None,
    style: Optional[str] = None,
    translated: bool = False,
    explained: Optional[set] = None,
) -> str:
    """
    Applies glossary replacements to text using word-boundary substitutions.
    Sorted by term length descending so longer phrases match first.
    Includes fast substring pre-filtering for high performance across 1000+ terms.
    When style is literary/comic/audiobook/poetry, excludes technical/IT categories and skips
    English-only bibliographic citation lines.
    ``translated``: `text` is a finished Greek translation. Then English quotations, titles, links and code stay,
    and a term inside a Greek sentence is explained, not replaced (see _in_translation). Give the fragments of one
    document the same ``explained`` set, so that each term is explained once.
    """
    if not text or not isinstance(target_lang, str) or target_lang.lower() not in ("greek", "el"):
        return text

    glossary = load_glossary(category=category, style=style)
    if not glossary:
        return text

    # Sort terms by length descending to prevent sub-string overlap
    sorted_terms = sorted(glossary.keys(), key=len, reverse=True)
    full_lower = text.lower()
    active_terms = [
        (t, glossary[t], _build_term_regex(t))
        for t in sorted_terms
        if t and glossary.get(t) and t.lower() in full_lower
    ]
    if not active_terms:
        return text
    if translated:
        return _apply_to_translation(text, active_terms, explained)

    protect_citations = (style or "").lower() in ("literature", "audiobook", "poetry", "natural")
    if not protect_citations:
        return _apply_terms_single_pass(text, active_terms)

    out_lines = []
    for line in text.split("\n"):
        if _is_english_citation_line(line):
            out_lines.append(line)
            continue
        out_lines.append(_apply_terms_single_pass(line, active_terms))
    return "\n".join(out_lines)
