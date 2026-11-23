"""One model over the corpus, one segment at a time, through Ayvu's own linguistic stages.

Each segment runs the stages a book's unit runs (``ayvu.translation.LegacyTextPipelineFacade``): special
terms are protected, the provider is called through ``ayvu.providers.execute``, protected content is
checked and, when a provider broke it, recovered around it; the glossary is applied last. No cache is
read or written, so every segment is really sent. A call refused by the run's cost cap stops the model
cleanly: the remaining segments are marked as not run. A segment an earlier run already translated under the
same identity is taken from that run (``reuse.py``) and not sent again. ``--segment-timeout`` gives each
segment a deadline: no further call of the segment (a recovery call) starts after it.

The strict result check is Ayvu's ``protected_content_is_intact``: a segment passes when its first answer
kept every placeholder and protected part. An LLM answer that broke them is already refused by the LLM
core (``placeholder_mismatch``); a LibreTranslate answer is recovered by the stages but still fails here.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable
from uuid import uuid4

from ayvu.content import protected_content_is_intact
from ayvu.kernel import LanguagePair
from ayvu.knowledge.glossary import apply_glossary_with_usage
from ayvu.providers import DeliveryState, ProviderStatus, TranslationProviderRequest, cost_micro_usd, execute
from ayvu.translation import LegacyTextPipelineFacade

from .corpus import CHUNK_LIMIT, Corpus, Segment, restored_html, visible_text
from .metrics import COST_CAP, FAILED, NOT_RUN, TRANSLATED, SegmentResult, glossary_adherence, sum_known
from .chrf import sentence_chrf
from .sources import PreparedModel

COST_BUDGET_REACHED = "cost_budget_reached"  # ayvu.providers.llm's BUDGET_REACHED code
PROTECTED_CONTENT_LOST = "protected_content_lost"
SEGMENT_TIMEOUT = "segment_timeout"


class ProviderFailure(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class _Call:
    sent: str
    text: str | None
    input_tokens: int | None
    output_tokens: int | None
    cached_input_tokens: int | None


class MeasuredProvider:
    """The stages' text provider: one rich request per call, every result kept for the metrics."""

    def __init__(self, provider: object, deadline: float | None = None,
                 clock: Callable[[], float] = time.perf_counter) -> None:
        self._provider = provider
        self._deadline, self._clock = deadline, clock
        self.calls: list[_Call] = []

    def translate(self, text: str, source: str, target: str) -> str:
        if self._deadline is not None and self._clock() >= self._deadline:
            raise ProviderFailure(SEGMENT_TIMEOUT)  # never started: the segment's time is up
        result = execute(self._provider, TranslationProviderRequest(str(uuid4()), text, source, target))
        usage = result.usage
        if result.status is ProviderStatus.SUCCEEDED or result.delivery is not DeliveryState.NOT_SENT:
            self.calls.append(_Call(text, result.text, usage.input_tokens, usage.output_tokens,
                                    usage.cached_input_tokens))
        if result.status is not ProviderStatus.SUCCEEDED:
            raise ProviderFailure(result.failure.code if result.failure is not None else "provider_failed")
        return result.text


class _NoCache:
    """Nothing is reused, so every segment reaches the provider; nothing is written."""

    def get(self, text, language_pair):
        return None

    def set(self, text, language_pair, translated):
        pass


@dataclass
class ModelRun:
    prepared: PreparedModel
    results: list[SegmentResult] = field(default_factory=list)
    wall_seconds: float = 0.0
    stopped_at_cap: bool = False


def _usage(prepared: PreparedModel, calls: list[_Call]) -> tuple[int | None, int | None, int | None]:
    inputs = sum_known([call.input_tokens for call in calls])
    outputs = sum_known([call.output_tokens for call in calls])
    cached = sum_known([call.cached_input_tokens or 0 for call in calls])
    price = None if prepared.price is None else prepared.price.price
    return inputs, outputs, cost_micro_usd(price, inputs, outputs, cached)


def _strict(calls: list[_Call]) -> bool:
    """The first answer is the provider's own: it passes when Ayvu's check accepts it unchanged."""
    first = calls[0] if calls else None
    return first is not None and first.text is not None and protected_content_is_intact(first.sent, first.text)


def _scored(result: SegmentResult, segment: Segment, final_template: str, raw_template: str) -> None:
    result.output_html = restored_html(segment, final_template)
    result.output_text = visible_text(result.output_html)
    result.raw_text = visible_text(restored_html(segment, raw_template))
    if segment.reference is not None:
        result.chrf = sentence_chrf(result.output_text, segment.reference)
    if segment.has_glossary_checks:
        result.glossary_provider = glossary_adherence(result.raw_text, segment.required, segment.forbidden)
        result.glossary_final = glossary_adherence(result.output_text, segment.required, segment.forbidden)


def translate_segment(prepared: PreparedModel, segment: Segment, corpus: Corpus,
                      clock: Callable[[], float] = time.perf_counter, timeout: float | None = None) -> SegmentResult:
    started = clock()
    measured = MeasuredProvider(prepared.provider, None if timeout is None else started + timeout, clock)
    stages = LegacyTextPipelineFacade(measured, _NoCache(),
                                      lambda text: apply_glossary_with_usage(text, corpus.glossary))
    result = SegmentResult(segment.id, segment.kind, TRANSLATED, reference=segment.reference,
                           request_sha256=segment.request_sha256)
    try:
        outcome = stages.run(segment.template, LanguagePair(corpus.source, corpus.target), chunk_limit=CHUNK_LIMIT)
    except ProviderFailure as failure:
        result.status = COST_CAP if failure.code == COST_BUDGET_REACHED else FAILED
        result.failure = failure.code
        outcome = None
    except ValueError:  # the stages' ProtectedContentError: even recovery could not keep protected content
        result.status, result.failure, outcome = FAILED, PROTECTED_CONTENT_LOST, None
    elapsed = clock() - started
    result.calls = len(measured.calls)
    result.input_tokens, result.output_tokens, result.cost_micro_usd = _usage(prepared, measured.calls)
    result.strict_pass = _strict(measured.calls) if result.status != COST_CAP else None
    result.recovered = result.calls > 1
    if outcome is not None:
        result.latency_ms = elapsed * 1000
        _scored(result, segment, outcome.text, outcome.raw_text or outcome.text)
    return result


def run_model(prepared: PreparedModel, corpus: Corpus, *, clock: Callable[[], float] = time.perf_counter,
              on_segment: Callable[[SegmentResult], None] = lambda result: None,
              reuse: Callable[[Segment], SegmentResult | None] = lambda segment: None,
              timeout: float | None = None) -> ModelRun:
    """``reuse`` gives an earlier run's result for a segment, or None when the segment must be sent."""
    run = ModelRun(prepared)
    started = clock()
    for segment in corpus.segments:
        if run.stopped_at_cap:
            run.results.append(SegmentResult(segment.id, segment.kind, NOT_RUN, reference=segment.reference,
                                             request_sha256=segment.request_sha256))
            continue
        result = reuse(segment) or translate_segment(prepared, segment, corpus, clock, timeout)
        run.results.append(result)
        run.stopped_at_cap = result.status == COST_CAP
        on_segment(result)
    run.wall_seconds = clock() - started
    return run
