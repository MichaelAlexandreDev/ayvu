"""``OpenAiModel``, the model check and the token counter, against a stub client (#382)."""
from __future__ import annotations

import json
from datetime import date

import pytest

from ayvu.kernel import JobOperationError
from ayvu.network.remote_http import RemoteResponse, RemoteTransportError
from ayvu.providers import ProviderSetupError, RemoteCredential
from ayvu.providers.llm import (
    DecodingSettings, FinishReason, ModelCallError, ModelRequest, OUTPUT_SCHEMA, TransportReason,
)
from ayvu.providers.openai.adapter import OpenAiAdapter
from ayvu.providers.openai.model import OpenAiModel, OpenAiTokenCounter, verify_model
from tests.support.openai_fakes import KEY, MODEL, response

CREDENTIAL = RemoteCredential(KEY, "OPENAI_API_KEY")
TODAY = date(2026, 11, 21)


class Stub:
    def __init__(self, *answers):
        self.answers, self.calls, self.closed = list(answers), [], False

    def _next(self, call):
        self.calls.append(call)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def post_json(self, path, body, *, headers=None, credential_headers=None):
        return self._next(("POST", path, body, headers, credential_headers))

    def get_json(self, path, *, headers=None, credential_headers=None):
        return self._next(("GET", path, None, headers, credential_headers))

    def close(self):
        self.closed = True


def request(effort=None):
    extras = () if effort is None else (("openai_effort", "string", effort),)
    return ModelRequest("sys", json.dumps({"segments": [{"id": "s0", "text": "Hi"}]}), json.dumps(OUTPUT_SCHEMA),
                        DecodingSettings(sampling=False, extras=extras))


def ok(payload):
    return RemoteResponse(200, json.dumps(payload).encode())


def good():
    return ok(response({"model": MODEL, "input": request().user}))


def test_the_key_goes_only_in_the_authorization_credential_header_and_the_effort_defaults_to_low():
    stub = Stub(good())
    result = OpenAiModel(stub, CREDENTIAL, MODEL).complete(request())
    [(method, path, body, headers, secret)] = stub.calls
    assert (method, path) == ("POST", "/v1/responses") and result.finish is FinishReason.STOP
    assert secret == {"Authorization": f"Bearer {KEY}"} and KEY not in json.dumps(headers) + json.dumps(body)
    assert headers == {"content-type": "application/json", "accept": "application/json"}
    assert body["reasoning"] == {"effort": "low"}


@pytest.mark.parametrize("effort", ["medium", "max"])
def test_the_effort_comes_from_the_run_settings(effort):
    stub = Stub(good())
    OpenAiModel(stub, CREDENTIAL, MODEL).complete(request(effort))
    assert stub.calls[0][2]["reasoning"] == {"effort": effort}


@pytest.mark.parametrize("status", [401, 403, 429, 500, 503, 400])
def test_an_http_failure_never_quotes_the_key_or_the_body(status):
    body = json.dumps({"error": {"message": f"bad key {KEY} and book text", "code": "x"}}).encode()
    with pytest.raises(ModelCallError) as caught:
        OpenAiModel(Stub(RemoteResponse(status, body)), CREDENTIAL, MODEL).complete(request())
    assert caught.value.status_code == status and KEY not in repr(caught.value) + str(caught.value)


@pytest.mark.parametrize("reason,expected", [("timeout", TransportReason.TIMEOUT), ("connection", TransportReason.CONNECTION),
                                             ("policy", TransportReason.POLICY), ("request", TransportReason.REQUEST)])
def test_transport_errors_are_typed(reason, expected):
    with pytest.raises(ModelCallError) as caught:
        OpenAiModel(Stub(RemoteTransportError(reason)), CREDENTIAL, MODEL).complete(request())
    assert caught.value.reason is expected


def test_a_refused_redirect_is_a_permanent_code():
    with pytest.raises(JobOperationError) as caught:
        OpenAiModel(Stub(RemoteTransportError("redirect")), CREDENTIAL, MODEL).complete(request())
    assert caught.value.failure.code == "provider_redirect_refused"


def test_the_model_check_sends_only_the_key_and_the_id_and_states_no_limits():
    stub = Stub(ok({"id": MODEL, "created": 1, "owned_by": "openai", "shutdown_date": "2027-01-01"}))
    limits = verify_model(stub, CREDENTIAL, MODEL, TODAY)
    assert (limits.max_input_tokens, limits.max_output_tokens, limits.canonical_id) == (None, None, MODEL) and stub.closed
    [(method, path, body, headers, secret)] = stub.calls
    assert (method, path, body, secret) == ("GET", f"/v1/models/{MODEL}", None, {"Authorization": f"Bearer {KEY}"})


@pytest.mark.parametrize("answer,code", [
    (RemoteResponse(404, b"{}"), "model_not_found"), (RemoteResponse(401, b"{}"), "credential_rejected"),
    (RemoteResponse(403, b"{}"), "credential_rejected"), (RemoteResponse(500, b"{}"), "model_check_failed"),
    (RemoteResponse(200, b"[]"), "model_check_failed"), (RemoteTransportError("connection"), "provider_unreachable"),
    (RemoteTransportError("policy"), "policy_refused"),
    (ok({"id": MODEL, "shutdown_date": "2026-11-20"}), "model_shut_down")])
def test_the_model_check_fails_with_a_code(answer, code):
    with pytest.raises(ProviderSetupError) as caught:
        verify_model(Stub(answer), CREDENTIAL, MODEL, TODAY)
    assert str(caught.value) == code


def test_a_shutdown_today_or_later_is_still_served_and_the_clock_is_injected():
    assert verify_model(Stub(ok({"id": MODEL, "shutdown_date": "2026-11-21"})), CREDENTIAL, MODEL, TODAY)
    stub = Stub(ok({"id": MODEL, "shutdown_date": "2026-11-21"}))
    adapter = OpenAiAdapter(today=lambda: date(2026, 11, 22))
    with pytest.raises(ProviderSetupError) as caught:
        adapter.verify(stub, CREDENTIAL, MODEL)
    assert str(caught.value) == "model_shut_down"


def test_the_counter_counts_the_requests_own_fields_and_gives_up_after_one_failure():
    stub = Stub(ok({"input_tokens": 42}), RemoteResponse(500, b"{}"))
    counter = OpenAiTokenCounter(stub, CREDENTIAL, MODEL)
    assert counter.count_input_tokens(request("high")) == 42
    [(method, path, body, headers, secret)] = stub.calls
    assert (method, path, secret) == ("POST", "/v1/responses/input_tokens", {"Authorization": f"Bearer {KEY}"})
    assert set(body) == {"model", "instructions", "input", "text", "reasoning"} and body["reasoning"] == {"effort": "high"}
    assert counter.count_input_tokens(request()) is None and counter.count_input_tokens(request()) is None
    assert len(stub.calls) == 2


def test_the_adapter_identity_has_effort_and_api_and_no_temperature():
    adapter = OpenAiAdapter()
    keys = {key: value for key, _, value in adapter.llm_settings({"effort": "high"}).semantics().generation_parameters}
    assert keys["openai_effort"] == "high" and keys["openai_api"] == "responses"
    assert not any("temperature" in key or "top_" in key or "seed" in key for key in keys)
    assert adapter.llm_settings().semantics() != adapter.llm_settings({"effort": "medium"}).semantics()
    assert adapter.llm_settings({"effort": "low"}).semantics() == adapter.llm_settings().semantics()
    assert adapter.llm_settings().decoding.max_output_tokens == 8192
    assert adapter.producer(MODEL).provider == "openai" and adapter.ALLOWED_HOSTS == ("api.openai.com",)
    assert adapter.BASE_URL == "https://api.openai.com" and adapter.CREDENTIAL_ENV == "OPENAI_API_KEY"
    for fact in ("2026-11-21", "30 days", "store=false"):
        assert fact in adapter.RETENTION_CLAIM
    assert KEY not in repr(adapter) + repr(OpenAiModel(Stub(), CREDENTIAL, MODEL))
