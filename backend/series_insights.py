"""
series_insights.py - Book Insights of a whole series (📚 Series in Book Insights): the books of one of the user's series
taken together, in the series' order.

* ask_series        - a question answered from every book of the series, citing the book and its pages ("(Βιβλίο 2,
                      σ. 45)"); with a limit (up to book N, or up to a page of it) nothing after it is given away;
                      follow-ups as for one book
* series_summary    - the whole series in a few paragraphs
* series_synopsis   - a section for each book, then the series as a whole
* series_characters - who is who across the series: each book's 👥 Characters & terms merged (a short form of a name
                      folded into the full one), with the books each one is in and where they first appear
* series_timeline   - each book's 🕰️ Timeline, in the series' order
* series_relations  - one relationship map from each book's map
* series_so_far     - the series so far, up to book N (or a page of it): the earlier books, then that book up to
                      the page
* series_stats      - the series at a glance (counted on the server, no request)

Built on book_insights and insights_more: what a series result needs of a book (its synopsis, characters, timeline,
map, the story so far up to a page) is made with that book and kept there when it is missing, exactly as if it had been
asked in the book itself, so a series result costs nothing more for the books that already have it. The characters,
the timelines and the maps are merged here, without a request. The results are kept as a book's are, in
data/series_insights/<series id>/insights/ (series.insights_dir), and go with the series when it is deleted.

A book is {"n": its place in the series (1 = the first), "job_id", "title", "file_path", "file_type", "out_dir"}.
"""

import asyncio
import logging
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

from backend import book_insights as bi
from backend import insights_more as im
from backend.book_insights import InsightsError, OUTPUT_LANGUAGES

logger = logging.getLogger(__name__)

SERIES_VERSION = "1.0"  # bump when prompts/checks change: stored series results are made again
SERIES_TYPES: Dict[str, Dict[str, str]] = {
    "series_summary": {"kind": "summary"},
    "series_synopsis": {"kind": "synopsis"},
    "series_characters": {"kind": "characters"},
    "series_timeline": {"kind": "timeline"},
    "series_relations": {"kind": "relations"},
    "series_so_far": {"kind": "recap"},
}
LABELS = {
    "greek": {"series_summary": "Περίληψη της σειράς", "series_synopsis": "Σύνοψη της σειράς, βιβλίο προς βιβλίο",
              "series_characters": "Πρόσωπα & όροι της σειράς", "series_timeline": "Χρονολόγιο της σειράς",
              "series_relations": "Χάρτης σχέσεων της σειράς", "series_so_far": "Η σειρά ως τώρα"},
    "english": {"series_summary": "Series summary", "series_synopsis": "Series synopsis, book by book",
                "series_characters": "Characters & terms of the series", "series_timeline": "Series timeline",
                "series_relations": "Series relationship map", "series_so_far": "The series so far"},
}
BOOK_WORDS = {"greek": ("Βιβλίο", "Βιβλία"), "english": ("Book", "Books")}
UP_TO = {"greek": {"page": "ως τη σελίδα", "chapter": "ως το κεφάλαιο"},
         "english": {"page": "up to page", "chapter": "up to chapter"}}
SERIES_MATERIAL_CHARS = 600_000  # all the books' accounts in one request (each book's share: at most SERIES_BOOK_CHARS)
MAX_PEOPLE = 60
MAX_TERMS = 60
MAX_NODES = 50
MAX_LINKS = 120
# a book these stop is left out of a series result (noted in its warnings); any other error stops the work
BOOK_SKIP = im.BOOK_SKIP_CODES + ("ai_output_rejected", "too_few_people")

Prepare = Optional[Callable[[Dict[str, Any], Callable[[int, str], None]], Awaitable[Any]]]


# ---------------------------------------------------------------------------
# Words and references
# ---------------------------------------------------------------------------

def _lw(lang: Optional[str]) -> str:
    return "greek" if lang == "greek" else "english"


def label(insight_type: str, lang: str) -> str:
    return LABELS[_lw(lang)][insight_type]


def book_word(lang: str, many: bool = False) -> str:
    return BOOK_WORDS[_lw(lang)][1 if many else 0]


def book_ref(lang: str, n: int, unit: str, pages: Any) -> str:
    """'(Βιβλίο 2, σ. 45)', '(Book 3, ch. 4)': pages of one book of the series, as the page links them."""
    return f"({book_word(lang)} {int(n)}, {im._words(lang)[unit if unit == 'chapter' else 'page']} {pages})"


def books_label(lang: str, numbers) -> str:
    """'Βιβλίο 2', 'Βιβλία 1, 3'."""
    nums = sorted({int(n) for n in numbers})
    return f"{book_word(lang, len(nums) > 1)} {', '.join(str(n) for n in nums)}"


_PAGE_REF_RE = re.compile(r"\((σ\.|p\.|κεφ\.|ch\.)\s*(\d+(?:\s*(?:,|–|-|και|and)\s*\d+)*)\)")
BOOK_CITE_RE = re.compile(r"\((?:Βιβλίο|Book)\s+(\d+)\s*,\s*(?:σ\.|p\.|κεφ\.|ch\.)\s*"
                          r"(\d+(?:\s*(?:,|–|-|και|and)\s*\d+)*)\)")


def in_book(text: str, n: int, lang: str) -> str:
    """A book's own page references ('(σ. 12)') in a text of the series: '(Βιβλίο n, σ. 12)'."""
    word = book_word(lang)
    return _PAGE_REF_RE.sub(lambda m: f"({word} {int(n)}, {m.group(1)} {m.group(2)})", text or "")


def cited(answer: str, numbers: Dict[int, set]) -> List[Dict[str, Any]]:
    """[{"n": book, "pages": [...]}] of the book references in a text, only the pages each book has."""
    found: Dict[int, set] = {}
    for m in BOOK_CITE_RE.finditer(answer or ""):
        n = int(m.group(1))
        if n in numbers:
            found.setdefault(n, set()).update(p for p in (int(x) for x in re.findall(r"\d+", m.group(2)))
                                              if p in numbers[n])
    return [{"n": n, "pages": sorted(found[n])} for n in sorted(found) if found[n]]


def _demote(text: str) -> str:
    return re.sub(r"^## ", "### ", text or "", flags=re.MULTILINE)


def _tidy_answer(text: str, lang: str, units: Dict[int, str]) -> str:
    """A book's page written as the prompt marks it ('(Βιβλίο 2, [[45]])') reads as the reader's reference."""
    word = book_word(lang)

    def book_page(m: "re.Match") -> str:
        n = int(m.group(1))
        return book_ref(lang, n, units.get(n, "page"), m.group(2))
    text = re.sub(r"\(\s*(?:Βιβλίο|Book|BOOK)\s*(\d+)\s*,\s*\[\[(\d+)\]\]\s*\)", book_page, text or "")
    text = re.sub(rf"\b{re.escape(word)}\s+(\d+)\s*,\s*\[\[(\d+)\]\]",
                  lambda m: book_ref(lang, int(m.group(1)), units.get(int(m.group(1)), "page"), m.group(2))[1:-1],
                  text)
    return im.tidy(text, lang, "page")


def _hash(*parts: Any) -> str:
    return bi._text_hash("|".join(str(p) for p in parts))


@asynccontextmanager
async def _own_session(session):
    if session is not None:
        yield session
        return
    import aiohttp
    owned = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=240))
    try:
        yield owned
    finally:
        await owned.close()


def book_step(book: Dict[str, Any], step: str) -> str:
    """A step of the progress for one book of the series: '📖 Title · step' (the page switches the step's words)."""
    return f"📖 {book['title']} · {step}"


def _book_progress(progress, i: int, count: int, start: int, span: int, book: Dict[str, Any]):
    def _prog(pct: int, step: str) -> None:
        if progress:
            progress(start + int((i + max(0, min(pct, 100)) / 100) / max(count, 1) * span), book_step(book, step))
    return _prog


def book_pages(book: Dict[str, Any]) -> Tuple[List[Tuple[int, str]], str]:
    return im.extract_pages(book.get("file_path") or "", book.get("file_type") or "")


def series_language(books: List[Dict[str, Any]]) -> Optional[str]:
    """The language of the series: its first book's with text."""
    for book in books:
        try:
            pages, _ = book_pages(book)
        except InsightsError:
            continue
        sample = "\n\n".join(t for _, t in pages)[:60_000]
        found = bi.detect_language(sample) if sample.strip() else None
        if found:
            return found
    return None


# ---------------------------------------------------------------------------
# Records
# ---------------------------------------------------------------------------

def _stored(series_dir: Optional[Path], insight_type: str, lang: str, source_hash: str, progress) -> Optional[Dict]:
    if series_dir is None:
        return None
    existing = bi.load_insight(series_dir, insight_type, lang)
    if (existing and existing.get("source_hash") == source_hash and existing.get("text")
            and existing.get("version") == SERIES_VERSION):
        if progress:
            progress(100, "Έτοιμο (αποθηκευμένο αποτέλεσμα)")
        existing["reused"] = True
        return existing
    return None


def _record(series: Dict[str, Any], insight_type: str, lang: str, text: str, data: Dict[str, Any], *,
            src_lang: Optional[str], source_hash: str, warnings: List[str], words: int, suffix: str = "",
            until_book: Optional[int] = None, until: Optional[int] = None) -> Dict[str, Any]:
    return {
        "version": SERIES_VERSION,
        "insight_type": insight_type,
        "kind": SERIES_TYPES[insight_type]["kind"],
        "language": lang,
        "source_language": src_lang,
        "title": series["name"],
        "series_id": series["id"],
        "label": label(insight_type, lang) + suffix,
        "text": text,
        "data": data,
        "unit": "page",
        "until_book": until_book,
        "until": until,
        "chapter": None,
        "word_count": bi._plain_words(text),
        "warnings": warnings,
        "source_words": words,
        "source_hash": source_hash,
        "text_hash": bi._text_hash(text),
        "created_at": time.time(),
        "audio_file": None,
    }


def _save(series_dir: Optional[Path], record: Dict[str, Any], progress) -> Dict[str, Any]:
    if series_dir is not None:
        bi.save_insight(series_dir, record)
    if progress:
        progress(100, "Έτοιμο")
    return record


def _books_data(books: List[Dict[str, Any]], kinds: Dict[int, str] = None) -> List[Dict[str, Any]]:
    return [{"n": b["n"], "job_id": b["job_id"], "title": b["title"],
             **({"from": kinds[b["n"]]} if kinds and b["n"] in kinds else {})} for b in books]


def _left_out(warnings: List[str], titles: List[str]) -> None:
    if titles:
        warnings.append(f"{len(titles)} book(s) left out: {', '.join(titles)}")


async def _book_result(book: Dict[str, Any], kind: str, lang: str, api_key: str, session, progress,
                       prepare: Prepare, skipped: List[str], until: Optional[int] = None) -> Optional[Dict[str, Any]]:
    """The book's own result of `kind` (made and kept with the book when it is missing); None for a book that has
    none to give (no text, a comic, too few people for a map...)."""
    try:
        if prepare is not None:
            await prepare(book, progress)
        return await im.generate_extra(book.get("file_path") or "", book.get("file_type") or "", kind,
                                       lang if lang in OUTPUT_LANGUAGES else None, api_key, title=book["title"],
                                       job_output_dir=Path(book["out_dir"]), progress=progress, until=until,
                                       session=session)
    except InsightsError as e:
        if e.code not in BOOK_SKIP:
            raise
        logger.info(f"Series insights: {book['title']} left out of {kind} ({e.code}: {e.detail})")
        skipped.append(book["title"])
        return None


# ---------------------------------------------------------------------------
# The series in words: summary, synopsis, the series so far
# ---------------------------------------------------------------------------

_HEAD = "You are an expert literary and academic editor. Series: \"{series}\" ({count} books). {rule}\n"

_SUMMARY_TASK = (
    "TASK: write a SUMMARY OF THE WHOLE SERIES. The source holds, in the series' order, a faithful account of each "
    "book, opened by <<BOOK n: title>>. Write {lo}-{hi} words of flowing prose in 2-5 paragraphs, no headings and no "
    "lists: the premise, how the story (or the argument) develops from book to book, naming each book where its part "
    "begins, how it ends (or where it stands after the last book given) and the main themes. Use ONLY the source.\n"
)
_SYNOPSIS_TASK = (
    "TASK: write a SYNOPSIS OF THE WHOLE SERIES, book by book. The source holds, in the series' order, a faithful "
    "account of each book, opened by <<BOOK n: title>>. Write Markdown: for each book a section '## ' with its number "
    "and title (e.g. '## 2. The title', the title in the output language), then two to four paragraphs on what happens "
    "in it, its ending included; then a last section '## ' and the words 'The series as a whole' (in the output "
    "language): how the story and its people (or the argument) develop across the books, the main themes, and how the "
    "series ends (or where it stands after the last book given). Use ONLY the source.\n"
)
_SO_FAR_TASK = (
    "TASK: write 'THE SERIES SO FAR' for a reader of the series who has read the books below. The source holds, in "
    "the series' order, a faithful account of each of them, opened by <<BOOK n: title>>. Write Markdown: for each book "
    "a section '## ' with its number and title (e.g. '## 2. The title', the title in the output language), then one "
    "or two paragraphs on what happens in it, its ending included{tail}. Use ONLY the source.\n"
)
_SO_FAR_END = ("; then a last section '## ' and the words 'Where things stand' (in the output language) on where the "
               "story stands now: who is who and what is still open")
_SO_FAR_NEXT = (". The reader is now reading the next book, which is recapped separately: do not write about it, and "
                "end with the last book given")


async def _accounts(books: List[Dict[str, Any]], out_lang: str, api_key: str, session, progress, prepare: Prepare,
                    start: int = 5, span: int = 55):
    per = max(4_000, min(im.SERIES_BOOK_CHARS, SERIES_MATERIAL_CHARS // max(1, len(books))))
    parts, skipped = await im.book_accounts(books, out_lang, api_key, session=session, progress=progress,
                                            start=start, span=span, book_chars=per, prepare=prepare,
                                            step_text=book_step)
    material = "\n\n".join(f"<<BOOK {b['n']}: {b['title']}>>\n{text}" for b, text, _ in parts)
    return parts, skipped, material


def _ctx(series: Dict[str, Any], material: str, out_lang: str, api_key: str, session, progress) -> "im._Ctx":
    return im._Ctx(pages=[], unit="page", full=material, lang=out_lang, src_lang=bi.detect_language(material),
                   api_key=api_key, session=session, title=series["name"], words=bi.count_words(material),
                   progress=progress)


async def _written(series, books, insight_type, out_lang, api_key, series_dir, session, progress, prepare):
    """series_summary and series_synopsis: written from what Book Insights keeps of each book (a synopsis first)."""
    parts, skipped, material = await _accounts(books, out_lang, api_key, session, progress, prepare)
    if not parts:
        raise InsightsError("series_empty", "the books of the series have no text", http_status=422)
    source_hash = _hash(insight_type, out_lang, series["name"],
                        *(f"{b['n']}:{b['job_id']}:{bi._text_hash(t)}" for b, t, _ in parts))
    stored = _stored(series_dir, insight_type, out_lang, source_hash, progress)
    if stored:
        return stored
    ctx = _ctx(series, material, out_lang, api_key, session, progress)
    _left_out(ctx.warnings, skipped)
    head = _HEAD.format(series=series["name"], count=len(parts), rule=im._lang_rule(out_lang))
    if insight_type == "series_summary":
        lo = min(200 + 60 * len(parts), 500)
        hi = lo * 2
        prompt = head + _SUMMARY_TASK.format(lo=lo, hi=hi) + bi._COMMON_RULES

        def check(t: str) -> List[str]:
            problems = im._common_checks(t, ctx, material, min_words=int(lo * 0.6))
            words = bi.count_words(t)
            if words > hi * 1.6:
                problems.append(f"output far too long: {words} words (target {lo}-{hi})")
            return problems
    else:
        prompt = head + _SYNOPSIS_TASK + bi._COMMON_RULES

        def check(t: str) -> List[str]:
            problems = im._common_checks(t, ctx, material, min_words=min(120 * len(parts), 600))
            if bi._heading_count(t) < len(parts) + 1:
                problems.append("the series synopsis needs a section for each book")
            return problems
    ctx.step(65, "Συγγραφή κειμένου για τη σειρά…")
    text = await im._text_call(ctx, material, prompt, check)
    data = {"books": _books_data([b for b, _, _ in parts], {b["n"]: kind for b, _, kind in parts})}
    return _save(series_dir, _record(series, insight_type, out_lang, text, data, src_lang=ctx.src_lang,
                                     source_hash=source_hash, warnings=ctx.warnings, words=ctx.words), progress)


def up_to(lang: str, unit: str, until: int) -> str:
    """'ως τη σελίδα 120', 'up to chapter 4'."""
    return f"{UP_TO[_lw(lang)][unit if unit == 'chapter' else 'page']} {int(until)}"


async def _so_far(series, books, out_lang, api_key, series_dir, session, progress, prepare,
                  until_book: Optional[int], until: Optional[int]):
    """Up to book N: the earlier books from their accounts, then book N up to the page (its own "story so far",
    kept with it). Without a page, books 1..N from their accounts, and where things stand."""
    current = next((b for b in books if b["n"] == until_book), None)
    if current is None:
        raise InsightsError("invalid_request", "choose a book of the series", http_status=400)
    earlier = [b for b in books if b["n"] < until_book]
    if until is None:
        earlier, current = earlier + [current], None
    warnings: List[str] = []
    parts, skipped, material = ([], [], "")
    if earlier:
        parts, skipped, material = await _accounts(earlier, out_lang, api_key, session, progress, prepare,
                                                   start=5, span=45 if current else 55)
    recap = None
    if current is not None:
        prog = _book_progress(progress, 0, 1, 50 if earlier else 5, 30 if earlier else 80, current)
        if prepare is not None:
            await prepare(current, prog)
        recap = await im.generate_extra(current.get("file_path") or "", current.get("file_type") or "", "recap",
                                        out_lang if out_lang in OUTPUT_LANGUAGES else None, api_key,
                                        title=current["title"], job_output_dir=Path(current["out_dir"]),
                                        progress=prog, until=until, session=session)
    if not parts and recap is None:
        raise InsightsError("series_empty", "the books of the series have no text", http_status=422)
    source_hash = _hash("series_so_far", out_lang, series["name"], until_book, until,
                        *(f"{b['n']}:{b['job_id']}:{bi._text_hash(t)}" for b, t, _ in parts),
                        (recap or {}).get("text_hash", ""))
    stored = _stored(series_dir, "series_so_far", out_lang, source_hash, progress)
    if stored:
        return stored
    _left_out(warnings, skipped)
    sections: List[str] = []
    src_lang = None
    words = 0
    if parts:
        ctx = _ctx(series, material, out_lang, api_key, session, progress)
        src_lang, words = ctx.src_lang, ctx.words
        tail = _SO_FAR_NEXT if recap is not None else _SO_FAR_END
        prompt = (_HEAD.format(series=series["name"], count=len(books), rule=im._lang_rule(out_lang))
                  + _SO_FAR_TASK.format(tail=tail) + bi._COMMON_RULES)
        need = len(parts) + (0 if recap is not None else 1)

        def check(t: str) -> List[str]:
            problems = im._common_checks(t, ctx, material, min_words=min(60 * len(parts), 240))
            if bi._heading_count(t) < need:
                problems.append("the recap needs a section for each book")
            return problems
        ctx.step(82 if recap is not None else 65, "Τα προηγούμενα της σειράς…")
        sections.append(await im._text_call(ctx, material, prompt, check))
        warnings += ctx.warnings
    if recap is not None:
        unit = recap.get("unit") or "page"
        sections.append(f"## {current['n']}. {current['title']} ({up_to(out_lang, unit, until)})\n"
                        + in_book(_demote(recap["text"]), current["n"], out_lang))
        src_lang = src_lang or recap.get("source_language")
        words += int(recap.get("source_words") or 0)
        warnings += [f"{current['title']}: {w}" for w in recap.get("warnings") or []]
    text = "\n\n".join(sections)
    where = f"{book_word(out_lang)} {until_book}" + (
        f", {im._ref(out_lang, (recap or {}).get('unit') or 'page', until)}" if until is not None else "")
    data = {"books": _books_data([b for b, _, _ in parts] + ([current] if current else [])),
            "until_book": until_book, "until": until}
    return _save(series_dir, _record(series, "series_so_far", out_lang, text, data, src_lang=src_lang,
                                     source_hash=source_hash, warnings=warnings, words=words, suffix=f" ({where})",
                                     until_book=until_book, until=until), progress)


# ---------------------------------------------------------------------------
# Merged from each book's own result: characters, timeline, relations
# ---------------------------------------------------------------------------

def _aka(item: Dict[str, Any]) -> List[Tuple[str, str]]:
    return [(str(a[0]), str(a[1])) for a in item.get("aka") or [] if isinstance(a, (list, tuple)) and len(a) == 2]


def _absorbed(store: Dict[str, Dict[str, Any]], key: str, alias: Dict[str, str]) -> Dict[str, str]:
    """{an entry's key before the short forms were folded: the key it is now under}."""
    final: Dict[str, str] = {}
    for k, e in store.items():
        final[k] = k
        for name in [e[key]] + [a for a, _ in e.get("aka") or []]:
            old = alias.get(name.casefold())
            if old is not None and old not in store:
                final[old] = k
            if name.casefold() not in store:
                final.setdefault(name.casefold(), k)
    return final


def merge_characters(books_data: List[Tuple[int, str, Dict[str, Any]]], lang: str
                     ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Each book's people and terms (books_data: [(its number, its unit, its characters data)] in the series' order)
    as one list for the series: a name met again (or one of its short forms) is the same entry, its description as
    the latest book has it and its spelling in the output language as the first book wrote it; a short form ("Siri")
    is folded into the one full name that holds it ("Siri Keeton"). Each entry: its books and where it first appears."""
    merged: List[List[Dict[str, Any]]] = []
    stores = {}
    for kind, key, out_key, text_keys in (("people", "name", "name_out", ("role", "relations")),
                                          ("terms", "term", "term_out", ("definition",))):
        store: Dict[str, Dict[str, Any]] = {}
        alias: Dict[str, str] = {}
        books: Dict[str, set] = {}
        first: Dict[str, Tuple[int, Optional[int], str]] = {}
        for n, unit, data in books_data:
            for item in (data or {}).get(kind) or []:
                if not isinstance(item, dict):
                    continue
                source = str(item.get(key) or "").strip()
                if not source:
                    continue
                names = [source] + [a for a, _ in _aka(item)]
                k = next((alias[x.casefold()] for x in names if x.casefold() in alias), None)
                if k is None:
                    k = source.casefold()
                    store[k] = {key: source, out_key: "", **{t: "" for t in text_keys}, "aka": []}
                entry = store[k]
                entry[out_key] = entry[out_key] or str(item.get(out_key) or "").strip()
                for t in text_keys:  # as the latest book has them
                    value = str(item.get(t) or "").strip()
                    if value:
                        entry[t] = value
                known = {entry[key].casefold()} | {a.casefold() for a, _ in entry["aka"]}
                for a in [(source, str(item.get(out_key) or "").strip())] + _aka(item):
                    if a[0].casefold() not in known:
                        entry["aka"].append(a)
                        known.add(a[0].casefold())
                for x in names:
                    alias.setdefault(x.casefold(), k)
                books.setdefault(k, set()).add(int(n))
                page = item.get("first")
                if k not in first or (first[k][0] == n and first[k][1] is None):
                    first[k] = (int(n), int(page) if isinstance(page, int) else None, unit)
        im._fold_short_names(store, key, out_key, text_keys, lang)
        final = _absorbed(store, key, alias)
        for k, entry in store.items():
            olds = [o for o, now in final.items() if now == k and o in books]
            entry["books"] = sorted(set().union(*(books[o] for o in olds))) if olds else []
            starts = sorted((first[o] for o in olds if o in first), key=lambda f: (f[0], f[1] is None, f[1] or 0))
            entry["first_book"], entry["first"], entry["unit"] = starts[0] if starts else (None, None, "page")
            entry["aka"] = [list(a) for a in entry["aka"] if a[0].casefold() != entry[key].casefold()]
        stores[kind] = store
    for name in [k for k in stores["people"] if k in stores["terms"]]:  # named both ways (a ship, a place): a term
        del stores["people"][name]
    for kind, limit in (("people", MAX_PEOPLE), ("terms", MAX_TERMS)):
        items = sorted(stores[kind].values(), key=lambda e: (e["first_book"] is None, e["first_book"] or 0,
                                                             e["first"] is None, e["first"] or 0))
        merged.append(items[:limit])
    return merged[0], merged[1]


def characters_text(people: List[Dict[str, Any]], terms: List[Dict[str, Any]], lang: str) -> str:
    w = im._words(lang)

    def line(item: Dict[str, Any], key: str, out_key: str, desc: str) -> str:
        name, out = item[key], item.get(out_key) or ""
        shown = f"**{out or name}**" + (f" ({name})" if out and out.casefold() != name.casefold() else "")
        where = f" · {books_label(lang, item['books'])}" if item.get("books") else ""
        if item.get("first") and item.get("first_book"):
            where += f" · {book_ref(lang, item['first_book'], item.get('unit') or 'page', item['first'])}"
        return f"- {shown} — {desc.rstrip('.')}.{where}" if desc else f"- {shown}{where}"

    blocks = []
    if people:
        blocks.append(f"## {w['people']}\n" + "\n".join(
            line(p, "name", "name_out", p.get("role", "") + (f" {w['relations']}: {p['relations']}"
                                                             if p.get("relations") else "")) for p in people))
    if terms:
        blocks.append(f"## {w['terms']}\n" + "\n".join(
            line(t, "term", "term_out", t.get("definition", "")) for t in terms))
    return "\n\n".join(blocks)


def merge_relations(books_data: List[Tuple[int, Dict[str, Any]]]) -> Tuple[List[Dict[str, Any]], List[Dict]]:
    """Each book's relationship map (books_data: [(its number, its relations data)] in the series' order) as one map:
    a person met again (or a short form of their name) is one point, a relation found in several books one line (its
    words as the latest book has them). At most MAX_NODES people, the most connected, and MAX_LINKS lines."""
    store: Dict[str, Dict[str, Any]] = {}
    alias: Dict[str, str] = {}
    books: Dict[str, set] = {}
    where: Dict[Tuple[int, Any], str] = {}
    for n, data in books_data:
        for node in (data or {}).get("nodes") or []:
            if not isinstance(node, dict):
                continue
            source = str(node.get("source") or node.get("name") or "").strip()
            shown = str(node.get("name") or source).strip()
            if not source:
                continue
            k = alias.get(source.casefold()) or alias.get(shown.casefold())
            if k is None:
                k = source.casefold()
                store[k] = {"name": source, "name_out": shown, "role": "", "relations": "", "aka": []}
            if str(node.get("role") or "").strip():
                store[k]["role"] = str(node["role"]).strip()
            alias.setdefault(source.casefold(), k)
            alias.setdefault(shown.casefold(), k)
            books.setdefault(k, set()).add(int(n))
            where[(int(n), node.get("id"))] = k
    im._fold_short_names(store, "name", "name_out", ("role", "relations"))
    final = _absorbed(store, "name", alias)
    lines: Dict[frozenset, Dict[str, Any]] = {}
    for n, data in books_data:
        for link in (data or {}).get("links") or []:
            if not isinstance(link, dict):
                continue
            a = final.get(where.get((int(n), link.get("a")), ""))
            b = final.get(where.get((int(n), link.get("b")), ""))
            if not a or not b or a == b:
                continue
            entry = lines.setdefault(frozenset((a, b)), {"a": a, "b": b, "label": "", "books": set()})
            text = " ".join(str(link.get("label") or "").split())
            if text:  # as the latest book says it, a as it is to b
                entry.update(a=a, b=b, label=text)
            entry["books"].add(int(n))
    degree: Dict[str, int] = {}
    for line in lines.values():
        degree[line["a"]] = degree.get(line["a"], 0) + 1
        degree[line["b"]] = degree.get(line["b"], 0) + 1
    order = list(store)
    kept = sorted((k for k in store if degree.get(k)), key=lambda k: (-degree[k], order.index(k)))[:MAX_NODES]
    kept.sort(key=order.index)
    ids = {k: i for i, k in enumerate(kept)}
    links = [{"a": ids[line["a"]], "b": ids[line["b"]], "label": line["label"], "books": sorted(line["books"])}
             for line in lines.values() if line["a"] in ids and line["b"] in ids][:MAX_LINKS]
    count = [0] * len(kept)
    for link in links:
        count[link["a"]] += 1
        count[link["b"]] += 1
    nodes = []
    for k in kept:
        olds = [o for o, now in final.items() if now == k and o in books]
        e = store[k]
        nodes.append({"id": ids[k], "name": e["name_out"] or e["name"], "source": e["name"], "role": e["role"],
                      "first": None, "degree": count[ids[k]],
                      "books": sorted(set().union(*(books[o] for o in olds))) if olds else []})
    return nodes, links


async def _merged(series, books, insight_type, out_lang, api_key, series_dir, session, progress, prepare):
    """series_characters, series_timeline, series_relations: each book's own result (made and kept with it when it
    is missing), merged here without a request."""
    kind = {"series_characters": "characters", "series_timeline": "timeline",
            "series_relations": "relations"}[insight_type]
    skipped: List[str] = []
    found: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    for i, book in enumerate(books):
        rec = await _book_result(book, kind, out_lang, api_key, session,
                                 _book_progress(progress, i, len(books), 3, 90, book), prepare, skipped)
        if rec and rec.get("text"):
            found.append((book, rec))
    if not found:
        raise InsightsError("series_empty", f"no book of the series has its {kind}", http_status=422)
    source_hash = _hash(insight_type, out_lang, series["name"],
                        *(f"{b['n']}:{b['job_id']}:{r.get('text_hash')}" for b, r in found))
    stored = _stored(series_dir, insight_type, out_lang, source_hash, progress)
    if stored:
        return stored
    if progress:
        progress(94, "Ένωση των βιβλίων της σειράς…")
    warnings: List[str] = []
    _left_out(warnings, skipped)
    langs = [r.get("source_language") for _, r in found if r.get("source_language")]
    src_lang = max(set(langs), key=langs.count) if langs else None
    words = sum(int(r.get("source_words") or 0) for _, r in found)
    data: Dict[str, Any] = {"books": _books_data([b for b, _ in found])}
    if insight_type == "series_characters":
        people, terms = merge_characters([(b["n"], r.get("unit") or "page", r.get("data") or {}) for b, r in found],
                                         out_lang)
        if not people and not terms:
            raise InsightsError("ai_output_rejected", "no people or terms found in the book", http_status=502)
        text = characters_text(people, terms, out_lang)
        data.update(people=people, terms=terms)
    elif insight_type == "series_timeline":
        blocks = []
        for b, r in found:
            unit = r.get("unit") or "page"
            rows = []
            for e in (r.get("data") or {}).get("events") or []:
                if not isinstance(e, dict) or not str(e.get("event") or "").strip():
                    continue
                when = f"**{e['when']}** — " if e.get("when") else ""
                ref = f" {book_ref(out_lang, b['n'], unit, e['page'])}" if isinstance(e.get("page"), int) else ""
                rows.append(f"- {when}{str(e['event']).rstrip()}{ref}")
            if rows:
                blocks.append(f"## {b['n']}. {b['title']}\n" + "\n".join(rows))
        text = "\n\n".join(blocks)
        data["events"] = [{"n": b["n"], "unit": r.get("unit") or "page",
                           "events": (r.get("data") or {}).get("events") or []} for b, r in found]
    else:
        nodes, links = merge_relations([(b["n"], r.get("data") or {}) for b, r in found])
        if not links:
            raise InsightsError("ai_output_rejected", "no relations found between the people", http_status=502)
        names = {n["id"]: n["name"] for n in nodes}
        rows = [f"- **{names[link['a']]}** — **{names[link['b']]}**" + (f": {link['label']}" if link["label"] else "")
                + f" · {books_label(out_lang, link['books'])}" for link in links]
        text = f"## {im._words(out_lang)['relations']}\n" + "\n".join(rows)
        data.update(nodes=nodes, links=links)
    if not text.strip():
        raise InsightsError("series_empty", f"no book of the series has its {kind}", http_status=422)
    for b, r in found:
        warnings += [f"{b['title']}: {w}" for w in r.get("warnings") or []]
    return _save(series_dir, _record(series, insight_type, out_lang, text, data, src_lang=src_lang,
                                     source_hash=source_hash, warnings=warnings, words=words), progress)


async def generate_series(
    series: Dict[str, Any],
    books: List[Dict[str, Any]],
    insight_type: str,
    language: Optional[str],
    api_key: str,
    series_dir: Optional[Path] = None,
    progress: Optional[Callable[[int, str], None]] = None,
    session=None,
    until_book: Optional[int] = None,
    until: Optional[int] = None,
    prepare: Prepare = None,
) -> Dict[str, Any]:
    """One of SERIES_TYPES for the series {id, name} and its books (in order), stored in `series_dir`. Raises
    InsightsError. `language`: greek | english | auto (the series' language: its first book's). series_so_far:
    `until_book` (its number in the series) and `until` (a page of it; None: the whole book)."""
    if insight_type not in SERIES_TYPES:
        raise InsightsError("invalid_request", f"unknown type {insight_type}")
    if not books:
        raise InsightsError("series_empty", "the series has no books", http_status=422)
    if not (api_key or "").strip():
        raise InsightsError("no_api_key", http_status=401)
    if insight_type == "series_so_far" and until_book is None:
        raise InsightsError("invalid_request", "choose a book of the series")
    auto = (language or "auto").strip().lower() == "auto"
    out_lang = im.resolve_language(language, await asyncio.to_thread(series_language, books) if auto else None)
    async with _own_session(session) as s:
        if insight_type in ("series_summary", "series_synopsis"):
            return await _written(series, books, insight_type, out_lang, api_key, series_dir, s, progress, prepare)
        if insight_type == "series_so_far":
            return await _so_far(series, books, out_lang, api_key, series_dir, s, progress, prepare, until_book, until)
        return await _merged(series, books, insight_type, out_lang, api_key, series_dir, s, progress, prepare)


# ---------------------------------------------------------------------------
# Questions to the series
# ---------------------------------------------------------------------------

def _limit(book: Any, page: Any) -> Optional[Tuple[int, float]]:
    """A question's limit, comparable: (book, page) — the whole book is its last page; None: the whole series."""
    if book is None:
        return None
    return int(book), float("inf") if page is None else float(page)


def earlier_exchange(series_dir: Optional[Path], question: Optional[str], question_book: Optional[int],
                     question_until: Optional[int], until_book: Optional[int],
                     until: Optional[int]) -> List[Dict[str, Any]]:
    """The earlier question a follow-up continues, with the ones it continued in turn (up to 3, oldest first). A
    follow-up with a limit never reads an answer written from further on (no limit, or a later one): the chain ends."""
    if series_dir is None or not (question or "").strip():
        return []
    stored = im.list_questions(series_dir)
    limit = _limit(until_book, until)
    chain: List[Dict[str, Any]] = []
    want = (question, question_book, question_until)
    while want[0] and len(chain) < im.FOLLOW_UP_DEPTH:
        rec = next((r for r in stored if r.get("question") == want[0] and r.get("until_book") == want[1]
                    and r.get("until") == want[2] and r not in chain), None)
        if rec is None:
            break
        if limit is not None:
            theirs = _limit(rec.get("until_book"), rec.get("until"))
            if theirs is None or theirs > limit:
                break  # no spoilers
        chain.append(rec)
        want = (rec.get("follow_up_of"), rec.get("follow_up_until_book"), rec.get("follow_up_until"))
    return list(reversed(chain))


def delete_questions(series_dir: Path, question: Optional[str] = None, until_book: Any = im.ANY_LIMIT,
                     until: Any = im.ANY_LIMIT) -> int:
    """Removes the question with this text (asked with this limit: until_book None = of the whole series), or every
    question when none is given; how many were removed."""
    history = im.list_questions(series_dir)
    keep = [] if question is None else [r for r in history if not (
        r.get("question") == question and (until_book is im.ANY_LIMIT or r.get("until_book") == until_book)
        and (until is im.ANY_LIMIT or r.get("until") == until))]
    removed = len(history) - len(keep)
    if removed:
        if keep:
            bi._write_json_atomic(im._qa_path(series_dir), keep)
        else:
            im._qa_path(series_dir).unlink(missing_ok=True)
    return removed


async def ask_series(
    series: Dict[str, Any],
    books: List[Dict[str, Any]],
    question: str,
    language: Optional[str],
    api_key: str,
    series_dir: Optional[Path] = None,
    progress: Optional[Callable[[int, str], None]] = None,
    session=None,
    until_book: Optional[int] = None,
    until: Optional[int] = None,
    follow_up_of: Optional[str] = None,
    follow_up_until_book: Optional[int] = None,
    follow_up_until: Optional[int] = None,
    prepare: Prepare = None,
) -> Dict[str, Any]:
    """An answer from the books of the series, citing the book and its pages; kept with the series' earlier
    questions (newest first). `until_book` (with `until`, a page of it; without, the whole book): answered only from
    the books up to there, so nothing after it is given away. Books that fit go whole; a longer series goes by the
    parts related to the question (search words in the books' own languages), with the account Book Insights keeps
    of each book read in full. `follow_up_of`: as for one book."""
    question = re.sub(r"\s+", " ", question or "").strip()
    if not (3 <= len(question) <= 500):
        raise InsightsError("invalid_request", "a question of 3-500 characters")
    if not (api_key or "").strip():
        raise InsightsError("no_api_key", http_status=401)
    if until is not None and until_book is None:
        raise InsightsError("invalid_request", "a page needs its book")
    if until_book is not None and not any(b["n"] == until_book for b in books):
        raise InsightsError("invalid_request", "choose a book of the series")
    chosen_books = [b for b in books if until_book is None or b["n"] <= until_book]
    per_book: List[Tuple[Dict[str, Any], List[Tuple[int, str]], str]] = []
    skipped: List[str] = []
    for i, book in enumerate(chosen_books):
        if prepare is not None:
            await prepare(book, _book_progress(progress, i, len(chosen_books), 1, 8, book))
        try:
            pages, unit = await asyncio.to_thread(book_pages, book)
        except InsightsError as e:
            if e.code not in BOOK_SKIP:
                raise
            skipped.append(book["title"])
            continue
        if book["n"] == until_book and until is not None:
            if not pages or until < pages[0][0]:
                raise InsightsError("invalid_request", f"a question up to a page needs a page from "
                                                       f"{pages[0][0] if pages else 1}")
            pages = [p for p in pages if p[0] <= until]
        if pages:
            per_book.append((book, pages, unit))
    if not per_book:
        raise InsightsError("series_empty", "the books of the series have no text", http_status=422)
    words = sum(bi.count_words(t) for _, pages, _ in per_book for _, t in pages)
    if words < bi.MIN_SUMMARY_WORDS:
        raise InsightsError("insufficient_text", f"{words} words", http_status=422)
    lang = im._question_language(question, language)
    earlier = earlier_exchange(series_dir, follow_up_of, follow_up_until_book, follow_up_until, until_book,
                               until) if follow_up_of else []
    whole = sum(len(t) for _, pages, _ in per_book for _, t in pages) <= im.ASK_FULL_CHARS
    overview = ""
    if not whole:  # the books read in full, as Book Insights keeps them (none of the book the reader is in)
        order = tuple(dict.fromkeys((lang, "greek", "english")))
        rows = []
        read = [b for b, _, _ in per_book if until_book is None or b["n"] < until_book
                or (b["n"] == until_book and until is None)]
        for b in read:
            found = im.stored_material(Path(b["out_dir"]), order)
            if found:
                rows.append(f"<<BOOK {b['n']}: {b['title']}>>\n{found[2].strip()[:12_000]}")
        overview = "\n\n".join(rows)[:im.ASK_FULL_CHARS // 8]
    units = {b["n"]: unit for b, _, unit in per_book}
    cite =book_ref(lang, 0, "page", "N").replace(" 0,", " n,")
    cite_ch = book_ref(lang, 0, "chapter", "N").replace(" 0,", " n,")
    last = next(b for b in books if b["n"] == until_book) if until_book is not None else None
    where = (f"book {until_book} (\"{last['title']}\"), "
             + (f"{'chapter' if units.get(until_book) == 'chapter' else 'page'} {until}" if until is not None
                else "its end") if last is not None else "")
    prompt = (f"You answer a reader's question about the series \"{series['name']}\" using ONLY the text of its books "
              f"below. The books come in the series' order, each opened by <<BOOK n: title>>; in a book, [[N]] opens "
              f"its page N (its chapter N where the book's opening line says it is counted in chapters)"
              + ("" if whole else "; only the parts most related to the question are given")
              + (". An account of each book read in full, written earlier from the whole book, comes first between "
                 "<OVERVIEW> tags: use it to place the passages, and the books' text for the details"
                 if overview else "")
              + (". This is a FOLLOW-UP: the reader's earlier questions and the answers they were given come first "
                 "between <EARLIER> tags; read the new question in their light (who 'he', 'she' or 'then' means), but "
                 "answer it from the books' text, not from the earlier answers alone" if earlier else "")
              + (f". The reader has read the series only up to {where}, where the text given ends: never reveal, "
                 f"guess or hint at anything after it, in this book or in a later one; when the answer would lie "
                 f"further on, say that the series has not told it yet up to there" if last is not None else "")
              + f". {im._lang_rule(lang)}\nAnswer clearly in 1-4 short paragraphs. Cite the book and the pages you "
              f"rely on as {cite} (for a book counted in chapters, {cite_ch}), the book's number as in <<BOOK n>>; "
              f"say which book you speak of when the answer moves from one book to another. If the books do not "
              f"answer the question, say so plainly in one sentence and do not guess. Never use knowledge from "
              f"outside the books. No headings.\n\nQUESTION: {question}")
    async with _own_session(session) as s:
        if whole:
            chosen = per_book
        else:
            if progress:
                progress(10, "Αναζήτηση των σχετικών σελίδων…")
            searched = " ".join([r["question"] for r in earlier] + [question])
            languages = list(dict.fromkeys(bi.detect_language("\n".join(t for _, t in pages[:30])) or ""
                                           for _, pages, _ in per_book))[:2]
            terms: List[str] = []
            for book_language in languages:
                terms += await im.search_terms(searched, book_language, api_key, s)
            flat = [(i, n, t) for i, (_, pages, _) in enumerate(per_book) for n, t in pages]
            picked = {k for k, _ in im.relevant_pages(searched, [(k, t) for k, (_, _, t) in enumerate(flat)],
                                                      im.ASK_FULL_CHARS - len(overview), terms)}
            chosen = []
            for i, (book, _, unit) in enumerate(per_book):
                kept = [(n, t) for k, (j, n, t) in enumerate(flat) if j == i and k in picked]
                if kept:
                    chosen.append((book, kept, unit))
        exchange = "".join(f"Q: {r['question']}\nA: {r['answer']}\n\n" for r in earlier)
        text = "\n\n".join(f"<<BOOK {b['n']}: {b['title']}"
                           + (" — counted in chapters: [[N]] opens chapter N" if unit == "chapter" else "")
                           + f">>\n{im.marked(pages)}" for b, pages, unit in chosen)
        content = ((f"<EARLIER>\n{exchange.strip()}\n</EARLIER>\n\n" if exchange else "")
                   + (f"<OVERVIEW>\n{overview}\n</OVERVIEW>\n\n" if overview else "") + text)
        if progress:
            progress(20, "Αναζήτηση της απάντησης στα βιβλία της σειράς…")
        raw = await bi._ai(content, prompt, api_key, s, temperature=0.2)
        answer = _tidy_answer(bi.normalize_output(raw, lang), lang, units)
        problems = [p for p in im.language_problems(answer, lang) if p != im.LATIN_NAMES] + (
            ["prompt text leaked"] if im._leak(answer) else [])
        if problems:
            raw = await bi._ai(content, prompt + "\nYOUR PREVIOUS ANSWER WAS REJECTED BECAUSE: "
                               + "; ".join(problems) + ".", api_key, s, temperature=0.1, bypass_cache=True)
            answer = _tidy_answer(bi.normalize_output(raw, lang), lang, units)
            if [p for p in im.language_problems(answer, lang) if p != im.LATIN_NAMES] or im._leak(answer):
                raise InsightsError("ai_output_rejected", "; ".join(problems), http_status=502)
    numbers = {b["n"]: {n for n, _ in pages} for b, pages, _ in per_book}
    titles = {b["n"]: b["title"] for b, _, _ in per_book}
    record: Dict[str, Any] = {
        "question": question, "answer": answer, "language": lang,
        "books": [{**c, "title": titles[c["n"]], "unit": units[c["n"]]} for c in cited(answer, numbers)],
        "whole_series": whole, "created_at": time.time()}
    if skipped:
        record["left_out"] = skipped
    if until_book is not None:
        record["until_book"] = until_book
        record["unit"] = units.get(until_book, "page")
    if until is not None:
        record["until"] = until
    if earlier:  # a follow-up: the question it follows (with its limit, when it had one)
        record["follow_up_of"] = earlier[-1]["question"]
        if earlier[-1].get("until_book") is not None:
            record["follow_up_until_book"] = earlier[-1]["until_book"]
        if earlier[-1].get("until") is not None:
            record["follow_up_until"] = earlier[-1]["until"]
    if series_dir is not None:  # one answer per question (and limit)
        history = [r for r in im.list_questions(series_dir) if not (
            r.get("question") == question and r.get("until_book") == until_book and r.get("until") == until)]
        bi._write_json_atomic(im._qa_path(series_dir), [record, *history][:im.QA_KEEP])
    if progress:
        progress(100, "Έτοιμο")
    return record


# ---------------------------------------------------------------------------
# The series at a glance
# ---------------------------------------------------------------------------

def series_stats(books: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Counted from each book's text on the server, as 📊 is for one book (backend/book_stats.py), no request:
    the books' lengths, the whole series' words, reading and listening time, its dialogue and recurring names."""
    from backend import book_stats as bs
    rows, names = [], {}
    words = pages = dialogue = 0
    for b in books:
        try:
            s = bs.stats_for(b.get("file_path") or "", b.get("file_type") or "")
        except InsightsError:
            s = {"available": False}
        if not s.get("available"):
            rows.append({"n": b["n"], "title": b["title"], "job_id": b["job_id"], "words": 0, "available": False})
            continue
        rows.append({"n": b["n"], "title": b["title"], "job_id": b["job_id"], "words": s["words"],
                     "pages": s["pages"], "unit": s["unit"], "language": s.get("language"), "available": True})
        words += s["words"]
        pages += s["pages"]
        dialogue += s.get("dialogue", 0) * s["words"]
        for item in s.get("names") or []:
            names[item["name"]] = names.get(item["name"], 0) + int(item.get("count") or 0)
    if not words:
        return {"available": False, "books": rows}
    return {"available": True, "series": True, "books": rows, "words": words, "pages": pages,
            "reading": bs._duration(words, bs.READING_WPM), "listening": bs._duration(words, bs.LISTENING_WPM),
            "dialogue": round(dialogue / words),
            "names": [{"name": n, "count": c} for n, c in sorted(names.items(), key=lambda x: -x[1])[:bs.MAX_NAMES]]}
