"""
glossary_learning.py - The Glossary learns from the user's translations: suggestions to accept or dismiss.

After each translation, the names it used (backend/book_names.py) are offered for the Glossary, so the next books
write them the same way; a name the user wrote another way in the editor (✏️ Review & Edit) is offered with the new
spelling. Nothing goes into the Glossary unless the user accepts it, because the Glossary serves every book (and, with
user accounts, every user).

data/glossary_suggestions.json, by user id ("" with accounts off):
  {owner: {"items": {source casefolded: {"source", "target", "origin", "books": {job_id: title}, "seen",
                                         "ordinary_word", "checked": target, "doubt": {"reason", "better"}}},
           "dismissed": {source casefolded: target}}}

A suggestion is marked when the Glossary already writes the name another way (`glossary`), or when the name is also
an ordinary English word of the book ("Will", "Hope", "Mark"): a Glossary rule would then apply to the word too.
After a translation into Greek, the suggestions not checked yet go to Gemini in one light request (check_suggestions);
a Greek form that does not look right ("Perverseness" -> "Περνερσότητα") gets a `doubt`: the reason and a better form.
The user's own corrections and the Greek of a Greek original are never questioned. All of these are left out of
"accept all".
"""

import json
import logging
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

STORE = Path(__file__).resolve().parent.parent / "data" / "glossary_suggestions.json"
_lock = threading.RLock()
MAX_ITEMS = 500
MAX_DISMISSED = 2000


def _load() -> Dict[str, Any]:
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as e:
        from backend.series import keep_unreadable
        logger.warning(f"glossary_suggestions.json unreadable, starting empty (a copy is kept as .corrupt): {e}")
        keep_unreadable(STORE)
        return {}


def _save(data: Dict[str, Any]) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_name(f".{STORE.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, STORE)
    finally:
        tmp.unlink(missing_ok=True)


def _mine(data: Dict[str, Any], owner: str) -> Dict[str, Any]:
    mine = data.get(owner or "")
    if not isinstance(mine, dict):
        mine = {}
        data[owner or ""] = mine
    for key in ("items", "dismissed"):
        if not isinstance(mine.get(key), dict):
            mine[key] = {}
    mine["items"] = {k: v for k, v in mine["items"].items() if isinstance(v, dict)}
    for item in mine["items"].values():
        if not isinstance(item.get("books"), dict):
            item["books"] = {}
    mine["dismissed"] = {k: v for k, v in mine["dismissed"].items() if isinstance(v, str)}
    return mine


def _glossary_lookup() -> Dict[str, Tuple[str, str]]:
    """{source casefolded: (source, target)} of the user's Glossary, every category: without the names a running
    translation borrows from its series (learning runs at the end of that translation)."""
    from backend import glossary
    token = glossary.use_job_terms({})
    try:
        return {k.casefold(): (k, v) for k, v in glossary.load_glossary(category="all").items()}
    finally:
        glossary.reset_job_terms(token)


def ordinary_words(english_text: str) -> set:
    """The words the English text also writes in small letters ("will", "hope"): names that are words too."""
    return {w for w in re.findall(r"(?<![\w'’-])([a-z][a-z'’-]*)(?![\w'’-])", english_text or "")}


def add(owner: str, pairs: Iterable[Tuple[str, str, str]], job_id: str, title: str, english_text: str = "") -> int:
    """Offers (English, Greek, origin) pairs from one book; returns how many are new or changed. Pairs the
    Glossary already has, or that the user dismissed with this spelling, are not offered again."""
    glossary = _glossary_lookup()
    words = ordinary_words(english_text)
    changed = 0
    with _lock:
        data = _load()
        mine = _mine(data, owner)
        items, dismissed = mine["items"], mine["dismissed"]
        for source, target, origin in pairs:
            source, target = " ".join(source.split()), " ".join(target.split())
            if not source or not target or len(source) > 120 or len(target) > 200:
                continue
            key = source.casefold()
            known = glossary.get(key)
            if known and known[1].casefold() == target.casefold():
                items.pop(key, None)
                continue
            if dismissed.get(key, "").casefold() == target.casefold() and origin != "edit":
                continue
            old = items.get(key)
            if old and old.get("origin") == "edit" and origin != "edit" and old.get("target") != target:
                continue  # the user's own correction is not replaced by a translation's spelling
            entry = old if old and old.get("target") == target else {"books": {}}
            entry.update({"source": source, "target": target, "seen": time.time(),
                          "origin": "edit" if origin == "edit" or entry.get("origin") == "edit" else origin,
                          "ordinary_word": " " not in source and source.lower() in words})
            entry["books"] = {**(entry.get("books") or {}), job_id: title}
            if entry is not old:
                changed += 1
            items[key] = entry
        if len(items) > MAX_ITEMS:  # the oldest go
            for key in sorted(items, key=lambda k: items[k].get("seen") or 0)[: len(items) - MAX_ITEMS]:
                del items[key]
        _save(data)
    return changed


def listing(owner: str, alive: Optional[Callable[[str], bool]] = None) -> List[Dict[str, Any]]:
    """The suggestions, the user's corrections first, then those of more books, newest first; each says whether
    the Glossary writes it another way and whether it is also an ordinary word. `alive(job_id)`: whether a book still
    exists; one only from books that are gone is left out."""
    glossary = _glossary_lookup()
    with _lock:
        data = _load()
        mine = _mine(data, owner)
        items = mine["items"]
        out, stale = [], []
        for key, item in items.items():
            known = glossary.get(key)
            if known and known[1].casefold() == str(item.get("target", "")).casefold():
                stale.append(key)
                continue
            books = item.get("books") or {}
            if alive is not None and books and not any(alive(j) for j in books):
                continue
            out.append({"source": item.get("source", ""), "target": item.get("target", ""),
                        "origin": item.get("origin") or "translation",
                        "books": [{"job_id": j, "title": t} for j, t in (item.get("books") or {}).items()],
                        "glossary": known[1] if known else "",
                        "ordinary_word": bool(item.get("ordinary_word")), "seen": item.get("seen") or 0,
                        "doubt": _doubt_of(item)})
        if stale:
            for key in stale:
                del items[key]
            _save(data)
    out.sort(key=lambda s: (s["origin"] != "edit", -len(s["books"]), -s["seen"]))
    return out


def safe_to_accept(item: Dict[str, Any]) -> bool:
    """For "accept all": neither another spelling in the Glossary, nor an ordinary word, nor a doubtful Greek form."""
    return not item.get("glossary") and not item.get("ordinary_word") and not item.get("doubt")


def accept(owner: str, sources: Optional[List[str]], alive: Optional[Callable[[str], bool]] = None,
           better: bool = False) -> List[Tuple[str, str]]:
    """Puts the chosen suggestions (all safe ones when `sources` is None) in the Glossary; returns them. Only those
    `listing` shows: "accept all" never takes one the user cannot see. `better`: the better form the check proposed
    goes in instead (a suggestion without one is left as it is)."""
    from backend.glossary import set_term
    chosen = listing(owner, alive)
    if sources is None:
        chosen = [s for s in chosen if safe_to_accept(s)]
    else:
        wanted = {s.casefold() for s in sources if isinstance(s, str)}
        chosen = [s for s in chosen if s["source"].casefold() in wanted]
    pairs = []
    for s in chosen:
        target = ((s.get("doubt") or {}).get("better") or "") if better else s["target"]
        if target:
            pairs.append((s["source"], target))
    for source, target in pairs:
        set_term(source, target, "general")
    with _lock:
        data = _load()
        items = _mine(data, owner)["items"]
        for source, _target in pairs:
            items.pop(source.casefold(), None)
        _save(data)
    return pairs


def dismiss(owner: str, sources: List[str]) -> int:
    """These suggestions go, and are not offered again with the same spelling."""
    with _lock:
        data = _load()
        mine = _mine(data, owner)
        gone = 0
        for source in sources or []:
            key = str(source).casefold()
            item = mine["items"].pop(key, None)
            if item:
                mine["dismissed"][key] = item.get("target", "")
                gone += 1
        if len(mine["dismissed"]) > MAX_DISMISSED:
            for key in list(mine["dismissed"])[: len(mine["dismissed"]) - MAX_DISMISSED]:
                del mine["dismissed"][key]
        _save(data)
    return gone


def forget_book(job_id: str) -> None:
    forget_books({job_id})


def forget_books(job_ids) -> None:
    """Deleted books are no longer named as a suggestion's source; a suggestion of no other book goes (a correction
    the user made stays: it is theirs)."""
    gone = set(job_ids)
    with _lock:
        data = _load()
        changed = False
        for mine in data.values():
            items = mine.get("items") if isinstance(mine, dict) else None
            if not isinstance(items, dict):
                continue
            for key in list(items):
                books = items[key].get("books") or {}
                if gone & set(books):
                    for jid in gone & set(books):
                        books.pop(jid)
                    changed = True
                    if not books and items[key].get("origin") != "edit":
                        del items[key]
        if changed:
            _save(data)


# ---------------------------------------------------------------------------
# After a translation, after an edit
# ---------------------------------------------------------------------------

def _english_text(source_lang: str, original: str, translated: str) -> str:
    return translated if (source_lang or "").lower() in ("greek", "el") else original


def learn_from_translation(owner: str, job_id: str, title: str, out_dir: Path, translated: str,
                           source_lang: str, target_lang: str) -> int:
    """The names a finished translation used become suggestions (and the book's own names list)."""
    from backend import book_names
    data = book_names.refresh(out_dir, translated, source_lang, target_lang)
    tl = data.get("target_lang") or target_lang
    pairs = [(*book_names.english_greek(n["source"], n["target"], tl), n.get("origin") or "translation")
             for n in data["names"]]
    original = book_names.original_text(out_dir)
    return add(owner, pairs, job_id, title, _english_text(source_lang, original, translated))


def learn_from_comic(owner: str, job_id: str, title: str, out_dir: Path, target_lang: str) -> int:
    """A graphic novel's names, for the Glossary as prose writes them: "FRODO" as "Frodo". A name lettered only in
    capitals has lost its accents ("ΦΡΟΝΤΟ"), so it is not offered (the series still keeps it)."""
    from backend import book_names
    data = book_names.load(out_dir)
    pairs = []
    for n in data["names"]:
        en, gr = book_names.english_greek(n["source"], n["target"], data.get("target_lang") or target_lang)
        if gr == gr.upper():
            continue
        pairs.append((en.title() if en == en.upper() else en, gr, n.get("origin") or "comic"))
    return add(owner, pairs, job_id, title)


def learn_from_edit(owner: str, job_id: str, title: str, out_dir: Path, old_text: str, new_text: str,
                    source_lang: str, target_lang: str) -> List[Tuple[str, str, str]]:
    """Names the user wrote another way everywhere in the editor: kept with the book, offered for the Glossary."""
    from backend import book_names
    changes = book_names.learn_from_edit(out_dir, old_text, new_text, source_lang, target_lang)
    if changes:
        pairs = [(*book_names.english_greek(src, new, target_lang), "edit") for src, _old, new in changes]
        original = book_names.original_text(out_dir)
        add(owner, pairs, job_id, title, _english_text(source_lang, original, new_text))
    return changes


# ---------------------------------------------------------------------------
# A Greek form that does not look right ("Perverseness" -> "Περνερσότητα"): checked by Gemini after a translation
# ---------------------------------------------------------------------------

CHECK_MAX = 60  # suggestions in the one light request after a translation
DOUBT_REASONS = ("not_a_word", "misspelt", "wrong_sense")
_GREEK_LETTER_RE = re.compile(r"[Ͱ-Ͽἀ-῿]")
_checking: set = set()  # (owner, suggestion) pairs in a running check: a translation finishing meanwhile skips them

_CHECK_TASK = (
    "You review suggested entries of an English -> Greek glossary kept by a book translator. Each line is 'N. "
    "English => Greek': a name or a term of a book, and the Greek form a machine translation wrote for it. Mark ONLY "
    "the Greek forms that are clearly wrong:\n"
    "- not_a_word: neither a real Greek word or phrase nor a usual Greek transliteration of the English, but a "
    "garbled, half-transliterated or invented form (e.g. 'Perverseness => Περνερσότητα');\n"
    "- misspelt: the right word or transliteration, misspelt or wrongly accented (e.g. 'Pluto => Πλουτων');\n"
    "- wrong_sense: a real Greek word that cannot render the English (e.g. a name taken for a common word, "
    "'Will => Θα').\n"
    "A name transliterated by any usual Greek convention is right, even when other spellings exist (Keeton => "
    "Κίτον). A name given its established Greek form or its meaning is right (London => Λονδίνο, Hope => Ελπίδα), and "
    "so is a learned or older form beside the everyday one (Πλούτων and Πλούτωνας, Δίας and Ζευς). "
    "When unsure, do not mark it. For every marked line, \"better\" is required: the right form in Greek letters (the "
    "Greek word or phrase for a term, e.g. 'Lighthouse => Φάρος'; the usual Greek transliteration for a name), "
    "never empty and never in English. Return ONLY a JSON object: {\"doubts\": [{\"n\": N, \"reason\": \"not_a_word\" "
    "| \"misspelt\" | \"wrong_sense\", \"better\": \"...\"}]}, and {\"doubts\": []} when every form is right."
)

# The light model finds a garbled form but may not know the Greek word (live: "Perverseness" offered back in English or
# in French): those few are asked once more, of the usual (full) model
_BETTER_TASK = (
    "You help an English -> Greek book translator. Each line is 'N. English => Greek', a term or a name of a book and "
    "a Greek form that is wrong. Give the right form in Greek letters for each: the Greek word or phrase a good Greek "
    "literary translation uses for a term, as the same part of speech (a noun for a noun, in the nominative), the "
    "usual Greek transliteration for a name. Return ONLY a JSON object: "
    "{\"better\": [{\"n\": N, \"better\": \"...\"}]}."
)


def _doubt_of(item: Dict[str, Any]) -> Optional[Dict[str, str]]:
    """The check's doubt about the suggestion's Greek as it is now; never about the user's own correction."""
    doubt = item.get("doubt")
    if (not isinstance(doubt, dict) or item.get("origin") == "edit" or item.get("checked") != item.get("target")
            or doubt.get("reason") not in DOUBT_REASONS):
        return None
    return {"reason": doubt["reason"], "better": str(doubt.get("better") or "")}


def parse_doubts(raw: str, count: int, targets: List[str]) -> Dict[int, Dict[str, str]]:
    """{line number: {"reason", "better"}} from the check's answer; ValueError when it is no such answer (then nothing
    counts as checked). A better form must be Greek and differ from the suggestion's; a "doubt" whose better form is
    the suggestion itself is no doubt."""
    doubts = _json_object(raw).get("doubts")
    if not isinstance(doubts, list):
        raise ValueError("no list of doubts in the answer")
    out: Dict[int, Dict[str, str]] = {}
    for d in doubts:
        n = _line_number(d, count)
        reason = str(d.get("reason") or "").strip().lower() if n else ""
        if not n or n in out or reason not in DOUBT_REASONS:
            continue
        better = " ".join(str(d.get("better") or "").split())
        if better.casefold() == targets[n - 1].casefold():
            continue
        out[n] = {"reason": reason, "better": better if _greek_form(better) else ""}
    return out


def parse_better(raw: str, count: int, targets: List[str]) -> Dict[int, str]:
    """{line number: better form} from the follow-up's answer (Greek forms that differ from the wrong one only);
    ValueError when it is no such answer."""
    forms = _json_object(raw).get("better")
    if not isinstance(forms, list):
        raise ValueError("no list of better forms in the answer")
    out: Dict[int, str] = {}
    for d in forms:
        n = _line_number(d, count)
        better = " ".join(str(d.get("better") or "").split()) if n else ""
        if n and n not in out and _greek_form(better) and better.casefold() != targets[n - 1].casefold():
            out[n] = better
    return out


def _json_object(raw: str) -> Dict[str, Any]:
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip())
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in the answer")
    data = json.loads(s[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("the answer is not a JSON object")
    return data


def _line_number(d: Any, count: int) -> int:
    try:
        n = int(d.get("n")) if isinstance(d, dict) else 0
    except (TypeError, ValueError):
        return 0
    return n if 1 <= n <= count else 0


def _greek_form(text: str) -> bool:
    """Written in Greek letters (live: Flash-Lite offered "Perversité" for a Greek form), and of a glossary's size."""
    letters = [c for c in text if c.isalpha()]
    return (0 < len(text) <= 120 and bool(letters)
            and sum(1 for c in letters if _GREEK_LETTER_RE.match(c)) >= 0.8 * len(letters))


async def check_suggestions(owner: str, api_key: str, first: Optional[str] = None,
                            greek_written: Optional[Callable[[str], bool]] = None) -> Optional[int]:
    """The suggestions not checked yet (`first`'s, the finished translation's, first; then the newest; at most
    CHECK_MAX) go to Gemini in one light request; a Greek form that does not look right is marked with the reason and
    a better form. Only when `first` brought one; never the user's own corrections; `greek_written(job_id)`: whether
    that book's Greek was written by a translation (a Greek original's own spelling is never questioned). Returns how
    many were marked, None when nothing was asked. Errors (quota, key, network, an odd answer) propagate, and those
    suggestions stay unchecked for the next translation."""
    from backend.ai_polisher import _call_gemini_api
    from backend.scan_reader import LIGHT_MODELS_FIRST

    def checkable(item: Dict[str, Any]) -> bool:
        books = item.get("books") or {}
        return (item.get("origin") != "edit" and bool(item.get("source")) and bool(item.get("target"))
                and item.get("checked") != item.get("target") and bool(books)
                and (greek_written is None or all(greek_written(j) for j in books)))

    with _lock:
        data = _load()
        items = _mine(data, owner)["items"]
        if greek_written is not None:  # a Greek original writes it this way too: no longer in doubt
            cleared = [k for k, it in items.items()
                       if it.get("doubt") and not all(greek_written(j) for j in (it.get("books") or {}))]
            for k in cleared:
                items[k].pop("doubt", None)
            if cleared:
                _save(data)
        todo = [k for k, it in items.items() if checkable(it) and (owner, k) not in _checking]
        if first is None or not any(first in (items[k].get("books") or {}) for k in todo):
            return None
        todo.sort(key=lambda k: (first not in (items[k].get("books") or {}), -(items[k].get("seen") or 0)))
        asked = [(k, items[k]["source"], items[k]["target"]) for k in todo[:CHECK_MAX]]
        _checking.update((owner, k) for k, _s, _t in asked)
    try:
        targets = [t for _k, _s, t in asked]
        request = "\n".join(f"{n}. {s} => {t}" for n, (_k, s, t) in enumerate(asked, 1))

        def answer_ok(o: str) -> bool:
            try:
                parse_doubts(o, len(asked), targets)
                return True
            except Exception:
                return False
        raw = await _call_gemini_api(request, api_key, _CHECK_TASK, temperature=0.0, prefer_models=LIGHT_MODELS_FIRST,
                                     cache_gate=answer_ok)
        doubts = parse_doubts(raw, len(asked), targets)
        await _ask_better_forms(doubts, asked, api_key)
        with _lock:
            data = _load()
            items = _mine(data, owner)["items"]
            marked = 0
            for n, (key, _source, target) in enumerate(asked, 1):
                item = items.get(key)
                if not item or item.get("target") != target or item.get("origin") == "edit":
                    continue  # changed meanwhile: checked again after the next translation
                item["checked"] = target
                if n in doubts:
                    item["doubt"] = doubts[n]
                    marked += 1
                else:
                    item.pop("doubt", None)
            _save(data)
    finally:
        with _lock:
            _checking.difference_update((owner, k) for k, _s, _t in asked)
    if marked:
        logger.info(f"Glossary suggestions: {marked} of {len(asked)} Greek form(s) do not look right.")
    return marked


async def _ask_better_forms(doubts: Dict[int, Dict[str, str]], asked: List[Tuple[str, str, str]], api_key: str) -> None:
    """The doubts the light model gave no Greek better form: one small request to the usual (full) model for those
    only. Fills `doubts` in place; on any failure they keep their doubt without a better form."""
    from backend.ai_polisher import _call_gemini_api
    missing = [n for n in sorted(doubts) if not doubts[n]["better"]]
    if not missing:
        return
    targets = [asked[n - 1][2] for n in missing]
    request = "\n".join(f"{i}. {asked[n - 1][1]} => {asked[n - 1][2]}" for i, n in enumerate(missing, 1))

    def answer_ok(o: str) -> bool:
        try:
            return bool(parse_better(o, len(missing), targets))
        except Exception:
            return False
    try:
        raw = await _call_gemini_api(request, api_key, _BETTER_TASK, temperature=0.0, cache_gate=answer_ok)
        for i, better in parse_better(raw, len(missing), targets).items():
            doubts[missing[i - 1]]["better"] = better
    except Exception as e:  # quota, key, network, an odd answer: the doubt stays, without a better form
        logger.info(f"Glossary suggestions: no better Greek form found for {len(missing)} ({e}).")
