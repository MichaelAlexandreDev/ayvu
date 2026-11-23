"""The Messages API on the wire: the request bodies, and every answer read back as typed values.

Bodies carry only what the design allows: no ``temperature``, ``top_p``, ``top_k``, ``thinking``,
``cache_control`` or ``fallbacks``. An answer is read strictly and its text is never quoted: errors are
codes, and a refusal is decided from ``stop_reason`` before any content is read.
"""
from __future__ import annotations

import json
import re
from urllib.parse import quote

from ...kernel import JobFailure, JobFailureFamily, JobOperationError
from ...network.remote_http import RemoteResponse
from ..llm import FinishReason, ModelCallError, ModelRequest, ModelResponse, TransportReason, strict_schema

API_VERSION = "2026-10-21"
MESSAGES_PATH = "/v1/messages"
COUNT_PATH = "/v1/messages/count_tokens"
MODELS_PATH = "/v1/models/"
SPEND_LIMIT_CODE = "enforced_spend_limit_reached"

SPEND_LIMIT = JobFailure(JobFailureFamily.PROVIDER_PERMANENT, "provider_spend_limit_reached")
# The answer came from another model than the one asked: the producer of the output changed.
MODEL_CHANGED = JobFailure(JobFailureFamily.PROVIDER_PERMANENT, "plan_invalidated")
MALFORMED = JobFailure(JobFailureFamily.PROVIDER_PERMANENT, "malformed_response")
MAX_RETRY_AFTER_DIGITS = 9


def model_path(model: str) -> str:
    return MODELS_PATH + quote(model, safe="")


def message_body(model: str, request: ModelRequest, effort: str) -> dict:
    schema = messages_schema(strict_schema(request.response_schema))
    return {"model": model, "max_tokens": request.decoding.max_output_tokens, "system": request.system,
            "messages": [{"role": "user", "content": request.user}],
            "output_config": {"format": {"type": "json_schema", "schema": schema}, "effort": effort}}


def _json_type(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    return {int: "integer", float: "number", str: "string"}.get(type(value), "object")


def messages_schema(node: object) -> object:
    """``node`` as the Messages API accepts it: an ``enum`` under a type list is refused there (#408), so such a
    node becomes ``anyOf``, one branch per type with that type's values. ``node`` itself is never changed."""
    if isinstance(node, list):
        return [messages_schema(item) for item in node]
    if not isinstance(node, dict):
        return node
    # A property may be named ``type`` or ``enum``; its value is then a schema (a dict), never a list.
    cleaned = {key: messages_schema(value) for key, value in node.items()}
    types, values = cleaned.get("type"), cleaned.get("enum")
    if not isinstance(types, list) or not isinstance(values, list):
        return cleaned
    branches = []
    for kind in types:
        matching = [value for value in values if _json_type(value) == kind]
        if matching:
            branches.append({"type": kind} if kind == "null" else {"type": kind, "enum": matching})
    rest = {key: value for key, value in cleaned.items() if key not in ("type", "enum")}
    return {**rest, "anyOf": branches}


def count_body(model: str, request: ModelRequest) -> dict:
    return {"model": model, "system": request.system, "messages": [{"role": "user", "content": request.user}]}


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
    details = error.get("details") if isinstance(error, dict) else None
    return details.get("error_code") if isinstance(details, dict) else None


def call_error(response: RemoteResponse) -> Exception:
    """A failed HTTP answer as the core classifies it. A spend limit is permanent, whatever the wait it names."""
    if response.status_code == 429 and _error_code(response.content) == SPEND_LIMIT_CODE:
        return JobOperationError(SPEND_LIMIT)
    return ModelCallError(TransportReason.HTTP, status_code=response.status_code,
                          retry_after_seconds=_retry_after(response.retry_after))


def _count(value: object) -> int | None:
    return value if type(value) is int and 0 <= value < 2**63 else None


def _usage(data: object) -> tuple[int | None, int | None, int | None]:
    """``(input, output, cached)``. Cache writes are billed as input here, because no cache is ever asked for."""
    if not isinstance(data, dict):
        return None, None, None
    plain, written, read = _count(data.get("input_tokens")), _count(data.get("cache_creation_input_tokens", 0)), _count(
        data.get("cache_read_input_tokens", 0))
    return (None if plain is None or written is None else plain + written), _count(data.get("output_tokens")), read


def _text(content: object) -> str:
    if not isinstance(content, list):
        raise JobOperationError(MALFORMED)
    blocks = [block.get("text") for block in content if isinstance(block, dict) and block.get("type") == "text"]
    if any(not isinstance(text, str) for text in blocks):
        raise JobOperationError(MALFORMED)
    return "".join(blocks)


def parse_message(content: bytes, requested_model: str, canonical_id: str | None = None) -> ModelResponse:
    data = _json(content)
    if not isinstance(data, dict):
        raise JobOperationError(MALFORMED)
    # The name asked, or the canonical id the model check read for it (an alias is answered with its canonical id).
    if data.get("model") not in {requested_model, canonical_id} - {None}:
        raise JobOperationError(MODEL_CHANGED)
    used = _usage(data.get("usage"))
    stop = data.get("stop_reason")
    # Refusal and truncation are decided before any content is read: a refusal's content may be empty.
    if stop == "refusal":
        return ModelResponse(FinishReason.REFUSAL, None, *used)
    if stop == "max_tokens":
        return ModelResponse(FinishReason.LENGTH, None, *used)
    if stop != "end_turn":
        raise JobOperationError(MALFORMED)
    return ModelResponse(FinishReason.STOP, _text(data.get("content")), *used)


def parse_count(content: bytes) -> int:
    value = _count(_json(content).get("input_tokens")) if isinstance(_json(content), dict) else None
    if value is None:
        raise JobOperationError(MALFORMED)
    return value


def parse_limits(content: bytes) -> tuple[int | None, int | None, str | None]:
    """``(max_input_tokens, max_tokens, canonical id)`` of a model; each is ``None`` when the API did not state a
    positive integer, or a plain id of at most 128 characters."""
    data = _json(content)
    if not isinstance(data, dict):
        raise JobOperationError(MALFORMED)
    canonical = data.get("id")
    canonical = canonical if isinstance(canonical, str) and re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", canonical) else None
    return (*(value if (value := _count(data.get(key))) else None for key in ("max_input_tokens", "max_tokens")),
            canonical)
