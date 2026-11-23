"""``--batched``: the corpus in the LLM core's own batches, with its requests, tokens, cost and wall time."""
from __future__ import annotations

from ayvu.providers.llm import LlmSettings
from benchmarks.harness.batched import planned_batches, run_batched
from benchmarks.harness.corpus import load_corpus
from benchmarks.harness.judge import glossary_hints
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
