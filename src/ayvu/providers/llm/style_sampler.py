"""The style samples of a book (#419): its passages translated in every style, checked, and filtered of errors.

Each passage is translated once per style, under prompt v3 with the book's approved work profile and no note,
through ``call_model`` (the cost cap, the 429 wait, cancellation). Every version then goes to the LLM review
(``LlmReviewer``, #384). Only an accuracy finding rated major or critical filters (``hides``): that version is
translated once more, with the reviewer's finding and reason sent as data (``reviewer_note``) under the redo
prompt, and reviewed again; if it still has one, it is hidden. Style and fluency findings never hide a version,
since taste is the reader's. A version whose review failed is shown, marked unchecked, with the failure's code.

Nothing here is cached, written or recorded: the versions are shown and dropped. Every call is returned with
what it used, for the caller's meter. A cancellation, or the cost cap, stops before the next request.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Callable

from ...kernel import JobFailure
from ..ports import DeliveryState, ProviderUsage
from .calls import call_model, spent
from .estimate import OUTPUT_TOKEN_FACTOR, estimate_call
from .failures import EMPTY_RESULT, OUTPUT_INVALID, OUTPUT_TRUNCATED, REFUSAL
from .model import FinishReason, LlmCoreError, ModelPort
from .output import StructuredOutputError, parse_translations
from .prompt import REDO_PROMPTS, STYLE_PROMPTS, PromptSegment, render_prompt
from .review import LlmReviewer, LlmReviewEstimator, LlmReviewSettings, ReviewResult
from .review_output import ReviewAnswer
from .review_prompt import ReviewItem
from .settings import LlmSettings
from .style import STYLES

ACCURACY_FINDINGS = ("mistranslation", "omission", "addition", "terminology")
GRAVE_SEVERITIES = ("major", "critical")
CHECKED, REDONE, UNCHECKED, HIDDEN, FAILED = "checked", "redone", "unchecked", "hidden", "failed"
SHOWN = (CHECKED, REDONE, UNCHECKED)
# What a redo's estimate assumes the reviewer's reason is: a short sentence or two.
ASSUMED_REASON_CHARS = 300
_SEGMENT = "s0"


def hides(answer: ReviewAnswer | None) -> bool:
    """Only an accuracy finding rated major or critical filters a version; style and fluency never do."""
    return answer is not None and answer.finding in ACCURACY_FINDINGS and answer.severity in GRAVE_SEVERITIES


@dataclass(frozen=True, repr=False)
class SampleVersion:
    """One passage in one style. ``text`` is None for a version that is not shown; ``failure`` is a bounded code:
    why it failed or was hidden, or why its review did not happen."""

    passage: int
    style: str
    text: str | None
    status: str
    failure: str | None = None

    def __repr__(self) -> str:
        return f"SampleVersion(passage={self.passage}, style={self.style!r}, status={self.status!r})"

    @property
    def shown(self) -> bool:
        return self.status in SHOWN


@dataclass(frozen=True, repr=False)
class SampleCall:
    """What one request used, for the caller's meter. ``unit`` names its passage, style and step."""

    unit: str
    text: str
    usage: ProviderUsage
    delivery: DeliveryState

    def __repr__(self) -> str:
        return f"SampleCall(unit={self.unit!r})"


@dataclass(frozen=True, repr=False)
class SamplesOutcome:
    versions: tuple[SampleVersion, ...]
    calls: tuple[SampleCall, ...]

    def __repr__(self) -> str:
        return f"SamplesOutcome(versions={len(self.versions)})"

    @property
    def cancelled(self) -> bool:
        return any(version.failure == "cancelled_before_request" for version in self.versions)


class StyleSampler:
    """Translates with the run's model, settings and meter, and checks with the given reviewer."""

    def __init__(self, model: ModelPort, reviewer: LlmReviewer, settings: LlmSettings, *, meter=None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        if not callable(getattr(model, "complete", None)) or not callable(getattr(model, "close", None)):
            raise LlmCoreError("invalid_model_port")
        if type(settings) is not LlmSettings or not isinstance(reviewer, LlmReviewer):
            raise LlmCoreError("invalid_llm_settings")
        self._model, self._reviewer, self._settings, self._meter, self._sleep = model, reviewer, settings, meter, sleep
        self._calls: list[SampleCall] = []

    def __repr__(self) -> str:
        return "StyleSampler()"

    @property
    def calls(self) -> tuple[SampleCall, ...]:
        """Every request of the last run so far, also after it was interrupted."""
        return tuple(self._calls)

    def close(self) -> None:
        try:
            self._model.close()
        finally:
            self._reviewer.close()

    def run(self, passages: tuple[str, ...], source: str, target: str, *,
            cancelled: Callable[[], bool] = lambda: False) -> SamplesOutcome:
        """Every passage in every style, in order. Each version is reviewed; a grave one is redone once."""
        if type(passages) is not tuple or not passages or any(not isinstance(item, str) or not item.strip()
                                                               for item in passages):
            raise LlmCoreError("invalid_sample")
        self._calls = []
        keys = [(index, style) for index in range(len(passages)) for style in STYLES]
        first = {key: self._translate(key, passages[key[0]], source, target, None, cancelled) for key in keys}
        reviews = self._review(first, passages, source, target, cancelled, "review")
        again = {key: self._translate(key, passages[key[0]], source, target, (first[key], reviews[key].answer),
                                      cancelled)
                 for key in keys if isinstance(first[key], str) and hides(reviews[key].answer)}
        second = self._review(again, passages, source, target, cancelled, "review_redo")
        versions = tuple(self._version(key, first[key], reviews.get(key), again.get(key), second.get(key))
                         for key in keys)
        return SamplesOutcome(versions, tuple(self._calls))

    def _translate(self, key, passage: str, source: str, target: str, redo, cancelled) -> str | JobFailure:
        index, style = key
        reviewer_note = None
        template = STYLE_PROMPTS[style]
        if redo is not None:
            earlier, answer = redo
            template = REDO_PROMPTS[style]
            reviewer_note = {"earlier_translation": earlier, "finding": answer.finding, "severity": answer.severity,
                             "reason": answer.reason}
        request = render_prompt(template, source, target, (PromptSegment(_SEGMENT, passage),), self._settings.decoding,
                                (), self._settings.work_profile, None, reviewer_note)
        outcome = call_model(self._model, request, self._settings, meter=self._meter, sleep=self._sleep,
                             cancelled=cancelled)
        step = "redo" if redo is not None else "translation"
        delivery = outcome[1] if type(outcome) is tuple else DeliveryState.COMPLETED
        self._calls.append(SampleCall(f"p{index}:{style}:{step}", passage, spent(outcome) or ProviderUsage(), delivery))
        if type(outcome) is tuple:
            return outcome[0]
        if outcome.finish is FinishReason.REFUSAL:
            return REFUSAL
        if outcome.finish is FinishReason.LENGTH:
            return OUTPUT_TRUNCATED
        try:
            text = parse_translations(outcome.text, (_SEGMENT,))[_SEGMENT].strip()
        except StructuredOutputError:
            return OUTPUT_INVALID
        return text or EMPTY_RESULT

    def _review(self, versions: dict, passages, source, target, cancelled, step: str) -> dict:
        """The review of every translated version, in one call per batch the reviewer plans."""
        keys = [key for key, value in versions.items() if isinstance(value, str)]
        if not keys:
            return {}
        items = tuple(ReviewItem(f"v{number}", passages[key[0]], versions[key]) for number, key in enumerate(keys))
        results = self._reviewer.review(items, source, target, cancelled=cancelled)
        for key, item, result in zip(keys, items, results):
            self._calls.append(SampleCall(f"p{key[0]}:{key[1]}:{step}", item.source + item.translation, result.usage,
                                          result.delivery))
        return dict(zip(keys, results))

    @staticmethod
    def _version(key, first, review: ReviewResult | None, again, second: ReviewResult | None) -> SampleVersion:
        index, style = key
        if not isinstance(first, str):
            return SampleVersion(index, style, None, FAILED, first.code)
        if review.answer is None:
            return SampleVersion(index, style, first, UNCHECKED, review.failure.code)
        if not hides(review.answer):
            return SampleVersion(index, style, first, CHECKED)
        if not isinstance(again, str):
            return SampleVersion(index, style, None, HIDDEN, again.code)
        if second.answer is None:
            return SampleVersion(index, style, again, UNCHECKED, second.failure.code)
        if hides(second.answer):
            return SampleVersion(index, style, None, HIDDEN, f"{second.answer.finding}_{second.answer.severity}")
        return SampleVersion(index, style, again, REDONE)


@dataclass(frozen=True)
class SamplesEstimate:
    """What the samples would send. ``redo_*`` adds the worst case: every version translated and reviewed again."""

    calls: int
    characters: int
    input_tokens: int
    output_tokens: int
    worst_output_tokens: int
    redo_calls: int
    redo_input_tokens: int
    redo_output_tokens: int
    redo_worst_output_tokens: int


def estimate_samples(settings: LlmSettings, passages: tuple[str, ...], source: str, target: str) -> SamplesEstimate:
    """Rendered and counted as the run would send them, assuming each version is as long as its passage."""
    def translations(redo: bool) -> list:
        found = []
        for passage in passages:
            for style in STYLES:
                note = ({"earlier_translation": passage, "finding": "mistranslation", "severity": "major",
                         "reason": "x" * ASSUMED_REASON_CHARS} if redo else None)
                segments = (PromptSegment(_SEGMENT, passage),)
                request = render_prompt((REDO_PROMPTS if redo else STYLE_PROMPTS)[style], source, target, segments,
                                        settings.decoding, (), settings.work_profile, None, note)
                found.append(estimate_call(request, segments, settings.batch))
        return found

    def review() -> LlmReviewEstimator:
        estimator = LlmReviewEstimator(LlmReviewSettings.from_translation(settings), source, target)
        estimator.add(tuple(ReviewItem(f"v{index}", passage, passage) for index, passage in
                            enumerate(passage for passage in passages for _style in STYLES)))
        return estimator

    base, redo, checked = translations(False), translations(True), review()
    characters = sum(len(passage) for passage in passages) * len(STYLES)
    return SamplesEstimate(
        len(base) + checked.calls, characters + checked.characters,
        sum(item.input_tokens for item in base) + checked.input_tokens,
        sum(item.output_tokens for item in base) + checked.output_tokens,
        sum(item.worst_output_tokens for item in base) + checked.worst_output_tokens,
        len(redo) + checked.calls, sum(item.input_tokens for item in redo) + checked.input_tokens,
        sum(item.output_tokens for item in redo) + checked.output_tokens,
        sum(item.worst_output_tokens for item in redo) + checked.worst_output_tokens)
