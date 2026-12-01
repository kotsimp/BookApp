"""
anthropic_engine.py - Claude (Anthropic) as an optional paid AI engine (see ai_engines.py).

One request through Anthropic's official Python SDK with the user's own key. Each request is charged to that user's
Anthropic account; ai_engines counts the cost from the usage returned here.

* The instructions go in `system` and are cached (prompt caching): the same instructions come with every batch of
  pages, and a cache read costs a small part of the input price.
* Thinking is adaptive on the current models (it cannot be switched off on Claude Opus 5.5); `effort` sets how much
  they think: 'low' for light work, 'medium' (Claude Opus 5.5's own default) for translation and Book Insights,
  'high' for the best-quality revision. Thinking tokens are billed as output.
* No temperature: the current API accepts only the default sampling.
* Long answers are streamed (no request timeout); the final message is read whole.
* Claude Opus 5.5 and Sonnet 5.5 send server-side refusal fallbacks ("default"): when a safety check declines a
  passage (literature has war, crime, violence), Anthropic answers it with a fallback model in the same request.
"""

import base64
from typing import List, Optional

import anthropic

from backend.ai_engines import (Answer, PaidAnswerBlocked, PaidAnswerTruncated, PaidEngineError, clean_reason,
                                 error_text, messages_for)

MAX_TOKENS = 32000       # thinking and the answer together
MAX_RETRIES = 6          # the SDK retries 408/409/429/5xx with backoff (and follows retry-after)
TIMEOUT_S = 900.0
FALLBACK_BETA = "server-side-fallback-2026-07-01"
WITH_FALLBACKS = ("claude-opus-5-5", "claude-sonnet-5-5")


def _client(key: str) -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(api_key=key, max_retries=MAX_RETRIES, timeout=TIMEOUT_S)


def _error(e: Exception, key: str, model: str) -> Exception:
    """Anthropic's error, as what the pipelines need: a stop with a message (PaidEngineError) or a passing failure."""
    msgs = messages_for("anthropic")
    reason = clean_reason(error_text(e), key)
    if isinstance(e, anthropic.AuthenticationError):
        return PaidEngineError(msgs["invalid"].format(reason=reason))
    if isinstance(e, anthropic.PermissionDeniedError):
        return PaidEngineError(msgs["denied"].format(reason=reason))
    if isinstance(e, anthropic.NotFoundError):
        return PaidEngineError(msgs["model"].format(model=model, reason=reason))
    if isinstance(e, anthropic.RateLimitError):  # the SDK already waited and retried: a spending or request limit
        return PaidEngineError(msgs["limited"].format(reason=reason))
    if isinstance(e, anthropic.BadRequestError):
        if "credit balance" in reason.lower():
            return PaidEngineError(msgs["billing"])
        return RuntimeError(f"Claude: {reason}")
    if isinstance(e, anthropic.APIStatusError):
        if e.status_code == 402 or getattr(e, "type", "") == "billing_error":
            return PaidEngineError(msgs["billing"])
        return RuntimeError(f"Claude ({e.status_code}): {reason}")
    if isinstance(e, anthropic.APIConnectionError):  # also a timeout
        return RuntimeError(f"Claude: no connection to Anthropic ({reason})")
    return e


async def generate(key: str, model: str, system: str, text: str, image: Optional[tuple] = None,
                   effort: str = "medium") -> Answer:
    content: List[dict] = []
    if image is not None:
        mime, data = image
        content.append({"type": "image", "source": {"type": "base64", "media_type": mime,
                                                    "data": base64.standard_b64encode(data).decode("ascii")}})
    content.append({"type": "text", "text": text})
    params: dict = {
        "model": model,
        "max_tokens": MAX_TOKENS,
        "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": content}],
        "output_config": {"effort": effort if effort in ("low", "medium", "high") else "medium"},
    }
    try:
        async with _client(key) as client:
            if model in WITH_FALLBACKS:
                async with client.beta.messages.stream(**params, betas=[FALLBACK_BETA], fallbacks="default") as stream:
                    msg = await stream.get_final_message()
            else:
                async with client.messages.stream(**params) as stream:
                    msg = await stream.get_final_message()
    except Exception as e:
        raise _error(e, key, model) from e

    out = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    usage = msg.usage
    answer = Answer(
        text=out,
        model=getattr(msg, "model", "") or model,
        input_tokens=int(getattr(usage, "input_tokens", 0) or 0),
        cache_write_tokens=int(getattr(usage, "cache_creation_input_tokens", 0) or 0),
        cached_tokens=int(getattr(usage, "cache_read_input_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
        extra={"stop_reason": msg.stop_reason},
    )
    if msg.stop_reason == "refusal":
        details = getattr(msg, "stop_details", None)
        raise PaidAnswerBlocked(f"Claude declined ({getattr(details, 'category', None) or 'refusal'})", answer)
    if msg.stop_reason == "max_tokens":
        raise PaidAnswerTruncated(f"Claude reached {MAX_TOKENS} output tokens", answer)
    if not out.strip():
        raise PaidAnswerBlocked("Claude gave no text", answer)
    return answer


async def list_models(key: str) -> List[str]:
    """The models this key may use (Anthropic's model list: no charge)."""
    try:
        async with anthropic.AsyncAnthropic(api_key=key, max_retries=1, timeout=30.0) as client:
            return [m.id async for m in client.models.list()]
    except Exception as e:
        raise _error(e, key, "") from e
