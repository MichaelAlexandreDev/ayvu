"""The provider-neutral LLM translation core, behind the rich provider request and result.

A model adapter only maps transport (``ModelPort``). Prompting, batching, structured-output
validation, the strict result check and the failure mapping happen here, once, for every vendor.
Results map back to request ids through segment ids, never through positions.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, replace
from typing import Callable

from ...content import protected_content_is_intact
from ...kernel import JobFailure, JobFailureFamily, JobWarning
from ...provenance import ProducerIdentity
from ..ports import (
    ContextFeature, DeliveryState, ProviderRoute, ProviderStatus, TranslationProviderRequest, TranslationProviderResult,
)
from ..service import FeatureDecision, decide_features, failed_result
from .batching import plan_batches, prompt_overhead
from .calls import Outcome, call_model, plus, shares
from .estimate import CostMeter
from .facts import CORE_FEATURES
from .failures import EMPTY_RESULT, OUTPUT_INVALID, OUTPUT_TRUNCATED, PLACEHOLDER_MISMATCH, REFUSAL
from .model import FinishReason, GlossaryHint, LlmCoreError, ModelPort
from .output import StructuredOutputError, parse_translations
from .prompt import PromptSegment, render_prompt
from .settings import LlmSettings

LLM_SAFE_POINT = "provider_before_request"
LLM_SAFE_POINTS = (LLM_SAFE_POINT,)
MAX_BATCH_REQUESTS = 256
_Outcome = Outcome


@dataclass(frozen=True, repr=False)
class _Unit:
    request: TranslationProviderRequest
    segment: PromptSegment
    route: ProviderRoute
    warnings: tuple[JobWarning, ...]


def _language(locale: str) -> str:
    return locale.replace("_", "-").split("-")[0].lower()


def _context(request: TranslationProviderRequest) -> tuple[tuple[str, str], ...]:
    feature = request.feature(ContextFeature)
    return () if feature is None else tuple((item.role, item.text) for item in feature.items)


def _outer(text: str) -> tuple[str, str]:
    core = text.strip()
    if not core:
        return text, ""
    start = text.index(core)
    return text[:start], text[start + len(core):]


class LlmTranslationProvider:
    """A ``TranslationProvider`` over a model port. ``execute_batch`` sends several units per request."""

    def __init__(self, model: ModelPort, producer: ProducerIdentity, *, settings: LlmSettings = LlmSettings(),
                 glossary: tuple[GlossaryHint, ...] = (), sleep: Callable[[float], None] = time.sleep,
                 meter: CostMeter | None = None) -> None:
        if not callable(getattr(model, "complete", None)) or not callable(getattr(model, "close", None)):
            raise LlmCoreError("invalid_model_port")
        if type(producer) is not ProducerIdentity or type(settings) is not LlmSettings:
            raise LlmCoreError("invalid_llm_provider")
        if type(glossary) is not tuple or any(type(item) is not GlossaryHint for item in glossary):
            raise LlmCoreError("invalid_glossary_hint")
        self._model, self._producer, self._settings = model, producer, settings
        self._glossary, self._sleep, self._meter = glossary, sleep, meter

    def __repr__(self) -> str:
        return f"LlmTranslationProvider(prompt_revision={self._settings.prompt.revision})"

    def close(self) -> None:
        self._model.close()

    def execute(self, request: TranslationProviderRequest) -> TranslationProviderResult:
        return self.execute_batch((request,))[0]

    def execute_batch(self, requests: tuple[TranslationProviderRequest, ...]) -> tuple[TranslationProviderResult, ...]:
        """One result per request, in the order given. Units of one route only: a batch is one prompt."""
        if (type(requests) is not tuple or not 1 <= len(requests) <= MAX_BATCH_REQUESTS
                or any(type(item) is not TranslationProviderRequest for item in requests)):
            raise LlmCoreError("invalid_batch")
        if len({item.request_id for item in requests}) != len(requests):
            raise LlmCoreError("duplicate_request")
        if len({(item.source_locale, item.target_locale) for item in requests}) != 1:
            raise LlmCoreError("mixed_languages")
        results: dict[str, TranslationProviderResult] = {}
        units: list[_Unit] = []
        for request in requests:
            route = ProviderRoute(request.source_locale, request.target_locale)
            decision = decide_features(request, CORE_FEATURES)
            refusal = self._refusal(request, route, decision)
            if refusal is not None:
                results[request.request_id] = refusal
                continue
            segment = PromptSegment(f"s{len(units)}", request.text, _context(request))
            units.append(_Unit(request, segment, route, decision.ignored_advisory))
        if units:
            for group in self._groups(units[0].route, tuple(unit.segment for unit in units)):
                results.update(self._run(tuple(units[index] for index in group)))
        return tuple(results[item.request_id] for item in requests)

    def plan_batch(self, requests: tuple[TranslationProviderRequest, ...]) -> tuple[tuple[int, ...], ...]:
        """Indices of ``requests``, grouped in order as ``execute_batch`` would send them, sending nothing (#410).

        A caller sends each group alone; ``execute_batch`` then keeps it as one call, since a segment's id in a
        group's own call is never longer than its id here. Requests of one language pair only.
        """
        if type(requests) is not tuple or any(type(item) is not TranslationProviderRequest for item in requests):
            raise LlmCoreError("invalid_batch")
        if not requests:
            return ()
        if len({(item.source_locale, item.target_locale) for item in requests}) != 1:
            raise LlmCoreError("mixed_languages")
        route = ProviderRoute(requests[0].source_locale, requests[0].target_locale)
        return self._groups(route, tuple(PromptSegment(f"s{index}", item.text, _context(item))
                                         for index, item in enumerate(requests)))

    def _groups(self, route: ProviderRoute, segments: tuple[PromptSegment, ...]) -> tuple[tuple[int, ...], ...]:
        policy = self._settings.batch
        settings = self._settings
        return plan_batches(segments, policy, prompt_overhead(settings.prompt.system, route.source, route.target,
                                                              self._glossary, policy, settings.work_profile,
                                                              settings.style_note))

    def _failed(self, unit: _Unit, failure: JobFailure, delivery: DeliveryState) -> TranslationProviderResult:
        return failed_result(unit.request, failure, producer=self._producer, delivery=delivery,
                             warnings=unit.warnings, route=unit.route)

    def _refusal(self, request: TranslationProviderRequest, route: ProviderRoute,
                 decision: FeatureDecision) -> TranslationProviderResult | None:
        """Everything decided before any model call. A model translates directly, so no pivot route."""
        def refuse(code: str) -> TranslationProviderResult:
            return failed_result(request, JobFailure(JobFailureFamily.CAPABILITY, code), producer=self._producer,
                                 delivery=DeliveryState.NOT_SENT, warnings=decision.ignored_advisory, route=route)

        if decision.unsupported_required:
            return refuse("unsupported_required_feature")
        if request.route is not None and request.route != route:
            return refuse("route_conflict")
        return None

    def _run(self, units: tuple[_Unit, ...]) -> dict[str, TranslationProviderResult]:
        """One model call for these units. A structural failure is retried once per unit, alone.

        Each result carries its share of every call it took part in: a call's tokens are split evenly over its
        units, so the shares of one call add up to what the model reported, and a retry adds its own call.
        """
        outcome = self._call(units)
        results = self._results(units, outcome)
        for unit, share in zip(units, shares(outcome, len(units))):
            result = results[unit.request.request_id]
            results[unit.request.request_id] = replace(result, usage=plus(result.usage, share, len(unit.request.text)))
        return results

    def _results(self, units: tuple[_Unit, ...], outcome: _Outcome) -> dict[str, TranslationProviderResult]:
        if type(outcome) is tuple:
            failure, delivery = outcome
            return {unit.request.request_id: self._failed(unit, failure, delivery) for unit in units}
        if outcome.finish is FinishReason.REFUSAL:
            return {unit.request.request_id: self._failed(unit, REFUSAL, DeliveryState.COMPLETED) for unit in units}
        try:
            if outcome.finish is FinishReason.LENGTH:
                raise StructuredOutputError("truncated")
            texts = parse_translations(outcome.text, tuple(unit.segment.id for unit in units))
        except StructuredOutputError:
            if len(units) > 1:
                results: dict[str, TranslationProviderResult] = {}
                for unit in units:
                    results.update(self._run((unit,)))
                return results
            failure = OUTPUT_TRUNCATED if outcome.finish is FinishReason.LENGTH else OUTPUT_INVALID
            return {units[0].request.request_id: self._failed(units[0], failure, DeliveryState.COMPLETED)}
        return {unit.request.request_id: self._checked(unit, texts[unit.segment.id]) for unit in units}

    def _call(self, units: tuple[_Unit, ...]) -> _Outcome:
        """The model call, inside the run's cost cap: a call whose worst case does not fit is never sent."""
        first = units[0].route
        prompt = render_prompt(self._settings.prompt, first.source, first.target, tuple(unit.segment for unit in units),
                               self._settings.decoding, self._glossary, self._settings.work_profile,
                               self._settings.style_note)

        def cancelled() -> bool:
            return any(unit.request.cancellation is not None
                       and unit.request.cancellation.checkpoint(LLM_SAFE_POINT) is not None for unit in units)

        return call_model(self._model, prompt, self._settings, meter=self._meter, sleep=self._sleep,
                          cancelled=cancelled)

    def _checked(self, unit: _Unit, text: str) -> TranslationProviderResult:
        """The strict result check every provider result passes, plus language sanity."""
        request = unit.request
        core = text.strip()
        if not core:
            return self._failed(unit, EMPTY_RESULT, DeliveryState.COMPLETED)
        # A model drops the outer whitespace the pipeline relies on to join chunks; it comes back from the source.
        lead, trail = _outer(request.text)
        translated = lead + core + trail
        # A model sees names and may rightly translate an all-capitals word (`DATA`), so only markers and
        # structural terms are checked here (#465).
        if not protected_content_is_intact(request.text, translated, names=False):
            return self._failed(unit, PLACEHOLDER_MISMATCH, DeliveryState.COMPLETED)
        warnings = unit.warnings
        if (_language(request.source_locale) != _language(request.target_locale) and core == request.text.strip()
                and any(character.isalpha() for character in core)):
            warnings = (*warnings, JobWarning("untranslated_result"))
        return TranslationProviderResult(
            request.request_id, ProviderStatus.SUCCEEDED, self._producer, DeliveryState.COMPLETED, text=translated,
            route=unit.route, warnings=warnings)
