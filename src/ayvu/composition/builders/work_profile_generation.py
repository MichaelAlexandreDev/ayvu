"""Composition of `ayvu perfil BOOK --generate` (#418): the configured translator model writes a draft profile.

In the order that keeps book text on the machine until every check passed:

1. Only an LLM translator writes a profile: LibreTranslate follows the glossary alone.
2. The sample is read here, from the same extraction `ayvu extract` uses, with the package's title and authors.
3. A dry run renders the one request and prices it, with zero requests, no consent and no network.
4. Otherwise ``--max-cost`` without a known price is refused, then the model is prepared through the preflight
   a translation with it runs: the network policy, the credential, the project's remote consent (asked once)
   and the model check. A refusal sends nothing.
5. One call, under its own meter, cap and usage operation (``work_profile``). A refusal, a cut-short or a
   malformed answer leaves no draft. Only a valid profile is saved, as a draft that is not sent until approved.

The usage of the call is reported, not recorded in the project database, whose usage table knows only
translations and reviews.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from uuid import uuid4

from ...kernel import LanguagePair
from ...projects.work_profile_store import BookProfiles
from ...providers import DeliveryState, ProviderUsage, UsageEstimate, cost_micro_usd
from ...providers.llm import WorkProfiler, estimate_profile
from ...translation import PreflightError, RunMeter, UsageSummary, count_words
from .ollama import OLLAMA, ollama_preflight
from .project_resolution import resolve_translation_project
from .remote import is_remote, remote_preflight
from .remote_consent import ConsentGate, consent_scope
from .rich_provider import names_model
from .usage import llm_settings, run_price
from .work_profile import BookKey, WorkProfiles, book_key, profile_source

PROFILE_OPERATION = "work_profile"
# The project a remote profile's consent is recorded in: the one a default translation of the book with this
# translator and language uses, so that translation does not ask again.
DEFAULT_CHUNK_LIMIT = 3000


@dataclass(frozen=True, repr=False)
class ProfileRequest:
    epub_path: Path
    processing_dir: Path
    translator: str
    model: str | None
    source: str
    target: str
    url: str | None = None
    timeout: float = 30.0
    network_policy: object | None = None
    remote_consent: Callable[[object], bool] | None = None
    max_cost: int | None = None  # micro-dollars: the profile's own cap
    prices: dict | None = None
    translator_settings: dict | None = None
    dry_run: bool = False

    def __repr__(self) -> str:
        return "ProfileRequest()"


@dataclass(repr=False)
class ProfileRun:
    provider: str
    model: str | None
    key: BookKey
    estimate: UsageEstimate | None = None
    usage: UsageSummary | None = None
    profiles: BookProfiles | None = None
    failure: str | None = None  # a bounded code: nothing was saved

    def __repr__(self) -> str:
        return f"ProfileRun(provider={self.provider!r}, failure={self.failure!r})"


def glossary_only(translator: str) -> bool:
    """LibreTranslate, and any other translator that is not a model, has no work profile."""
    return not names_model(translator.strip().lower())


def _checked(request: ProfileRequest) -> tuple[str, str]:
    name = request.translator.strip().lower()
    if glossary_only(name):
        raise PreflightError("LibreTranslate segue apenas o glossário: o perfil da obra vale só para tradutores LLM.",
                             "Use --translator ollama, anthropic ou openai para gerar um perfil.",
                             detail="profile_not_llm")
    if not request.model:
        raise PreflightError(f"{name} precisa de um modelo, em translator_models.{name}.",
                             f"Defina translator_models.{name} em config.json ou passe --model.",
                             detail="model_missing")
    return name, request.model


def _estimate(name: str, model: str, request: ProfileRequest, source) -> UsageEstimate:
    call = estimate_profile(llm_settings(name, request.translator_settings), source)
    resolved = run_price(name, model, request.prices)
    price = None if resolved is None else resolved.price
    return UsageEstimate(
        1, source.characters, sum(count_words(item) for item in source.sample), call.input_tokens,
        call.output_tokens, call.worst_output_tokens, cost_micro_usd(price, call.input_tokens, call.output_tokens),
        cost_micro_usd(price, call.input_tokens, call.worst_output_tokens),
        None if resolved is None else resolved.version, None if resolved is None else resolved.source.value)


def _meter(name: str, model: str, request: ProfileRequest) -> RunMeter:
    price = run_price(name, model, request.prices)
    if request.max_cost is not None and price is None:
        raise PreflightError(f"No price is known for {name} model {model}, so --max-cost cannot be enforced. "
                             "Nothing was sent.",
                             f"Add prices.{name}.<model> to config.json (US dollars per million tokens), "
                             "or run without --max-cost.", detail="price_unknown")
    return RunMeter(name, model, price, max_cost_micro_usd=request.max_cost, operation=PROFILE_OPERATION)


def _consent_project(request: ProfileRequest, name: str) -> str:
    return resolve_translation_project(
        request.processing_dir, request.epub_path, source=request.source, target=request.target, glossary_path=None,
        profile_name=None, translator=name, url=request.url, chunk_limit=DEFAULT_CHUNK_LIMIT, translate_metadata=False,
        translate_alt_text=False, chapters=None, translation_memory=None).project.project_id


def _book_checks(**_checked) -> None:
    """The book part of a translation's preflight, for a profile: its book was already read whole for the sample,
    and a profile uses no glossary (so none is returned) and no cache."""
    return None


def _binding(name: str, model: str, request: ProfileRequest):
    """The model's binding, through the preflight a translation with it runs. No glossary is used."""
    common = dict(book_checks=_book_checks, epub_path=request.epub_path, cache_path=None,
                  glossary_path=None, url=request.url, timeout=request.timeout, retries=0,
                  language_pair=LanguagePair(request.source, request.target), network_policy=request.network_policy,
                  cache_check=lambda _path: None, model=model, workers=1)
    if name == OLLAMA:
        return ollama_preflight(**common).binding
    if not is_remote(name):
        raise PreflightError("Tradutor desconhecido.", "Use ollama, anthropic ou openai.", detail="unknown_translator")
    try:
        project_id = _consent_project(request, name)
    except ValueError as error:
        raise PreflightError("Não foi possível abrir o projeto local deste livro. Nada foi enviado.",
                             "Verifique as permissões da pasta de processamento e tente novamente.",
                             detail=str(error)) from None
    with consent_scope(ConsentGate(request.processing_dir, project_id, request.remote_consent)):
        return remote_preflight(translator_name=name, translator_settings=request.translator_settings,
                                **common).binding


def generate_profile(request: ProfileRequest) -> ProfileRun:
    name, model = _checked(request)
    key = book_key(request.epub_path, request.target)
    settings = llm_settings(name, request.translator_settings)
    source = profile_source(request.epub_path, request.source, request.target, settings)
    if request.dry_run:
        return ProfileRun(name, model, key, estimate=_estimate(name, model, request, source))
    meter = _meter(name, model, request)
    binding = _binding(name, model, request)
    profiler = WorkProfiler(binding.model(), binding.settings, meter=meter)
    try:
        outcome = profiler.generate(source)
    finally:
        profiler.close()
    if outcome.delivery is not DeliveryState.NOT_SENT:
        meter.record(job_id=PROFILE_OPERATION, document_id=PROFILE_OPERATION, unit_id="sample",
                     request_id=uuid4().hex, text="".join(source.sample), usage=outcome.usage or ProviderUsage(),
                     delivery=outcome.delivery)
    if outcome.profile is None:
        return ProfileRun(name, model, key, usage=meter.summary(), failure=outcome.failure.code)
    profiles = WorkProfiles(request.processing_dir).save_draft(key, outcome.profile, f"{name}:{model}")
    return ProfileRun(name, model, key, usage=meter.summary(), profiles=profiles)


class WorkProfileCommands(WorkProfiles):
    """What `ayvu perfil` and the guided offer use: the book's key, its profiles and their generation."""

    def __init__(self, processing_dir: Path) -> None:
        super().__init__(processing_dir)
        self._processing_dir = processing_dir

    def __repr__(self) -> str:
        return "WorkProfileCommands()"

    @staticmethod
    def key(epub_path: Path, target: str) -> BookKey:
        return book_key(epub_path, target)

    @staticmethod
    def glossary_only(translator: str) -> bool:
        return glossary_only(translator)

    def generate(self, **request) -> ProfileRun:
        return generate_profile(ProfileRequest(processing_dir=self._processing_dir, **request))
