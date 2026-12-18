"""Composition of a remote model provider (#379), in the order that keeps book text on the machine.

1. Refuse what a remote run cannot do here: a preview, a cache-only run, several workers. A dry run is an
   estimate made on this machine (#380) and never reaches this preflight.
2. Decide the network: only ``--network-policy remote``, only HTTPS, only the adapter's declared hosts.
3. Read the credential from the provider's standard environment variable, now, as an opaque reference.
4. Check the project's consent, asking the owner once through the interface's callback.
5. Check the book and the cache; only then build the LLM binding whose models make requests.

A refusal at any step sends nothing. Anthropic (AI-07) and OpenAI (AI-08) are registered in ``REMOTE_ADAPTERS``;
without an entry, a name is not a remote provider. After the book and the cache are checked, an adapter
that offers ``verify`` checks its model once (no text is sent), and the limits it returns bound the run's settings.
"""
from __future__ import annotations

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Callable

from ...knowledge.glossary import Glossary
from ...network import NetworkDecision, NetworkPolicy, NetworkPolicyError, network_next_step, resolve_network_policy
from ...network.remote_http import RemoteHttpClient
from ...providers import ProviderSetupError, RemoteModelAdapter, check_remote_adapter, credential_from_environment
from ...providers.anthropic.adapter import AnthropicAdapter
from ...providers.libretranslate.client import TranslationRoute, TranslatorError
from ...providers.llm import LlmSettings
from ...providers.openai.adapter import OpenAiAdapter
from ...translation import PreflightError, PreflightPolicyError
from .llm import LlmBinding
from .ollama import transport_controls
from .remote_consent import RemoteEgressNotice, current_gate

# Remote model adapters by translator name.
REMOTE_ADAPTERS: dict[str, RemoteModelAdapter] = {AnthropicAdapter.ADAPTER_ID: AnthropicAdapter(),
                                                 OpenAiAdapter.ADAPTER_ID: OpenAiAdapter()}


def remote_adapter(translator_name: str) -> RemoteModelAdapter | None:
    return REMOTE_ADAPTERS.get(str(translator_name).strip().lower())


def is_remote(translator_name: str) -> bool:
    return remote_adapter(translator_name) is not None


def egress_notice(translator_name: str) -> RemoteEgressNotice | None:
    """What a remote run would disclose, for the plan, the consent question and the report; None when local."""
    adapter = remote_adapter(translator_name)
    if adapter is None:
        return None
    return RemoteEgressNotice(adapter.ADAPTER_ID, tuple(adapter.ALLOWED_HOSTS), adapter.RETENTION_CLAIM)


@dataclass(frozen=True, repr=False)
class RemotePreflight:
    """What a remote translation hands the rich runtime. Each worker's model gets its own HTTPS client."""

    glossary: Glossary
    binding: LlmBinding
    route: TranslationRoute
    network_decision: NetworkDecision
    retention_claim: str
    translator: None = None

    def __repr__(self) -> str:
        return "RemotePreflight()"

    @staticmethod
    def translator_factory() -> None:
        return None


def require_remote_mode(*, dry_run=False, cache_only=False, preview=False) -> None:
    """A dry run is an estimate made on this machine (#380): selection lets it through without consent, and it
    never reaches the preflight, which still refuses one as a defence."""
    if dry_run or cache_only or preview:
        raise PreflightError("Previews and cache-only runs are not available with a remote provider.",
                             "Run a project translation without --cache-only, or use a local translator.")


def require_remote_model(name: str, model: str | None) -> None:
    if model is None:
        raise PreflightError(f"{name} needs a model, named in translator_models.{name}.",
                             f"Set translator_models.{name} to the provider's model id, or pass --model.")


def _checked_request(adapter: RemoteModelAdapter, *, model, workers, dry_run, cache_only, language_pair,
                     timeout) -> str:
    try:
        check_remote_adapter(adapter)
    except ProviderSetupError:
        raise PreflightError("The remote provider is not configured correctly.", "Use another translator.",
                             detail="invalid_remote_adapter") from None
    require_remote_mode(dry_run=dry_run, cache_only=cache_only)
    name = adapter.ADAPTER_ID
    require_remote_model(name, model)
    if workers != 1:
        raise PreflightError("A remote provider runs with one worker here.", "Use --workers 1.")
    if not {language_pair.source, language_pair.target} <= adapter.DECLARED_CODES:
        raise PreflightError(f"The language pair is not declared for {name}.", "Choose a declared language pair.")
    if not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise PreflightError("Invalid remote provider settings.", "Check --timeout.", detail="invalid_timeout")
    return model


def _decision(adapter: RemoteModelAdapter, network_policy, url: str | None) -> NetworkDecision:
    """``--url`` may only name a declared host; by default the adapter's own base URL is used."""
    decision = resolve_network_policy(network_policy, url or adapter.BASE_URL, adapter.ALLOWED_HOSTS)
    try:
        decision.require("translate")
        if not decision.remote:
            # A loopback URL is allowed under remote, but it is not this provider's host.
            raise NetworkPolicyError(decision, "translate", "unsupported_destination")
    except NetworkPolicyError as error:
        raise PreflightPolicyError(error.code, _next_step(error.code, decision.policy), detail=str(error)) from None
    return decision


def _next_step(code: str, policy: NetworkPolicy) -> str:
    """One next step for a remote provider: the generic advice is written for a local translator (#459)."""
    if policy is NetworkPolicy.LOOPBACK:
        return ("Um provedor remoto precisa de --network-policy remote. "
                "No modo developer, acrescente também --consent-remote antes de translate.")
    if policy is NetworkPolicy.REMOTE:
        return "Um provedor remoto só é acessado por HTTPS, nos hosts que ele declara: retire ou corrija --url."
    step = network_next_step(code) or ""
    return f"A remote provider needs --network-policy remote and HTTPS to the hosts it declares. {step}".strip()


_CHECK_FAILURES = {
    "model_not_found": ("{name} does not know that model. Nothing was translated.",
                        "Check translator_models.{name}, or pass --model with a model id the provider lists."),
    "credential_rejected": ("The {name} credential was rejected. Nothing was translated.",
                            "Check {env}. Ayvu never saves it."),
    "model_shut_down": ("The {name} model has passed its shutdown date. Nothing was translated.",
                        "Set translator_models.{name} to a model the provider still serves, or pass --model."),
}


def run_settings(adapter: RemoteModelAdapter, translator_settings, check) -> LlmSettings:
    """The adapter's settings for this run, bounded by what its model check says. ``check`` runs ``verify``."""
    build = getattr(adapter, "llm_settings", None)
    settings = LlmSettings() if build is None else build((translator_settings or {}).get(adapter.ADAPTER_ID))
    verify = getattr(adapter, "verify", None)
    if verify is None:
        return settings
    try:
        limits = check(verify)
    except ProviderSetupError as error:
        code = str(error)
        summary, step = _CHECK_FAILURES.get(code, ("The {name} model could not be checked. Nothing was translated.",
                                                   "Check the network and --network-policy, then try again."))
        fields = {"name": adapter.ADAPTER_ID, "env": adapter.CREDENTIAL_ENV}
        raise PreflightError(summary.format(**fields), step.format(**fields), detail=code) from None
    return bounded_settings(settings, limits)


def bounded_settings(settings: LlmSettings, limits) -> LlmSettings:
    """A model's stated limits only ever lower the settings; an unstated limit changes nothing."""
    decoding, batch = settings.decoding, settings.batch
    if limits.max_output_tokens is not None:
        decoding = replace(decoding, max_output_tokens=min(decoding.max_output_tokens, limits.max_output_tokens))
    if limits.max_input_tokens is not None:
        batch = replace(batch, token_budget=min(batch.token_budget, limits.max_input_tokens))
    return replace(settings, decoding=decoding, batch=batch)


def remote_preflight(*, book_checks, translator_name, epub_path, cache_path, glossary_path, url, timeout,
                     language_pair, network_policy, cache_check, retries=0, requests_per_second=None,
                     retry_backoff=0.5, retry_backoff_max=8.0, dry_run=False, cache_only=False, model=None,
                     workers=1, translator_settings=None, environ: Mapping[str, str] | None = None,
                     clock: Callable[[], datetime] = lambda: datetime.now(UTC), **_ignored) -> RemotePreflight:
    """Every refusal happens before the book is read and before any request is sent."""
    adapter = remote_adapter(translator_name)
    if adapter is None:
        raise PreflightError("Unknown remote provider.", "Use --translator libretranslate.")
    name = _checked_request(adapter, model=model, workers=workers, dry_run=dry_run, cache_only=cache_only,
                            language_pair=language_pair, timeout=timeout)
    try:
        limiter, delays = transport_controls(timeout, retries, requests_per_second, retry_backoff, retry_backoff_max)
    except TranslatorError as error:
        raise PreflightError("Invalid remote provider settings.", "Check --retries and --requests-per-second.",
                             detail=str(error)) from None
    decision = _decision(adapter, network_policy, url)
    try:
        credential = credential_from_environment(adapter.CREDENTIAL_ENV, os.environ if environ is None else environ)
    except ProviderSetupError as error:
        raise PreflightError(f"The {adapter.ADAPTER_ID} credential is not set or is invalid.",
                             f"Set {adapter.CREDENTIAL_ENV} in this shell's environment. Ayvu never saves it.",
                             detail=str(error)) from None
    gate = current_gate()
    if gate is None:
        raise PreflightError("A remote provider translates only inside a project.",
                             "Run a project translation (not a preview, dry run or legacy resume).",
                             detail="remote_without_project")
    gate.require(egress_notice(adapter.ADAPTER_ID))
    glossary = book_checks(epub_path=epub_path, cache_path=cache_path, glossary_path=glossary_path,
                           language_pair=language_pair, cache_check=cache_check)

    def new_client():
        return RemoteHttpClient(decision, timeout=timeout, rate_limiter=limiter, retry_delays=delays)

    checked = []

    def check(verify):
        checked.append(verify(new_client(), credential, name))
        return checked[0]

    settings = run_settings(adapter, translator_settings, check)
    canonical = getattr(checked[0], "canonical_id", None) if checked else None

    def model_factory():
        # The label of the run stays the name the owner configured; a canonical id is only also accepted back.
        extra = {"canonical_id": canonical} if canonical not in (None, name) else {}
        return adapter.model(new_client(), credential, name, **extra)

    def snapshot(now: datetime):
        return adapter.snapshot(name, now, timeout_seconds=timeout)

    binding = LlmBinding(model_factory, adapter.producer(name), snapshot, clock=clock, settings=settings)
    return RemotePreflight(glossary, binding, TranslationRoute(language_pair.source, language_pair.target), decision,
                           adapter.RETENTION_CLAIM)
