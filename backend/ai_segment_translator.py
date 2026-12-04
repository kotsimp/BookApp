"""
ai_segment_translator.py - Gemini translation of ordered text *segments* (format-preserving AI translation).

Used by backend.format_preserver for DOCX/EPUB "in place" translation when AI Polish is on: the document's
paragraphs / runs / HTML text nodes are collected in order, translated here in numbered batches (so the model
sees neighbouring context), and written back into exactly the same places — fonts, styles, tables, images and
HTML/CSS stay untouched.

Protocol: each segment is sent as `⟦n⟧ text` on its own block; the model must return every marker once, in order.
Robustness: missing/empty/duplicated segments fall back to the free engine individually; a batch with too many
problems, or whose answer was cut short, blocked or unusable, is retried in halves. Gemini not answering now (every
key at its per-minute limit, overloaded, offline) is waited out (wait_out_gemini_outage): with quota_behavior 'wait'
never handed to the free engine, with 'fallback' after a short wait. The daily limit either falls back ('fallback')
or propagates ('wait': the job stops and waits for the renewal). Whatever the free engine translates is counted in
`report` (record_free_engine): the finished job says so.
Batches go through _call_gemini_api (pool rotation, rate limiting, SQLite cache), so a resumed job re-uses
already translated batches without new API calls.
"""

import re
import asyncio
import logging
from typing import Optional, Callable, List, Dict

logger = logging.getLogger(__name__)

MAX_BATCH_CHARS = 4000
MAX_BATCH_SEGMENTS = 60
SECOND_CHANCE_GROUP = 5  # the segments Gemini did not translate, asked again a few at a time before the free engine
SECOND_CHANCE_MAX = 300  # at most so many: a book Gemini mostly refused is not asked again passage by passage
_SECOND_TRY_EL = ("\nΔΕΥΤΕΡΗ ΠΡΟΣΠΑΘΕΙΑ: αυτά τα τμήματα δεν μεταφράστηκαν σε προηγούμενη προσπάθεια. Μετάφρασε κάθε "
                  "τμήμα ολόκληρο και επίστρεψε όλους τους δείκτες ⟦n⟧.\n")
_SECOND_TRY_EN = ("\nSECOND ATTEMPT: these segments were not translated in an earlier attempt. Translate each segment in "
                  "full and return every ⟦n⟧ marker.\n")
_MARKER_RE = re.compile(r"⟦(\d{1,5})⟧")

_SEGMENT_PROTOCOL_EL = (
    "\nΜΟΡΦΗ ΕΙΣΟΔΟΥ/ΕΞΟΔΟΥ (ΑΥΣΤΗΡΟ): Το κείμενο αποτελείται από αριθμημένα τμήματα της μορφής ⟦n⟧ κείμενο, με τη σειρά "
    "που εμφανίζονται στο έγγραφο (παράγραφοι, επικεφαλίδες, κελιά πινάκων ή κομμάτια μίας πρότασης με διαφορετική "
    "μορφοποίηση). Μετάφρασε ΚΑΘΕ τμήμα και επίστρεψε ΟΛΑ τα τμήματα με τους ΙΔΙΟΥΣ δείκτες ⟦n⟧, με την ίδια σειρά, ένα "
    "ανά μπλοκ. ΜΗΝ ενώνεις, ΜΗΝ χωρίζεις και ΜΗΝ παραλείπεις τμήματα. Όταν διαδοχικά τμήματα είναι κομμάτια της ίδιας "
    "πρότασης, μετάφρασέ τα ώστε η πρόταση να διαβάζεται σωστά όταν ενωθούν με τη σειρά. Τμήματα που είναι αριθμοί, "
    "κωδικοί ή κύρια ονόματα μένουν όπως είναι όταν δεν μεταφράζονται.\n"
)
_SEGMENT_PROTOCOL_EN = (
    "\nINPUT/OUTPUT FORMAT (STRICT): the text consists of numbered segments `⟦n⟧ text`, in document order (paragraphs, "
    "headings, table cells, or pieces of one sentence with different formatting). Translate EVERY segment and return ALL "
    "segments with the SAME ⟦n⟧ markers, in the same order, one per block. Never merge, split or drop segments. When "
    "consecutive segments are pieces of one sentence, translate them so the sentence reads correctly when joined in "
    "order. Numbers, codes and proper names stay as they are when they are not translated.\n"
)


def _batches(segments: List[str], max_chars: int = MAX_BATCH_CHARS) -> List[List[int]]:
    out, cur, size = [], [], 0
    for i, s in enumerate(segments):
        ln = len(s) + 8
        if cur and (size + ln > max_chars or len(cur) >= MAX_BATCH_SEGMENTS):
            out.append(cur)
            cur, size = [], 0
        cur.append(i)
        size += ln
    if cur:
        out.append(cur)
    return out


def parse_segments(output: str, expected_ids: List[int]) -> Dict[int, str]:
    """Parses `⟦n⟧ text` blocks; returns {n: text} for expected ids that appear exactly once."""
    parts = _MARKER_RE.split(output or "")
    found: Dict[int, List[str]] = {}
    for k in range(1, len(parts) - 1, 2):
        try:
            n = int(parts[k])
        except ValueError:
            continue
        found.setdefault(n, []).append(parts[k + 1].strip())
    return {n: v[0] for n, v in found.items() if n in expected_ids and len(v) == 1 and v[0]}


async def translate_segments_with_gemini(
    segments: List[str],
    source_lang: str,
    target_lang: str,
    api_key: str,
    style: str = "literature",
    quota_behavior: str = "wait",
    progress: Optional[Callable[[int, int], None]] = None,
    fallback_translate: Optional[Callable[[str], "asyncio.Future"]] = None,
    max_batch_chars: int = MAX_BATCH_CHARS,
    report: Optional[dict] = None,
    on_wait: Optional[Callable[[int], None]] = None,
    outage_waits: Optional[tuple] = None,
) -> List[str]:
    """Translates segments in order; the result list is aligned 1:1 with the input. `report` (a dict) receives the
    characters translated and those the free engine translated and why; on_wait(seconds) is told before each pause
    while Gemini is not answering; outage_waits replaces those pauses (() = none)."""
    import aiohttp
    from backend.ai_polisher import (
        _call_gemini_api, _copied_source_prose, _extract_entity_dossier, _script_counts, english_glossary_rules,
        DailyQuotaExhaustedError,
        GeminiUnavailableError, free_engine_reason, gemini_outage, record_free_engine, wait_out_gemini_outage,
    )
    from backend.translation_prompts import build_direct_translation_prompt, dossier_header, is_greek
    from backend.glossary import load_glossary

    if fallback_translate is None:
        from backend.translator import _translate_with_retry

        async def fallback_translate(t: str) -> str:
            return await _translate_with_retry(t, source_lang, target_lang)

    results: List[Optional[str]] = [None] * len(segments)
    todo = [i for i, s in enumerate(segments) if s.strip()]
    for i, s in enumerate(segments):
        if not s.strip():
            results[i] = s
    if not todo:
        return [r or "" for r in results]

    greek = is_greek(target_lang)
    from backend import languages as _languages
    from backend.ai_polisher import copied_segment, retranslate_lines, set_language_pair
    new_pair = _languages.involves_new(source_lang, target_lang)  # French, German, ... on either side
    if new_pair:
        set_language_pair(source_lang, target_lang)
    system = build_direct_translation_prompt(source_lang, target_lang, style)
    system += _SEGMENT_PROTOCOL_EL if greek else _SEGMENT_PROTOCOL_EN
    full_text = "\n\n".join(segments[i] for i in todo)

    async with aiohttp.ClientSession() as session:
        if len(full_text) > 18000:
            dossier = await _extract_entity_dossier(full_text, api_key, session=session, target_lang=target_lang)
            if dossier:
                from backend.book_names import align_with_series, record_dossier, series_names
                from backend.glossary import align_dossier
                if not new_pair:  # the Glossary's (and the series') spellings: English <-> Greek
                    dossier = align_dossier(dossier, style, target_lang)
                else:  # another direction: the series' spellings of the same direction
                    dossier = align_with_series(dossier, series_names())
                record_dossier(dossier)  # kept with the book of the running translation
                system += dossier_header("translation", target_lang) + dossier + "\n"
        if new_pair:  # the names of the series' earlier books (same direction) that this book has: for the AI only
            from backend.book_names import series_names, series_names_block
            system += series_names_block(series_names(), full_text)
        glossary = {} if new_pair else (load_glossary(style=style) or {})  # the Glossary is English <-> Greek
        low = full_text.lower()
        matched = [(k, v) for k, v in glossary.items() if k.lower() in low][:50] if greek else []
        if not greek:
            system += english_glossary_rules(glossary, full_text)
        if matched:
            system += "\n--- GLOSSARY ---\n" + "\n".join(f"- {k} -> {v}" for k, v in matched) + "\n"

        sem = asyncio.Semaphore(3)
        done = 0
        quota_hit = False
        why: Dict[int, str] = {}  # a segment whose batch Gemini did not translate: why ('quota', 'unavailable', ...)
        copied: set = set()  # segments the AI left in the original language (any direction)
        # batch over the non-empty segments only; _batches returns positions in `todo`
        batches = [[todo[k] for k in b] for b in _batches([segments[i] for i in todo], max_batch_chars)]

        def _translated_only(got: Dict[int, str], ids: List[int]) -> Dict[int, str]:
            """The answers really in the target language: a segment left in another alphabet is not translated, nor
            one that hands back a passage of its source's prose as it was (the batch checks of the page-by-page
            path refuse it too; before, English -> Greek kept such a paragraph in English, silently)."""
            for k, value in list(got.items()):
                if _copied_source_prose(value, segments[ids[k - 1]]):
                    del got[k]
            if new_pair:  # a segment in another alphabet than the target's was not translated
                target_script = _languages.script(target_lang)
                for k, value in list(got.items()):
                    counts = _languages.script_counts(value)
                    main = max(counts, key=counts.get)
                    if (counts[main] >= 20 and main != target_script) or _languages.reads_as(value, source_lang,
                                                                                               target_lang):
                        del got[k]
            elif not greek:  # a segment left in Greek is not an English translation
                for k, value in list(got.items()):
                    in_greek, in_latin = _script_counts(value)
                    if in_greek >= 20 and in_greek > in_latin:
                        del got[k]
            return got

        async def _translate_batch(ids: List[int], depth: int = 0):
            nonlocal quota_hit
            if quota_hit:
                why.update((i, "quota") for i in ids)
                return
            numbered = "\n\n".join(f"⟦{k + 1}⟧ {segments[i]}" for k, i in enumerate(ids))
            content = f"<TEXT_TO_TRANSLATE>\n{numbered}\n</TEXT_TO_TRANSLATE>"
            try:
                out = await wait_out_gemini_outage(
                    lambda: _call_gemini_api(content, api_key, system, session=session, temperature=0.25,
                                             cache_gate=lambda o: bool(_MARKER_RE.search(o or ""))),
                    quota_behavior, on_wait, outage_waits)
            except DailyQuotaExhaustedError:
                if quota_behavior == "fallback":
                    quota_hit = True
                    why.update((i, "quota") for i in ids)
                    return
                raise
            except (PermissionError, GeminiUnavailableError):
                raise  # a rejected key / 'wait' and Gemini silent for hours: the job stops (resumable)
            except Exception as e:
                if not gemini_outage(e) and len(ids) > 1 and depth < 2:
                    # an answer cut short, blocked or unusable: smaller batches usually pass
                    mid = len(ids) // 2
                    await _translate_batch(ids[:mid], depth + 1)
                    await _translate_batch(ids[mid:], depth + 1)
                    return
                logger.warning(f"AI segment batch failed ({e}); falling back for {len(ids)} segments.")
                why.update((i, free_engine_reason(e)) for i in ids)
                return
            got = _translated_only(parse_segments(out, list(range(1, len(ids) + 1))), ids)
            missing = [k for k in range(1, len(ids) + 1) if k not in got]
            if len(missing) > max(2, len(ids) // 4) and len(ids) > 1 and depth < 2:
                mid = len(ids) // 2
                await _translate_batch(ids[:mid], depth + 1)
                await _translate_batch(ids[mid:], depth + 1)
                return
            for k, i in enumerate(ids, start=1):
                if k in got:
                    results[i] = got[k]
                    # a heading left as it was: asked again below, once the batches are done
                    if copied_segment(got[k], segments[i]):
                        copied.add(i)
                    else:
                        copied.discard(i)

        async def _run(ids):
            nonlocal done
            async with sem:
                await _translate_batch(ids)
            done += len(ids)
            if progress:
                progress(done, len(todo))

        from backend.async_utils import gather_or_cancel
        await gather_or_cancel(_run(b) for b in batches)

        # short segments the AI left in the original language (a heading, a caption): one small request translates
        # them again; one it keeps on purpose (a title, a name) stays
        again = [i for i in sorted(copied) if (results[i] or "").strip()]
        if again and not quota_hit:
            fixed = await retranslate_lines([segments[i] for i in again], api_key, source_lang, target_lang,
                                            session=session)
            for n, new in fixed.items():
                results[again[n]] = new

        # A second chance before the free engine takes a passage: what Gemini left out or answered unusably (with
        # 'fallback', also what it did not answer), asked again in small groups with a rule for a second attempt (so
        # not the cache's answer). The daily limit's passages are not asked again; a passage it still leaves goes to
        # the free engine as before, and the finished job says so.
        retry = [i for i in todo if not (results[i] or "").strip()
                 and why.get(i, "answers") != "quota"][:SECOND_CHANCE_MAX]
        if retry and not quota_hit:
            system2 = system + (_SECOND_TRY_EL if greek else _SECOND_TRY_EN)
            saved = 0
            stopped = False

            async def _second(ids: List[int]):
                nonlocal saved, stopped
                async with sem:
                    if stopped:
                        return
                    numbered = "\n\n".join(f"⟦{k + 1}⟧ {segments[i]}" for k, i in enumerate(ids))
                    try:
                        out = await _call_gemini_api(f"<TEXT_TO_TRANSLATE>\n{numbered}\n</TEXT_TO_TRANSLATE>", api_key,
                                                     system2, session=session, temperature=0.4,
                                                     cache_gate=lambda o: bool(_MARKER_RE.search(o or "")))
                    except Exception as e:  # a second chance only: what it cannot do, the free engine does as before
                        if isinstance(e, (PermissionError, DailyQuotaExhaustedError, GeminiUnavailableError)) \
                                or gemini_outage(e):
                            stopped = True  # Gemini not answering now: not one request per group against it
                        logger.info(f"Second chance of {len(ids)} segment(s) not answered ({type(e).__name__}: {e}).")
                        return
                got = _translated_only(parse_segments(out, list(range(1, len(ids) + 1))), ids)
                for k, i in enumerate(ids, start=1):
                    if k in got and not copied_segment(got[k], segments[i]):
                        results[i] = got[k]
                        why.pop(i, None)
                        saved += 1

            await gather_or_cancel(_second(retry[s:s + SECOND_CHANCE_GROUP])
                                   for s in range(0, len(retry), SECOND_CHANCE_GROUP))
            logger.info(f"AI segment translation: second chance translated {saved} of {len(retry)} segment(s).")

    fallbacks = [i for i in todo if not (results[i] or "").strip()]
    if report is not None:
        report["chars"] = int(report.get("chars", 0)) + sum(len(segments[i]) for i in todo)
        for i in fallbacks:  # the finished job says how much the free engine translated, and why
            record_free_engine(report, len(segments[i]), why.get(i, "answers"))
    if fallbacks:
        logger.info(f"AI segment translation: {len(fallbacks)}/{len(todo)} segments translated by the free engine.")
    for i in fallbacks:
        # a failure stops the job: source text must not be passed off as a translation
        results[i] = await fallback_translate(segments[i])
    return [r if r is not None else "" for r in results]
