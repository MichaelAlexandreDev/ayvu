"""The Responses API on the wire (#382): request bodies, answers, usage and failures, with no network."""
from __future__ import annotations

import json

import pytest

from ayvu.kernel import JobOperationError
from ayvu.network.remote_http import RemoteResponse
from ayvu.providers.llm import FinishReason, ModelCallError, ModelRequest, DecodingSettings, OUTPUT_SCHEMA, strict_schema
from ayvu.providers.openai.wire import (
    SCHEMA_NAME, SPEND_LIMIT_CODES, call_error, count_body, model_matches, model_path, parse_count, parse_model,
    parse_response, response_body,
)
from tests.support.openai_fakes import FORBIDDEN, MODEL, USAGE, message_output

REQUEST = ModelRequest("system text", json.dumps({"segments": [{"id": "s0", "text": "Hi"}]}),
                       json.dumps(OUTPUT_SCHEMA), DecodingSettings(max_output_tokens=777, sampling=False))


def keys(node):
    if isinstance(node, dict):
        return set(node) | {key for value in node.values() for key in keys(value)}
    return {key for value in node for key in keys(value)} if isinstance(node, list) else set()


def test_the_body_carries_only_what_the_design_allows():
    body = response_body(MODEL, REQUEST, "low")
    assert set(body) == {"model", "instructions", "input", "max_output_tokens", "text", "reasoning", "store",
                         "prompt_cache_options"}
    assert body["max_output_tokens"] == 777 and body["instructions"] == "system text" and body["model"] == MODEL
    assert body["input"] == REQUEST.user and body["reasoning"] == {"effort": "low"}
    assert body["store"] is False and body["prompt_cache_options"] == {"mode": "explicit"}
    fmt = body["text"]["format"]
    assert fmt == {"type": "json_schema", "name": SCHEMA_NAME, "schema": strict_schema(OUTPUT_SCHEMA), "strict": True}
    assert 0 < len(SCHEMA_NAME) <= 64 and all(c.isalnum() or c in "_-" for c in SCHEMA_NAME)
    assert not keys(body) & FORBIDDEN and "breakpoints" not in keys(body)
    assert set(count_body(MODEL, REQUEST, "high")) == {"model", "instructions", "input", "text", "reasoning"}


def test_the_output_allowance_never_goes_below_the_apis_minimum():
    request = ModelRequest("s", "u", json.dumps(OUTPUT_SCHEMA), DecodingSettings(max_output_tokens=1, sampling=False))
    assert response_body(MODEL, request, "low")["max_output_tokens"] == 16


def test_the_model_id_is_quoted_in_its_path():
    assert model_path("a/b c") == "/v1/models/a%2Fb%20c"


def answer(**values):
    data = {"model": MODEL, "status": "completed", "output": message_output("x"), "usage": USAGE}
    data.update(values)
    return json.dumps(data).encode()


def test_usage_takes_cached_tokens_out_of_input_and_keeps_written_tokens_as_input():
    response = parse_response(answer(output=message_output("{}")), MODEL)
    assert response.finish is FinishReason.STOP and response.text == "{}"
    # 105 input tokens hold 7 cached reads and 5 cache writes: 98 are billed as input, 7 as cached.
    assert (response.input_tokens, response.output_tokens, response.cached_input_tokens) == (98, 40, 7)


def test_usage_without_details_or_with_inconsistent_cached_counts():
    plain = parse_response(answer(usage={"input_tokens": 10, "output_tokens": 3}), MODEL)
    assert (plain.input_tokens, plain.output_tokens, plain.cached_input_tokens) == (10, 3, 0)
    odd = parse_response(answer(usage={"input_tokens": 3, "output_tokens": 3,
                                       "input_tokens_details": {"cached_tokens": 9}}), MODEL)
    assert (odd.input_tokens, odd.output_tokens, odd.cached_input_tokens) == (None, 3, None)
    assert parse_response(answer(usage=None), MODEL).input_tokens is None


def test_several_text_parts_are_concatenated_and_reasoning_items_are_ignored():
    output = [{"type": "reasoning", "summary": [{"type": "summary_text", "text": "thoughts"}]},
              {"type": "message", "content": [{"type": "output_text", "text": "a"}, {"type": "output_text", "text": "b"}]}]
    assert parse_response(answer(output=output), MODEL).text == "ab"


def test_a_refusal_part_is_decided_before_any_text_and_keeps_none():
    output = [{"type": "message", "content": [{"type": "output_text", "text": "partial secret"},
                                              {"type": "refusal", "refusal": "REFUSAL-TEXT"}]}]
    response = parse_response(answer(output=output), MODEL)
    assert response.finish is FinishReason.REFUSAL and response.text is None
    only = [{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}]
    assert parse_response(answer(output=only), MODEL).finish is FinishReason.REFUSAL


def test_incomplete_maps_to_length_or_refusal_and_everything_else_is_malformed():
    length = parse_response(answer(status="incomplete", incomplete_details={"reason": "max_output_tokens"}, output=[]), MODEL)
    assert length.finish is FinishReason.LENGTH and length.text is None
    filtered = parse_response(answer(status="incomplete", incomplete_details={"reason": "content_filter"},
                                     output=message_output("partial")), MODEL)
    assert filtered.finish is FinishReason.REFUSAL and filtered.text is None
    for bad in (dict(status="incomplete", incomplete_details={"reason": "other"}),
                dict(status="incomplete", incomplete_details=None), dict(status="failed"),
                dict(status="in_progress"), dict(status=None), dict(output=[]), dict(output="x"),
                dict(output=[{"type": "message", "content": [{"type": "output_text", "text": 3}]}])):
        with pytest.raises(JobOperationError) as caught:
            parse_response(answer(**bad), MODEL)
        assert caught.value.failure.code == "malformed_response"


def test_an_answer_from_another_model_is_rejected_as_a_changed_producer():
    for served in ("gpt-6.2-luna", "gpt-6.2-sol-extra", "gpt-6.2-sol-2026-1-01", "gpt-6.2-sol-2026-06-01x", None, 5):
        with pytest.raises(JobOperationError) as caught:
            parse_response(answer(model=served), MODEL)
        assert caught.value.failure.code == "plan_invalidated"


def test_a_dated_snapshot_of_the_requested_name_is_accepted():
    assert parse_response(answer(model="gpt-6.2-sol-2026-06-01"), MODEL).finish is FinishReason.STOP
    assert model_matches("gpt-6.2-sol-2026-06-01", MODEL)


def test_a_dated_request_accepts_only_itself_or_the_canonical_id():
    dated = "gpt-6.2-sol-2026-06-01"
    assert model_matches(dated, dated) and not model_matches(dated + "-2026-07-01", dated)
    assert not model_matches("gpt-6.2-sol-2026-07-01", dated) and not model_matches(MODEL, dated)
    assert model_matches("gpt-6.2-sol-2026-07-01", dated, "gpt-6.2-sol-2026-07-01")
    assert not model_matches("gpt-6.2-sol-2026-08-01", dated, "gpt-6.2-sol-2026-07-01")


@pytest.mark.parametrize("raw", [b"not json", b"[]", b"{}"])
def test_malformed_answers_are_codes(raw):
    with pytest.raises(JobOperationError):
        parse_response(raw, MODEL)


def test_counts_and_model_facts():
    assert parse_count(b'{"input_tokens": 12}') == 12
    for raw in (b'{"input_tokens": "12"}', b"[]", b'{"input_tokens": -1}'):
        with pytest.raises(JobOperationError):
            parse_count(raw)
    canonical, shutdown = parse_model(b'{"id": "gpt-6.2-sol", "shutdown_date": "2026-12-31"}')
    assert canonical == "gpt-6.2-sol" and shutdown.isoformat() == "2026-12-31"
    assert parse_model(b'{"id": "bad id\\n"}') == (None, None)
    assert parse_model(b'{"id": "m", "shutdown_date": 1767225600}')[1].isoformat() == "2026-01-01"
    assert parse_model(b'{"id": "m", "shutdown_date": "soon"}')[1] is None
    with pytest.raises(JobOperationError):
        parse_model(b"[]")


def failure(status, body=b"{}", retry_after=None):
    return call_error(RemoteResponse(status, body, retry_after))


@pytest.mark.parametrize("status", [400, 401, 403, 404, 500, 503])
def test_http_failures_carry_only_the_status(status):
    error = failure(status)
    assert isinstance(error, ModelCallError) and error.status_code == status and error.retry_after_seconds is None


def test_a_429_with_retry_after_or_slow_down_waits():
    assert failure(429, retry_after="7").retry_after_seconds == 7
    slow = failure(429, json.dumps({"error": {"code": "slow_down"}}).encode())
    assert isinstance(slow, ModelCallError) and slow.status_code == 429
    assert isinstance(failure(429, b'{"error": {"code": "rate_limit_exceeded"}}', "2"), ModelCallError)


@pytest.mark.parametrize("code", sorted(SPEND_LIMIT_CODES))
def test_a_spend_or_credit_429_is_permanent_whatever_wait_it_names(code):
    body = json.dumps({"error": {"code": code, "message": "sk-test-not-a-key"}}).encode()
    for retry_after in (None, "30"):
        error = failure(429, body, retry_after)
        assert isinstance(error, JobOperationError) and error.failure.code == "provider_spend_limit_reached"
        assert error.failure.family.value == "provider_permanent" and not error.failure.retryable
