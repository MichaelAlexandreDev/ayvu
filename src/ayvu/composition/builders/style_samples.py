"""Composition of the style samples (#419): `ayvu perfil BOOK --samples` and the guided style screen.

In the order that keeps book text on the machine until every check passed:

1. Only an LLM translator has styles: LibreTranslate follows the glossary alone.
2. Two passages are chosen here, from the same extraction `ayvu extract` uses (``select_passages``), and the
   book's approved work profile is read: the samples are translated with it.
3. A dry run renders and prices every request (six translations and their review, and the worst case of a redo
   for each), with zero requests, no consent and no network.
4. Otherwise ``--max-cost`` without a known price is refused, then the model is prepared through the preflight a
   translation with it runs: the network policy, the credential, the project's remote consent (asked once) and
   the model check. A refusal sends nothing.
5. The translations and the reviews run under their own meter, cap and usage operation (``style_samples``). The
   reviewer is the book's translator model, as ``ai-review`` builds one. Nothing is cached, written or saved: the
   versions are returned to be shown, and dropped. Ctrl+C stops before the next request.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from uuid import uuid4

from ...providers import UsageEstimate, cost_micro_usd
from ...providers.llm import (
    STYLES, LlmReviewer, LlmReviewSettings, SampleVersion, StylePassages, StyleSampler, estimate_samples,
    select_passages,
)
from ...translation import BookRefused, PreflightError, UsageSummary, count_words
from .book_model import model_binding, operation_meter
from .content import visible_documents
from .rich_provider import names_model
from .translation_style import TranslationStyles
from .usage import llm_settings, run_price
from .work_profile import BookKey, approved_profile, book_key

SAMPLES_OPERATION = "style_samples"


@dataclass(frozen=True, repr=False)
class SamplesRequest:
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
    max_cost: int | None = None  # micro-dollars: the samples' own cap
    prices: dict | None = None
    translator_settings: dict | None = None
    dry_run: bool = False
    cancelled: Callable[[], bool] = lambda: False

    def __repr__(self) -> str:
        return "SamplesRequest()"


@dataclass(repr=False)
class SamplesRun:
    """``versions`` holds every passage in every style, shown or not; ``interrupted`` is a Ctrl+C."""

    provider: str
    model: str | None
    key: BookKey
    passages: StylePassages
    with_profile: bool
    estimate: UsageEstimate | None = None
    worst: UsageEstimate | None = None  # the estimate if every version were redone
    versions: tuple[SampleVersion, ...] = ()
    usage: UsageSummary | None = None
    interrupted: bool = False

    def __repr__(self) -> str:
        return f"SamplesRun(provider={self.provider!r}, versions={len(self.versions)})"


def _checked(request: SamplesRequest) -> tuple[str, str]:
    name = request.translator.strip().lower()
    if not names_model(name):
        raise PreflightError("LibreTranslate segue apenas o glossário: os estilos de tradução valem só para tradutores "
                             "LLM.", "Use --translator ollama, anthropic ou openai para ver as amostras.",
                             detail="style_not_llm")
    if not request.model:
        raise PreflightError(f"{name} precisa de um modelo, em translator_models.{name}.",
                             f"Defina translator_models.{name} em config.json ou passe --model.",
                             detail="model_missing")
    return name, request.model


def style_passages(epub_path: Path) -> StylePassages:
    """The book's two sample passages, read as ``ayvu extract`` reads it. Nothing is sent."""
    extracted = visible_documents(Path(epub_path))
    if extracted.failure is not None:
        raise BookRefused(extracted.failure.code)
    passages = select_passages(tuple(document.fragments for document in extracted.documents))
    if not passages.passages:
        raise BookRefused("no_visible_text")
    return passages


def _priced(name: str, model: str, request: SamplesRequest, calls: int, characters: int, words: int,
            tokens: tuple[int, int, int]) -> UsageEstimate:
    resolved = run_price(name, model, request.prices)
    price = None if resolved is None else resolved.price
    input_tokens, output_tokens, worst_output = tokens
    return UsageEstimate(calls, characters, words, input_tokens, output_tokens, worst_output,
                         cost_micro_usd(price, input_tokens, output_tokens),
                         cost_micro_usd(price, input_tokens, worst_output),
                         None if resolved is None else resolved.version,
                         None if resolved is None else resolved.source.value)


def _estimates(name: str, model: str, request: SamplesRequest, settings, texts: tuple[str, ...]):
    found = estimate_samples(settings, texts, request.source, request.target)
    words = sum(count_words(text) for text in texts) * len(STYLES)
    base = _priced(name, model, request, found.calls, found.characters, words,
                   (found.input_tokens, found.output_tokens, found.worst_output_tokens))
    worst = _priced(name, model, request, found.calls + found.redo_calls, found.characters * 2, words * 2,
                    (found.input_tokens + found.redo_input_tokens, found.output_tokens + found.redo_output_tokens,
                     found.worst_output_tokens + found.redo_worst_output_tokens))
    return base, worst


def run_samples(request: SamplesRequest) -> SamplesRun:
    name, model = _checked(request)
    key = book_key(request.epub_path, request.target)
    profile = approved_profile(request.processing_dir, key.book_sha256, key.target)
    passages = style_passages(request.epub_path)
    texts = tuple(passage.text for passage in passages.passages)
    run = SamplesRun(name, model, key, passages, profile is not None)
    if request.dry_run:
        settings = llm_settings(name, request.translator_settings).with_work_profile(profile)
        run.estimate, run.worst = _estimates(name, model, request, settings, texts)
        return run
    meter = operation_meter(name, model, request, SAMPLES_OPERATION)
    binding = model_binding(name, model, request)
    reviewer = LlmReviewer(binding.model(), binding.producer, meter=meter,
                           settings=LlmReviewSettings.from_translation(binding.settings))
    sampler = StyleSampler(binding.model(), reviewer, binding.settings.with_work_profile(profile), meter=meter)
    try:
        outcome = sampler.run(texts, request.source, request.target, cancelled=request.cancelled)
        run.versions, run.interrupted = outcome.versions, outcome.cancelled
    except KeyboardInterrupt:
        run.interrupted = True  # the request in flight was the last; nothing else is sent
    finally:
        sampler.close()
        for call in sampler.calls:
            meter.record(job_id=SAMPLES_OPERATION, document_id=SAMPLES_OPERATION, unit_id=call.unit,
                         request_id=uuid4().hex, text=call.text, usage=call.usage, delivery=call.delivery)
    run.usage = meter.summary()
    return run


class StyleCommands(TranslationStyles):
    """What `ayvu perfil` and the guided screen use: the book's key, its style choice and its samples."""

    def __init__(self, processing_dir: Path) -> None:
        super().__init__(processing_dir)
        self._processing_dir = processing_dir

    def __repr__(self) -> str:
        return "StyleCommands()"

    @staticmethod
    def key(epub_path: Path, target: str) -> BookKey:
        return book_key(epub_path, target)

    @staticmethod
    def glossary_only(translator: str) -> bool:
        return not names_model(translator.strip().lower())

    def samples(self, **request) -> SamplesRun:
        return run_samples(SamplesRequest(processing_dir=self._processing_dir, **request))
