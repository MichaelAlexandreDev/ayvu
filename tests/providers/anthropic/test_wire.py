"""The Messages API on the wire (#381): request bodies, answers, usage and failures, with no network."""
from __future__ import annotations

import json

import pytest

from ayvu.kernel import JobOperationError
from ayvu.network.remote_http import RemoteResponse
from ayvu.providers.anthropic.schema import strict_schema
from ayvu.providers.anthropic.wire import (
    count_body, call_error, message_body, model_path, parse_count, parse_limits, parse_message,
)
from ayvu.providers.llm import FinishReason, ModelCallError, ModelRequest, DecodingSettings, OUTPUT_SCHEMA
from tests.support.anthropic_fakes import MODEL, USAGE, message

REQUEST = ModelRequest("system text", json.dumps({"segments": [{"id": "s0", "text": "Hi"}]}),
                       json.dumps(OUTPUT_SCHEMA), DecodingSettings(max_output_tokens=777, sampling=False))
FORBIDDEN = {"temperature", "top_p", "top_k", "thinking", "cache_control", "fallbacks"}


def keys(node):
    if isinstance(node, dict):
        return set(node) | {key for value in node.values() for key in keys(value)}
    return {key for value in node for key in keys(value)} if isinstance(node, list) else set()


def test_the_body_carries_only_what_the_design_allows():
    body = message_body(MODEL, REQUEST, "low")
    assert set(body) == {"model", "max_tokens", "system", "messages", "output_config"}
    assert body["max_tokens"] == 777 and body["system"] == "system text" and body["model"] == MODEL
    assert body["messages"] == [{"role": "user", "content": REQUEST.user}]
    assert body["output_config"]["effort"] == "low" and body["output_config"]["format"]["type"] == "json_schema"
    assert not keys(body) & FORBIDDEN
    assert set(count_body(MODEL, REQUEST)) == {"model", "system", "messages"}


def test_the_schema_is_strict_and_loses_constraints_without_touching_the_core_copy():
    schema = {"type": "object", "properties": {"n": {"type": "integer", "minimum": 1, "maximum": 3},
                                               "minimum": {"type": "string", "maxLength": 4},
                                               "xs": {"type": "array", "minItems": 1, "uniqueItems": True,
                                                      "items": {"type": "object", "properties": {}}}}}
    original = json.dumps(schema)
    strict = strict_schema(schema)
    assert json.dumps(schema) == original
    assert strict["additionalProperties"] is False and strict["properties"]["xs"]["items"]["additionalProperties"] is False
    assert strict["properties"]["n"] == {"type": "integer"} and strict["properties"]["minimum"] == {"type": "string"}
    assert strict["properties"]["xs"] == {"type": "array", "items": strict["properties"]["xs"]["items"]}
    assert message_body(MODEL, REQUEST, "max")["output_config"]["format"]["schema"] == strict_schema(OUTPUT_SCHEMA)


def test_the_model_id_is_quoted_in_its_path():
    assert model_path("a/b c") == "/v1/models/a%2Fb%20c"


def test_usage_maps_cache_writes_to_input_and_cache_reads_to_cached_input():
    response = parse_message(json.dumps(message({"model": MODEL, "messages": [{"content": json.dumps(
        {"segments": []})}]}, text="{}")).encode(), MODEL)
    assert response.finish is FinishReason.STOP and response.text == "{}"
    assert (response.input_tokens, response.output_tokens, response.cached_input_tokens) == (
        USAGE["input_tokens"] + USAGE["cache_creation_input_tokens"], USAGE["output_tokens"],
        USAGE["cache_read_input_tokens"])


def answer(**values):
    data = {"model": MODEL, "stop_reason": "end_turn", "content": [{"type": "text", "text": "x"}], "usage": USAGE}
    data.update(values)
    return json.dumps(data).encode()


def test_a_refusal_is_decided_before_content_is_read_and_carries_no_text():
    for content in ([], [{"type": "text", "text": "secret refusal text"}]):
        response = parse_message(answer(stop_reason="refusal", content=content,
                                        stop_details={"category": "cyber"}), MODEL)
        assert response.finish is FinishReason.REFUSAL and response.text is None
    # Content is not even needed: a refusal without a content key is still a refusal.
    data = json.loads(answer(stop_reason="refusal"))
    del data["content"]
    assert parse_message(json.dumps(data).encode(), MODEL).finish is FinishReason.REFUSAL


def test_truncation_is_length_and_other_stops_are_malformed():
    assert parse_message(answer(stop_reason="max_tokens"), MODEL).finish is FinishReason.LENGTH
    for stop in ("tool_use", "pause_turn", None):
        with pytest.raises(JobOperationError) as caught:
            parse_message(answer(stop_reason=stop), MODEL)
        assert caught.value.failure.code == "malformed_response"


def test_an_answer_from_another_model_is_rejected_as_a_changed_producer():
    with pytest.raises(JobOperationError) as caught:
        parse_message(answer(model="claude-haiku-5-5"), MODEL)
    assert caught.value.failure.code == "plan_invalidated"


def test_the_canonical_id_of_an_alias_is_accepted_and_any_third_id_is_not():
    alias, canonical = "claude-sonnet-latest", "claude-sonnet-5-5"
    assert parse_message(answer(model=canonical), alias, canonical).finish is FinishReason.STOP
    assert parse_message(answer(model=alias), alias, canonical).finish is FinishReason.STOP
    for served in ("claude-haiku-5-5", "claude-sonnet-5-5-other"):
        with pytest.raises(JobOperationError) as caught:
            parse_message(answer(model=served), alias, canonical)
        assert caught.value.failure.code == "plan_invalidated"
    with pytest.raises(JobOperationError):  # without the model check there is no canonical id: only the name
        parse_message(answer(model=canonical), alias)


@pytest.mark.parametrize("raw", [b"not json", b"[]", b"{}"])
def test_malformed_answers_are_codes(raw):
    with pytest.raises(JobOperationError):
        parse_message(raw, MODEL)


def test_counts_and_limits():
    assert parse_count(b'{"input_tokens": 12}') == 12
    with pytest.raises(JobOperationError):
        parse_count(b'{"input_tokens": "12"}')
    assert parse_limits(b'{"max_input_tokens": 9, "max_tokens": 0}') == (9, None, None)
    assert parse_limits(b'{"id": "claude-sonnet-5-5-20261101", "max_tokens": 5}') == (None, 5, "claude-sonnet-5-5-20261101")
    assert parse_limits(b'{"id": "bad id\\n"}')[2] is None


def failure(status, body=b"{}", retry_after=None):
    return call_error(RemoteResponse(status, body, retry_after))


@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 413, 500, 529])
def test_http_failures_carry_only_the_status(status):
    error = failure(status)
    assert isinstance(error, ModelCallError) and error.status_code == status and error.retry_after_seconds is None


def test_a_429_with_retry_after_waits_and_a_spend_limit_429_never_does():
    assert failure(429, retry_after="7").retry_after_seconds == 7
    spend = json.dumps({"error": {"type": "rate_limit_error", "details": {"error_code": "enforced_spend_limit_reached"}}}).encode()
    for retry_after in (None, "30"):
        error = failure(429, spend, retry_after)
        assert isinstance(error, JobOperationError) and error.failure.code == "provider_spend_limit_reached"
        assert error.failure.family.value == "provider_permanent" and not error.failure.retryable
    assert isinstance(failure(429, b'{"error": {"details": {"error_code": "other"}}}'), ModelCallError)
