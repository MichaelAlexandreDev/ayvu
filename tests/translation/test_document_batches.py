"""A chapter's LLM units sent in batches ahead of its unit loop (#410), through the real LLM core over a fake model."""
from __future__ import annotations

import math
from dataclasses import replace
from uuid import UUID

import pytest

from ayvu.knowledge.cache.entries import CacheLookupState, ExactCacheLookup
from ayvu.knowledge.memory.fuzzy import TranslationMemoryMatch
from ayvu.providers.llm import BatchPolicy, ModelCallError, TransportReason
from ayvu.providers.ports import ProviderRoute
from ayvu.translation.document_batches import ChapterBatches, request_key
from ayvu.translation.document_contracts import TranslationExecutionError, UnitSource
from ayvu.translation.stages.memory_retrieval import RetrievalPolicy
from tests.support.llm_fakes import CountingModel, FakeModel, segments_of, unit_request
from tests.support.translation_document_support import PlanCache, PlanMemory, env  # noqa: F401
from tests.translation.document_batches_support import Usage, chapter, llm, run, sent, texts

@pytest.mark.parametrize("count", [1, 16, 17, 35])
def test_a_chapter_of_n_cache_misses_takes_ceil_n_over_16_requests_in_order(env, count):
    model = FakeModel()
    result = run(env, chapter(*texts(count)), llm(model))
    assert len(model.requests) == math.ceil(count / 16)
    assert [len(batch) for batch in sent(model)] == [min(16, count - 16 * index) for index in range(len(model.requests))]
    assert [text for batch in sent(model) for text in batch] == list(texts(count))
    assert [unit.source for unit in result.units] == [UnitSource.PROVIDER] * count
    assert [unit.text for unit in result.units] == [f"PT[{text}]".upper() for text in texts(count)]


def test_the_token_budget_closes_a_batch_before_sixteen_units_as_the_core_plans_it(env):
    model, sources = FakeModel(), tuple(f"{index} " + "word " * 40 for index in range(10))
    # The budget leaves room for a few units after prompt v3's instructions (#419), about 600 tokens on their own.
    provider = llm(model, batch=BatchPolicy(token_budget=900))
    groups = provider.plan_batch(tuple(unit_request(index, text.strip()) for index, text in enumerate(sources)))
    run(env, chapter(*sources), provider)
    assert 1 < len(model.requests) == len(groups) < len(sources)
    assert [len(batch) for batch in sent(model)] == [len(group) for group in groups]


def test_without_a_batching_provider_each_unit_is_one_request_as_before(env):
    model = FakeModel()
    result = run(env, chapter(*texts(5)), llm(model), batches=False)
    assert sent(model) == [[text] for text in texts(5)]
    assert all(segment["id"] == "s0" for request in model.requests for segment in segments_of(request))
    assert [unit.source for unit in result.units] == [UnitSource.PROVIDER] * 5


def test_exact_cache_hits_and_repeated_texts_never_enter_a_batch(env):
    cache = PlanCache()
    run(env, chapter("One here.", "Two here.", key="first.vtt"), llm(FakeModel()), cache=cache)
    model = FakeModel()
    result = run(env, chapter("One here.", "Three here.", "Two here.", "Three here.", "Four here.", key="second.vtt"),
                 llm(model), cache=cache)
    assert sent(model) == [["Three here.", "Four here."]]
    assert [unit.source for unit in result.units] == [UnitSource.EXACT_CACHE, UnitSource.PROVIDER,
                                                       UnitSource.EXACT_CACHE, UnitSource.EXACT_CACHE,
                                                       UnitSource.PROVIDER]


def test_an_applied_memory_hit_never_enters_a_batch(env):
    class OneText(PlanMemory):
        def lookup(self, query):
            return super().lookup(query) if query.source_text == "Good night" else None

    model = FakeModel()
    memory = OneText(TranslationMemoryMatch("Good night", "Boa noite", 0.99, True))
    result = run(env, chapter("Hello there.", "Good night", "See you."), llm(model), memory=memory,
                 retrieval_policy=RetrievalPolicy(legacy_cache_enabled=True))
    assert sent(model) == [["Hello there.", "See you."]]
    assert [unit.source for unit in result.units] == [UnitSource.PROVIDER, UnitSource.APPLIED_MEMORY,
                                                       UnitSource.PROVIDER]


def test_a_request_the_plan_did_not_hold_is_sent_alone_and_checked_as_before(env):
    probe = PlanCache()
    run(env, chapter("Lost one.", key="probe.vtt"), llm(FakeModel()), cache=probe)
    digest = next(iter(probe.stored)).source_content_digest

    class Forgetful(PlanCache):
        """Serves one text while the batch plan is made, then loses it, so its unit asks on its own."""

        planning = True

        def lookup(self, key):
            if self.planning and key.source_content_digest == digest:
                self.planning = False
                return ExactCacheLookup(CacheLookupState.HIT, value="ANTIGO")
            return super().lookup(key)

    model = FakeModel(None, ModelCallError(TransportReason.HTTP, status_code=400))
    with pytest.raises(TranslationExecutionError) as raised:
        run(env, chapter("Kept one.", "Lost one.", "Kept two.", key="mismatch.vtt"), llm(model), cache=Forgetful())
    # The batch held the planned units; the other went alone, and its failure stops the unit as before.
    assert sent(model) == [["Kept one.", "Kept two."], ["Lost one."]]
    assert raised.value.failure.code == "provider_rejected"


def test_a_held_answer_serves_only_the_same_request():
    held = unit_request(0, "Same text.", route=ProviderRoute("en", "pt"), policy_ref="policy:" + "a" * 64)
    mine = str(UUID(int=99))
    for changed in ({"text": "Other text."}, {"route": ProviderRoute("en", "pt", "es")}, {"policy_ref": "policy:" + "b" * 64},
                    {"target_locale": "es", "route": ProviderRoute("en", "es")}):
        assert request_key(replace(held, request_id=mine, **changed)) != request_key(held)
    assert request_key(replace(held, request_id=mine)) == request_key(held)

    class Run:
        def checkpoint(self, point):
            raise AssertionError("no batch may be sent for an unknown request")

    batches = ChapterBatches(object(), Run(), (("u", held),), ((0,),))
    assert batches.take(replace(held, request_id=mine, text="Other text.")) is None


def test_a_rejected_batch_is_never_sent_again_and_its_first_unit_fails_as_its_own_call_would(env):
    model = FakeModel(ModelCallError(TransportReason.HTTP, status_code=401))
    with pytest.raises(TranslationExecutionError) as raised:
        run(env, chapter(*texts(5)), llm(model))
    assert len(model.requests) == 1 and raised.value.failure.code == "provider_unauthorized"


def test_each_unit_records_its_share_and_the_shares_add_up_to_the_batch(env):
    model, usage = CountingModel(), Usage()
    result = run(env, chapter(*texts(20)), llm(model), usage=usage)
    assert len(model.requests) == 2 and len(usage.records) == 20
    assert [record["unit_id"] for record in usage.records] == [unit.unit_id for unit in result.units]
    assert len({record["request_id"] for record in usage.records}) == 20
    for (spent_in, spent_out), records in zip(model.log, (usage.records[:16], usage.records[16:])):
        assert sum(record["usage"].input_tokens for record in records) == spent_in
        assert sum(record["usage"].output_tokens for record in records) == spent_out
