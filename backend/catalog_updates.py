"""
catalog_updates.py - Gemini's models and Microsoft's voices kept up to date by themselves: new ones taken into use,
failed and obsolete ones dropped, and a notice in the page about every change.

Gemini models
* Each key's list of models (ai_polisher._get_available_models) is asked again once it is a day old (before: once
  per server start). The first list a server sees is where it starts from.
* A model that appears later is recorded. A new stable Gemini Flash or Flash-Lite of a newer version than every one
  BookApp names is tried with one short request: when it answers with the key's allowance it is used first in its kind
  from then on, for translations, Book Insights and comics ("model_in_use"); otherwise it is dropped for now and tried
  again a week later. Any other new model (a preview, a Pro, a variant) comes after the known ones ("models_found").
* A model is dropped from every list BookApp uses ("models_dropped") when Google's lists no longer have it on two
  daily checks in a row (retired), or when it failed for good on 3 different days without a success between them:
  "not found", or not in the keys' plan (a daily limit of zero). A daily limit used up is no failure. A dropped model
  that Google lists again comes back; one not in the plan is tried again a week later.
* Without user accounts the server also asks with its own keys once a day. With accounts every user's own requests
  ask with their own keys: no user's key is used for anyone else's work.

Microsoft voices
* Once a day the voices of BookApp's eight languages (edge_tts.list_voices) are compared with the day before; the
  first list is where the server starts from (voices BookApp does not offer stay out). A new voice reads a short
  sentence first: when it speaks it is added to its language ("voices_added"); one that does not is tried again the
  next days (7 times), then once a week.
* A voice is dropped ("voices_dropped") when Microsoft's list no longer has it, or when it refused to speak on 3
  different days without speaking between them; never the last voice of a language. A saved choice of a dropped voice
  is read by another voice of its language. A list much shorter than the day before is taken for a glitch.

Kept in data/catalog_updates.json; the page shows the news (the models' to administrators only) until dismissed.
BOOKAPP_CATALOG_CHECK=0 turns the daily check off (the test sandbox never runs it); what was found stays in use.
"""

import asyncio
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

CHECK_EVERY = 24 * 3600
FIRST_CHECK_DELAY = 180
MODELS_TTL = 24 * 3600            # a key's list of models is asked again when it is this old
MISSING_LISTS_TO_RETIRE = 2       # daily lists in a row without a model: it was retired
FAIL_DAYS_TO_DROP = 3             # days with a lasting failure and no success between them
RECHECK_AFTER = 7 * 24 * 3600     # a model not in the plan, a voice that did not speak: tried again after this
MAX_VOICE_TRIES = 7
MAX_NEW_VOICES_PER_CHECK = 10
VOICE_LIST_GLITCH = 0.8           # a list with fewer voices than this share of the day before changes nothing
MAX_EVENTS = 50
PROBE_TIMEOUT = 30.0

LANGUAGE_OF_PREFIX = {"en": "english", "el": "greek", "fr": "french", "de": "german", "es": "spanish",
                      "it": "italian", "pt": "portuguese", "ru": "russian"}
MAIN_LOCALE = {"english": "en-US", "greek": "el-GR", "french": "fr-FR", "german": "de-DE", "spanish": "es-ES",
               "italian": "it-IT", "portuguese": "pt-PT", "russian": "ru-RU"}
_SAMPLE = {"english": "Hello, this is a voice check.", "greek": "Γεια σας, αυτός είναι ένας έλεγχος φωνής."}

_MODEL_RE = re.compile(r"^gemini-(\d+(?:\.\d+)?)-(flash-lite|flash|pro)(-.+)?$")

_lock = threading.RLock()
_tasks: set = set()
_cache: Dict[str, Any] = {}       # "dropped": {model}, "promoted": [model], "failing": {model}; from the file


# ---------------------------------------------------------------------------
# The store
# ---------------------------------------------------------------------------

def _now() -> float:
    return time.time()


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.localtime(_now()))


def _path() -> Path:
    from backend import database
    return Path(database.DB_DIR) / "catalog_updates.json"


def _blank() -> Dict[str, Any]:
    return {"models": {"baseline": False, "info": {}},
            "voices": {"baseline": False, "known": [], "added": {}, "dropped": {}, "pending": {}, "fail_days": {}},
            "events": [], "next_id": 1}


def _load() -> Dict[str, Any]:
    data = _blank()
    try:
        stored = json.loads(_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return data
    except Exception as e:
        from backend.series import keep_unreadable
        logger.warning(f"[Catalog] catalog_updates.json unreadable, starting afresh (a copy is kept as .corrupt): {e}")
        keep_unreadable(_path())
        return data
    if isinstance(stored, dict):
        for part in ("models", "voices"):
            if isinstance(stored.get(part), dict):
                data[part].update(stored[part])
        if isinstance(stored.get("events"), list):
            data["events"] = [ev for ev in stored["events"] if isinstance(ev, dict)]
        data["next_id"] = int(stored.get("next_id") or len(data["events"]) + 1)
        if stored.get("checked_at"):
            data["checked_at"] = float(stored["checked_at"])
    return data


def _save(data: Dict[str, Any]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    _remember(data)


def _remember(data: Dict[str, Any]) -> None:
    info = data["models"]["info"]
    promoted = [m for m, i in info.items() if i.get("status") == "in_use" and i.get("promoted")]
    promoted.sort(key=lambda m: (_tier(m) != "flash", -(_version(m) or 0)))
    _cache.update(dropped={m for m, i in info.items() if i.get("status") == "dropped"}, promoted=promoted,
                  failing={m for m, i in info.items() if i.get("fail_days")})


def _state() -> Dict[str, Any]:
    if "dropped" not in _cache:
        with _lock:
            _remember(_load())
    return _cache


def _event(data: Dict[str, Any], kind: str, items: List[Dict[str, Any]]) -> None:
    if not items:
        return
    data["events"].append({"id": data["next_id"], "at": _now(), "kind": kind, "items": items})
    data["next_id"] += 1
    data["events"] = data["events"][-MAX_EVENTS:]
    logger.info(f"[Catalog] {kind}: {', '.join(i.get('label') or i.get('name', '') for i in items)}")


def reset_cache() -> None:
    """Forgets the state read into memory, so the next call reads the file again (tests start clean with it)."""
    _cache.clear()


def monitoring_enabled() -> bool:
    if os.environ.get("BOOKAPP_TEST_MODE") == "1":
        return False
    return os.environ.get("BOOKAPP_CATALOG_CHECK", "1").strip().lower() not in ("0", "false", "no", "off")


# ---------------------------------------------------------------------------
# Gemini models
# ---------------------------------------------------------------------------

def _tier(name: str) -> Optional[str]:
    n = (name or "").lower()
    if not n.startswith("gemini"):
        return None
    return "flash-lite" if "flash-lite" in n else "flash" if "flash" in n else "pro" if "pro" in n else None


def _version(name: str) -> Optional[float]:
    m = _MODEL_RE.match((name or "").lower())
    return float(m.group(1)) if m else None


def _stable(name: str) -> bool:
    m = _MODEL_RE.match((name or "").lower())
    return bool(m) and m.group(3) is None


def app_models() -> List[str]:
    """Every model BookApp names in its code (text, light work, comics)."""
    from backend.ai_polisher import PREFERRED_FLASH_MODELS
    from backend.comic_translator import VISION_MODELS_PRIORITY
    from backend.scan_reader import LIGHT_MODELS_FIRST
    out: List[str] = []
    for m in [*PREFERRED_FLASH_MODELS, *VISION_MODELS_PRIORITY, *LIGHT_MODELS_FIRST]:
        if m not in out:
            out.append(m)
    return out


def _newest_known(tier: str) -> float:
    return max((_version(m) or 0.0 for m in app_models() if _tier(m) == tier), default=0.0)


def arrange(order: Iterable[str]) -> List[str]:
    """A list of models as BookApp uses it now: the new models in use put first in their kind (Flash, Flash-Lite),
    the dropped ones taken out (never all of them)."""
    order = list(order or [])
    st = _state()
    out = [m for m in order if m not in st["dropped"]]
    for model in reversed(st["promoted"]):
        if model in out:
            out.remove(model)
        tier = _tier(model)
        at = next((i for i, m in enumerate(out) if _tier(m) == tier), None)
        if at is not None:  # only into a list of its kind (light work keeps its light models)
            out.insert(at, model)
    return out or order


def is_dropped(model: str) -> bool:
    return model in _state()["dropped"]


def note_models(models: List[str]) -> List[str]:
    """A key's fresh list of models: new ones recorded, missing ones counted, retired ones dropped and listed ones
    brought back. Returns the models to try (new versions, and dropped ones whose week has passed)."""
    now, today = _now(), _today()
    listed = set(models or [])
    if not listed:
        return []
    to_try: List[str] = []
    with _lock:
        data = _load()
        m = data["models"]
        info = m["info"]
        if not m.get("baseline"):
            for name in sorted(listed | set(app_models())):
                info[name] = {"first_seen": now, "last_listed": now, "missing": 0, "status": "in_use"}
                if name not in listed:  # named in the code, not offered by Google: dropped if the next day agrees
                    info[name].update(last_listed=0, missing=1, missing_day=today)
            m["baseline"] = True
            _save(data)
            return []
        found, back, dropped = [], [], []
        for name in listed:
            item = info.get(name)
            if item is None:
                newer = (_tier(name) in ("flash", "flash-lite") and _stable(name)
                         and (_version(name) or 0) > _newest_known(_tier(name)))
                info[name] = {"first_seen": now, "last_listed": now, "missing": 0,
                              "status": "candidate" if newer else "in_use"}
                if newer:
                    to_try.append(name)
                else:
                    found.append({"name": name})
                continue
            item.update(last_listed=now, missing=0)
            if item.get("status") == "dropped":
                if item.get("why") == "retired":
                    item.update(status="in_use", why="", fail_days=[])
                    back.append({"name": name})
                elif now - float(item.get("checked_at") or 0) >= RECHECK_AFTER:
                    to_try.append(name)
            elif item.get("status") == "candidate":
                to_try.append(name)
        for name, item in info.items():
            if name in listed or item.get("status") in ("dropped", "candidate"):
                continue
            if item.get("missing_day") != today:
                item["missing"] = int(item.get("missing") or 0) + 1
                item["missing_day"] = today
            if item["missing"] >= MISSING_LISTS_TO_RETIRE:
                item.update(status="dropped", why="retired", checked_at=now)
                dropped.append({"name": name, "why": "retired"})
        _event(data, "models_found", found)
        _event(data, "models_back", back)
        _event(data, "models_dropped", dropped)
        _save(data)
    return to_try


def note_model_failure(model: str, kind: str) -> None:
    """A lasting failure of a model on a key: "not_found" (404) or "not_available" (not in the plan, a daily limit of
    zero). On FAIL_DAYS_TO_DROP different days without a success between them it is dropped."""
    today, now = _today(), _now()
    with _lock:
        data = _load()
        item = data["models"]["info"].setdefault(model, {"first_seen": now, "last_listed": 0, "missing": 0,
                                                         "status": "in_use"})
        days = list(item.get("fail_days") or [])
        if today in days or item.get("status") == "dropped":
            return
        days.append(today)
        item["fail_days"] = days[-FAIL_DAYS_TO_DROP:]
        if len(item["fail_days"]) >= FAIL_DAYS_TO_DROP:
            item.update(status="dropped", why=kind, checked_at=now, promoted=False)
            _event(data, "models_dropped", [{"name": model, "why": kind}])
        _save(data)


def note_model_success(model: str) -> None:
    """A model answered: its failing days are forgotten (cheap when it had none)."""
    if model not in _state()["failing"]:
        return
    with _lock:
        data = _load()
        item = data["models"]["info"].get(model)
        if item and item.get("fail_days"):
            item["fail_days"] = []
            _save(data)


async def probe(model: str, api_key: str, session=None) -> Tuple[bool, str]:
    """One short request to a model: (whether it answered, why not)."""
    import aiohttp
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    body = {"contents": [{"parts": [{"text": "Reply with the single word OK."}]}],
            "generationConfig": {"maxOutputTokens": 16, "temperature": 0}}
    own = session is None
    session = session or aiohttp.ClientSession()
    try:
        async with session.post(url, json=body, headers={"x-goog-api-key": api_key},
                                timeout=aiohttp.ClientTimeout(total=PROBE_TIMEOUT)) as resp:
            text = await resp.text()
            if resp.status == 200:
                return True, ""
            if resp.status == 429 and not re.search(r"limit:\s*0(?![\d.])", text.lower()):
                return True, "busy"  # in the plan, only its allowance is used up for now
            return False, f"HTTP {resp.status}"
    except Exception as e:
        return False, type(e).__name__
    finally:
        if own:
            await session.close()


async def try_models(models: List[str], api_key: str, prober: Optional[Callable] = None) -> None:
    """The models note_models gave: in use (first in their kind when newer) or dropped for a week."""
    prober = prober or probe
    for name in models:
        ok, why = await prober(name, api_key)
        now = _now()
        with _lock:
            data = _load()
            item = data["models"]["info"].setdefault(name, {"first_seen": now, "last_listed": now, "missing": 0})
            was = item.get("status")
            if ok:
                newer = _stable(name) and (_version(name) or 0) > _newest_known(_tier(name) or "")
                item.update(status="in_use", why="", fail_days=[], checked_at=now, promoted=bool(newer))
                _event(data, "model_in_use", [{"name": name, "first": bool(newer)}])
            else:
                item.update(status="dropped", why="not_available", checked_at=now, promoted=False)
                if was != "dropped":
                    _event(data, "models_dropped", [{"name": name, "why": "not_available", "detail": why}])
            _save(data)


def after_discovery(models: List[str], api_key: str) -> None:
    """Called with a key's fresh list (in a running event loop): recorded now, new models tried in the background."""
    to_try = note_models(models)
    if not to_try:
        return
    try:
        task = asyncio.get_running_loop().create_task(try_models(to_try, api_key))
    except RuntimeError:
        return
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def check_models() -> Dict[str, Any]:
    """The daily check with the server's own keys (without user accounts only)."""
    from backend import auth
    if auth.is_enabled():
        return {"skipped": "user accounts: each user's requests check with their own keys"}
    from backend.gemini_key_pool import GeminiKeyPool
    from backend import ai_polisher
    import aiohttp
    keys = [k for k in GeminiKeyPool.get_keys() if k and not k.startswith(("AQ.Test", "AIzaTest"))]
    if not keys:
        return {"skipped": "no Gemini key"}
    listed = 0
    async with aiohttp.ClientSession() as session:
        for key in keys:
            ai_polisher.forget_models_of(key)
            models = await ai_polisher._get_available_models(key, session)
            listed = max(listed, len(models))
    await asyncio.gather(*list(_tasks), return_exceptions=True)
    return {"keys": len(keys), "models": listed}


# ---------------------------------------------------------------------------
# Microsoft voices
# ---------------------------------------------------------------------------

def language_of(code: str) -> Optional[str]:
    return LANGUAGE_OF_PREFIX.get((code or "").split("-")[0].lower())


def label_of(voice: Dict[str, Any]) -> str:
    """'en-GB-OliviaNeural' -> 'Olivia (Female, United Kingdom)'; the main locale of its language has no place name."""
    code = voice.get("ShortName", "")
    name = code.split("-", 2)[-1]
    name = re.sub(r"Neural$", "", name)
    name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).strip() or code
    gender = voice.get("Gender") or "Voice"
    lang = language_of(code)
    locale = voice.get("Locale") or "-".join(code.split("-")[:2])
    if lang and locale != MAIN_LOCALE.get(lang):
        place = re.search(r"\(([^)]+)\)", voice.get("LocaleName") or voice.get("FriendlyName") or "")
        return f"{name} ({gender}, {place.group(1) if place else locale})"
    return f"{name} ({gender})"


async def _speaks(code: str) -> bool:
    import edge_tts
    from backend.tts_engine import _PREVIEW_TEXTS
    lang = language_of(code) or "english"
    text = _SAMPLE.get(lang) or _PREVIEW_TEXTS.get(code[:2].lower()) or _SAMPLE["english"]
    total = 0

    async def read():
        nonlocal total
        async for chunk in edge_tts.Communicate(text, code).stream():
            if chunk.get("type") == "audio":
                total += len(chunk.get("data") or b"")
    try:
        await asyncio.wait_for(read(), PROBE_TIMEOUT)
    except asyncio.CancelledError:
        raise
    except Exception:
        return False
    return total > 0


async def _microsoft_voices() -> List[Dict[str, Any]]:
    import edge_tts
    return await asyncio.wait_for(edge_tts.list_voices(), PROBE_TIMEOUT)


def _offered(data: Dict[str, Any]) -> Dict[str, Tuple[str, str]]:
    """{voice code: (language, label)} BookApp offers now (its own list, the added ones; not the dropped ones)."""
    from backend.tts_engine import BASE_VOICES
    out = {code: (lang, label) for lang, voices in BASE_VOICES.items() for label, code in voices.items()}
    for code, item in data["voices"]["added"].items():
        out[code] = (item.get("language", ""), item.get("label", code))
    return out


async def check_voices(fetch: Optional[Callable] = None, speaks: Optional[Callable] = None) -> Dict[str, Any]:
    """The daily comparison with Microsoft's list: new voices that speak added, missing ones dropped."""
    from backend.tts_engine import _RETIRED_VOICES
    fetch, speaks = fetch or _microsoft_voices, speaks or _speaks
    voices = await fetch()
    ours = {v["ShortName"]: v for v in voices or [] if isinstance(v, dict) and language_of(v.get("ShortName", ""))}
    now = _now()
    with _lock:
        data = _load()
        vs = data["voices"]
        if not vs.get("baseline"):
            vs.update(baseline=True, known=sorted(ours), checked_at=now)
            _save(data)
            return {"baseline": len(ours)}
        known = set(vs.get("known") or [])
        if len(ours) < VOICE_LIST_GLITCH * len(known):
            logger.warning(f"[Catalog] Microsoft listed {len(ours)} voices of BookApp's languages, "
                           f"{len(known)} the day before: taken for a glitch, nothing changed.")
            return {"glitch": len(ours)}
        retired = {k for k in _RETIRED_VOICES if k.endswith("neural")}  # taken out of BookApp on purpose (Athina)
        pending = vs.setdefault("pending", {})

        def due(voice_code: str) -> bool:  # a voice that did not speak: the next days, then once a week
            p = pending.get(voice_code)
            if not p:
                return True
            wait = RECHECK_AFTER if int(p.get("tries") or 0) >= MAX_VOICE_TRIES else 20 * 3600
            return now - float(p.get("tried_at") or 0) >= wait
        new = [c for c in sorted(ours) if c not in known and c not in vs["added"] and c.lower() not in retired
               and due(c)]
        offered = _offered(data)
        gone = [c for c in known if c not in ours]
    spoke = {}
    for code in new[:MAX_NEW_VOICES_PER_CHECK]:
        spoke[code] = await speaks(code)
    with _lock:
        data = _load()
        vs = data["voices"]
        pending = vs.setdefault("pending", {})
        added, dropped, back = [], [], []
        for code, ok in spoke.items():
            if ok:
                lang = language_of(code)
                item = {"language": lang, "label": label_of(ours[code]), "locale": ours[code].get("Locale", ""),
                        "gender": ours[code].get("Gender", ""), "added_at": now}
                vs["added"][code] = item
                pending.pop(code, None)
                added.append({"code": code, "label": item["label"], "language": lang})
            else:
                p = pending.setdefault(code, {"first_seen": now, "tries": 0})
                p.update(tries=int(p.get("tries") or 0) + 1, tried_at=now)
        for code in gone:
            if code in offered and code not in vs["dropped"]:
                lang, label = offered[code]
                vs["dropped"][code] = {"at": now, "why": "removed", "language": lang, "label": label}
                vs["added"].pop(code, None)
                dropped.append({"code": code, "label": label, "language": lang, "why": "removed"})
        for code in list(vs["dropped"]):
            if code in ours and vs["dropped"][code].get("why") == "removed":
                item = vs["dropped"].pop(code)
                back.append({"code": code, "label": item.get("label", code), "language": item.get("language", "")})
        vs["known"] = sorted(c for c in ours if c not in pending)
        vs["checked_at"] = now
        _event(data, "voices_added", added)
        _event(data, "voices_dropped", dropped)
        _event(data, "voices_back", back)
        _save(data)
    apply_voices()
    return {"listed": len(ours), "added": len(added), "dropped": len(dropped), "tried": len(spoke)}


def note_voice_result(code: str, spoke: bool) -> None:
    """After a narration: a voice that refused every part it was given on FAIL_DAYS_TO_DROP different days, without
    speaking between them, is dropped (never the last voice of its language)."""
    today = _today()
    with _lock:
        data = _load()
        vs = data["voices"]
        days = vs.setdefault("fail_days", {}).get(code) or []
        if spoke:
            if days:
                vs["fail_days"].pop(code, None)
                _save(data)
            return
        if today in days or code in vs["dropped"]:
            return
        days = (days + [today])[-FAIL_DAYS_TO_DROP:]
        vs["fail_days"][code] = days
        offered = _offered(data)
        if len(days) >= FAIL_DAYS_TO_DROP and code in offered:
            lang, label = offered[code]
            others = [c for c, (lg, _l) in offered.items() if lg == lang and c != code and c not in vs["dropped"]]
            if others:
                vs["dropped"][code] = {"at": _now(), "why": "refuses", "language": lang, "label": label}
                vs["added"].pop(code, None)
                _event(data, "voices_dropped", [{"code": code, "label": label, "language": lang, "why": "refuses"}])
        _save(data)
    apply_voices()


def apply_voices(data: Optional[Dict[str, Any]] = None) -> None:
    """The voices BookApp offers: its own list, with the added voices and without the dropped ones (at least one per
    language), and who reads for a voice that refuses."""
    from backend import tts_engine
    with _lock:
        data = data or _load()
    vs = data["voices"]
    rebuilt: Dict[str, Dict[str, str]] = {lang: dict(v) for lang, v in tts_engine.BASE_VOICES.items()}
    for code, item in sorted(vs["added"].items(), key=lambda kv: kv[1].get("added_at") or 0):
        lang = item.get("language")
        if lang not in rebuilt or code in rebuilt[lang].values():
            continue
        label = item.get("label") or code
        if label in rebuilt[lang]:
            label = f"{label} [{item.get('locale') or code}]"
        rebuilt[lang][label] = code
    for lang, voices in rebuilt.items():
        keep = {label: code for label, code in voices.items() if code not in vs["dropped"]}
        rebuilt[lang] = keep or voices
    tts_engine.VOICES.clear()
    tts_engine.VOICES.update(rebuilt)
    fallbacks = tts_engine._FALLBACK_VOICES
    for code in list(fallbacks):  # restored from the code's own map first
        if code not in tts_engine.BASE_FALLBACKS:
            del fallbacks[code]
    fallbacks.update(tts_engine.BASE_FALLBACKS)
    for lang, voices in rebuilt.items():
        codes = list(voices.values())
        sex = {code: ("Female" if "(Female" in label else "Male" if "(Male" in label else "") for label, code in voices.items()}
        for code in codes:
            sub = fallbacks.get(code)
            if sub is None or sub in vs["dropped"] or sub == code or sub not in codes and language_of(sub) == lang:
                same = [c for c in codes if c != code and sex.get(c) == sex.get(code)]
                others = same or [c for c in codes if c != code]
                if others:
                    fallbacks[code] = others[0]
                else:
                    fallbacks.pop(code, None)


# ---------------------------------------------------------------------------
# The news for the page, the daily check
# ---------------------------------------------------------------------------

MODEL_EVENTS = ("model_in_use", "models_found", "models_back", "models_dropped")


def news(after: int = 0, models: bool = True) -> Dict[str, Any]:
    """The changes after event `after` (the models' only for those who may see them)."""
    with _lock:
        data = _load()
    events = [e for e in data["events"] if int(e.get("id") or 0) > after and (models or e.get("kind") not in MODEL_EVENTS)]
    return {"events": events, "latest": data["next_id"] - 1}


async def check_now() -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    try:
        out["voices"] = await check_voices()
    except Exception as e:
        logger.warning(f"[Catalog] Microsoft's voices not checked: {e}")
        out["voices"] = {"error": type(e).__name__}
    try:
        out["models"] = await check_models()
    except Exception as e:
        logger.warning(f"[Catalog] Gemini's models not checked: {e}")
        out["models"] = {"error": type(e).__name__}
    with _lock:
        data = _load()
        data["checked_at"] = _now()
        _save(data)
    return out


async def monitor() -> None:
    """The server's background check (started with the server unless turned off)."""
    await asyncio.sleep(FIRST_CHECK_DELAY)
    while True:
        try:
            with _lock:
                last = float(_load().get("checked_at") or 0)
            wait = last + CHECK_EVERY - _now()
            if wait <= 0:
                await check_now()
                continue
            await asyncio.sleep(min(wait, 3600.0))
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.debug(f"[Catalog] Check loop: {e}")
            await asyncio.sleep(600.0)
