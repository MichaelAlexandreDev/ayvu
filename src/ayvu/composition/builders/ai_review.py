"""Composition of the AI review (#384): `ayvu ai-review BOOK PACKAGE --reviewer <provider>:<model>`.

In the order that keeps book text on the machine until every check passed:

1. The reviewer is an LLM translator (Ollama or a remote provider); LibreTranslate translates but does not review.
2. The package is read (v2 or v3) and bound to the book, its project and its machine artifact; the output is
   checked before anything is paid for.
3. A dry run estimates the review's tokens and cost here, with zero requests, no consent and no network.
4. Otherwise the reviewer is prepared through the same preflight as a translation with it: the network policy,
   the credential, the project's AI-05 consent (asked once) and the model check, so a refusal sends nothing.
5. The review runs as its own job, under its own meter and ``--max-cost`` cap, recorded with ``operation =
   review``, through its own cache entries. Only then is the version 3 package written.

The input package, the machine translation, its cache entries and every EPUB are only read.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ...knowledge.cache import CacheAuthorizationPolicy
from ...knowledge.cache.repository import SQLiteExactCache
from ...knowledge.cache.schema import SchemaState, classify_cache
from ...kernel import LanguagePair
from ...preferences import MODEL_TRANSLATORS
from ...projects.schema import open_provider_usage
from ...providers import UsageEstimate, capability_fingerprint, cost_micro_usd
from ...providers.llm import LlmReviewEstimator, LlmReviewer, LlmReviewSettings, ReviewItem
from ...review import (
    AiReviewCounts, AiReviewError, AiReviewStopped, ReviewExchangeError, ReviewImportError, decode_review_package,
    read_review_csv_bytes, review_package, review_units,
)
from ...review.ai_review_cache import AiReviewCache, CachedReviewer, review_operation
from ...review.exchange_files import write_review_package
from ...review.local_ai_review import LocalAiReviewJob, bind_package
from ...review.local_files import read_review_input
from ...translation import PreflightError, RunMeter, UsageSummary, count_words
from .llm import glossary_hints
from .ollama import OLLAMA, ollama_preflight
from .remote import remote_adapter, remote_preflight
from .remote_consent import ConsentGate, consent_scope
from .review import epub_review_formats
from .translate_project import v2_cache_path
from .usage import llm_settings, run_price


@dataclass(frozen=True, repr=False)
class AiReviewRequest:
    epub_path: Path
    package_path: Path
    output_path: Path
    reviewer: str
    processing_dir: Path
    cache_path: Path
    glossary_path: Path | None = None
    overwrite: bool = False
    dry_run: bool = False
    url: str | None = None
    timeout: float = 30.0
    network_policy: object | None = None
    remote_consent: Callable[[object], bool] | None = None
    max_cost: int | None = None  # micro-dollars: the reviewer's own cap, separate from any translation's
    prices: dict | None = None
    translator_settings: dict | None = None

    def __repr__(self) -> str:
        return "AiReviewRequest()"


@dataclass(repr=False)
class AiReviewRun:
    provider: str
    model: str
    counts: AiReviewCounts | None = None
    usage: UsageSummary | None = None
    estimate: UsageEstimate | None = None
    output: Path | None = None
    stopped: str | None = None  # why nothing was written, after a review started

    def __repr__(self) -> str:
        return f"AiReviewRun(provider={self.provider!r}, stopped={self.stopped!r})"


def default_output(package_path: Path) -> Path:
    return package_path.with_name(f"{package_path.stem}-ai-review.csv")


def parse_reviewer(spec: str) -> tuple[str, str]:
    name, separator, model = str(spec).partition(":")
    name, model = name.strip().lower(), model.strip()
    if not separator or not name or not model:
        raise PreflightError("Name the reviewer as <provider>:<model>.",
                             "For example --reviewer ollama:qwen2.5:7b or --reviewer anthropic:<model id>.",
                             detail="invalid_reviewer")
    if name == "libretranslate":
        raise PreflightError("LibreTranslate translates, but it cannot review a translation.",
                             "Choose an LLM reviewer: ollama, anthropic or openai.", detail="reviewer_not_llm")
    if name != OLLAMA and remote_adapter(name) is None:
        raise PreflightError("Unknown reviewer.", "Choose ollama, anthropic or openai.", detail="unknown_reviewer")
    if not MODEL_TRANSLATORS.get(name, lambda _model: False)(model):
        raise PreflightError("Invalid reviewer model.", f"Use the model id {name} lists.", detail="invalid_model")
    return name, model


def _package(path: Path):
    raw = read_review_input(path)
    try:
        return raw, decode_review_package(raw)
    except ReviewExchangeError as error:
        try:
            read_review_csv_bytes(raw)
        except ReviewImportError:
            raise AiReviewError(error.code) from None
        raise AiReviewError("legacy_reexport_required") from None


def _check_output(request: AiReviewRequest) -> None:
    output = request.output_path.expanduser().resolve(strict=False)
    if output in (request.package_path.expanduser().resolve(strict=False), request.epub_path.expanduser().resolve(strict=False)):
        raise AiReviewError("output_is_input")
    if output.exists() and not request.overwrite:
        raise AiReviewError("review_file_exists")


def _items(documents) -> tuple[tuple[ReviewItem, ...], ...]:
    return tuple(tuple(ReviewItem(unit.unit_id, unit.source, unit.translation, unit.glossary, unit.context)
                       for unit in units) for units in documents)


def _estimate(name: str, model: str, request: AiReviewRequest, documents, project) -> UsageEstimate:
    """What the review would send, rendered and priced here. No request, no consent, no network decision."""
    estimator = LlmReviewEstimator(LlmReviewSettings.from_translation(llm_settings(name, request.translator_settings)),
                                   project.source, project.target)
    for items in _items(documents):
        estimator.add(items)
    resolved = run_price(name, model, request.prices)
    price = None if resolved is None else resolved.price
    words = sum(count_words(unit.source) for units in documents for unit in units)
    return UsageEstimate(
        estimator.calls, estimator.characters, words, estimator.input_tokens, estimator.output_tokens,
        estimator.worst_output_tokens, cost_micro_usd(price, estimator.input_tokens, estimator.output_tokens),
        cost_micro_usd(price, estimator.input_tokens, estimator.worst_output_tokens),
        None if resolved is None else resolved.version, None if resolved is None else resolved.source.value)


def _meter(name: str, model: str, request: AiReviewRequest) -> RunMeter:
    price = run_price(name, model, request.prices)
    if request.max_cost is not None and price is None:
        raise PreflightError(f"No price is known for {name} model {model}, so --max-cost cannot be enforced. "
                             "Nothing was sent.",
                             f"Add prices.{name}.<model> to config.json (US dollars per million tokens), "
                             "or run without --max-cost.", detail="price_unknown")
    return RunMeter(name, model, price, max_cost_micro_usd=request.max_cost, operation="review")


def _prepare(name: str, model: str, request: AiReviewRequest, project, book_checks):
    """The reviewer's binding and the glossary, through the preflight a translation with it runs."""
    common = dict(book_checks=book_checks, epub_path=request.epub_path, cache_path=request.cache_path,
                  glossary_path=request.glossary_path, url=request.url, timeout=request.timeout, retries=0,
                  language_pair=LanguagePair(project.source, project.target), network_policy=request.network_policy,
                  cache_check=lambda _path: None, model=model, workers=1)
    if name == OLLAMA:
        prepared = ollama_preflight(**common)
    else:
        with consent_scope(ConsentGate(request.processing_dir, project.project_id, request.remote_consent)):
            prepared = remote_preflight(translator_name=name, translator_settings=request.translator_settings, **common)
    return prepared.binding, prepared.glossary


def _cache(path: Path) -> SQLiteExactCache | None:
    target = v2_cache_path(path)
    try:
        if classify_cache(target) not in (SchemaState.ABSENT, SchemaState.EMPTY, SchemaState.V2):
            return None
        return SQLiteExactCache(target)
    except Exception:
        return None  # without a cache the review still runs; it is only paid for again next time


def run_ai_review(request: AiReviewRequest, *, book_checks: Callable[..., object]) -> AiReviewRun:
    """``book_checks`` is the provider-independent part of a translation's preflight, given by the CLI root."""
    name, model = parse_reviewer(request.reviewer)
    raw, package = _package(request.package_path)
    if not request.dry_run:
        _check_output(request)  # before anything is paid for; a dry run writes nothing
    bound = bind_package(request.processing_dir, epub_review_formats(), request.epub_path, package)
    project = bound.project
    if request.dry_run:
        glossary = book_checks(epub_path=request.epub_path, cache_path=request.cache_path,
                                        glossary_path=request.glossary_path,
                                        language_pair=LanguagePair(project.source, project.target),
                                        cache_check=lambda _path: None)
        documents = review_units(package, bound.order, glossary_hints(glossary))
        return AiReviewRun(name, model, estimate=_estimate(name, model, request, documents, project))
    meter = _meter(name, model, request)
    binding, glossary = _prepare(name, model, request, project, book_checks)
    documents = review_units(package, bound.order, glossary_hints(glossary))
    settings = LlmReviewSettings.from_translation(binding.settings)
    semantics = settings.semantics()
    operation = review_operation(project.source, project.target, binding.producer,
                                 capability_fingerprint(binding.capabilities()), semantics)
    cache = AiReviewCache(_cache(request.cache_path), CacheAuthorizationPolicy(project.project_id).resolve(), operation,
                          binding.producer)
    job = LocalAiReviewJob(request.processing_dir, project.project_id, bound.machine_artifact_id)
    job.start("sha256:" + hashlib.sha256(b"\0".join((raw, operation.fingerprint.encode("ascii")))).hexdigest())
    meter.bind(job.job_id, (), open_provider_usage(job.database, job.backups, project.project_id))
    reviewer = LlmReviewer(binding.model(), binding.producer, settings=settings, meter=meter)
    try:
        written, counts = review_package(package, documents, CachedReviewer(
            reviewer, cache, meter, job.job_id, project.source, project.target),
            job.recorder(binding.producer, semantics.prompt_snapshot))
        if documents and counts.reviewed == 0:
            raise AiReviewStopped(counts.failures.most_common(1)[0][0])
        write_review_package(request.output_path, written, overwrite=request.overwrite)
    except AiReviewStopped as stop:
        job.finish(stop.code, succeeded=False)
        return AiReviewRun(name, model, usage=meter.summary(), stopped=stop.code)
    except ReviewExchangeError as error:
        job.finish(error.code, succeeded=False)
        raise AiReviewError(error.code) from None
    except BaseException:
        job.finish("review_interrupted", succeeded=False)
        raise
    finally:
        reviewer.close()
    job.finish("ai_review_written", (("reviewed", counts.reviewed), ("suggestions", counts.suggestions),
                                     ("dropped", counts.dropped), ("failed", counts.failed)), succeeded=True)
    return AiReviewRun(name, model, counts, meter.summary(), output=request.output_path)
