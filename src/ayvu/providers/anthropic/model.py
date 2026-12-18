"""``ModelPort`` over Anthropic's Messages API, plus the model check and the exact token count.

The core owns the prompt, batching, the strict result check and the 429 wait; this module maps one
``ModelRequest`` to one HTTPS call and the answer back. The key is read from its ``RemoteCredential`` only
while a header is built, and is never kept, logged or placed in an error. A failed call is described by typed
values: a response body is read only for a spend-limit code, and never quoted.
"""
from __future__ import annotations

from ...kernel import JobFailure, JobFailureFamily, JobOperationError
from ...network.remote_http import RemoteHttpClient, RemoteResponse, RemoteTransportError
from ..errors import ProviderSetupError
from ..llm import ModelCallError, ModelRequest, ModelResponse, TransportReason
from ..remote import RemoteCredential, RemoteModelLimits
from ..translator_settings import DEFAULT_EFFORT
from .wire import (
    API_VERSION, COUNT_PATH, MESSAGES_PATH, call_error, count_body, message_body, model_path, parse_count,
    parse_limits, parse_message,
)

EFFORT_KEY = "anthropic_effort"
_TRANSPORT = {"policy": TransportReason.POLICY, "timeout": TransportReason.TIMEOUT,
              "connection_unknown": TransportReason.CONNECTION,
              "connection": TransportReason.CONNECTION, "request": TransportReason.REQUEST}


def _transport_error(error: RemoteTransportError) -> Exception:
    if error.reason in _TRANSPORT:
        return ModelCallError(_TRANSPORT[error.reason])
    code = "provider_redirect_refused" if error.reason == "redirect" else "malformed_response"
    return JobOperationError(JobFailure(JobFailureFamily.PROVIDER_PERMANENT, code))


class AnthropicClient:
    """One HTTPS client and one key. Each call carries the version header; the key only in ``x-api-key``."""

    def __init__(self, client: RemoteHttpClient, credential: RemoteCredential) -> None:
        self._client, self._credential = client, credential

    def __repr__(self) -> str:
        return "AnthropicClient()"

    def _headers(self) -> dict[str, str]:
        return {"anthropic-version": API_VERSION, "content-type": "application/json", "accept": "application/json"}

    def post(self, path: str, body: dict) -> RemoteResponse:
        try:
            return self._client.post_json(path, body, headers=self._headers(),
                                          credential_headers={"x-api-key": self._credential.reveal()})
        except RemoteTransportError as error:
            raise _transport_error(error) from None

    def get(self, path: str) -> RemoteResponse:
        try:
            return self._client.get_json(path, headers=self._headers(),
                                         credential_headers={"x-api-key": self._credential.reveal()})
        except RemoteTransportError as error:
            raise _transport_error(error) from None

    def close(self) -> None:
        self._client.close()


def _checked(response: RemoteResponse) -> bytes:
    if response.status_code != 200:
        raise call_error(response)
    return response.content


class AnthropicModel:
    """One model behind one client. ``close`` releases the client's HTTP session."""

    def __init__(self, client: RemoteHttpClient, credential: RemoteCredential, model_name: str,
                 canonical_id: str | None = None) -> None:
        self._api, self._name, self._canonical = AnthropicClient(client, credential), model_name, canonical_id

    def __repr__(self) -> str:
        return "AnthropicModel()"

    def complete(self, request: ModelRequest) -> ModelResponse:
        effort = dict((key, value) for key, _kind, value in request.decoding.extras).get(EFFORT_KEY, DEFAULT_EFFORT)
        return parse_message(_checked(self._api.post(MESSAGES_PATH, message_body(self._name, request, effort))),
                             self._name, self._canonical)

    def close(self) -> None:
        self._api.close()


def verify_model(client: RemoteHttpClient, credential: RemoteCredential, model: str) -> RemoteModelLimits:
    """``GET /v1/models/{id}``: it sends the key and the id, never text. Fails before any book work is sent.

    Raises ``ProviderSetupError`` with ``model_not_found``, ``credential_rejected``, ``model_check_failed`` or the
    network policy's own code.
    """
    api = AnthropicClient(client, credential)
    try:
        response = api.get(model_path(model))
    except ModelCallError as error:
        raise ProviderSetupError("policy_refused" if error.reason is TransportReason.POLICY else "provider_unreachable") from None
    except JobOperationError:
        raise ProviderSetupError("model_check_failed") from None
    finally:
        api.close()
    if response.status_code == 404:
        raise ProviderSetupError("model_not_found")
    if response.status_code in (401, 403):
        raise ProviderSetupError("credential_rejected")
    if response.status_code != 200:
        raise ProviderSetupError("model_check_failed")
    try:
        return RemoteModelLimits(*parse_limits(response.content))
    except JobOperationError:
        raise ProviderSetupError("model_check_failed") from None


class AnthropicTokenCounter:
    """``TokenCounter`` over ``/v1/messages/count_tokens``. It sends the request's text, so composition builds it
    only where the project's remote consent is recorded. After one failure it stops asking and the estimate stays
    approximate; it never raises into a dry run."""

    def __init__(self, client: RemoteHttpClient, credential: RemoteCredential, model: str) -> None:
        self._api, self._name, self._failed = AnthropicClient(client, credential), model, False
        self.requests_sent = 0  # each one carried a request's text (#446)

    def __repr__(self) -> str:
        return "AnthropicTokenCounter()"

    def count_input_tokens(self, request: ModelRequest) -> int | None:
        if self._failed:
            return None
        self.requests_sent += 1
        try:
            return parse_count(_checked(self._api.post(COUNT_PATH, count_body(self._name, request))))
        except (ModelCallError, JobOperationError):
            self._failed = True
            return None

    def close(self) -> None:
        self._api.close()
