"""The LLM review's cache and its reviewer adapter (#384): a review is paid for once.

Reviews live in the v2 exact cache next to translations, under their own value kind (``review:v1``) and their
own semantic operation (``post_edit_review``), so a review never answers a translation lookup or the reverse.
The semantic fingerprint holds the reviewer (provider, model, adapter, capabilities), the review prompt's
revision and the decoding and batch settings; the entry's source is the unit's source, its machine
translation, the glossary rules and the context sent with it. Any change of these is another entry.
"""
from __future__ import annotations

import json
from uuid import uuid4

from ..knowledge.cache import (
    CACHE_ENTRY_V2_LIMITS, AuthorizedCacheScope, CacheIdentityError, CacheLookupState, CacheProvenanceMetadata,
    CacheValueKind, CanonicalValue, ExactCacheEntry, OpaqueSemanticRevision, SemanticOperationV2, SemanticRouteHop,
    exact_entry_key,
)
from ..provenance import ProducerIdentity
from ..providers import DeliveryState
from ..providers.llm import LlmReviewer, LlmSemantics, ReviewAnswer, ReviewItem, answer_from_mapping
from .ai_review_model import AiReviewOutcome, AiReviewUnit

REVIEW_VALUE_KIND = CacheValueKind("review", 1)
REVIEW_OPERATION = "post_edit_review"
REVIEW_PIPELINE_REVISION = OpaqueSemanticRevision("ayvu", "review_pipeline", 1, "post-edit-review-v1")
_SEGMENTATION = OpaqueSemanticRevision("ayvu", "review_unit", 1, "review-package-unit-v1")
_BATCHING = OpaqueSemanticRevision("ayvu", "review_batching", 1, "llm-review-batches-v1")
_PROTECTION = OpaqueSemanticRevision("ayvu", "review_protection", 1, "local-tag-tokens-v1")
_NORMALIZATION = OpaqueSemanticRevision("ayvu", "review_normalization", 1, "outer-whitespace-v1")
# A unit is reviewed whole; the package's cell limit bounds it.
_UNIT_LIMIT = 64 * 1024


def review_operation(source: str, target: str, producer: ProducerIdentity, capability_fingerprint: str,
                     semantics: LlmSemantics) -> SemanticOperationV2:
    prompt = OpaqueSemanticRevision("ayvu", "llm_review_prompt", semantics.prompt_version, semantics.prompt_value,
                                    snapshot_reference=semantics.prompt_snapshot)
    return SemanticOperationV2(
        REVIEW_OPERATION, source, target, (SemanticRouteHop(source, target, producer, capability_fingerprint),),
        REVIEW_PIPELINE_REVISION, ((REVIEW_OPERATION, 1),), semantics.prompt_strategy, prompt, "none", None, None,
        tuple((key, CanonicalValue(kind, value)) for key, kind, value in semantics.generation_parameters),
        _SEGMENTATION, _UNIT_LIMIT, _BATCHING, _PROTECTION, _NORMALIZATION)


def review_input(unit: AiReviewUnit) -> str:
    """Everything a review of this unit was asked about, canonically: the cache entry's source."""
    glossary = [[hint.rule.value, hint.term, hint.translation] for hint in unit.glossary]
    return json.dumps({"context": [list(item) for item in unit.context], "glossary": glossary, "source": unit.source,
                       "translation": unit.translation}, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class AiReviewCache:
    """``cache`` is the v2 exact cache, or None when it could not be opened: every lookup then misses."""

    def __init__(self, cache, scope: AuthorizedCacheScope, operation: SemanticOperationV2,
                 producer: ProducerIdentity) -> None:
        self._cache, self._scope, self._producer = cache, scope, producer
        self._fingerprint, self._canonical = operation.fingerprint, operation.canonical_payload()

    def __repr__(self) -> str:
        return "AiReviewCache()"

    def _key(self, text: str):
        if len(text.encode("utf-8")) > CACHE_ENTRY_V2_LIMITS.source_text:
            return None
        return exact_entry_key(self._scope, REVIEW_VALUE_KIND, self._fingerprint, text)

    def get(self, unit: AiReviewUnit) -> ReviewAnswer | None:
        key = None if self._cache is None else self._key(review_input(unit))
        if key is None:
            return None
        found = self._cache.lookup(key)
        if found.state is not CacheLookupState.HIT:
            return None
        try:
            return answer_from_mapping(json.loads(found.value))
        except (ValueError, TypeError):
            return None  # an entry this revision cannot read is a miss, never a review

    def put(self, unit: AiReviewUnit, answer: ReviewAnswer) -> None:
        text = review_input(unit)
        key = None if self._cache is None else self._key(text)
        if key is None:
            return
        value = json.dumps(answer.to_mapping(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        try:
            self._cache.put_if_absent(ExactCacheEntry(
                key, value, CacheProvenanceMetadata(REVIEW_OPERATION, self._producer, REVIEW_PIPELINE_REVISION),
                source_text=text, canonical_identity=self._canonical))
        except CacheIdentityError:
            return  # a review that could not be cached is still a review; the next run pays for it again


class CachedReviewer:
    """The reviewer port of the use case: cached answers first, then the model, its usage recorded per unit."""

    def __init__(self, reviewer: LlmReviewer, cache: AiReviewCache, meter, job_id: str, source: str,
                 target: str) -> None:
        self._reviewer, self._cache, self._meter, self._job_id = reviewer, cache, meter, job_id
        self._source, self._target = source, target

    def __repr__(self) -> str:
        return "CachedReviewer()"

    def review(self, units: tuple[AiReviewUnit, ...]) -> tuple[AiReviewOutcome, ...]:
        outcomes: list[AiReviewOutcome | None] = []
        for unit in units:
            answer = self._cache.get(unit)
            outcomes.append(None if answer is None else AiReviewOutcome(answer, cached=True))
        misses = [index for index, outcome in enumerate(outcomes) if outcome is None]
        if misses:
            items = tuple(ReviewItem(units[index].unit_id, units[index].source, units[index].translation,
                                     units[index].glossary, units[index].context) for index in misses)
            try:
                results = self._reviewer.review(items, self._source, self._target)
                for index, result in zip(misses, results):
                    unit = units[index]
                    self._meter.record(job_id=self._job_id, document_id=unit.document_ref, unit_id=unit.unit_id,
                                       request_id=str(uuid4()), text=unit.source, usage=result.usage,
                                       delivery=result.delivery)
                    if result.answer is not None and result.delivery is DeliveryState.COMPLETED:
                        self._cache.put(unit, result.answer)
                        outcomes[index] = AiReviewOutcome(result.answer)
                    else:
                        outcomes[index] = AiReviewOutcome(None, result.failure.code)
            finally:
                self._meter.flush()
        return tuple(outcomes)
