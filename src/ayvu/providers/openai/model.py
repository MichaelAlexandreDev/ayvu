"""``ModelPort`` over OpenAI's Responses API, plus the model check and the exact token count.

The core owns the prompt, batching, the strict result check and the 429 wait; this module maps one
``ModelRequest`` to one HTTPS call and the answer back. The key is read from its ``RemoteCredential`` only
while a header is built, and is never kept, logged or placed in an error. A failed call is described by typed
values: a response body is read only for a spend-limit code, and never quoted.
"""
from __future__ import annotations

from datetime import date

from ...kernel import JobFailure, JobFailureFamily, JobOperationError
from ...network.remote_http import RemoteHttpClient, RemoteResponse, RemoteTransportError
from ..errors import ProviderSetupError
from ..llm import ModelCallError, ModelRequest, ModelResponse, TransportReason
from ..remote import RemoteCredential, RemoteModelLimits
from ..translator_settings import DEFAULT_EFFORT
from .wire import (
    COUNT_PATH, RESPONSES_PATH, call_error, count_body, model_path, parse_count, parse_model, parse_response,
    response_body,
)

EFFORT_KEY = "openai_effort"
_TRANSPORT = {"policy": TransportReason.POLICY, "timeout": TransportReason.TIMEOUT,
              "connection_unknown": TransportReason.CONNECTION,
              "connection": TransportReason.CONNECTION, "request": TransportReason.REQUEST}


def _transport_error(error: RemoteTransportError) -> Exception:
    if error.reason in _TRANSPORT:
        return ModelCallError(_TRANSPORT[error.reason])
    code = "provider_redirect_refused" if error.reason == "redirect" else "malformed_response"
    return JobOperationError(JobFailure(JobFailureFamily.PROVIDER_PERMANENT, code))


def _effort(request: ModelRequest) -> str:
    return dict((key, value) for key, _kind, value in request.decoding.extras).get(EFFORT_KEY, DEFAULT_EFFORT)


class OpenAiClient:
    """One HTTPS client and one key. The key goes only in the ``Authorization`` credential header."""

    def __init__(self, client: RemoteHttpClient, credential: RemoteCredential) -> None:
        self._client, self._credential = client, credential

    def __repr__(self) -> str:
        return "OpenAiClient()"

    @staticmethod
    def _headers() -> dict[str, str]:
        return {"content-type": "application/json", "accept": "application/json"}

    def _secret(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._credential.reveal()}"}

    def post(self, path: str, body: dict) -> RemoteResponse:
        try:
            return self._client.post_json(path, body, headers=self._headers(), credential_headers=self._secret())
        except RemoteTransportError as error:
            raise _transport_error(error) from None

    def get(self, path: str) -> RemoteResponse:
        try:
            return self._client.get_json(path, headers=self._headers(), credential_headers=self._secret())
        except RemoteTransportError as error:
            raise _transport_error(error) from None

    def close(self) -> None:
        self._client.close()


def _checked(response: RemoteResponse) -> bytes:
    if response.status_code != 200:
        raise call_error(response)
    return response.content


class OpenAiModel:
    """One model behind one client. ``close`` releases the client's HTTP session."""

    def __init__(self, client: RemoteHttpClient, credential: RemoteCredential, model_name: str,
                 canonical_id: str | None = None) -> None:
        self._api, self._name, self._canonical = OpenAiClient(client, credential), model_name, canonical_id

    def __repr__(self) -> str:
        return "OpenAiModel()"

    def complete(self, request: ModelRequest) -> ModelResponse:
        body = response_body(self._name, request, _effort(request))
        return parse_response(_checked(self._api.post(RESPONSES_PATH, body)), self._name, self._canonical)

    def close(self) -> None:
        self._api.close()


def verify_model(client: RemoteHttpClient, credential: RemoteCredential, model: str, today: date) -> RemoteModelLimits:
    """``GET /v1/models/{id}``: it sends the key and the id, never text. Fails before any book work is sent.

    The API states no limits, so none is returned; only the canonical id is. A model whose ``shutdown_date``
    is before ``today`` fails early. Raises ``ProviderSetupError`` with ``model_not_found``,
    ``credential_rejected``, ``model_shut_down``, ``model_check_failed`` or the network policy's own code.
    """
    api = OpenAiClient(client, credential)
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
        canonical, shutdown = parse_model(response.content)
    except JobOperationError:
        raise ProviderSetupError("model_check_failed") from None
    if shutdown is not None and shutdown < today:
        raise ProviderSetupError("model_shut_down")
    return RemoteModelLimits(canonical_id=canonical)


class OpenAiTokenCounter:
    """``TokenCounter`` over ``/v1/responses/input_tokens``. It sends the request's text, so composition builds it
    only where the project's remote consent is recorded. After one failure it stops asking and the estimate stays
    approximate; it never raises into a dry run."""

    def __init__(self, client: RemoteHttpClient, credential: RemoteCredential, model: str) -> None:
        self._api, self._name, self._failed = OpenAiClient(client, credential), model, False
        self.requests_sent = 0  # each one carried a request's text (#446)

    def __repr__(self) -> str:
        return "OpenAiTokenCounter()"

    def count_input_tokens(self, request: ModelRequest) -> int | None:
        if self._failed:
            return None
        self.requests_sent += 1
        try:
            return parse_count(_checked(self._api.post(COUNT_PATH, count_body(self._name, request, _effort(request)))))
        except (ModelCallError, JobOperationError):
            self._failed = True
            return None

    def close(self) -> None:
        self._api.close()
