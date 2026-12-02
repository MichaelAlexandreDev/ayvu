"""``RemoteHttpClient.get_json`` (#381): a GET has no body, and the same policy, redirect and credential rules as a POST."""
from __future__ import annotations

import pytest
import requests

from ayvu.network import resolve_network_policy
from ayvu.network.remote_http import RemoteHttpClient, RemoteTransportError
from tests.support.remote_fakes import wire  # noqa: F401

KEY = {"x-api-key": "sk-wire-secret"}


def client(url="https://api.provider.test", policy="remote"):
    return RemoteHttpClient(resolve_network_policy(policy, url, ("api.provider.test", "files.provider.test")), timeout=5)


def test_a_get_sends_no_body_and_carries_the_credential_to_the_authorized_host(wire):
    response = client().get_json("/v1/models/m", headers={"accept": "application/json"}, credential_headers=KEY)
    assert response.status_code == 200
    [sent] = wire.requests
    assert (sent["method"], sent["url"], sent["body"]) == ("GET", "https://api.provider.test/v1/models/m", None)
    assert sent["headers"]["x-api-key"] == KEY["x-api-key"] and sent["proxies"] == {} and sent["verify"] is True


def test_a_get_follows_a_declared_redirect_without_the_credential_and_refuses_others(wire):
    wire.script = [lambda body: (307, {}, {"Location": "https://files.provider.test/x"}), lambda body: (200, {}, {})]
    client().get_json("/v1/models/m", credential_headers=KEY)
    assert "x-api-key" not in wire.requests[1]["headers"] and wire.requests[1]["method"] == "GET"
    wire.script = [lambda body: (307, {}, {"Location": "https://evil.test/x"})]
    with pytest.raises(RemoteTransportError) as caught:
        client().get_json("/v1/models/m", credential_headers=KEY)
    assert caught.value.code == "redirect_refused" and len(wire.requests) == 3


@pytest.mark.parametrize("url,policy", [("https://api.provider.test", "loopback"), ("https://api.provider.test", "none"),
                                        ("http://localhost:5000", "remote")])
def test_no_get_without_a_remote_decision(wire, url, policy):
    with pytest.raises(RemoteTransportError):
        client(url, policy).get_json("/v1/models/m", credential_headers=KEY)
    assert wire.requests == []


def test_get_retries_connection_failures_and_server_errors_as_before(monkeypatch, wire):
    retrying = RemoteHttpClient(client().network_decision, timeout=5, retry_delays=(0,), sleep=lambda _: None)
    wire.script = [lambda body: (503, {}, {}), lambda body: (200, {}, {})]
    assert retrying.get_json("/models/m").status_code == 200 and len(wire.requests) == 2
    calls = []

    def dropped(adapter, request, **kwargs):
        calls.append(request.method)
        raise requests.exceptions.ConnectionError("aborted")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", dropped)
    with pytest.raises(RemoteTransportError, match="^connection$"):
        retrying.get_json("/models/m")
    assert calls == ["GET", "GET"]
