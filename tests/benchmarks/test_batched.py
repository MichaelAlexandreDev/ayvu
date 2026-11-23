"""``--batched``: the corpus in the LLM core's own batches, with its requests, tokens, cost, wall time and judged translations."""
from __future__ import annotations

from dataclasses import replace
from uuid import uuid4

from ayvu.providers.ports import DeliveryState, ProviderStatus, TranslationProviderRequest, TranslationProviderResult
from ayvu.providers.service import UNKNOWN_PRODUCER
from ayvu.providers.llm import LlmSettings
from benchmarks.harness.batched import _Answered, book_label, planned_batches, run_batched, run_batched_scored
from benchmarks.harness.corpus import load_corpus
from benchmarks.harness.judge import glossary_hints
from benchmarks.harness.metrics import TRANSLATED
from benchmarks.harness.sources import FakeSource, ModelSpec
from tests.benchmarks.bench_support import CORPUS, isolated, run  # noqa: F401


def _ticking():
    now = [0.0]

    def clock():
        now[0] += 0.5
        return now[0]
    return clock


def test_the_batched_pass_sends_the_core_batches_and_sums_their_usage():
    corpus = load_corpus(CORPUS)
    source = FakeSource()
    prepared = source.prepare(ModelSpec.parse("anthropic:claude-haiku-5-5"), corpus, max_cost_micro_usd=None)
    hints = glossary_hints(corpus.glossary)
    batched = run_batched(prepared, corpus, hints, clock=_ticking())
    planned = planned_batches([segment.request_text for segment in corpus.segments], LlmSettings(), "en", "pt", hints)
    [model] = source.models
    assert batched.applicable and batched.batches == len(planned) == model.requests
    assert 1 < model.requests < len(corpus.segments)  # fewer requests than segments: the instructions are shared
    assert (batched.segments, batched.translated, batched.failed) == (36, 36, 0)
    assert batched.input_tokens > 0 and batched.cost_micro_usd > 0 and batched.wall_seconds == 0.5


def test_libretranslate_has_no_batch_and_sends_nothing():
    corpus = load_corpus(CORPUS)
    source = FakeSource()
    prepared = source.prepare(ModelSpec.parse("libretranslate:local"), corpus, max_cost_micro_usd=None)
    batched = run_batched(prepared, corpus)
    assert not batched.applicable and source.models[0].requests == 0


def test_a_batched_run_reports_both_measures_and_costs_less_per_segment(isolated):
    source = FakeSource()
    outcome = run(isolated, "--fake", "--batched", "--models", "libretranslate:local", "openai:gpt-6-luna",
                  fake_source=lambda: source)
    assert outcome.code == 0, outcome.text
    data = outcome.data()
    libre, luna = data["batched"]
    assert libre["applicable"] is False and luna["applicable"] is True
    per_segment = data["models"][1]["summary"]
    assert luna["translated"] == 36 and luna["input_tokens"] < per_segment["input_tokens"]
    assert luna["cost_micro_usd"] < per_segment["cost_micro_usd"]
    assert source.models[1].requests == 36 + luna["batches"]
    markdown = [path for path in outcome.reports() if path.name.endswith("-fake.md")][0].read_text(encoding="utf-8")
    assert "## Per book (`--batched`)" in markdown and "| `libretranslate:local` | n/a (no batch) |" in markdown


def test_the_batched_translations_are_scored_from_their_batches_with_no_extra_request():
    corpus = load_corpus(CORPUS)
    source = FakeSource()
    prepared = source.prepare(ModelSpec.parse("openai:gpt-6-luna"), corpus, max_cost_micro_usd=None)
    batched, scored = run_batched_scored(prepared, corpus, glossary_hints(corpus.glossary))
    [model] = source.models
    assert model.requests == batched.batches and batched.single_calls == 0
    assert [result.segment_id for result in scored.results] == [segment.id for segment in corpus.segments]
    assert all(result.status == TRANSLATED and result.output_text for result in scored.results)
    assert book_label("openai:gpt-6-luna") == "openai:gpt-6-luna (per book)"


class _Provider:
    def __init__(self):
        self.sent = []

    def execute(self, request):
        self.sent.append(request.text)
        return "alone"


def test_a_request_the_batches_did_not_hold_is_sent_alone_and_counted():
    provider = _Provider()
    held = TranslationProviderResult(str(uuid4()), ProviderStatus.SUCCEEDED, UNKNOWN_PRODUCER, DeliveryState.COMPLETED,
                                     text="feito")
    answered = _Answered(provider, {"done": [held]})
    request = TranslationProviderRequest(str(uuid4()), "done", "en", "pt")
    answer = answered.execute(request)
    assert answer.request_id == request.request_id and answer.text == "feito" and provider.sent == []
    # The batch's answer is served once; the same text asked again, or another text, goes to the model alone.
    assert answered.execute(request) == "alone" and answered.execute(replace(request, text="other")) == "alone"
    assert provider.sent == ["done", "other"] and answered.single_calls == 2


def _judge(source, translation):
    return ("fluency", "minor") if "Holmes" in source else ("none", None)


def test_judges_score_the_batched_translations_under_their_own_label(isolated):
    source = FakeSource(judge=_judge)
    outcome = run(isolated, "--fake", "--batched", "--models", "libretranslate:local", "openai:gpt-6-luna",
                  "--judges", "anthropic:claude-haiku-5-5", fake_source=lambda: source)
    assert outcome.code == 0, outcome.text
    data = outcome.data()
    book = "openai:gpt-6-luna (per book)"
    assert data["assignment"][book] == ["anthropic:claude-haiku-5-5"]
    assert "libretranslate:local (per book)" not in data["assignment"]
    assert data["mqm"][book]["judged"] == 36 and data["mqm"][book]["score"] > 0
    assert len([item for item in data["judgements"] if item["model"] == book]) == 36
    assert len(data["judgements"]) == 3 * 36
    markdown = [path for path in outcome.reports() if path.name.endswith("-fake.md")][0].read_text(encoding="utf-8")
    assert "| Single calls | MQM / 100 words |" in markdown and "judging openai:gpt-6-luna (per book)" in outcome.text


def _judge_characters(text):
    row = [line for line in text.split("MQM judges")[1].splitlines() if line.startswith("| `anthropic")][0]
    return int(row.split("|")[3])


def test_a_dry_run_with_batches_estimates_judging_the_batched_translations_too(isolated):
    arguments = ("--models", "libretranslate:local", "openai:gpt-6-luna", "--judges", "anthropic:claude-haiku-5-5")
    alone = run(isolated, "--dry-run", *arguments)
    batched = run(isolated, "--dry-run", "--batched", *arguments)
    assert alone.code == batched.code == 0, batched.text
    # LibreTranslate and luna per segment, then luna per book: three models' worth of review instead of two.
    assert _judge_characters(batched.text) * 2 == _judge_characters(alone.text) * 3
