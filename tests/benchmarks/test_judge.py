"""The MQM judges: cross-provider assignment, blindness, Ayvu's review answer, failures and the judge's own cap."""
from __future__ import annotations

import json

import pytest

from benchmarks.harness.corpus import load_corpus
from benchmarks.harness.judge import assign, checked_judges, judge_identity, judge_model, review_items
from benchmarks.harness.metrics import FAILED, TRANSLATED, SegmentResult
from benchmarks.harness.sources import ModelSpec, SpecError
from tests.benchmarks.bench_support import CORPUS, fake_judge, model_run

MODELS = [ModelSpec.parse(value) for value in ("libretranslate:local", "ollama:llama3.2:3b", "anthropic:claude-haiku-5-5",
                                               "anthropic:claude-sonnet-5-5", "openai:gpt-6-luna", "openai:gpt-6.2-sol")]
JUDGES = [ModelSpec.parse("anthropic:claude-haiku-5-5"), ModelSpec.parse("openai:gpt-6-luna")]


def test_no_model_is_judged_by_its_own_provider_and_local_models_are_judged_by_both():
    assignment = assign(MODELS, JUDGES)
    assert assignment == {
        "libretranslate:local": ("anthropic:claude-haiku-5-5", "openai:gpt-6-luna"),
        "ollama:llama3.2:3b": ("anthropic:claude-haiku-5-5", "openai:gpt-6-luna"),
        "anthropic:claude-haiku-5-5": ("openai:gpt-6-luna",),
        "anthropic:claude-sonnet-5-5": ("openai:gpt-6-luna",),
        "openai:gpt-6-luna": ("anthropic:claude-haiku-5-5",),
        "openai:gpt-6.2-sol": ("anthropic:claude-haiku-5-5",),
    }
    for model in MODELS:
        assert all(ModelSpec.parse(judge).provider != model.provider for judge in assignment[model.label])


def test_a_judge_is_an_llm_named_once():
    with pytest.raises(SpecError, match="LibreTranslate cannot judge"):
        checked_judges([ModelSpec.parse("libretranslate:local")])
    with pytest.raises(SpecError, match="listed twice"):
        checked_judges(JUDGES + JUDGES[:1])


def _translated(corpus, ids, text=lambda segment: f"PT {segment.source_text}"):
    by_id = {segment.id: segment for segment in corpus.segments}
    return [SegmentResult(segment_id, by_id[segment_id].kind, TRANSLATED, output_text=text(by_id[segment_id]))
            for segment_id in ids]


def test_the_judge_sees_only_source_translation_and_glossary_under_prompt_ids():
    corpus = load_corpus(CORPUS)
    results = [*_translated(corpus, ["lit-07", "tec-06", "par-02"]),
               SegmentResult("lit-01", "prose", FAILED, failure="output_invalid")]
    run = model_run("openai:gpt-6-luna", results)
    judge, model = fake_judge("anthropic:claude-haiku-5-5")
    judgements = judge_model(judge, run, corpus)
    assert [item.segment_id for item in judgements] == ["lit-07", "tec-06", "par-02"]  # a failed segment is not judged
    [request] = model.requests
    payload = json.loads(request.user)
    assert [item["id"] for item in payload["items"]] == ["r0", "r1", "r2"]
    assert {key for item in payload["items"] for key in item} <= {"id", "source", "translation", "glossary"}
    shown = request.system + request.user
    for hidden in ("openai:gpt-6-luna", "gpt-6-luna", "declared:", "lit-07", "tec-06", "par-02"):
        assert hidden not in shown
    assert payload["target_language"] == "pt"
    assert any(rule["term"] == "Sherlock Holmes" for item in payload["items"] for rule in item.get("glossary", ()))


def test_findings_failures_and_cost_are_recorded_per_judgement():
    corpus = load_corpus(CORPUS)
    run = model_run("ollama:llama3.2:3b", _translated(corpus, ["lit-01", "lit-02"]))

    def judge(source, translation):
        return ("omission", "major") if "Bennet" in source else ("none", None)

    prepared, _model = fake_judge("openai:gpt-6-luna", judge)
    first, second = judge_model(prepared, run, corpus)
    assert (first.finding, first.severity, second.finding, second.severity) == ("none", None, "omission", "major")
    assert first.judge == "openai:gpt-6-luna" and first.model == "ollama:llama3.2:3b" and first.words == 23
    assert first.cost_micro_usd > 0 and first.input_tokens > 0
    identity = judge_identity(prepared)
    assert identity["prompt_revision"] == 1 and identity["prompt_strategy"] == "llm_post_edit_review"
    assert identity["price"]["version"] == "2026-11-21"


def test_an_invalid_review_is_a_judge_failure_never_a_score():
    corpus = load_corpus(CORPUS)
    run = model_run("ollama:llama3.2:3b", _translated(corpus, ["lit-01"]))
    prepared, _model = fake_judge("openai:gpt-6-luna", lambda source, translation: ("approved", None))
    [judgement] = judge_model(prepared, run, corpus)
    assert judgement.finding is None and judgement.failure == "provider_output_invalid"


def test_the_judge_cap_stops_its_calls_before_they_are_sent():
    corpus = load_corpus(CORPUS)
    ids = [segment.id for segment in corpus.segments]
    runs = [model_run(label, _translated(corpus, ids)) for label in ("ollama:a", "ollama:b", "ollama:c")]
    prepared, model = fake_judge("openai:gpt-6-luna", cap=4000)
    judgements = [item for run in runs for item in judge_model(prepared, run, corpus)]
    stopped = [item for item in judgements if item.failure == "cost_budget_reached"]
    assert stopped and prepared.stopped_at_cap and judge_identity(prepared)["stopped_at_cost_cap"] is True
    sent = len(model.requests)
    assert 0 < sent < len(judgements)
    assert sum(item.cost_micro_usd or 0 for item in judgements) <= 4000
    assert all(item.finding is None for item in stopped)


def test_review_items_skip_empty_and_untranslated_outputs():
    corpus = load_corpus(CORPUS)
    results = [*_translated(corpus, ["lit-01"]), SegmentResult("lit-02", "dialogue", TRANSLATED, output_text="  ")]
    assert [item.id for item in review_items(model_run("ollama:x", results), corpus)] == ["lit-01"]
