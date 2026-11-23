"""The report writer, on fixed fake results: its names, tables, warnings and the absence of any credential."""
from __future__ import annotations

import json
from decimal import Decimal

from ayvu.provenance import ProducerIdentity
from ayvu.providers import ModelPrice, PriceSource, ResolvedPrice
from ayvu.providers.llm import LlmSettings
from ayvu.translation import RunMeter
from benchmarks.harness.corpus import load_corpus
from benchmarks.harness.execution import ModelRun
from benchmarks.harness.metrics import COST_CAP, NOT_RUN, TRANSLATED, Adherence, SegmentResult
from benchmarks.harness.report import REPORT_SCHEMA, RunInfo, render_markdown, report_data, write_report
from benchmarks.harness.sources import ModelSpec, PreparedModel
from tests.benchmarks.bench_support import CORPUS, authored, write_corpus

SECRET = "sk-test-SECRET-0000"
PRICE = ResolvedPrice(ModelPrice(Decimal("0.10"), Decimal("0.50")), PriceSource.TABLE, "2026-11-21")


def _info(mode="real", cap=500_000):
    return RunInfo("abc12345", "2026-11-22T10:00:00+00:00", mode, 1, "2026-11-21", cap, "remote", "0.0.1", "deadbeef0000")


def _run(spec="anthropic:claude-haiku-5-5", *, stopped=False, consent=None):
    parsed = ModelSpec.parse(spec)
    producer = ProducerIdentity("anthropic", "declared:claude-haiku-5-5", "anthropic_messages@1", "llm_core@1")
    prepared = PreparedModel(parsed, object(), producer, LlmSettings(), PRICE, RunMeter("anthropic", parsed.model, PRICE),
                             consent=consent, network_policy="remote")
    results = [
        SegmentResult("lit-07", "prose", TRANSLATED, strict_pass=True, calls=1, latency_ms=812.0, input_tokens=300,
                      output_tokens=40, cost_micro_usd=50, output_text="Para Sherlock Holmes, ela | é sempre a mulher.",
                      reference="Para Sherlock Holmes, ela é sempre a mulher.", chrf=97.5,
                      glossary_provider=Adherence((), (), 1), glossary_final=Adherence((), (), 1)),
        SegmentResult("mkp-01", "markup", COST_CAP if stopped else TRANSLATED, failure="cost_budget_reached" if stopped else None,
                      calls=0 if stopped else 1, input_tokens=0, output_tokens=0, cost_micro_usd=0),
        SegmentResult("mkp-02", "markup", NOT_RUN if stopped else TRANSLATED, calls=0, input_tokens=None,
                      output_tokens=None, cost_micro_usd=None),
    ]
    return ModelRun(prepared, results, wall_seconds=2.5, stopped_at_cap=stopped)


def test_markdown_has_configuration_models_summary_and_segments():
    corpus = load_corpus(CORPUS)
    consent = {"provider": "anthropic", "hosts": ["api.anthropic.com"], "retention_claim": "x",
               "text_version": "remote-egress-v1", "given_at": "2026-11-22T10:00:00+00:00"}
    text = render_markdown(_info(), corpus, [_run(consent=consent)])
    assert text.startswith("# Provider evaluation, 2026-11-22 (run abc12345)")
    assert f"sha256 `{corpus.sha256}`" in text and "| Price table | 2026-11-21 |" in text
    assert "| Cost cap | US$ 0.500000 per model run |" in text
    assert "`anthropic` / `declared:claude-haiku-5-5`" in text and "remote-egress-v1 at 2026-11-22" in text
    assert "decoding_max_output_tokens=4096" in text and "batch_max_units" not in text.split("## Summary")[0]
    assert "| `anthropic:claude-haiku-5-5` | 3/3 | 1/3 (33%) |" in text
    assert "| 812 | 300/40 | 0.000050 |" in text
    assert "ela \\| é sempre" in text  # a pipe inside an output never breaks the table
    assert "**Draft references.**" not in text  # the shipped references were reviewed on 2026-11-23
    assert "Fake providers" not in text and "Cost cap reached" not in text


def test_a_stopped_run_and_a_fake_run_say_so():
    text = render_markdown(_info(mode="fake"), load_corpus(CORPUS), [_run(stopped=True)])
    assert "**Fake providers.**" in text
    assert "**Cost cap reached** for `anthropic:claude-haiku-5-5`: the run stopped cleanly at US$ 0.500000 after 1 of 3" in text
    assert "| mkp-01 | markup | cost_cap (cost_budget_reached) | n/a |" in text


def test_json_holds_every_segment_and_the_run_identity():
    data = report_data(_info(), load_corpus(CORPUS), [_run(stopped=True)])
    assert data["schema"] == REPORT_SCHEMA and data["run"]["price_table_version"] == "2026-11-21"
    assert data["corpus"]["draft_references"] == 0
    [model] = data["models"]
    assert model["identity"]["producer"]["model"] == "declared:claude-haiku-5-5"
    assert model["identity"]["prompt_revision"] == 3 and len(model["identity"]["prompt_digest"]) == 64  # v3 since #419
    assert model["identity"]["price"] == {"version": "2026-11-21", "source": "table", "input": "0.10",
                                          "output": "0.50", "cached_input": "0"}
    assert model["stopped_at_cost_cap"] is True
    assert [item["status"] for item in model["segments"]] == ["translated", "cost_cap", "not_run"]
    assert model["summary"]["cost_micro_usd"] == 50 and model["summary"]["strict_attempted"] == 1


def test_files_are_named_by_date_and_run_and_never_hold_a_credential(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", SECRET)
    corpus = load_corpus(CORPUS)
    markdown, data = write_report(tmp_path, _info(), corpus, [_run()])
    assert (markdown.name, data.name) == ("2026-11-22-abc12345.md", "2026-11-22-abc12345.json")
    fake_markdown, _ = write_report(tmp_path, _info(mode="fake"), corpus, [_run()])
    assert fake_markdown.name == "2026-11-22-abc12345-fake.md"
    for path in tmp_path.iterdir():
        assert SECRET not in path.read_text(encoding="utf-8")
    json.loads(data.read_text(encoding="utf-8"))


def test_a_draft_reference_makes_the_report_call_chrf_provisional(tmp_path):
    reference = {"text": "Uma frase.", "status": "draft"}
    corpus = load_corpus(write_corpus(tmp_path / "corpus", [authored("a-01", "<p>A sentence.</p>", reference=reference)]))
    text = render_markdown(_info(), corpus, [])
    assert "**Draft references.** 1 of 1" in text
    assert report_data(_info(), corpus, [])["corpus"]["draft_references"] == 1


def test_version_2_records_what_a_later_run_needs_to_reuse_and_the_new_measures():
    corpus = load_corpus(CORPUS)
    run = _run()
    run.results[0].output_text = "O facto é que o utilizador saiu. Diga-me."
    run.results[0].request_sha256 = "a" * 64
    run.results[1].reused_from, run.results[1].cost_micro_usd = "old12345", 70
    data = report_data(_info(), corpus, [run])
    assert data["version"] == 2 and data["corpus"]["glossary_sha256"] == corpus.glossary_sha256
    [model] = data["models"]
    assert model["segments"][0]["request_sha256"] == "a" * 64 and model["segments"][1]["reused_from"] == "old12345"
    assert model["pt_pt_markers"]["strong"] == 2 and model["pt_pt_markers"]["weak"] == 1
    assert model["summary"]["reused"] == 1 and model["summary"]["reused_cost_micro_usd"] == 70
    assert model["summary"]["cost_micro_usd"] == 50  # the reused segment's earlier cost is not this run's
    assert data["judges"] == [] and data["judgements"] == [] and data["batched"] == []
    text = render_markdown(_info(), corpus, [run])
    assert "No judge ran (`--judges`)" in text and text.index("## Quality (MQM)") < text.index("## Summary")
    assert "| 2/1 |" in text and "| mkp-01 | markup | translated, reused from old12345 |" in text
