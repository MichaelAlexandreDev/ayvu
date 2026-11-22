"""The LLM review over a model port (#384): batches of one document's units, one structured review per unit.

It reuses the translation core's limits and mechanics: the batch policy and decoding settings of the run,
``call_model`` (the cost cap, the wait on a 429, cancellation), the split of a truncated or invalid batch
into single units, and the refusal and failure mapping. A failed unit gets a bounded failure and no answer;
it never changes or fails anything else. Results map back to item ids through prompt ids, never positions.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Callable

from ...kernel import JobFailure
from ...provenance import ProducerIdentity
from ..ports import DeliveryState, ProviderUsage
from .batching import estimate_tokens, plan_batches
from .calls import Outcome, call_model, plus, shares
from .estimate import OUTPUT_TOKEN_FACTOR, CostMeter, input_estimate
from .failures import OUTPUT_INVALID, OUTPUT_TRUNCATED, REFUSAL
from .model import LLM_CORE_VERSION, BatchPolicy, DecodingSettings, FinishReason, LlmCoreError, ModelPort
from .output import StructuredOutputError
from .review_output import ReviewAnswer, parse_reviews
from .review_prompt import (
    DEFAULT_REVIEW_PROMPT, REVIEW_PROMPT_STRATEGY, REVIEW_SCHEMA_REVISION, ReviewItem, ReviewPromptTemplate,
    render_review_prompt, render_review_user,
)
from .settings import LlmSemantics, LlmSettings

REVIEW_PROMPT_NAMESPACE = "llm_review_prompt"
MAX_REVIEW_ITEMS = 256


@dataclass(frozen=True, repr=False)
class LlmReviewSettings:
    """The review's own prompt with the run's batch policy, decoding settings and 429 bounds."""

    prompt: ReviewPromptTemplate = DEFAULT_REVIEW_PROMPT
    batch: BatchPolicy = BatchPolicy()
    decoding: DecodingSettings = DecodingSettings()
    rate_limit_retries: int = 1
    max_retry_wait_ms: int = 60_000

    def __post_init__(self) -> None:
        LlmSettings(batch=self.batch, decoding=self.decoding, rate_limit_retries=self.rate_limit_retries,
                    max_retry_wait_ms=self.max_retry_wait_ms)
        if type(self.prompt) is not ReviewPromptTemplate:
            raise LlmCoreError("invalid_llm_settings")

    def __repr__(self) -> str:
        return f"LlmReviewSettings(prompt_revision={self.prompt.revision})"

    @classmethod
    def from_translation(cls, settings: LlmSettings, prompt: ReviewPromptTemplate = DEFAULT_REVIEW_PROMPT):
        """A reviewer runs with what its translator settings and model limits give a translation."""
        return cls(prompt, settings.batch, settings.decoding, settings.rate_limit_retries, settings.max_retry_wait_ms)

    def semantics(self) -> LlmSemantics:
        """Everything of a review that can change its answer, as plain values for the review cache's identity."""
        parameters = (("llm_core_version", "integer", LLM_CORE_VERSION),
                      ("review_schema_revision", "integer", REVIEW_SCHEMA_REVISION),
                      *self.batch.parameters(), *self.decoding.parameters())
        return LlmSemantics(REVIEW_PROMPT_STRATEGY, self.prompt.revision, f"llm-review-prompt-v{self.prompt.revision}",
                            f"{REVIEW_PROMPT_NAMESPACE}:{self.prompt.digest}", tuple(sorted(parameters)))


@dataclass(frozen=True, repr=False)
class ReviewResult:
    """``answer`` is None exactly when ``failure`` says why. ``usage`` is this item's share of its calls."""

    item_id: str
    answer: ReviewAnswer | None
    failure: JobFailure | None
    delivery: DeliveryState
    usage: ProviderUsage = ProviderUsage()

    def __repr__(self) -> str:
        return f"ReviewResult(failure={None if self.failure is None else self.failure.code!r})"


def _overhead(settings: LlmReviewSettings, source: str, target: str) -> int:
    return estimate_tokens(settings.prompt.system + render_review_user(source, target, ()), settings.batch)


def _prompt_items(items: tuple[ReviewItem, ...]) -> tuple[ReviewItem, ...]:
    """Short prompt ids, so a long unit id never costs tokens and a model never sees one."""
    return tuple(replace(item, id=f"r{index}") for index, item in enumerate(items))


class LlmReviewer:
    """Reviews the units of one document. The producer is the reviewer's identity; it never chooses a model."""

    def __init__(self, model: ModelPort, producer: ProducerIdentity, *, settings: LlmReviewSettings = LlmReviewSettings(),
                 sleep: Callable[[float], None] = time.sleep, meter: CostMeter | None = None) -> None:
        if not callable(getattr(model, "complete", None)) or not callable(getattr(model, "close", None)):
            raise LlmCoreError("invalid_model_port")
        if type(producer) is not ProducerIdentity or type(settings) is not LlmReviewSettings:
            raise LlmCoreError("invalid_llm_provider")
        self._model, self.producer, self.settings, self._sleep, self._meter = model, producer, settings, sleep, meter

    def __repr__(self) -> str:
        return f"LlmReviewer(prompt_revision={self.settings.prompt.revision})"

    def close(self) -> None:
        self._model.close()

    def review(self, items: tuple[ReviewItem, ...], source: str, target: str, *,
               cancelled: Callable[[], bool] = lambda: False) -> tuple[ReviewResult, ...]:
        """One result per item, in the order given."""
        if (type(items) is not tuple or not 1 <= len(items) <= MAX_REVIEW_ITEMS
                or any(type(item) is not ReviewItem for item in items) or len({item.id for item in items}) != len(items)):
            raise LlmCoreError("invalid_batch")
        prompted = _prompt_items(items)
        by_prompt: dict[str, ReviewResult] = {}
        for group in plan_batches(prompted, self.settings.batch, _overhead(self.settings, source, target)):
            by_prompt.update(self._run(tuple(prompted[index] for index in group), source, target, cancelled))
        return tuple(replace(by_prompt[prompt.id], item_id=item.id) for item, prompt in zip(items, prompted))

    def _run(self, items, source, target, cancelled) -> dict[str, ReviewResult]:
        prompt = render_review_prompt(self.settings.prompt, source, target, items, self.settings.decoding)
        outcome = call_model(self._model, prompt, self.settings, meter=self._meter, sleep=self._sleep,
                             cancelled=cancelled)
        results = self._results(items, outcome, source, target, cancelled)
        for item, share in zip(items, shares(outcome, len(items))):
            result = results[item.id]
            usage = plus(result.usage, share, len(item.source) + len(item.translation))
            results[item.id] = replace(result, usage=usage)
        return results

    def _results(self, items, outcome: Outcome, source, target, cancelled) -> dict[str, ReviewResult]:
        def failed(failure: JobFailure, delivery: DeliveryState) -> dict[str, ReviewResult]:
            return {item.id: ReviewResult(item.id, None, failure, delivery) for item in items}

        if type(outcome) is tuple:
            return failed(*outcome)
        if outcome.finish is FinishReason.REFUSAL:
            return failed(REFUSAL, DeliveryState.COMPLETED)
        try:
            if outcome.finish is FinishReason.LENGTH:
                raise StructuredOutputError("truncated")
            answers = parse_reviews(outcome.text, tuple(item.id for item in items))
        except StructuredOutputError:
            if len(items) > 1:
                results: dict[str, ReviewResult] = {}
                for item in items:
                    results.update(self._run((item,), source, target, cancelled))
                return results
            return failed(OUTPUT_TRUNCATED if outcome.finish is FinishReason.LENGTH else OUTPUT_INVALID,
                          DeliveryState.COMPLETED)
        return {item.id: ReviewResult(item.id, answers[item.id], None, DeliveryState.COMPLETED) for item in items}


def _answer_chars(items: tuple[ReviewItem, ...]) -> int:
    """The answer the estimate assumes: a finding and a suggestion as long as the translation, for every item."""
    answer = {"reviews": [{"id": item.id, "finding": "mistranslation", "severity": "minor",
                           "suggested_text": item.translation, "reason": None} for item in items]}
    return len(json.dumps(answer, ensure_ascii=False, separators=(",", ":")))


class LlmReviewEstimator:
    """A dry run's estimate of a review: the batches it would send, rendered as the run renders them (#380)."""

    def __init__(self, settings: LlmReviewSettings, source: str, target: str) -> None:
        self._settings, self._source, self._target = settings, source, target
        self.calls = self.characters = self.input_tokens = self.output_tokens = self.worst_output_tokens = 0
        self.approximate = True

    def __repr__(self) -> str:
        return f"LlmReviewEstimator(calls={self.calls})"

    def add(self, items: tuple[ReviewItem, ...]) -> None:
        """The units of one document."""
        if not items:
            return
        prompted = _prompt_items(items)
        policy = self._settings.batch
        for group in plan_batches(prompted, policy, _overhead(self._settings, self._source, self._target)):
            batch = tuple(prompted[index] for index in group)
            request = render_review_prompt(self._settings.prompt, self._source, self._target, batch,
                                           self._settings.decoding)
            self.calls += 1
            self.characters += sum(len(item.source) + len(item.translation) for item in batch)
            self.input_tokens += input_estimate(request, policy)
            self.output_tokens += math.ceil(Fraction(_answer_chars(batch), policy.chars_per_token) * OUTPUT_TOKEN_FACTOR)
            self.worst_output_tokens += request.decoding.max_output_tokens
