"""The harness end to end with judges, with fakes only: translate, judge, blind form; subsets, timeouts, dry runs."""
from __future__ import annotations

import csv
import json

import pytest
from requests.adapters import HTTPAdapter

from benchmarks.harness import cli, wiring
from benchmarks.harness.corpus import load_corpus
from benchmarks.harness.execution import SEGMENT_TIMEOUT, translate_segment
from benchmarks.harness.sources import FakeSource, HarnessRefusal, ModelSpec
from tests.benchmarks.bench_support import CORPUS, Forbidden, isolated, run  # noqa: F401

MODELS = ("libretranslate:local", "ollama:llama3.2:3b", "anthropic:claude-haiku-5-5", "anthropic:claude-sonnet-5-5",
          "openai:gpt-6-luna", "openai:gpt-6.2-sol")
JUDGES = ("anthropic:claude-haiku-5-5", "openai:gpt-6-luna")


@pytest.fixture
def no_network(monkeypatch):
    monkeypatch.setattr(wiring, "RealSource", Forbidden)

    def send(*args, **kwargs):
        raise AssertionError("an HTTP request was sent")

    monkeypatch.setattr(HTTPAdapter, "send", send)


def _judge(source, translation):
    return ("terminology", "minor") if "Holmes" in source else ("none", None)


def test_translate_judge_and_blind_form_end_to_end_with_fakes(isolated, no_network):
    source = FakeSource(judge=_judge)
    outcome = run(isolated, "--fake", "--models", *MODELS, "--judges", *JUDGES, fake_source=lambda: source)
    assert outcome.code == 0, outcome.text
    data = outcome.data()
    assert data["assignment"]["libretranslate:local"] == list(JUDGES)
    assert data["assignment"]["anthropic:claude-sonnet-5-5"] == ["openai:gpt-6-luna"]
    mqm = data["mqm"]["ollama:llama3.2:3b"]
    assert mqm["score"] > 0 and mqm["categories"]["terminology"] == 2 * 2 and mqm["judged"] == 36
    assert data["mqm"]["openai:gpt-6.2-sol"]["by_judge"].keys() == {"anthropic:claude-haiku-5-5"}
    assert len(data["judgements"]) == 36 * (2 * 2 + 4) and len(source.judges) == 2
    assert [judge["identity"]["spec"] for judge in data["judges"]] == list(JUDGES)
    markdown = [path for path in outcome.reports() if path.name.endswith("-fake.md")][0].read_text(encoding="utf-8")
    assert markdown.index("## Quality (MQM)") < markdown.index("## Summary") < markdown.index("## Per-segment results")
    assert "terminology/minor" in markdown
    [form] = [path for path in outcome.reports() if path.name.endswith("-blind.csv")]
    rows = list(csv.reader(form.open(encoding="utf-8")))
    assert len(rows) == 13
    key = json.loads(form.with_name(form.name.replace(".csv", "-key.json")).read_text(encoding="utf-8"))
    assert all(item["mqm_a"] is not None and item["mqm_b"] is not None for item in key["pairs"])
    for row in rows[1:]:
        row[4] = "tie"
    with form.open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle).writerows(rows)
    scored = run(isolated, "--score-blind", str(form))
    assert scored.code == 0 and "12 pairs answered" in scored.text


def test_segments_runs_only_those_and_the_report_says_so(isolated, no_network):
    source = FakeSource()
    outcome = run(isolated, "--fake", "--segments", "mkp-01", "lit-02", "--models", "ollama:qwen3:8b",
                  fake_source=lambda: source)
    assert outcome.code == 0, outcome.text
    data = outcome.data()
    assert [item["segment_id"] for item in data["models"][0]["segments"]] == ["lit-02", "mkp-01"]
    assert data["run"]["segment_filter"] == ["lit-02", "mkp-01"] and data["corpus"]["corpus_segments"] == 36
    assert source.models[0].requests == 2
    bad = run(isolated, "--fake", "--segments", "nope", "--models", "ollama:qwen3:8b", fake_source=Forbidden)
    assert bad.code == cli.EXIT_USAGE and "unknown segment id: nope" in bad.text


def test_a_segment_past_its_time_starts_no_further_call():
    corpus = load_corpus(CORPUS)
    source = FakeSource()
    prepared = source.prepare(ModelSpec.parse("ollama:qwen3:8b"), corpus, max_cost_micro_usd=None)
    ticks = iter([0.0, 700.0, 700.0])
    result = translate_segment(prepared, corpus.segments[0], corpus, clock=lambda: next(ticks), timeout=600)
    assert result.status == "failed" and result.failure == SEGMENT_TIMEOUT and source.models[0].requests == 0
    within = translate_segment(prepared, corpus.segments[0], corpus, timeout=600)
    assert within.status == "translated" and source.models[0].requests == 1


def test_the_segment_timeout_is_also_the_http_timeout_of_a_real_run(isolated, monkeypatch):
    built = {}

    class Recording:
        mode = "real"

        def __init__(self, *args, **kwargs):
            built.update(kwargs)

        def prepare(self, *args, **kwargs):
            raise HarnessRefusal("stop here")

    monkeypatch.setattr(wiring, "RealSource", Recording)
    outcome = run(isolated, "--real", "--segment-timeout", "600", "--models", "ollama:qwen3:8b")
    assert outcome.code == cli.EXIT_REFUSED and built["timeout"] == 600
    assert run(isolated, "--real", "--segment-timeout", "0", "--models", "ollama:qwen3:8b").code == cli.EXIT_USAGE


def test_a_dry_run_with_judges_batches_and_reuse_sends_nothing_and_counts_only_what_would_be_sent(isolated, no_network):
    first = run(isolated, "--fake", "--out", str(isolated / "first"), "--segments", "lit-01", "lit-02",
                "--models", "anthropic:claude-haiku-5-5", fake_source=FakeSource)
    [earlier] = (isolated / "first").glob("*-fake.json")
    built = []
    outcome = run(isolated, "--dry-run", "--batched", "--max-cost", "0.25", "--reuse", str(earlier),
                  "--models", *MODELS, "--judges", *JUDGES, fake_source=lambda: built.append(1))
    assert first.code == 0 and outcome.code == 0, outcome.text
    assert built == [] and outcome.reports() == []
    text = outcome.text
    assert "nothing was sent" in text and "| `anthropic:claude-haiku-5-5` | 34 | 2 |" in text
    assert "| `openai:gpt-6-luna` | 36 | 0 |" in text
    judges = text.split("MQM judges")[1]
    assert "| `anthropic:claude-haiku-5-5` |" in judges and "| `openai:gpt-6-luna` |" in judges
    assert "Per-book pass" in text and "the run also checks the producer as served" in text
    assert "Cost cap: US$ 0.250000 per model run and per judge." in text


def test_judges_never_build_a_real_source_without_real(isolated, no_network):
    outcome = run(isolated, "--fake", "--models", "ollama:qwen3:8b", "--judges", *JUDGES, fake_source=FakeSource)
    assert outcome.code == 0, outcome.text
    nothing = run(isolated, "--models", "ollama:qwen3:8b", "--judges", *JUDGES, fake_source=Forbidden)
    assert nothing.code == cli.EXIT_USAGE


@pytest.mark.parametrize(("judges", "message"), [
    (("libretranslate:local",), "LibreTranslate cannot judge"),
    (("deepl:pro",), "unknown provider in judge"),
    (("openai:gpt-6-luna", "openai:gpt-6-luna"), "listed twice"),
])
def test_bad_judges_stop_before_anything_runs(isolated, no_network, judges, message):
    outcome = run(isolated, "--fake", "--models", "ollama:qwen3:8b", "--judges", *judges, fake_source=Forbidden)
    assert outcome.code == cli.EXIT_USAGE and message in outcome.text


def test_a_judge_cap_without_a_price_is_refused_before_any_segment_is_sent(isolated, no_network):
    source = FakeSource()
    outcome = run(isolated, "--fake", "--max-cost", "0.10", "--models", "anthropic:claude-haiku-5-5",
                  "--judges", "openai:gpt-unlisted-1", fake_source=lambda: source)
    assert outcome.code == cli.EXIT_REFUSED and "No price is known for the judge openai:gpt-unlisted-1" in outcome.text
    assert [model.requests for model in source.models] == [0] and outcome.reports() == []
