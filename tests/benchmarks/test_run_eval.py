"""The harness end to end with fake providers, and its gates: no mode, ``--fake`` and ``--dry-run`` reach
no real provider, a dry run sends nothing, and ``--max-cost`` stops a model cleanly through Ayvu's meter."""
from __future__ import annotations

import pytest
from requests.adapters import HTTPAdapter

from benchmarks.harness import cli, wiring
from benchmarks.harness.sources import FakeSource
from tests.benchmarks.bench_support import Forbidden, isolated, run  # noqa: F401

MODELS = ("libretranslate:local", "ollama:qwen3:8b", "anthropic:claude-haiku-5-5", "openai:gpt-6.2-sol")


@pytest.fixture
def no_network(monkeypatch):
    """The real source and every HTTP send fail the test the moment they are reached."""
    monkeypatch.setattr(wiring, "RealSource", Forbidden)

    def send(*args, **kwargs):
        raise AssertionError("an HTTP request was sent")

    monkeypatch.setattr(HTTPAdapter, "send", send)


def test_a_fake_run_writes_a_report_for_every_model_end_to_end(isolated, no_network):
    outcome = run(isolated, "--fake", "--models", *MODELS)
    assert outcome.code == 0, outcome.text
    key, form, data, markdown = outcome.reports()
    assert data.name.endswith("-fake.json") and markdown.name == data.name.replace(".json", ".md")
    assert form.name == data.name.replace(".json", "-blind.csv") and key.name == data.name.replace(".json", "-blind-key.json")
    report = outcome.data()
    assert report["run"]["mode"] == "fake" and report["corpus"]["segments"] == 36 and report["version"] == 2
    assert [model["identity"]["spec"] for model in report["models"]] == list(MODELS)
    for model in report["models"]:
        summary = model["summary"]
        assert summary["translated"] == 36 and summary["strict_passed"] == 36 and summary["chrf_segments"] == 10
        assert summary["p50_ms"] is not None and summary["p95_ms"] >= summary["p50_ms"]
    by_spec = {model["identity"]["spec"]: model["summary"] for model in report["models"]}
    assert by_spec["ollama:qwen3:8b"]["cost_micro_usd"] == 0
    assert by_spec["openai:gpt-6.2-sol"]["cost_micro_usd"] > by_spec["anthropic:claude-haiku-5-5"]["cost_micro_usd"] > 0
    text = [path for path in outcome.reports() if path.suffix == ".md"][0].read_text(encoding="utf-8")
    assert "**Fake providers.**" in text and "## Per-segment results" in text


def test_without_a_mode_nothing_runs_and_no_provider_is_built(isolated, no_network):
    built = []
    outcome = run(isolated, "--models", "ollama:qwen3:8b", fake_source=lambda: built.append(1))
    assert outcome.code == cli.EXIT_USAGE
    assert "--dry-run" in outcome.text and "--real" in outcome.text
    assert built == [] and outcome.reports() == []


def test_the_modes_exclude_each_other():
    with pytest.raises(SystemExit):
        cli.parser().parse_args(["--models", "ollama:qwen3:8b", "--fake", "--real"])


def test_a_dry_run_prints_the_estimate_and_sends_nothing(isolated, no_network):
    sources = []
    outcome = run(isolated, "--dry-run", "--max-cost", "0.50", "--models", *MODELS,
                  fake_source=lambda: sources.append(FakeSource()) or sources[-1])
    assert outcome.code == 0, outcome.text
    assert sources == [] and outcome.reports() == []
    text = outcome.text
    assert "nothing was sent" in text and "Cost cap: US$ 0.500000 per model run and per judge." in text
    for model in MODELS:
        assert f"| `{model}` | 36 |" in text
    # 8192 since #465: `e.g.` and `i.e.` are prose, no longer sent as longer protected markers.
    assert "| `ollama:qwen3:8b` | 36 | 8192 |" in text and "| 0.000000 | 0.000000 | 2026-11-21 |" in text
    assert "Total estimated cost: US$ 0." in text


def test_a_dry_run_says_an_unknown_price_is_unknown(isolated, no_network):
    outcome = run(isolated, "--dry-run", "--models", "anthropic:claude-unlisted-1")
    assert outcome.code == 0
    assert "| unknown | unknown | unknown |" in outcome.text and "its cost is unknown, never zero" in outcome.text


def test_the_cost_cap_stops_a_model_cleanly_and_no_call_passes_it(isolated, no_network):
    source = FakeSource()
    outcome = run(isolated, "--fake", "--max-cost", "0.0025", "--models", "anthropic:claude-haiku-5-5",
                  fake_source=lambda: source)
    assert outcome.code == 0, outcome.text
    [model] = outcome.data()["models"]
    statuses = [item["status"] for item in model["segments"]]
    translated = statuses.count("translated")
    assert 0 < translated < 36 and model["stopped_at_cost_cap"] is True
    assert statuses == ["translated"] * translated + ["cost_cap"] + ["not_run"] * (35 - translated)
    [fake_model] = source.models
    assert fake_model.requests == translated  # the refused call was never sent
    assert model["summary"]["cost_micro_usd"] <= 2500
    markdown = [path for path in outcome.reports() if path.suffix == ".md"][0].read_text(encoding="utf-8")
    assert f"stopped cleanly at US$ 0.002500 after {translated} of 36 segments" in markdown


def test_a_cap_without_a_known_price_is_refused_before_anything_is_prepared(isolated, no_network):
    source = FakeSource()
    outcome = run(isolated, "--fake", "--max-cost", "0.10", "--models", "anthropic:claude-unlisted-1",
                  fake_source=lambda: source)
    assert outcome.code == cli.EXIT_REFUSED
    assert "No price is known for anthropic:claude-unlisted-1" in outcome.text and "detail: price_unknown" in outcome.text
    assert source.models == [] and outcome.reports() == []


@pytest.mark.parametrize(("arguments", "message"), [
    (("--models", "qwen3"), "provider:model"),
    (("--models", "deepl:pro"), "unknown provider"),
    (("--models", "ollama:qwen3:8b", "ollama:qwen3:8b"), "listed twice"),
    (("--models", "anthropic:claude-haiku-5-5", "--max-cost", "lots"), "--max-cost"),
    (("--models", "anthropic:claude-haiku-5-5", "--effort", "extreme"), "--effort"),
])
def test_bad_arguments_stop_before_anything_runs(isolated, no_network, arguments, message):
    outcome = run(isolated, "--fake", *arguments)
    assert outcome.code == cli.EXIT_USAGE and message in outcome.text
