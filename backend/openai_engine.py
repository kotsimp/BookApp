"""
openai_engine.py - OpenAI as an optional paid AI engine (see ai_engines.py).

One request to OpenAI's Responses API through its official Python SDK with the user's own key. Each request is
charged to that user's OpenAI account; ai_engines counts the cost from the usage returned here.

* The instructions go in `instructions`; OpenAI caches repeated prompt beginnings by itself (cheaper "cached" input).
* `reasoning.effort`: 'low' for light work, the model's own default for translation and Book Insights, 'high' for the
  best-quality revision. Reasoning tokens are billed as output.
* No temperature (reasoning models take their own sampling) and store=False: OpenAI keeps no copy of the response.
"""

import base64
from typing import List, Optional

import openai

from backend.ai_engines import (Answer, PaidAnswerBlocked, PaidAnswerTruncated, PaidEngineError, clean_reason,
                                 error_text, messages_for)

MAX_OUTPUT_TOKENS = 32000   # reasoning and the answer together
MAX_RETRIES = 6             # the SDK retries 408/409/429/5xx with backoff
TIMEOUT_S = 900.0


def _error(e: Exception, key: str, model: str) -> Exception:
    msgs = messages_for("openai")
    reason = clean_reason(error_text(e), key)
    if isinstance(e, openai.AuthenticationError):
        return PaidEngineError(msgs["invalid"].format(reason=reason))
    if isinstance(e, openai.PermissionDeniedError):
        return PaidEngineError(msgs["denied"].format(reason=reason))
    if isinstance(e, openai.NotFoundError):
        return PaidEngineError(msgs["model"].format(model=model, reason=reason))
    if isinstance(e, openai.RateLimitError):  # the SDK already waited and retried
        if getattr(e, "code", None) == "insufficient_quota":
            return PaidEngineError(msgs["billing"])
        return PaidEngineError(msgs["limited"].format(reason=reason))
    if isinstance(e, openai.BadRequestError):
        return RuntimeError(f"OpenAI: {reason}")
    if isinstance(e, openai.APIStatusError):
        if e.status_code == 402:
            return PaidEngineError(msgs["billing"])
        return RuntimeError(f"OpenAI ({e.status_code}): {reason}")
    if isinstance(e, openai.APIConnectionError):  # also a timeout
        return RuntimeError(f"OpenAI: no connection ({reason})")
    return e


async def generate(key: str, model: str, system: str, text: str, image: Optional[tuple] = None,
                   effort: str = "medium") -> Answer:
    content: List[dict] = [{"type": "input_text", "text": text}]
    if image is not None:
        mime, data = image
        content.append({"type": "input_image",
                        "image_url": f"data:{mime};base64,{base64.standard_b64encode(data).decode('ascii')}"})
    params: dict = {
        "model": model,
        "instructions": system,
        "input": [{"role": "user", "content": content}],
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "store": False,
    }
    if effort in ("low", "high"):
        params["reasoning"] = {"effort": effort}
    try:
        async with openai.AsyncOpenAI(api_key=key, max_retries=MAX_RETRIES, timeout=TIMEOUT_S) as client:
            resp = await client.responses.create(**params)
    except Exception as e:
        raise _error(e, key, model) from e

    usage = getattr(resp, "usage", None)
    in_all = int(getattr(usage, "input_tokens", 0) or 0)
    cached = int(getattr(getattr(usage, "input_tokens_details", None), "cached_tokens", 0) or 0)
    out = resp.output_text or ""
    answer = Answer(
        text=out,
        model=getattr(resp, "model", "") or model,
        input_tokens=max(0, in_all - cached),
        cached_tokens=cached,
        output_tokens=int(getattr(usage, "output_tokens", 0) or 0),
        extra={"status": getattr(resp, "status", "")},
    )
    if getattr(resp, "status", "") == "incomplete":
        why = getattr(getattr(resp, "incomplete_details", None), "reason", "") or ""
        if why == "max_output_tokens":
            raise PaidAnswerTruncated(f"OpenAI reached {MAX_OUTPUT_TOKENS} output tokens", answer)
        raise PaidAnswerBlocked(f"OpenAI stopped ({why or 'incomplete'})", answer)
    if not out.strip():
        raise PaidAnswerBlocked("OpenAI gave no text (declined)", answer)
    return answer


async def list_models(key: str) -> List[str]:
    """The models this key may use (OpenAI's model list: no charge)."""
    try:
        async with openai.AsyncOpenAI(api_key=key, max_retries=1, timeout=30.0) as client:
            return [m.id async for m in client.models.list()]
    except Exception as e:
        raise _error(e, key, "") from e
