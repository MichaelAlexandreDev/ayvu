"""The LLM review's cache (#384): its own value kind and identity, and a review paid for once."""
from __future__ import annotations

from dataclasses import replace

from ayvu.kernel import JobFailure, JobFailureFamily
from ayvu.knowledge.cache import CacheAuthorizationPolicy, TRANSLATION_STAGE_AGGREGATE, exact_entry_key
from ayvu.knowledge.cache.repository import SQLiteExactCache
from ayvu.provenance import ProducerIdentity
from ayvu.providers import DeliveryState, ProviderUsage
from ayvu.providers.llm import DecodingSettings, GlossaryHint, GlossaryRule, LlmReviewSettings, ReviewAnswer, ReviewResult
from ayvu.review.ai_review_cache import (
    REVIEW_VALUE_KIND, AiReviewCache, CachedReviewer, review_input, review_operation,
)
from ayvu.review.ai_review_model import AiReviewUnit
from ayvu.translation import RunMeter

PROJECT = "00000000-0000-4000-8000-000000000384"
PRODUCER = ProducerIdentity("ollama", "qwen2.5:7b@" + "a" * 64, "ollama_chat@1", "llm_core@1")
CAPABILITIES = "capfp:v1:" + "b" * 64
UNIT = AiReviewUnit("doc:v1:" + "c" * 64, "unit:v1:" + "d" * 64, "Hello reader.", "Olá leitor.",
                    (GlossaryHint(GlossaryRule.TRANSLATE, "reader", "leitor"),), (("next", "Bye."),))
ANSWER = ReviewAnswer("style", "minor", "Olá, leitor.", "Comma.")


def operation(producer=PRODUCER, settings=LlmReviewSettings()):
    return review_operation("en", "pt", producer, CAPABILITIES, settings.semantics())


def cache_at(tmp_path, producer=PRODUCER, settings=LlmReviewSettings()):
    store = SQLiteExactCache(tmp_path / "cache.sqlite.v2.sqlite")
    return store, AiReviewCache(store, CacheAuthorizationPolicy(PROJECT).resolve(), operation(producer, settings), producer)


def test_a_review_is_stored_under_its_own_value_kind_and_read_back(tmp_path):
    store, cache = cache_at(tmp_path)
    assert cache.get(UNIT) is None
    cache.put(UNIT, ANSWER)
    assert cache.get(UNIT).to_mapping() == ANSWER.to_mapping()
    assert REVIEW_VALUE_KIND.value == "review:v1"
    # A translation lookup of the same text never finds a review.
    scope = CacheAuthorizationPolicy(PROJECT).resolve()
    assert store.lookup(exact_entry_key(scope, TRANSLATION_STAGE_AGGREGATE, operation().fingerprint,
                                        review_input(UNIT))).value is None


def test_the_machine_translation_the_glossary_and_the_context_are_part_of_the_identity(tmp_path):
    _store, cache = cache_at(tmp_path)
    cache.put(UNIT, ANSWER)
    for changed in (replace(UNIT, translation="Olá, leitor!"), replace(UNIT, glossary=()), replace(UNIT, context=()),
                    replace(UNIT, source="Hello, reader.")):
        assert cache.get(changed) is None
    assert cache.get(replace(UNIT, unit_id="unit:v1:" + "e" * 64)) is not None  # the same text reviewed elsewhere


def test_the_reviewer_prompt_and_settings_are_part_of_the_identity(tmp_path):
    store, cache = cache_at(tmp_path)
    cache.put(UNIT, ANSWER)
    other_model = replace(PRODUCER, model="qwen2.5:14b@" + "a" * 64)
    warmer = LlmReviewSettings(decoding=DecodingSettings(temperature="0.7"))
    for producer, settings in ((other_model, LlmReviewSettings()), (PRODUCER, warmer)):
        assert AiReviewCache(store, CacheAuthorizationPolicy(PROJECT).resolve(), operation(producer, settings),
                             producer).get(UNIT) is None
    assert operation().fingerprint != operation(other_model).fingerprint


def test_without_a_cache_every_lookup_misses_and_nothing_fails(tmp_path):
    cache = AiReviewCache(None, CacheAuthorizationPolicy(PROJECT).resolve(), operation(), PRODUCER)
    cache.put(UNIT, ANSWER)
    assert cache.get(UNIT) is None


class Writer:
    def __init__(self):
        self.records = []

    def record_many(self, records):
        self.records.extend(records)
        return len(records)

    def totals(self, job_ids):
        raise OSError


class Model:
    def __init__(self, results):
        self.results, self.calls = results, 0

    def review(self, items, source, target):
        self.calls += 1
        return tuple(replace(result, item_id=item.id) for item, result in zip(items, self.results))


def test_the_cached_reviewer_pays_once_and_records_its_usage_as_review(tmp_path):
    _store, cache = cache_at(tmp_path)
    writer, meter = Writer(), RunMeter("ollama", "qwen2.5:7b", None, operation="review")
    meter.bind("review-job", (), writer)
    usage = ProviderUsage(characters_submitted=24, input_tokens=9, output_tokens=3, cached_input_tokens=0)
    model = Model((ReviewResult("x", ANSWER, None, DeliveryState.COMPLETED, usage),))
    reviewer = CachedReviewer(model, cache, meter, "review-job", "en", "pt")

    [first] = reviewer.review((UNIT,))
    [second] = reviewer.review((UNIT,))

    assert (first.answer.finding, first.cached, second.cached, model.calls) == ("style", False, True, 1)
    [record] = writer.records
    assert (record.job_id, record.operation, record.unit_id, record.input_tokens) == (
        "review-job", "review", UNIT.unit_id, 9)


def test_a_failed_review_is_not_cached_and_says_why(tmp_path):
    _store, cache = cache_at(tmp_path)
    meter = RunMeter("ollama", "m", None, operation="review")
    meter.bind("review-job", (), Writer())
    refusal = JobFailure(JobFailureFamily.PROVIDER_PERMANENT, "provider_refusal")
    reviewer = CachedReviewer(Model((ReviewResult("x", None, refusal, DeliveryState.COMPLETED),)), cache, meter,
                              "review-job", "en", "pt")
    [outcome] = reviewer.review((UNIT,))
    assert (outcome.answer, outcome.failure) == (None, "provider_refusal") and cache.get(UNIT) is None


def test_the_stored_value_is_the_answer_and_never_a_package_cell(tmp_path):
    store, cache = cache_at(tmp_path)
    cache.put(UNIT, ANSWER)
    scope = CacheAuthorizationPolicy(PROJECT).resolve()
    found = store.lookup(exact_entry_key(scope, REVIEW_VALUE_KIND, operation().fingerprint, review_input(UNIT)))
    assert found.value == ('{"finding":"style","reason":"Comma.","severity":"minor","suggested_text":"Olá, leitor."}')
