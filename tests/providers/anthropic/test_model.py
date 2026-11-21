"""``AnthropicModel``, the model check and the token counter, against a stub client (#381)."""
from __future__ import annotations

import json

import pytest

from ayvu.kernel import JobOperationError
from ayvu.network.remote_http import RemoteResponse, RemoteTransportError
from ayvu.providers import ProviderSetupError, RemoteCredential
from ayvu.providers.anthropic.adapter import AnthropicAdapter
from ayvu.providers.anthropic.model import AnthropicModel, AnthropicTokenCounter, verify_model
from ayvu.providers.llm import (
    DecodingSettings, FinishReason, ModelCallError, ModelRequest, OUTPUT_SCHEMA, TransportReason,
)
from tests.support.anthropic_fakes import KEY, MODEL, message

CREDENTIAL = RemoteCredential(KEY, "ANTHROPIC_API_KEY")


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
    extras = () if effort is None else (("anthropic_effort", "string", effort),)
    return ModelRequest("sys", json.dumps({"segments": [{"id": "s0", "text": "Hi"}]}), json.dumps(OUTPUT_SCHEMA),
                        DecodingSettings(sampling=False, extras=extras))


def ok(payload):
    return RemoteResponse(200, json.dumps(payload).encode())


def test_headers_carry_the_key_only_as_a_credential_header_and_the_effort_defaults_to_low():
    stub = Stub(ok(message({"model": MODEL, "messages": [{"content": request().user}]})))
    response = AnthropicModel(stub, CREDENTIAL, MODEL).complete(request())
    [(method, path, body, headers, secret)] = stub.calls
    assert (method, path) == ("POST", "/v1/messages") and response.finish is FinishReason.STOP
    assert secret == {"x-api-key": KEY} and KEY not in json.dumps(headers) + json.dumps(body)
    assert headers["anthropic-version"] == "2026-10-21" and headers["content-type"] == "application/json"
    assert body["output_config"]["effort"] == "low"


@pytest.mark.parametrize("effort", ["medium", "max"])
def test_the_effort_comes_from_the_run_settings(effort):
    stub = Stub(ok(message({"model": MODEL, "messages": [{"content": request().user}]})))
    AnthropicModel(stub, CREDENTIAL, MODEL).complete(request(effort))
    assert stub.calls[0][2]["output_config"]["effort"] == effort


@pytest.mark.parametrize("status,kind", [(401, "http"), (403, "http"), (500, "http"), (529, "http"), (402, "http")])
def test_an_http_failure_never_quotes_the_key_or_the_body(status, kind):
    body = json.dumps({"error": {"message": f"bad key {KEY} and book text"}}).encode()
    with pytest.raises(ModelCallError) as caught:
        AnthropicModel(Stub(RemoteResponse(status, body)), CREDENTIAL, MODEL).complete(request())
    assert caught.value.status_code == status and KEY not in repr(caught.value) + str(caught.value)


@pytest.mark.parametrize("reason,expected", [("timeout", TransportReason.TIMEOUT), ("connection", TransportReason.CONNECTION),
                                             ("policy", TransportReason.POLICY), ("request", TransportReason.REQUEST)])
def test_transport_errors_are_typed(reason, expected):
    with pytest.raises(ModelCallError) as caught:
        AnthropicModel(Stub(RemoteTransportError(reason)), CREDENTIAL, MODEL).complete(request())
    assert caught.value.reason is expected


def test_a_refused_redirect_is_a_permanent_code():
    with pytest.raises(JobOperationError) as caught:
        AnthropicModel(Stub(RemoteTransportError("redirect")), CREDENTIAL, MODEL).complete(request())
    assert caught.value.failure.code == "provider_redirect_refused"


def test_the_model_check_sends_only_the_key_and_the_id_and_reads_the_limits():
    stub = Stub(ok({"id": MODEL, "max_input_tokens": 500, "max_tokens": 64}))
    limits = verify_model(stub, CREDENTIAL, MODEL)
    assert (limits.max_input_tokens, limits.max_output_tokens, limits.canonical_id) == (500, 64, MODEL) and stub.closed
    [(method, path, body, headers, secret)] = stub.calls
    assert (method, path, body, secret) == ("GET", f"/v1/models/{MODEL}", None, {"x-api-key": KEY})


@pytest.mark.parametrize("answer,code", [
    (RemoteResponse(404, b"{}"), "model_not_found"), (RemoteResponse(401, b"{}"), "credential_rejected"),
    (RemoteResponse(403, b"{}"), "credential_rejected"), (RemoteResponse(500, b"{}"), "model_check_failed"),
    (RemoteResponse(200, b"[]"), "model_check_failed"), (RemoteTransportError("connection"), "provider_unreachable"),
    (RemoteTransportError("policy"), "policy_refused")])
def test_the_model_check_fails_with_a_code(answer, code):
    with pytest.raises(ProviderSetupError) as caught:
        verify_model(Stub(answer), CREDENTIAL, MODEL)
    assert str(caught.value) == code


def test_the_counter_counts_without_the_effort_and_gives_up_after_one_failure():
    stub = Stub(ok({"input_tokens": 42}), RemoteResponse(500, b"{}"))
    counter = AnthropicTokenCounter(stub, CREDENTIAL, MODEL)
    assert counter.count_input_tokens(request()) == 42
    assert set(stub.calls[0][2]) == {"model", "system", "messages"} and stub.calls[0][1] == "/v1/messages/count_tokens"
    assert counter.count_input_tokens(request()) is None and counter.count_input_tokens(request()) is None
    assert len(stub.calls) == 2


def test_the_adapter_identity_has_effort_and_api_version_and_no_temperature():
    adapter = AnthropicAdapter()
    keys = {key: value for key, _, value in adapter.llm_settings({"effort": "high"}).semantics().generation_parameters}
    assert keys["anthropic_effort"] == "high" and keys["anthropic_api_version"] == "2026-10-21"
    assert not any("temperature" in key or "top_" in key or "seed" in key for key in keys)
    assert adapter.llm_settings().semantics() != adapter.llm_settings({"effort": "medium"}).semantics()
    assert adapter.llm_settings({"effort": "low"}).semantics() == adapter.llm_settings().semantics()
    assert adapter.producer(MODEL).provider == "anthropic" and adapter.ALLOWED_HOSTS == ("api.anthropic.com",)
    assert adapter.CREDENTIAL_ENV == "ANTHROPIC_API_KEY" and "2026-07-01" in adapter.RETENTION_CLAIM
