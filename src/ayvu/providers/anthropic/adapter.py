"""What Anthropic's adapter declares: hosts, retention, credential variable, identity and capabilities.

The producer is ``anthropic`` with the declared model id. The reasoning effort and the API version are part of
the semantic identity (through the run's decoding settings); ``temperature`` is not, because the API refuses it
and this adapter never sends it. Prices live in ``providers.prices`` and are dated.
"""
from __future__ import annotations

import hashlib
from collections.abc import Mapping
from datetime import datetime

from ...provenance import ProducerIdentity, declared_model
from ..capabilities import (
    Capability, CapabilityFact, EvidenceSource, LimitOrigin, LimitScope, LimitSemantics, LimitUnit, ProviderDescriptor,
    ProviderLimit, SupportState,
)
from ..llm import LLM_CORE_VERSION, DecodingSettings, LlmSettings, llm_snapshot
from ..remote import RemoteCredential, RemoteModelLimits
from ..translator_settings import DEFAULT_EFFORT
from .model import EFFORT_KEY, AnthropicModel, AnthropicTokenCounter, verify_model
from .wire import API_VERSION

ADAPTER_ID = "anthropic"
ADAPTER_VERSION = 1
# Thinking tokens count against ``max_tokens``, so the allowance is larger than a non-reasoning model needs.
MAX_OUTPUT_TOKENS = 8192
DESCRIPTOR = ProviderDescriptor(ADAPTER_ID, ADAPTER_VERSION, "anthropic_messages_https", 1, (1,), (1,))
DECLARED_CODES = frozenset({"ar", "de", "en", "es", "fr", "hi", "it", "ja", "ko", "nl", "pl", "pt", "ru", "sv", "tr",
                            "uk", "zh"})


def _fact(capability: Capability, state: SupportState, evidence: EvidenceSource) -> CapabilityFact:
    return CapabilityFact(capability, state, evidence)


TRANSPORT_FACTS = (
    # A versioned model id the owner names; the answer's ``model`` must equal it.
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


class AnthropicAdapter:
    ADAPTER_ID = ADAPTER_ID
    BASE_URL = "https://api.anthropic.com"
    ALLOWED_HOSTS = ("api.anthropic.com",)
    RETENTION_CLAIM = ("Anthropic privacy page, 2026-07-01: inputs and outputs deleted within 30 days; content "
                       "flagged under the usage policy may be kept up to 2 years.")
    CREDENTIAL_ENV = "ANTHROPIC_API_KEY"
    DECLARED_CODES = DECLARED_CODES

    def __repr__(self) -> str:
        return "AnthropicAdapter()"

    def producer(self, model: str) -> ProducerIdentity:
        return ProducerIdentity(ADAPTER_ID, declared_model(model), f"anthropic_messages@{ADAPTER_VERSION}",
                                f"llm_core@{LLM_CORE_VERSION}")

    def snapshot(self, model: str, observed_at: datetime, *, timeout_seconds: float):
        limits = (ProviderLimit("client_request_timeout", LimitUnit.MILLISECONDS, LimitScope.REQUEST,
                                LimitOrigin.CLIENT_POLICY, LimitSemantics.KNOWN, EvidenceSource.CONFIGURATION,
                                timeout_seconds * 1000),)
        return llm_snapshot(DESCRIPTOR, TRANSPORT_FACTS, limits, observed_at, configuration_ref=f"anthropic_model:{hashlib.sha256(model.encode()).hexdigest()}")

    def model(self, client: object, credential: RemoteCredential, model: str,
              canonical_id: str | None = None) -> AnthropicModel:
        """The requested name stays the identity; ``canonical_id`` (from ``verify``) is also accepted in answers."""
        return AnthropicModel(client, credential, model, canonical_id)

    def llm_settings(self, settings: Mapping[str, str] | None = None) -> LlmSettings:
        """No sampling value is sent, so none is identity; the effort and the API version are."""
        effort = (settings or {}).get("effort", DEFAULT_EFFORT)
        return LlmSettings(decoding=DecodingSettings(
            max_output_tokens=MAX_OUTPUT_TOKENS, sampling=False,
            extras=(("anthropic_api_version", "string", API_VERSION), (EFFORT_KEY, "string", effort))))

    def verify(self, client: object, credential: RemoteCredential, model: str) -> RemoteModelLimits:
        return verify_model(client, credential, model)

    def token_counter(self, client: object, credential: RemoteCredential, model: str) -> AnthropicTokenCounter:
        return AnthropicTokenCounter(client, credential, model)
