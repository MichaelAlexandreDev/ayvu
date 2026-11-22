"""The Responses API on the wire: the request bodies, and every answer read back as typed values.

Bodies carry only what the design allows: ``store`` is false, the prompt cache is explicit with no breakpoint,
and there is no ``temperature``, ``top_p``, ``tools``, ``previous_response_id``, ``background``, ``stream``,
``prompt_cache_key``, ``service_tier`` or ``truncation``. An answer is read strictly and its text is never
quoted: errors are codes, and a refusal or a stop is decided from ``status`` and the content part types before
any text is read.
"""
from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
from urllib.parse import quote

from ...kernel import JobFailure, JobFailureFamily, JobOperationError
from ...network.remote_http import RemoteResponse
from ..llm import FinishReason, ModelCallError, ModelRequest, ModelResponse, TransportReason, strict_schema

RESPONSES_PATH = "/v1/responses"
COUNT_PATH = "/v1/responses/input_tokens"
MODELS_PATH = "/v1/models/"
SCHEMA_NAME = "ayvu_translations"
MIN_OUTPUT_TOKENS = 16
# Codes of a 429 that waiting never fixes: the account has no credit or has reached a spend or usage limit.
SPEND_LIMIT_CODES = frozenset({"credit_balance_exhausted", "organization_spend_limit_exceeded",
                               "project_spend_limit_exceeded", "organization_usage_limit_exceeded"})

SPEND_LIMIT = JobFailure(JobFailureFamily.PROVIDER_PERMANENT, "provider_spend_limit_reached")
# The answer came from another model than the one asked: the producer of the output changed.
MODEL_CHANGED = JobFailure(JobFailureFamily.PROVIDER_PERMANENT, "plan_invalidated")
MALFORMED = JobFailure(JobFailureFamily.PROVIDER_PERMANENT, "malformed_response")
MAX_RETRY_AFTER_DIGITS = 9
_DATED = re.compile(r"-\d{4}-\d{2}-\d{2}")


def model_path(model: str) -> str:
    return MODELS_PATH + quote(model, safe="")


def _text_format(request: ModelRequest) -> dict:
    return {"format": {"type": "json_schema", "name": SCHEMA_NAME, "schema": strict_schema(request.response_schema),
                       "strict": True}}


def response_body(model: str, request: ModelRequest, effort: str) -> dict:
    return {"model": model, "instructions": request.system, "input": request.user,
            "max_output_tokens": max(MIN_OUTPUT_TOKENS, request.decoding.max_output_tokens),
            "text": _text_format(request), "reasoning": {"effort": effort},
            # Nothing is kept as application state, and no prompt cache is read or written.
            "store": False, "prompt_cache_options": {"mode": "explicit"}}


def count_body(model: str, request: ModelRequest, effort: str) -> dict:
    return {"model": model, "instructions": request.system, "input": request.user,
            "text": _text_format(request), "reasoning": {"effort": effort}}


def _json(content: bytes) -> object:
    try:
        return json.loads(content)
    except (ValueError, RecursionError):
        return None


def _retry_after(raw: str | None) -> float | None:
    return float(raw) if raw is not None and raw.isdigit() and len(raw) <= MAX_RETRY_AFTER_DIGITS else None


def _error_code(content: bytes) -> object:
    data = _json(content)
    error = data.get("error") if isinstance(data, dict) else None
    return error.get("code") if isinstance(error, dict) else None


def call_error(response: RemoteResponse) -> Exception:
    """A failed HTTP answer as the core classifies it. A spend limit is permanent, whatever the wait it names."""
    if response.status_code == 429 and _error_code(response.content) in SPEND_LIMIT_CODES:
        return JobOperationError(SPEND_LIMIT)
    return ModelCallError(TransportReason.HTTP, status_code=response.status_code,
                          retry_after_seconds=_retry_after(response.retry_after))


def _count(value: object) -> int | None:
    return value if type(value) is int and 0 <= value < 2**63 else None


def _usage(data: object) -> tuple[int | None, int | None, int | None]:
    """``(input, output, cached)`` in the core's terms: ``input`` excludes the cached tokens.

    OpenAI's ``input_tokens`` already holds the cached and the cache-written tokens, so the cached ones are
    taken out and the rest, written tokens included, is billed at the input rate. Reasoning tokens are inside
    ``output_tokens``. An inconsistent count (more cached than input) is unknown.
    """
    if not isinstance(data, dict):
        return None, None, None
    details = data.get("input_tokens_details")
    cached = _count(details.get("cached_tokens", 0)) if isinstance(details, dict) else 0
    total, output = _count(data.get("input_tokens")), _count(data.get("output_tokens"))
    if total is None or cached is None or cached > total:
        return None, output, None
    return total - cached, output, cached


def _parts(data: dict) -> list[dict]:
    output = data.get("output")
    if not isinstance(output, list):
        raise JobOperationError(MALFORMED)
    parts: list[dict] = []
    for item in output:
        # Reasoning items and anything else that is not a message are ignored.
        if isinstance(item, dict) and item.get("type") == "message":
            content = item.get("content")
            if not isinstance(content, list):
                raise JobOperationError(MALFORMED)
            parts.extend(part for part in content if isinstance(part, dict))
    return parts


def _text(parts: list[dict]) -> str:
    texts = [part.get("text") for part in parts if part.get("type") == "output_text"]
    if not texts or any(not isinstance(text, str) for text in texts):
        raise JobOperationError(MALFORMED)
    return "".join(texts)


def model_matches(served: object, requested: str, canonical_id: str | None = None) -> bool:
    """The name asked, a dated snapshot of it (``<name>-YYYY-MM-DD``) or the canonical id of the model check.

    A name that is itself dated names one snapshot, and only an exact match is accepted for it.
    """
    if not isinstance(served, str):
        return False
    if served == requested or (canonical_id is not None and served == canonical_id):
        return True
    return (_DATED.search(requested) is None and served.startswith(requested)
            and re.fullmatch(r"-\d{4}-\d{2}-\d{2}", served[len(requested):]) is not None)


def parse_response(content: bytes, requested_model: str, canonical_id: str | None = None) -> ModelResponse:
    data = _json(content)
    if not isinstance(data, dict):
        raise JobOperationError(MALFORMED)
    if not model_matches(data.get("model"), requested_model, canonical_id):
        raise JobOperationError(MODEL_CHANGED)
    used = _usage(data.get("usage"))
    status = data.get("status")
    if status == "incomplete":
        details = data.get("incomplete_details")
        reason = details.get("reason") if isinstance(details, dict) else None
        if reason == "max_output_tokens":
            return ModelResponse(FinishReason.LENGTH, None, *used)
        if reason == "content_filter":
            return ModelResponse(FinishReason.REFUSAL, None, *used)
        raise JobOperationError(MALFORMED)
    if status != "completed":
        raise JobOperationError(MALFORMED)
    parts = _parts(data)
    # A refusal part is decided before any text is read.
    if any(part.get("type") == "refusal" for part in parts):
        return ModelResponse(FinishReason.REFUSAL, None, *used)
    return ModelResponse(FinishReason.STOP, _text(parts), *used)


def parse_count(content: bytes) -> int:
    data = _json(content)
    value = _count(data.get("input_tokens")) if isinstance(data, dict) else None
    if value is None:
        raise JobOperationError(MALFORMED)
    return value


def parse_model(content: bytes) -> tuple[str | None, date | None]:
    """``(canonical id, shutdown date)`` of a model; each is ``None`` when absent, not a plain id of at most 128
    characters, or not a date (an ISO date or a Unix time in seconds)."""
    data = _json(content)
    if not isinstance(data, dict):
        raise JobOperationError(MALFORMED)
    canonical = data.get("id")
    canonical = canonical if isinstance(canonical, str) and re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", canonical) else None
    return canonical, _shutdown(data.get("shutdown_date"))


def _shutdown(value: object) -> date | None:
    try:
        if type(value) is int and 0 <= value < 2**40:
            return datetime.fromtimestamp(value, tz=UTC).date()
        if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}([T ].{0,40})?", value):
            return date.fromisoformat(value[:10])
    except (ValueError, OverflowError, OSError):
        return None
    return None
