"""Chapter batches (#410) under cancellation, a crash, a resume and the cost cap, over the real LLM core."""
from __future__ import annotations

import pytest

from ayvu.jobs.execution import CancellationSource
from ayvu.providers.llm import BatchPolicy
from ayvu.providers.llm.estimate import input_estimate
from ayvu.translation.document_contracts import (
    PIPELINE_BEFORE_BATCH, SAFE_POINTS, TranslationCancelled, UnitSource,
)
from tests.support.llm_fakes import FakeModel
from tests.support.translation_document_support import NOW, Env, PlanCache, env  # noqa: F401
from tests.translation.document_batches_support import LLM_PLAN, chapter, llm, run, sent, texts


class CancelAtBatch(CancellationSource):
    """Asks for cancellation when the before-batch safe point is reached for the ``nth`` time."""

    def __init__(self, nth: int) -> None:
        super().__init__(SAFE_POINTS)
        inner, outer, self.batches = self.token, self, 0

        class Token:
            def checkpoint(_, safe_point):
                if safe_point == PIPELINE_BEFORE_BATCH:
                    outer.batches += 1
                    if outer.batches == nth:
                        outer.request("user_requested", NOW)
                return inner.checkpoint(safe_point)

        self.token = Token()


class Crash(BaseException):
    """The process dies: nothing below may catch it."""


class CrashingCache(PlanCache):
    """Dies on the ``nth`` cache write, after that unit's answer arrived and before it was stored."""

    def __init__(self, nth: int) -> None:
        super().__init__()
        self.nth, self.writes = nth, 0

    def put_if_absent(self, entry):
        self.writes += 1
        if self.writes == self.nth:
            raise Crash()
        return super().put_if_absent(entry)


def test_cancelling_between_batches_stops_before_the_next_request(env):
    model, source, cache = FakeModel(), CancelAtBatch(2), PlanCache()
    provider = llm(model)
    with pytest.raises(TranslationCancelled):
        env.translate(chapter(*texts(20)), provider, subject_plan=LLM_PLAN, context=env.context(cancellation=source),
                      translator_options={"exact_cache": cache, "batches": provider})
    assert source.acknowledgement.safe_point == PIPELINE_BEFORE_BATCH
    assert sent(model) == [list(texts(16))]  # the second batch was never sent
    assert len(cache.stored) == 16  # every answer of the first batch reached the cache before the stop


def test_a_crash_mid_chapter_loses_at_most_one_batch_and_resume_asks_only_for_the_rest(env, tmp_path):
    cache = CrashingCache(20)  # the 20th unit dies: the first batch is stored, the second only up to unit 19
    first = FakeModel()
    with pytest.raises(Crash):
        run(env, chapter(*texts(40)), llm(first), cache=cache)
    assert [len(batch) for batch in sent(first)] == [16, 16]
    assert len(cache.stored) == 19  # lost: units 20 to 32, fewer than one batch
    cache.nth = 0
    again = FakeModel()  # the resumed run is a new process and a new job over the same cache
    resumed = tmp_path / "resumed"
    resumed.mkdir()
    result = run(Env(resumed), chapter(*texts(40)), llm(again), cache=cache)
    assert sent(again) == [list(texts(16, 19)), list(texts(5, 35))]
    assert [unit.source for unit in result.units] == [UnitSource.EXACT_CACHE] * 19 + [UnitSource.PROVIDER] * 21
    writes = [call[1] for call in cache.calls if call[0] == "put_if_absent"]
    assert len(writes) == len(set(writes)) == 40  # every unit stored once, across the crash and the resume


class Meter:
    """The run's cost cap: records each reservation, and refuses one whose input passes ``limit``."""

    def __init__(self, limit=None):
        self.limit, self.reserved = limit, []

    def reserve(self, input_tokens, max_output_tokens):
        self.reserved.append((input_tokens, max_output_tokens))
        return None if self.limit is not None and input_tokens > self.limit else object()

    def settle(self, reservation, spent):
        pass


def test_the_cost_cap_reserves_each_batch_whole(env):
    model, meter = FakeModel(), Meter()
    provider = llm(model)
    provider._meter = meter
    run(env, chapter(*texts(20)), provider)
    policy = BatchPolicy()
    assert [tokens for tokens, _ in meter.reserved] == [input_estimate(request, policy) for request in model.requests]
    assert len(meter.reserved) == 2 and meter.reserved[0][0] > meter.reserved[1][0]


def test_a_batch_whose_worst_case_does_not_fit_sends_its_units_alone(env):
    single = FakeModel()
    probe = llm(single)
    probe._meter = Meter()
    run(env, chapter("Only one.", key="probe.vtt"), probe)
    limit = probe._meter.reserved[0][0] + 10  # one short unit fits; a batch of three does not
    model, meter = FakeModel(), Meter(limit)
    provider = llm(model)
    provider._meter = meter
    result = run(env, chapter("One here.", "Two here.", "Six here.", key="capped.vtt"), provider)
    assert sent(model) == [["One here."], ["Two here."], ["Six here."]]
    assert [unit.source for unit in result.units] == [UnitSource.PROVIDER] * 3
    assert len(meter.reserved) == 4 and meter.reserved[0][0] > limit
