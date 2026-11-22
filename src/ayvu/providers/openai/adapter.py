"""What OpenAI's adapter declares: hosts, retention, credential variable, identity and capabilities.

The producer is ``openai`` with the declared model id. The reasoning effort and the API are part of the
semantic identity (through the run's decoding settings); ``temperature`` is not, because this adapter never
sends it. Prices live in ``providers.prices`` and are dated.
"""
from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime

from ...provenance import ProducerIdentity, declared_model
from ..capabilities import (
    Capability, CapabilityFact, EvidenceSource, LimitOrigin, LimitScope, LimitSemantics, LimitUnit, ProviderDescriptor,
    ProviderLimit, SupportState,
)
from ..llm import LLM_CORE_VERSION, DecodingSettings, LlmSettings, llm_snapshot
from ..remote import RemoteCredential, RemoteModelLimits
from ..translator_settings import DEFAULT_EFFORT
from .model import EFFORT_KEY, OpenAiModel, OpenAiTokenCounter, verify_model

ADAPTER_ID = "openai"
ADAPTER_VERSION = 1
# Reasoning tokens count against ``max_output_tokens``, so the allowance is larger than a non-reasoning model needs.
MAX_OUTPUT_TOKENS = 8192
API_NAME = "responses"
DESCRIPTOR = ProviderDescriptor(ADAPTER_ID, ADAPTER_VERSION, "openai_responses_https", 1, (1,), (1,))
DECLARED_CODES = frozenset({"ar", "de", "en", "es", "fr", "hi", "it", "ja", "ko", "nl", "pl", "pt", "ru", "sv", "tr",
                            "uk", "zh"})


def _fact(capability: Capability, state: SupportState, evidence: EvidenceSource) -> CapabilityFact:
    return CapabilityFact(capability, state, evidence)


TRANSPORT_FACTS = (
    # A model id the owner names; the answer's ``model`` must be it or a dated snapshot of it.
    _fact(Capability.MODEL_IDENTITY, SupportState.SUPPORTED, EvidenceSource.CONFIGURATION),
    _fact(Capability.LANGUAGE_DISCOVERY, SupportState.UNSUPPORTED, EvidenceSource.ADAPTER_CODE),
    _fact(Capability.ROUTE_DISCOVERY, SupportState.UNSUPPORTED, EvidenceSource.ADAPTER_CODE),
    _fact(Capability.IN_FLIGHT_CANCELLATION, SupportState.UNSUPPORTED, EvidenceSource.ADAPTER_CODE),
    # Each worker gets its own client and HTTP session.
    _fact(Capability.SHARED_INSTANCE_CONCURRENCY, SupportState.UNSUPPORTED, EvidenceSource.ADAPTER_CODE),
    _fact(Capability.AUTHENTICATION, SupportState.SUPPORTED, EvidenceSource.ADAPTER_CODE),
    # Token counts are read from every answer and priced from the dated table.
    _fact(Capability.COST_REPORTING, SupportState.SUPPORTED, EvidenceSource.ADAPTER_CODE),
    _fact(Capability.NETWORK_CLASS, SupportState.SUPPORTED, EvidenceSource.ADAPTER_CODE),
    _fact(Capability.RETENTION_CLAIM, SupportState.SUPPORTED, EvidenceSource.PROVIDER_DOCUMENTATION),
    *(_fact(item, SupportState.UNKNOWN, EvidenceSource.NONE) for item in (
        Capability.TRAINING_CLAIM, Capability.RESOURCE_REPORTING)),
)


class OpenAiAdapter:
    ADAPTER_ID = ADAPTER_ID
    BASE_URL = "https://api.openai.com"
    ALLOWED_HOSTS = ("api.openai.com",)
    RETENTION_CLAIM = ("OpenAI data controls, 2026-11-21: abuse-monitoring logs kept up to 30 days; not used for "
                       "training by default; Ayvu sends store=false; zero retention needs OpenAI's approval.")
    CREDENTIAL_ENV = "OPENAI_API_KEY"
    DECLARED_CODES = DECLARED_CODES

    def __init__(self, today: Callable[[], date] = lambda: datetime.now(UTC).date()) -> None:
        """``today`` is the clock the model check compares a model's shutdown date with."""
        self._today = today

    def __repr__(self) -> str:
        return "OpenAiAdapter()"

    def producer(self, model: str) -> ProducerIdentity:
        return ProducerIdentity(ADAPTER_ID, declared_model(model), f"openai_responses@{ADAPTER_VERSION}",
                                f"llm_core@{LLM_CORE_VERSION}")

    def snapshot(self, model: str, observed_at: datetime, *, timeout_seconds: float):
        limits = (ProviderLimit("client_request_timeout", LimitUnit.MILLISECONDS, LimitScope.REQUEST,
                                LimitOrigin.CLIENT_POLICY, LimitSemantics.KNOWN, EvidenceSource.CONFIGURATION,
                                timeout_seconds * 1000),)
        return llm_snapshot(DESCRIPTOR, TRANSPORT_FACTS, limits, observed_at, configuration_ref=f"openai_model:{hashlib.sha256(model.encode()).hexdigest()}")

    def model(self, client: object, credential: RemoteCredential, model: str,
              canonical_id: str | None = None) -> OpenAiModel:
        """The requested name stays the identity; ``canonical_id`` (from ``verify``) and dated snapshots of the name are also accepted in answers."""
        return OpenAiModel(client, credential, model, canonical_id)

    def llm_settings(self, settings: Mapping[str, str] | None = None) -> LlmSettings:
        """No sampling value is sent, so none is identity; the effort and the API are."""
        effort = (settings or {}).get("effort", DEFAULT_EFFORT)
        return LlmSettings(decoding=DecodingSettings(
            max_output_tokens=MAX_OUTPUT_TOKENS, sampling=False,
            extras=(("openai_api", "string", API_NAME), (EFFORT_KEY, "string", effort))))

    def verify(self, client: object, credential: RemoteCredential, model: str) -> RemoteModelLimits:
        return verify_model(client, credential, model, self._today())

    def token_counter(self, client: object, credential: RemoteCredential, model: str) -> OpenAiTokenCounter:
        return OpenAiTokenCounter(client, credential, model)
