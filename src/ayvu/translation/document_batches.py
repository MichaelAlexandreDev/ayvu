"""A chapter's provider requests, sent in batches ahead of its units (#410).

Before a document's units run, ``plan_chapter`` takes each unit through its stages up to the provider and sends
nothing: a unit that the exact cache, approved memory or legacy memory serves makes no request, and a unit that
reaches the provider makes the requests ``provider_chunks`` names, after protection. The batching provider groups
those requests as its core would, in order. A group is sent when the first of its units asks for one of its
answers, right after a safe point, so cancellation lands between batches and at most one group's answers wait
for their units: a crash loses at most those, and a resume requests them again. Each answer is recorded at once,
per unit, with its share of the call.

A unit's request takes a held answer only when it is the same request: text, languages, route, features and
plan reference; any other request is sent alone, as with one unit per request. A failed answer is held too, so a
rejection is never sent again: its unit fails as its own call would have. Only an answer whose request was never
sent (a batch whose worst case passes the cost cap) is not held, and its units are sent alone. Every answer then
passes the unit's usual checks.
"""
from __future__ import annotations

from typing import Any

from ..content import TextParts
from ..kernel import LanguagePair
from ..providers import BatchingProvider, DeliveryState, TranslationProviderRequest, execute_batch
from .document_bindings import provider_request, record_usage
from .document_contracts import PIPELINE_BEFORE_BATCH, _template
from .pipeline import LinguisticSource, provider_chunks


def request_key(request: TranslationProviderRequest) -> tuple:
    """Everything of a request that can change its answer; its id and unit reference cannot."""
    return (request.text, request.source_locale, request.target_locale, request.route, request.features,
            request.policy_ref, request.idempotency_key, request.configuration_ref)


class _Untouched:
    """The batch plan reads no glossary: only whether a unit reaches the provider matters there."""

    usage = None

    def __init__(self, text: str) -> None:
        self.text = text


class _NoProvider:
    def translate(self, *args) -> str:
        raise AssertionError("batch_plan_provider_forbidden")


class ChapterBatches:
    """The planned groups of one document and the answers held for its units."""

    def __init__(self, provider: BatchingProvider, run: Any,
                 planned: tuple[tuple[str, TranslationProviderRequest], ...],
                 groups: tuple[tuple[int, ...], ...]) -> None:
        self._provider, self._run = provider, run
        self._groups = tuple(tuple(planned[index] for index in group) for group in groups)
        self._waiting = {request_key(request): number for number, group in enumerate(self._groups)
                         for _, request in group}
        self._held: dict[tuple, object] = {}

    def __repr__(self) -> str:
        return f"ChapterBatches(groups={len(self._groups)})"

    def take(self, request: TranslationProviderRequest):
        """The held answer to this request, sending its group first; None when no batch holds it."""
        key = request_key(request)
        if key not in self._held:
            number = self._waiting.get(key)
            if number is None:
                return None
            self._send(number)
        return self._held.pop(key, None)

    def _send(self, number: int) -> None:
        group = self._groups[number]
        for _, request in group:
            self._waiting.pop(request_key(request), None)
        self._run.checkpoint(PIPELINE_BEFORE_BATCH)
        results = execute_batch(self._provider, tuple(request for _, request in group))
        translator = self._run.translator
        for (unit_id, request), result in zip(group, results):
            record_usage(translator, self._run, unit_id, request, result)
            if result.delivery is not DeliveryState.NOT_SENT:
                self._held[request_key(request)] = result


def _valid(groups: object, count: int) -> bool:
    """The groups cover every planned request once, in order."""
    return (type(groups) is tuple and all(type(group) is tuple and group for group in groups)
            and [index for group in groups for index in group] == list(range(count)))


def plan_chapter(run: Any, provider: BatchingProvider) -> ChapterBatches | None:
    """The batches of ``run``'s document, or None when none of its units would reach the provider.

    The plan stops at a unit whose stages fail: that unit and the ones after it are sent alone, and the
    unit's own run reports the failure exactly as it would without batches.
    """
    translator = run.translator
    plan = translator._plan
    pair = LanguagePair(source=plan.route.source, target=plan.route.target)
    planned: list[tuple[str, TranslationProviderRequest]] = []
    seen: set[tuple] = set()
    for unit in run.document.units:
        template, _ = _template(unit)
        stages, _ = run.stages(unit, plan, _NoProvider(), _Untouched)
        try:
            outcome = stages.run(template, pair, dry_run=True, chunk_limit=plan.chunk_limit)
        except Exception:
            break
        if outcome.source is not LinguisticSource.DRY_RUN:
            continue
        for chunk in provider_chunks(TextParts.from_text(template).core, plan.chunk_limit,
                                     names_visible=plan.names_visible):
            request = provider_request(translator, run.document, unit, plan, chunk, pair.source, pair.target)
            # A repeated text is asked once: its unit's cache write then serves the others, as before.
            if request_key(request) not in seen:
                seen.add(request_key(request))
                planned.append((unit.unit_id, request))
    if not planned:
        return None
    requests = tuple(request for _, request in planned)
    try:
        groups = provider.plan_batch(requests)
    except Exception:
        return None
    return ChapterBatches(provider, run, tuple(planned), groups) if _valid(groups, len(planned)) else None
