"""
ai_engines.py - Optional paid AI engines next to Gemini, the free default: Claude (Anthropic) and OpenAI.

Each user (with user accounts on; the one shared setting otherwise) picks the AI engine in the 🔑 window: Gemini
(free), Claude or OpenAI. A paid engine runs only when it is picked and has a key: nothing ever switches to it by
itself. Comics always use Gemini (balloon positions), and so does the free engine's stand-in when Google refuses.

Every request to a paid engine is charged to the user's own account with that company. The cost is estimated before
a job (estimate_cost), counted after every request (record_paid_usage: per job, and today per user) and shown in the
page, with a standing 💳 notice wherever a paid engine is involved.

The rest of the app keeps asking for "the Gemini key": gemini_key_pool.resolve_gemini_api_key() returns a marker
(marker(engine), never the key) when a paid engine is picked, and ai_polisher._call_gemini_api hands such calls to
generate() here. The paid key itself never leaves this module and the engine modules (anthropic_engine.py,
openai_engine.py), and the page only ever sees it masked.
"""

import asyncio
import contextvars
import logging
import threading
import time
import weakref
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

GEMINI = "gemini"
PAID = ("anthropic", "openai")
ENGINE_MARK = "@engine:"   # stands in for a key: "@engine:anthropic"
PRICES_AS_OF = "2026-12-01"

# Prices in US dollars per million tokens (standard tier), as published by each company on PRICES_AS_OF.
# Anthropic: "write" is a prompt-cache write (5-minute cache: 1.25x input), "cached" a cache read.
# OpenAI: "cached" is the price of the input tokens its automatic prompt cache served.
# "long": a request whose input is above "above" tokens is billed at these prices (Claude Haiku 5.5, OpenAI).
ENGINES: Dict[str, Dict[str, Any]] = {
    "anthropic": {
        "label": "Claude",
        "company": "Anthropic",
        "package": "anthropic",
        "default_model": "claude-opus-5-5",
        "key_prefix": "sk-ant-",
        # Not offered, but a server-side refusal fallback may answer with one of them: priced at its own price
        "price_only": [
            {"id": "claude-opus-5", "label": "Claude Opus 5", "in": 5.00, "out": 25.00, "cached": 0.50, "write": 6.25},
            {"id": "claude-opus-4-8", "label": "Claude Opus 4.8", "in": 5.00, "out": 25.00, "cached": 0.50,
             "write": 6.25},
            {"id": "claude-sonnet-5", "label": "Claude Sonnet 5", "in": 2.00, "out": 10.00, "cached": 0.20,
             "write": 2.50},
        ],
        "keys_url": "https://console.anthropic.com/settings/keys",
        "pricing_url": "https://platform.claude.com/docs/en/about-claude/pricing",
        "models": [
            {"id": "claude-opus-5-5", "label": "Claude Opus 5.5", "in": 4.00, "out": 20.00, "cached": 0.20,
             "write": 5.00},
            {"id": "claude-sonnet-5-5", "label": "Claude Sonnet 5.5", "in": 2.00, "out": 10.00, "cached": 0.10,
             "write": 2.50},
            {"id": "claude-haiku-5-5", "label": "Claude Haiku 5.5", "in": 0.10, "out": 0.50, "cached": 0.01,
             "write": 0.125,
             "long": {"above": 100_000, "in": 0.50, "out": 2.50, "cached": 0.05, "write": 0.625}},
        ],
    },
    "openai": {
        "label": "OpenAI",
        "company": "OpenAI",
        "package": "openai",
        "default_model": "gpt-6.2-astra",
        "key_prefix": "sk-",
        "keys_url": "https://platform.openai.com/api-keys",
        "pricing_url": "https://developers.openai.com/api/docs/pricing",
        "models": [
            {"id": "gpt-6.2-astra", "label": "GPT-6.2 Astra", "in": 8.00, "out": 40.00, "cached": 0.40,
             "long": {"above": 272_000, "in": 16.00, "out": 60.00, "cached": 0.80}},
            {"id": "gpt-6.2-sol", "label": "GPT-6.2 Sol", "in": 2.00, "out": 10.00, "cached": 0.10,
             "long": {"above": 272_000, "in": 4.00, "out": 15.00, "cached": 0.20}},
            {"id": "gpt-6.1-terra", "label": "GPT-6.1 Terra", "in": 1.00, "out": 5.00, "cached": 0.05,
             "long": {"above": 272_000, "in": 2.00, "out": 7.50, "cached": 0.10}},
            {"id": "gpt-6-luna", "label": "GPT-6 Luna", "in": 0.10, "out": 0.50, "cached": 0.01,
             "long": {"above": 272_000, "in": 0.20, "out": 0.75, "cached": 0.02}},
        ],
    },
}

# At most this many requests of one engine at the same time (the companies' per-minute limits; retries follow them),
# per event loop: a semaphore belongs to the loop it first waited in, and a later loop can reuse a closed one's id
_CONCURRENCY = 4
_SEMAPHORES: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Dict[str, asyncio.Semaphore]]" = \
    weakref.WeakKeyDictionary()

# Work that must use Gemini whatever engine is picked (a queued document queued for Gemini): see set_gemini_only
_GEMINI_ONLY: contextvars.ContextVar[bool] = contextvars.ContextVar("ai_engine_gemini_only", default=False)


class PaidEngineError(PermissionError):
    """
    A paid engine refused the work: the key is not valid, the account has no credit, a spending or request limit was
    reached, or the model is not available to the account. The job stops with this message (a PermissionError, so no
    pipeline falls back to another engine without saying so) and is not retried by itself: each retry would cost.
    """


class PaidAnswerTruncated(RuntimeError):
    """The answer reached the output limit (the pipelines split the work and ask again)."""


class PaidAnswerBlocked(RuntimeError):
    """The engine declined or gave no text (the pipelines treat it like a blocked answer)."""


@dataclass
class Answer:
    text: str
    model: str
    input_tokens: int = 0          # input billed at the full price
    cache_write_tokens: int = 0    # Anthropic: written to the prompt cache
    cached_tokens: int = 0         # served from the prompt cache
    output_tokens: int = 0         # visible text and reasoning ("thinking") tokens: both billed as output
    extra: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------

def model_info(engine: str, model: str) -> Optional[Dict[str, Any]]:
    for m in ENGINES.get(engine, {}).get("models", []):
        if m["id"] == model:
            return m
    return None


def _price_info(engine: str, model: str) -> Optional[Dict[str, Any]]:
    """The prices of a model: one offered, or one a refusal fallback may answer with."""
    e = ENGINES.get(engine, {})
    return next((m for m in (*e.get("models", []), *e.get("price_only", [])) if m["id"] == model), None)


def known_model(engine: str, name: Optional[str]) -> Optional[str]:
    """The priced model an answer names: its id, or the id a dated snapshot starts with ('gpt-6-luna-2026-…')."""
    if not name:
        return None
    e = ENGINES.get(engine, {})
    ids = sorted((m["id"] for m in (*e.get("models", []), *e.get("price_only", []))), key=len, reverse=True)
    return next((i for i in ids if name == i or name.startswith(i + "-")), None)


def engine_label(engine: str, model: str = "") -> str:
    info = model_info(engine, model) if model else None
    if info:
        return info["label"]
    return ENGINES.get(engine, {}).get("label", "Gemini")


def catalogue() -> Dict[str, Any]:
    """What the 🔑 window offers: every paid engine with its models and prices (no keys)."""
    return {
        "prices_as_of": PRICES_AS_OF,
        "engines": {
            name: {k: e[k] for k in ("label", "company", "default_model", "keys_url", "pricing_url")}
            | {"models": [dict(m) for m in e["models"]]}
            for name, e in ENGINES.items()
        },
    }


# ---------------------------------------------------------------------------
# Settings: the picked engine, keys and models (per user with accounts on)
# ---------------------------------------------------------------------------

_SETTING_NAMES = {"engine": "ai_engine", "anthropic_key": "anthropic_api_key", "anthropic_model": "anthropic_model",
                  "openai_key": "openai_api_key", "openai_model": "openai_model"}
_COLUMNS = ("engine", "anthropic_key", "anthropic_model", "openai_key", "openai_model")


def _owner() -> Optional[str]:
    """None: the one shared setting (accounts off). Otherwise the user whose engine and keys the work uses."""
    from backend import auth
    if not auth.is_enabled():
        return None
    from backend.request_context import key_owner_id
    return key_owner_id() or ""


def _empty() -> Dict[str, str]:
    return {c: "" for c in _COLUMNS}


def _read(owner: Optional[str]) -> Dict[str, str]:
    if owner is None:
        from backend.settings_manager import load_settings
        s = load_settings()
        return {c: str(s.get(_SETTING_NAMES[c]) or "") for c in _COLUMNS}
    if not owner:
        return _empty()  # user accounts on, nobody signed in: nothing but the free engines
    from backend import auth
    with auth._db() as c:
        row = c.execute(f"SELECT {', '.join(_COLUMNS)} FROM user_ai_engines WHERE user_id = ?", (owner,)).fetchone()
    return {col: str(row[col] or "") for col in _COLUMNS} if row else _empty()


def _write(owner: Optional[str], values: Dict[str, str]) -> None:
    if owner is None:
        from backend.settings_manager import _settings_lock, load_settings, save_settings
        with _settings_lock:
            s = load_settings()
            for col in _COLUMNS:
                name = _SETTING_NAMES[col]
                if values.get(col):
                    s[name] = values[col]
                else:
                    s.pop(name, None)
            save_settings(s)
        return
    if not owner:
        raise ValueError("The AI engine belongs to a signed-in user.")
    from backend import auth
    with auth._db() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("DELETE FROM user_ai_engines WHERE user_id = ?", (owner,))
        if any(values.get(col) for col in _COLUMNS):
            c.execute(f"INSERT INTO user_ai_engines (user_id, {', '.join(_COLUMNS)}, updated_at) "
                      f"VALUES (?, {', '.join('?' for _ in _COLUMNS)}, ?)",
                      (owner, *[values.get(col) or "" for col in _COLUMNS], time.time()))


def get_config(owner: Any = "current") -> Dict[str, Any]:
    """{'engine': 'gemini'|'anthropic'|'openai', 'anthropic': {'key', 'model'}, 'openai': {'key', 'model'}}."""
    raw = _read(_owner() if owner == "current" else owner)
    cfg: Dict[str, Any] = {"engine": raw["engine"] if raw["engine"] in PAID else GEMINI}
    for name in PAID:
        model = raw[f"{name}_model"]
        if not model_info(name, model):
            model = ENGINES[name]["default_model"]
        cfg[name] = {"key": raw[f"{name}_key"].strip(), "model": model}
    if cfg["engine"] in PAID and not cfg[cfg["engine"]]["key"]:
        cfg["engine"] = GEMINI  # a paid engine without its key is not picked
    return cfg


def set_gemini_only(on: bool) -> None:
    """For the work of the current task: Gemini whatever engine is picked (on), or the picked engine (off)."""
    _GEMINI_ONLY.set(bool(on))


def chosen_paid_engine() -> Optional[str]:
    """The paid engine the current work uses, or None (Gemini, or the free engines)."""
    if _GEMINI_ONLY.get():
        return None
    try:
        engine = get_config()["engine"]
    except Exception as e:  # the settings cannot be read: never charge anyone by accident
        logger.warning(f"[AI engine] Settings not readable ({e}): using Gemini.")
        return None
    return engine if engine in PAID else None


def marker(engine: str) -> str:
    return ENGINE_MARK + engine


def engine_of_key(key: Any) -> Optional[str]:
    """The paid engine a value from resolve_gemini_api_key stands for, or None for a Gemini key."""
    if isinstance(key, str) and key.startswith(ENGINE_MARK):
        name = key[len(ENGINE_MARK):]
        return name if name in PAID else None
    return None


def _mask(key: str) -> str:
    from backend.gemini_key_pool import mask_api_key
    return mask_api_key(key) if key else ""


def set_config(engine: Optional[str] = None, keys: Optional[Dict[str, Optional[str]]] = None,
               models: Optional[Dict[str, Optional[str]]] = None) -> Dict[str, Any]:
    """
    Saves the picked engine and the paid engines' keys and models. A masked key sent back keeps the stored key; an
    empty one removes it (and a paid engine left without its key is no longer picked). Raises ValueError with a
    message for the user when something does not fit.
    """
    owner = _owner()
    raw = _read(owner)
    from backend.gemini_key_pool import is_masked_key
    for name, value in (keys or {}).items():
        if name not in PAID or value is None:
            continue
        value = value.strip()
        if value and is_masked_key(value):
            continue  # unchanged
        if value:
            prefix = ENGINES[name]["key_prefix"]
            if not value.startswith(prefix) or " " in value or len(value) < 20:
                raise ValueError(f"Αυτό δεν μοιάζει με κλειδί {ENGINES[name]['label']} "
                                 f"({ENGINES[name]['company']}): ένα κλειδί του αρχίζει με «{prefix}».")
            if name == "openai" and value.startswith(ENGINES["anthropic"]["key_prefix"]):
                raise ValueError("Αυτό είναι κλειδί Claude (Anthropic): βάλτε το στη θέση του Claude.")
        raw[f"{name}_key"] = value
    for name, model in (models or {}).items():
        if name in PAID and model:
            if not model_info(name, model):
                raise ValueError(f"Άγνωστο μοντέλο {ENGINES[name]['label']}: {model}")
            raw[f"{name}_model"] = model
    if engine is not None:
        engine = engine.strip().lower()
        if engine not in (GEMINI, *PAID):
            raise ValueError(f"Άγνωστη μηχανή AI: {engine}")
        if engine in PAID and not raw[f"{engine}_key"]:
            raise ValueError(f"Για να διαλέξετε το {ENGINES[engine]['label']}, βάλτε πρώτα το κλειδί του.")
        raw["engine"] = "" if engine == GEMINI else engine
    if raw["engine"] in PAID and not raw[f"{raw['engine']}_key"]:
        raw["engine"] = ""  # its key was removed: back to Gemini
    _write(owner, raw)
    return public_config()


def _model_costs(engine: str) -> Dict[str, Any]:
    """Per model: about what 100 pages cost (measured or rough) and what the 🧪 cost test costs."""
    out = {}
    for m in ENGINES[engine]["models"]:
        page = per_100_pages(engine, m["id"])
        test = estimate_cost(engine, m["id"], 1, len(COST_TEST_TEXT))
        out[m["id"]] = {"per_100_pages_low": page["low_usd"], "per_100_pages_high": page["high_usd"],
                        "basis": page["basis"], "cost_test_usd": max(test["high_usd"], 0.01)}
    return out


def public_config() -> Dict[str, Any]:
    """The engine settings for the page: masked keys only."""
    cfg = get_config()
    return {
        "ai_engine": cfg["engine"],
        "ai_engine_label": engine_label(cfg["engine"], cfg[cfg["engine"]]["model"]) if cfg["engine"] in PAID else "Gemini",
        "paid_engines": {name: {"key": _mask(cfg[name]["key"]), "has_key": bool(cfg[name]["key"]),
                                "model": cfg[name]["model"], "costs": _model_costs(name)} for name in PAID},
        "ai_engine_catalogue": catalogue(),
        "paid_spending": spending(),  # this month's paid cost and the user's monthly limit
    }


# ---------------------------------------------------------------------------
# Cost and usage
# ---------------------------------------------------------------------------

def _prices(engine: str, model: str, input_tokens: int = 0) -> Dict[str, float]:
    """The prices one request pays: the long-prompt tier when its input is above the model's threshold."""
    info = _price_info(engine, model) or model_info(engine, ENGINES[engine]["default_model"])
    long = info.get("long")
    if long and input_tokens > long["above"]:
        return {k: long.get(k, info.get(k, info["in"])) for k in ("in", "out", "cached", "write")}
    return {"in": info["in"], "out": info["out"], "cached": info.get("cached", info["in"]),
            "write": info.get("write", info["in"])}


def _cost_parts(engine: str, model: str, answer: Answer) -> tuple:
    """(input cost, output cost) of one request in US dollars, from its usage and the model's prices."""
    p = _prices(engine, model, answer.input_tokens + answer.cached_tokens + answer.cache_write_tokens)
    per = 1_000_000.0
    cost_in = (answer.input_tokens * p["in"] + answer.cached_tokens * p["cached"]
               + answer.cache_write_tokens * p["write"]) / per
    return cost_in, answer.output_tokens * p["out"] / per


def cost_usd(engine: str, model: str, answer: Answer) -> float:
    cost_in, cost_out = _cost_parts(engine, model, answer)
    return cost_in + cost_out


_DAILY: Dict[str, Any] = {"date": "", "by_owner": {}}
_LOCK = threading.Lock()


def _blank_usage(engine: str, model: str) -> Dict[str, Any]:
    return {"engine": engine, "label": ENGINES[engine]["label"], "company": ENGINES[engine]["company"],
            "model": model, "model_label": engine_label(engine, model), "requests": 0, "cached": 0,
            "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}


def record_paid_usage(engine: str, model: str, answer: Optional[Answer], cached: bool = False) -> float:
    """Adds one paid request (or a cache hit, which costs nothing) to the job and to today's total; returns its cost."""
    cost = 0.0 if cached or answer is None else cost_usd(engine, known_model(engine, answer.model) or model, answer)
    today = time.strftime("%Y-%m-%d")
    from backend.ai_polisher import _USAGE_ACC
    from backend.request_context import key_owner_id
    owner = (key_owner_id() or "") if _owner() is not None else ""  # accounts off: the server's one total
    with _LOCK:
        if _DAILY["date"] != today:
            _DAILY.update(date=today, by_owner={})
        targets = [_DAILY["by_owner"].setdefault(owner, {}).setdefault(engine, _blank_usage(engine, model))]
        acc = _USAGE_ACC.get()
        if acc is not None:
            targets.append(acc.setdefault("paid", {}).setdefault(engine, _blank_usage(engine, model)))
        for t in targets:
            t["model"], t["model_label"] = model, engine_label(engine, model)
            if cached:
                t["cached"] += 1
            else:
                t["requests"] += 1
                t["input_tokens"] += answer.input_tokens + answer.cached_tokens + answer.cache_write_tokens
                t["output_tokens"] += answer.output_tokens
                t["cost_usd"] = round(t["cost_usd"] + cost, 6)
    try:
        add_month_spend(cost)  # the month's total, for the user's monthly limit
    except Exception as e:  # never loses the answer that was paid for
        logger.warning(f"[AI engine] The month's spending was not saved: {e}")
    return cost


def paid_usage_today(owner: Any = "current") -> Dict[str, Dict[str, Any]]:
    """Today's paid usage of a user (accounts on) or of the server (accounts off), per engine."""
    who = _owner() if owner == "current" else owner
    key = (who or "") if who is not None else ""
    with _LOCK:
        if _DAILY["date"] != time.strftime("%Y-%m-%d"):
            return {}
        return {e: dict(u) for e, u in _DAILY["by_owner"].get(key, {}).items()}


def paid_usage_by_user_today() -> Dict[str, Dict[str, Dict[str, Any]]]:
    with _LOCK:
        if _DAILY["date"] != time.strftime("%Y-%m-%d"):
            return {}
        return {uid: {e: dict(u) for e, u in per.items()} for uid, per in _DAILY["by_owner"].items() if uid}


# ---------------------------------------------------------------------------
# What a month cost, and the monthly limit the user set (data/paid_spending.json)
# ---------------------------------------------------------------------------
# {owner: {"limit_usd": 20.0, "months": {"2026-12": 3.2104}}}: per user with accounts on, "" for the server's one
# setting with accounts off. On disk, unlike today's usage above. Once a month reached its limit, every paid request
# is refused (the job stops with the reason; Gemini stays free); requests already running when it is reached still
# finish (at most 4 at once per engine), so a month may end a little above it.

_SPEND_NAME = "paid_spending.json"
_SPEND_LOCK = threading.Lock()
MONTHS_KEPT = 24
MAX_MONTHLY_LIMIT = 100000.0


def _spend_path():
    from backend import database
    return database.DB_DIR / _SPEND_NAME


def _spend_owner(owner: Any = "current") -> str:
    if owner != "current":
        return owner or ""
    return _owner() or ""


def _load_spending() -> Dict[str, Any]:
    import json
    path = _spend_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except Exception as e:
        from backend.series import keep_unreadable
        logger.warning(f"[AI engine] {_SPEND_NAME} unreadable, starting empty (a copy is kept as .corrupt): {e}")
        keep_unreadable(path)
        return {}


def _save_spending(data: Dict[str, Any]) -> None:
    import json
    import os
    import uuid
    path = _spend_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _owner_spending(data: Dict[str, Any], who: str) -> Dict[str, Any]:
    mine = data.get(who)
    if not isinstance(mine, dict):
        mine = data[who] = {}
    if not isinstance(mine.get("months"), dict):
        mine["months"] = {}
    return mine


def add_month_spend(cost: float, owner: Any = "current") -> None:
    """Adds a paid request's cost to its user's month (or the server's, accounts off)."""
    if not cost or cost <= 0:
        return
    who, month = _spend_owner(owner), time.strftime("%Y-%m")
    with _SPEND_LOCK:
        data = _load_spending()
        months = _owner_spending(data, who)["months"]
        months[month] = round(float(months.get(month) or 0) + cost, 6)
        for old in sorted(months)[:-MONTHS_KEPT]:
            del months[old]
        _save_spending(data)


def spending(owner: Any = "current") -> Dict[str, Any]:
    """{'month': 'YYYY-MM', 'spent_usd': this month's paid requests, 'limit_usd': the limit, 0 for none}."""
    who, month = _spend_owner(owner), time.strftime("%Y-%m")
    with _SPEND_LOCK:
        mine = _load_spending().get(who)
    mine = mine if isinstance(mine, dict) else {}
    months = mine.get("months") if isinstance(mine.get("months"), dict) else {}
    try:
        spent, limit = float(months.get(month) or 0), float(mine.get("limit_usd") or 0)
    except (TypeError, ValueError):
        spent, limit = 0.0, 0.0
    return {"month": month, "spent_usd": round(spent, 4), "limit_usd": limit}


def set_monthly_limit(value: Any) -> Dict[str, Any]:
    """The current user's (or the server's) monthly limit in US dollars; 0 removes it. ValueError for the user."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        value = -1.0
    if not 0 <= value <= MAX_MONTHLY_LIMIT:  # also NaN
        raise ValueError(f"Το μηνιαίο όριο δαπάνης είναι ποσό σε δολάρια, από 0 (χωρίς όριο) έως {MAX_MONTHLY_LIMIT:.0f}.")
    if _owner() == "":
        raise ValueError("The AI engine belongs to a signed-in user.")
    who = _spend_owner()
    with _SPEND_LOCK:
        data = _load_spending()
        mine = _owner_spending(data, who)
        if value:
            mine["limit_usd"] = round(value, 2)
        else:
            mine.pop("limit_usd", None)
        _save_spending(data)
    return spending()


def month_limit_reached(owner: Any = "current") -> Optional[str]:
    """The reason a paid request is refused (the month reached its limit), or None."""
    s = spending(owner)
    if s["limit_usd"] and s["spent_usd"] >= s["limit_usd"]:
        return (f"Έφτασε το μηνιαίο όριο δαπάνης για Claude και OpenAI: ${s['spent_usd']:.2f} από "
                f"${s['limit_usd']:.2f} αυτόν τον μήνα. Αυξήστε το όριο στο 🔑 ή διαλέξτε το Gemini (δωρεάν).")
    return None


def forget_spending(user_id: str) -> None:
    """A deleted user's months and limit go too."""
    if not user_id:
        return
    with _SPEND_LOCK:
        data = _load_spending()
        if data.pop(user_id, None) is not None:
            _save_spending(data)


# ---------------------------------------------------------------------------
# What requests really cost: measured, then used by every estimate
# ---------------------------------------------------------------------------
# Every real paid request (a job, a Book Insights result, a question, the cost test) adds what it sent and what it
# was billed: characters and tokens in (the instructions included), visible characters and tokens out (the model's
# "thinking" included, which is billed as output), and the input's cost after the prompt cache. Per engine and model,
# with the text's script (Greek takes more tokens per character than English). Only totals, no text: kept in
# data/ai_cost_measurements.json, shared by every user of the server (the same models, the same prompts).

_MEASURE_NAME = "ai_cost_measurements.json"
_MEASURE_LOCK = threading.Lock()
_MEASURE: Dict[str, Any] = {}
_measure_loaded = False
_MEASURE_HALF_AT = 400            # older requests count less: totals are halved every 400 requests
MIN_MEASURED_OUT_CHARS = 600      # an estimate uses a measurement from this much answer text on

# Without a measurement, rough sizes: characters per token of the text and of a translation (Greek takes more tokens),
# the instructions sent with every request, and the reasoning ("thinking") added to the output
_CHARS_PER_TOKEN_IN = 3.6
_CHARS_PER_TOKEN_OUT = 2.6
_PROMPT_TOKENS = 1600
_IMAGE_TOKENS_IN, _IMAGE_TOKENS_OUT = 1700, 900
_REASONING_LOW, _REASONING_HIGH = 1.15, 1.9
_MEASURED_LOW, _MEASURED_HIGH = 0.85, 1.2   # a measured estimate: requests and books still differ
PAGE_CHARS = 2000                 # a book page, for "per 100 pages"
BATCH_CHARS = 12000               # the text of one translation request, about


def _measure_path():
    from backend import database
    return database.DB_DIR / _MEASURE_NAME


def _load_measurements() -> Dict[str, Any]:
    global _measure_loaded
    if not _measure_loaded:
        _measure_loaded = True
        try:
            import json
            data = json.loads(_measure_path().read_text(encoding="utf-8"))
            if isinstance(data, dict):
                _MEASURE.update(data)
        except (OSError, ValueError):
            pass
    return _MEASURE


def _save_measurements() -> None:
    import json
    import os
    path = _measure_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(_MEASURE, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    except OSError as e:
        logger.debug(f"[AI engine] Cost measurements not saved: {e}")


def text_script(text: str) -> str:
    letters = [ch for ch in (text or "") if ch.isalpha()]
    greek = sum(1 for ch in letters if "Ͱ" <= ch <= "Ͽ" or "ἀ" <= ch <= "῿")
    if letters and greek / len(letters) >= 0.5:
        return "greek"
    cyrillic = sum(1 for ch in letters if "Ѐ" <= ch <= "ӿ")  # Russian: more tokens per character than Latin text
    return "cyrillic" if letters and cyrillic / len(letters) >= 0.5 else "latin"


def record_measurement(engine: str, model: str, system: str, text: str, answer: Answer) -> None:
    """Adds one real request to the measurements of its engine and model."""
    if not answer.text:
        return
    served = known_model(engine, answer.model) or model  # a fallback model answered: measured as that model
    cost_in, _cost_out = _cost_parts(engine, served, answer)
    tokens_in = answer.input_tokens + answer.cached_tokens + answer.cache_write_tokens
    with _MEASURE_LOCK:
        data = _load_measurements()
        m = data.setdefault(f"{engine}:{served}", {"requests": 0, "system_chars": 0, "in_tokens": 0, "in_cost": 0.0,
                                                    "in": {}, "out": {}})
        m["requests"] += 1
        m["system_chars"] += len(system or "")
        m["in_tokens"] += tokens_in
        m["in_cost"] = round(m["in_cost"] + cost_in, 8)
        b = m["in"].setdefault(text_script(text), {"chars": 0, "tokens": 0})
        b["chars"] += len(system or "") + len(text or "")
        b["tokens"] += tokens_in
        o = m["out"].setdefault(text_script(answer.text), {"chars": 0, "tokens": 0})
        o["chars"] += len(answer.text)
        o["tokens"] += answer.output_tokens
        if m["requests"] >= _MEASURE_HALF_AT:
            m["requests"] //= 2
            for k in ("system_chars", "in_tokens"):
                m[k] //= 2
            m["in_cost"] = round(m["in_cost"] / 2, 8)
            for bucket in (*m["in"].values(), *m["out"].values()):
                bucket["chars"] //= 2
                bucket["tokens"] //= 2
        m["updated"] = time.time()
        _save_measurements()


def measurement(engine: str, model: str) -> Optional[Dict[str, Any]]:
    """What the requests of this engine and model really cost (ratios), or None before any was measured."""
    with _MEASURE_LOCK:
        m = _load_measurements().get(f"{engine}:{model}")
        if not m or m.get("requests", 0) < 1 or m.get("in_tokens", 0) <= 0:
            return None
        return {
            "requests": m["requests"],
            "system_chars": m["system_chars"] / m["requests"],
            "in_price": m["in_cost"] / m["in_tokens"],   # per token, after the prompt cache
            "in_chars_per_token": {s: b["chars"] / b["tokens"] for s, b in m["in"].items() if b["tokens"] > 0},
            "out_tokens_per_char": {s: b["tokens"] / b["chars"] for s, b in m["out"].items()
                                    if b["chars"] >= MIN_MEASURED_OUT_CHARS},
        }


def estimate_cost(engine: str, model: str, requests: int, text_chars: int, out_chars: int = -1,
                  images: int = 0, source_script: str = "latin", target_script: str = "greek") -> Dict[str, Any]:
    """
    About what a job costs: a range in US dollars. From what this engine and model's requests really cost on this
    server (the measurements, basis 'measured') when there are any for the target's script; otherwise from rough
    sizes and the list prices (basis 'rough', a wider range: the models' reasoning varies).
    """
    info = model_info(engine, model) or model_info(engine, ENGINES[engine]["default_model"])
    if out_chars < 0:
        out_chars = int(text_chars * 1.1)
    meas = measurement(engine, info["id"])
    out_rate = meas and meas["out_tokens_per_char"].get(target_script)
    if out_rate:
        cpt_in = meas["in_chars_per_token"].get(source_script) or next(iter(meas["in_chars_per_token"].values()),
                                                                        _CHARS_PER_TOKEN_IN)
        tok_in = (text_chars + requests * meas["system_chars"]) / cpt_in + images * _IMAGE_TOKENS_IN
        tok_out = out_chars * out_rate + images * _IMAGE_TOKENS_OUT
        total = tok_in * meas["in_price"] + tok_out * _prices(engine, info["id"])["out"] / 1_000_000
        low, high = total * _MEASURED_LOW, total * _MEASURED_HIGH
        basis = {"kind": "measured", "requests": meas["requests"]}
    else:
        tok_in = text_chars / _CHARS_PER_TOKEN_IN + requests * _PROMPT_TOKENS + images * _IMAGE_TOKENS_IN
        tok_out = out_chars / _CHARS_PER_TOKEN_OUT + images * _IMAGE_TOKENS_OUT
        base_in = tok_in * info["in"] / 1_000_000
        low = base_in + tok_out * _REASONING_LOW * info["out"] / 1_000_000
        high = base_in + tok_out * _REASONING_HIGH * info["out"] / 1_000_000
        basis = {"kind": "rough", "requests": 0}
    return {"engine": engine, "model": info["id"], "model_label": info["label"], "company": ENGINES[engine]["company"],
            "requests": requests, "low_usd": round(low, 2), "high_usd": round(high, 2), "basis": basis,
            "tokens_in": int(tok_in), "tokens_out": int(tok_out), "prices_as_of": PRICES_AS_OF}


def per_100_pages(engine: str, model: str) -> Dict[str, Any]:
    """What translating 100 book pages (English into Greek) costs with this model, about."""
    import math
    chars = 100 * PAGE_CHARS
    return estimate_cost(engine, model, math.ceil(chars / BATCH_CHARS), chars)


# ---------------------------------------------------------------------------
# A request
# ---------------------------------------------------------------------------

def _semaphore(engine: str) -> asyncio.Semaphore:
    per_loop = _SEMAPHORES.setdefault(asyncio.get_running_loop(), {})
    if engine not in per_loop:
        per_loop[engine] = asyncio.Semaphore(_CONCURRENCY)
    return per_loop[engine]


def _module(engine: str):
    try:
        if engine == "anthropic":
            from backend import anthropic_engine as mod
        else:
            from backend import openai_engine as mod
        return mod
    except ImportError as e:  # the SDK is not installed on this server
        pkg = ENGINES[engine]["package"]
        raise PaidEngineError(
            f"Η μηχανή {ENGINES[engine]['label']} χρειάζεται το πακέτο Python «{pkg}», που δεν είναι εγκατεστημένο "
            f"στον διακομιστή: pip install -r requirements.txt (στο Docker: docker compose up -d --build).") from e


async def generate(engine: str, system: str, text: str, image: Optional[tuple] = None,
                   effort: str = "medium") -> Answer:
    """
    One request to the picked paid engine with the current user's own key and model. `effort`: 'low' for light work
    (search words, reading a scanned page), 'medium' for translation and Book Insights, 'high' for the best-quality
    revision. Counts the cost; raises PaidEngineError, PaidAnswerTruncated or PaidAnswerBlocked.
    """
    cfg = get_config()
    if engine not in PAID or not cfg[engine]["key"]:
        raise PaidEngineError(f"Δεν υπάρχει κλειδί {ENGINES.get(engine, {}).get('label', engine)}: "
                              f"βάλτε το στο 🔑 ή διαλέξτε το Gemini (δωρεάν).")
    key, model = cfg[engine]["key"], cfg[engine]["model"]
    stop = month_limit_reached()  # the user's monthly limit (🔑): reached, no more paid requests this month
    if stop:
        raise PaidEngineError(stop)
    mod = _module(engine)
    async with _semaphore(engine):
        try:
            answer = await mod.generate(key, model, system, text, image=image, effort=effort)
        except (PaidAnswerTruncated, PaidAnswerBlocked) as e:
            if len(e.args) > 1 and isinstance(e.args[1], Answer):
                record_paid_usage(engine, model, e.args[1])  # a cut-off or declined answer is billed too
            raise
    cost = record_paid_usage(engine, model, answer)
    answer.extra["cost_usd"] = cost
    if image is None:
        record_measurement(engine, model, system, text, answer)
    logger.info(f"[AI engine] {engine_label(engine, answer.model or model)}: {answer.input_tokens + answer.cached_tokens}"
                f" in / {answer.output_tokens} out tokens, ≈ ${cost:.4f}")
    return answer


async def check_key(engine: str, key: str) -> Dict[str, Any]:
    """Whether the company accepts a key, from its free model list (no charge). {'ok', 'models' or 'message'}."""
    if engine not in PAID:
        raise ValueError(engine)
    from backend.gemini_key_pool import is_masked_key
    if not key or is_masked_key(key):
        key = get_config()[engine]["key"]
    if not key:
        return {"ok": False, "message": f"Δεν υπάρχει κλειδί {ENGINES[engine]['label']}."}
    try:
        mod = _module(engine)
        models = await mod.list_models(key)
    except PaidEngineError as e:
        return {"ok": False, "message": str(e)}
    ours = [m["id"] for m in ENGINES[engine]["models"] if m["id"] in models]
    return {"ok": True, "models": ours, "all_models": len(models)}


def error_text(e: Exception) -> str:
    """The company's own sentence from an SDK error ('invalid x-api-key'), not the SDK's whole raw text."""
    body = getattr(e, "body", None)
    if isinstance(body, dict):
        inner = body.get("error") if isinstance(body.get("error"), dict) else body
        if isinstance(inner.get("message"), str) and inner["message"].strip():
            return inner["message"]
    return str(getattr(e, "message", None) or e)


def clean_reason(text: Any, key: str = "") -> str:
    """A company's error message for a user: one line, no key in it, no word the quota checks would take as a
    Gemini daily-limit stop (each such retry would cost money)."""
    import re
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if key:
        s = s.replace(key, _mask(key))
    s = re.sub(r"sk-[A-Za-z0-9_\-]{8,}", "sk-…", s)
    s = re.sub(r"(?i)\bquota\b", "limit", s).replace("429", "").replace("RESOURCE_EXHAUSTED", "")
    return s[:160].strip(" .,:;-") or "χωρίς άλλη εξήγηση"


def messages_for(engine: str) -> Dict[str, str]:
    company, label = ENGINES[engine]["company"], ENGINES[engine]["label"]
    return {
        "invalid": f"❌ Η {company} απέρριψε το κλειδί {label} ({{reason}}). Βάλτε ένα έγκυρο κλειδί στο 🔑 "
                   f"(Μηχανή AI) ή διαλέξτε το Gemini (δωρεάν).",
        "billing": f"💳 Ο λογαριασμός σας στην {company} δεν έχει υπόλοιπο ή η χρέωση απέτυχε. Προσθέστε υπόλοιπο "
                   f"στον λογαριασμό σας ή διαλέξτε το Gemini (δωρεάν) στο 🔑.",
        "limited": f"⏳ Ο λογαριασμός σας στην {company} έφτασε ένα όριο αιτημάτων ή δαπάνης ({{reason}}). "
                   f"Δοκιμάστε αργότερα, αλλάξτε τα όρια στον λογαριασμό σας ή διαλέξτε το Gemini (δωρεάν) στο 🔑.",
        "model": f"❌ Το μοντέλο {{model}} δεν είναι διαθέσιμο στον λογαριασμό σας στην {company} ({{reason}}). "
                 f"Διαλέξτε άλλο μοντέλο στο 🔑.",
        "denied": f"❌ Η {company} δεν επιτρέπει αυτό το αίτημα στο κλειδί σας ({{reason}}).",
    }


# ---------------------------------------------------------------------------
# 🧪 The cost test: one real request, what it cost, and every estimate measured from then on
# ---------------------------------------------------------------------------

COST_TEST_TEXT = (
    "The harbour was quiet when the last ferry came in. A few fishermen were still mending their nets on the stone "
    "quay, and the smell of salt and diesel hung over the water. Anna stood by the railing with her suitcase, "
    "watching the lights of the village climb the hill in uneven rows. She had not been back for eleven years. "
    "Her grandmother's house, she had been told, still stood at the top of the steps behind the church, its blue "
    "shutters faded to the colour of the sky in August. As the ferry bumped against the pier, a boy ran along the "
    "edge of the quay shouting a name she did not recognise, and an old man lifted his cap to her as if she had "
    "never left. She picked up the suitcase, took a breath that tasted of the sea, and stepped onto the island. "
    "Somewhere above her a dog began to bark, then another, and the bells of the church struck nine. The road to "
    "the house was steeper than she remembered, and the cobblestones were worn smooth by a century of feet. Halfway "
    "up she stopped to rest beside a fig tree heavy with fruit, and for a moment she was a child again, reaching "
    "for the lowest branch while her grandmother laughed and told her to be patient."
)


async def cost_test(engine: str) -> Dict[str, Any]:
    """One real request with the user's own key and model (a page of a novel, translated into Greek), charged to the
    user's account. Returns what it cost and, from this measurement, what 100 pages cost."""
    cfg = get_config()
    if engine not in PAID or not cfg[engine]["key"]:
        return {"ok": False, "message": f"Αποθηκεύστε πρώτα το κλειδί {ENGINES.get(engine, {}).get('label', engine)}."}
    model = cfg[engine]["model"]
    from backend.translation_prompts import build_direct_translation_prompt
    system = build_direct_translation_prompt("english", "greek")
    try:
        answer = await generate(engine, system, f"--- INPUT TEXT ---\n{COST_TEST_TEXT}", effort="medium")
    except PaidEngineError as e:
        return {"ok": False, "message": str(e)}
    except (PaidAnswerTruncated, PaidAnswerBlocked, RuntimeError) as e:
        return {"ok": False, "message": f"{engine_label(engine, model)}: {clean_reason(e.args[0] if e.args else e)}"}
    page = per_100_pages(engine, model)
    return {
        "ok": True, "engine": engine, "model": model, "model_label": engine_label(engine, model),
        "input_tokens": answer.input_tokens + answer.cached_tokens + answer.cache_write_tokens,
        "output_tokens": answer.output_tokens, "cost_usd": round(answer.extra.get("cost_usd", 0.0), 6),
        "per_100_pages_low": page["low_usd"], "per_100_pages_high": page["high_usd"], "basis": page["basis"],
    }
