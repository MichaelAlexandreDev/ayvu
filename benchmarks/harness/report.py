"""The run's report: a Markdown page for people and a JSON file with every per-segment result.

Both are written from the run's own records, field by field; nothing from the environment is copied in,
so a report never holds a credential. Corpus text is public domain or project-authored, so outputs and
references are included. Version 2 adds the MQM judges, reuse, the European Portuguese markers and the
per-book pass, and records each request's SHA-256 and the glossary's, so a later run can reuse its answers.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from .corpus import Corpus
from .execution import ModelRun
from .metrics import TRANSLATED, Summary, summarize, usd
from .ptpt import count_markers
from .report_quality import Evaluation, batched_labels, batched_markdown, quality_data, quality_markdown, segment_mqm

REPORT_SCHEMA = "ayvu-provider-evaluation"
REPORT_VERSION = 2
# Batching and schema versions are in the JSON; the Markdown table shows what changes how a model writes.
_PLUMBING = ("batch_", "llm_core_version", "output_schema_revision")


@dataclass(frozen=True)
class RunInfo:
    run_id: str
    date: str  # UTC, ISO 8601
    mode: str  # "real" or "fake"
    harness_revision: int
    price_table_version: str
    max_cost_micro_usd: int | None
    network_policy: str
    ayvu_version: str
    ayvu_commit: str
    segment_filter: tuple[str, ...] | None = None  # ``--segments``: only these ran
    segment_timeout: float | None = None


def _cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _number(value: float | None, digits: int = 1) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def _ratio(passed: int, total: int) -> str:
    return "n/a" if total == 0 else f"{passed}/{total} ({100 * passed / total:.0f}%)"


def identity(run: ModelRun) -> dict:
    """What produced the outputs, as the provider served it, and what was asked of it."""
    prepared = run.prepared
    settings = prepared.settings
    price = prepared.price
    return {
        "spec": prepared.spec.label,
        "producer": asdict(prepared.producer),
        "prompt_revision": None if settings is None else settings.prompt.revision,
        "prompt_digest": None if settings is None else settings.prompt.digest,
        "generation_parameters": None if settings is None else [
            [key, kind, value] for key, kind, value in settings.semantics().generation_parameters],
        "price": None if price is None else {"version": price.version, "source": price.source.value,
                                             "input": str(price.price.input), "output": str(price.price.output),
                                             "cached_input": str(price.price.cached_input)},
        "network_policy": prepared.network_policy,
        "consent": prepared.consent,
        "notes": list(prepared.notes),
    }


def _summary_dict(summary: Summary) -> dict:
    data = asdict(summary)
    data["strict_rate"] = summary.strict_rate
    return data


def _markers(run: ModelRun):
    return count_markers([item.output_text or "" for item in run.results if item.status == TRANSLATED])


def report_data(info: RunInfo, corpus: Corpus, runs: list[ModelRun], evaluation: Evaluation | None = None) -> dict:
    evaluation = evaluation or Evaluation()
    return {
        "schema": REPORT_SCHEMA, "version": REPORT_VERSION, "run": asdict(info),
        "corpus": {"id": corpus.corpus_id, "sha256": corpus.sha256, "glossary_sha256": corpus.glossary_sha256,
                   "segments": len(corpus.segments), "corpus_segments": corpus.total_segments or len(corpus.segments),
                   "source": corpus.source, "target": corpus.target_variant,
                   "references": len(corpus.references), "draft_references": corpus.draft_references},
        "models": [{"identity": identity(run), "summary": _summary_dict(summarize(run.results)),
                    "pt_pt_markers": asdict(_markers(run)),
                    "wall_seconds": run.wall_seconds, "stopped_at_cost_cap": run.stopped_at_cap,
                    "segments": [asdict(result) for result in run.results]} for run in runs],
        **quality_data(evaluation, [run.prepared.spec.label for run in runs] + batched_labels(evaluation)),
    }


def _warnings(info: RunInfo, corpus: Corpus, runs: list[ModelRun], evaluation: Evaluation) -> list[str]:
    lines = [f"> **Note.** {note}" for note in evaluation.notes]
    if info.mode != "real":
        lines.append("> **Fake providers.** This is a rehearsal: no provider was contacted, and no number here "
                     "is a measurement.")
    if corpus.draft_references:
        lines.append(f"> **Draft references.** {corpus.draft_references} of {len(corpus.references)} reference "
                     "translations are still `draft`; chrF++ is provisional until the owner reviews them.")
    for run in runs:
        if run.stopped_at_cap:
            done = sum(1 for result in run.results if result.status not in ("not_run", "cost_cap"))
            lines.append(f"> **Cost cap reached** for `{run.prepared.spec.label}`: the run stopped cleanly at "
                         f"US$ {usd(info.max_cost_micro_usd)} after {done} of {len(run.results)} segments.")
    for judge in evaluation.judges:
        if judge.stopped_at_cap:
            lines.append(f"> **Cost cap reached** for the judge `{judge.spec.label}`: the calls past its cap were "
                         "never sent, and the segments they held are not judged.")
    return lines


def _configuration(info: RunInfo, corpus: Corpus) -> list[str]:
    cap = "none" if info.max_cost_micro_usd is None else f"US$ {usd(info.max_cost_micro_usd)} per model run"
    run = f"{len(corpus.segments)} segments" if info.segment_filter is None else (
        f"{len(corpus.segments)} of {corpus.total_segments} segments ({', '.join(info.segment_filter)})")
    rows = [("Date (UTC)", info.date), ("Run id", info.run_id), ("Mode", info.mode),
            ("Corpus", f"{corpus.corpus_id}, {run}, sha256 `{corpus.sha256}`"),
            ("Language pair", f"{corpus.source} → {corpus.target_variant}"),
            ("References", f"{len(corpus.references)} ({corpus.draft_references} draft)"),
            ("Price table", info.price_table_version), ("Cost cap", cap), ("Network policy", info.network_policy),
            ("Segment timeout", "none" if info.segment_timeout is None else f"{info.segment_timeout:g} s"),
            ("Harness revision", str(info.harness_revision)),
            ("Ayvu", f"{info.ayvu_version} (commit `{info.ayvu_commit}`)")]
    return [*_header("Field", "Value"), *(_row(key, _cell(value)) for key, value in rows)]


def _row(*cells: object) -> str:
    return "| " + " | ".join(str(cell) for cell in cells) + " |"


def _header(*names: str) -> list[str]:
    return [_row(*names), _row(*("---" for _ in names))]


def _known(value: int | None, unknown: str = "unknown") -> str:
    return unknown if value is None else str(value)


def _models(runs: list[ModelRun]) -> list[str]:
    lines = _header("Model", "Producer (as served)", "Adapter", "Prompt", "Decoding",
                    "Price in/out (US$ per M tokens)", "Consent")
    for run in runs:
        data = identity(run)
        producer, price, consent = data["producer"], data["price"], data["consent"]
        prompt = "n/a" if data["prompt_revision"] is None else (
            f"v{data['prompt_revision']} `{data['prompt_digest'][:12]}`")
        decoding = "n/a" if data["generation_parameters"] is None else ", ".join(
            f"{key}={value}" for key, _kind, value in data["generation_parameters"] if not key.startswith(_PLUMBING))
        lines.append(_row(f"`{data['spec']}`", f"`{producer['provider']}` / `{producer['model']}`", producer["adapter"],
                          prompt, _cell(decoding),
                          "unknown" if price is None else f"{price['input']} / {price['output']}",
                          "not needed" if consent is None else f"{consent['text_version']} at {consent['given_at']}"))
    return lines


def _summary(runs: list[ModelRun]) -> list[str]:
    lines = _header("Model", "Translated", "Strict check", "Glossary, provider", "Glossary, final",
                    "pt-PT markers (strong/weak)", "chrF++ (n)", "p50 ms", "p95 ms", "Wall s", "Tokens in",
                    "Tokens out", "Cost US$", "Reused", "Reused tokens in/out", "Reused cost US$")
    for run in runs:
        s, markers = summarize(run.results), _markers(run)
        lines.append(_row(f"`{run.prepared.spec.label}`", f"{s.translated}/{s.segments}",
                          _ratio(s.strict_passed, s.strict_attempted), _ratio(*s.glossary_provider),
                          _ratio(*s.glossary_final), f"{markers.strong}/{markers.weak}",
                          f"{_number(s.chrf)} ({s.chrf_segments})", _number(s.p50_ms, 0),
                          _number(s.p95_ms, 0), _number(run.wall_seconds, 2), _known(s.input_tokens),
                          _known(s.output_tokens), usd(s.cost_micro_usd), s.reused,
                          f"{_known(s.reused_input_tokens)}/{_known(s.reused_output_tokens)}",
                          usd(s.reused_cost_micro_usd)))
    return lines


def _segments(run: ModelRun, findings: dict[tuple[str, str], str]) -> list[str]:
    label = run.prepared.spec.label
    lines = [f"### `{label}`", "",
             *_header("Segment", "Kind", "Status", "Strict", "MQM findings", "chrF++", "Glossary", "Calls", "ms",
                      "Tokens in/out", "Cost US$", "Output")]
    for r in run.results:
        status = r.status if r.failure is None else f"{r.status} ({r.failure})"
        status += "" if r.reused_from is None else f", reused from {r.reused_from}"
        strict = "n/a" if r.strict_pass is None else ("pass" if r.strict_pass else "fail")
        glossary = "n/a" if r.glossary_final is None or r.glossary_provider is None else (
            f"{r.glossary_provider.passed}/{r.glossary_provider.checks} → "
            f"{r.glossary_final.passed}/{r.glossary_final.checks}")
        lines.append(_row(r.segment_id, r.kind, _cell(status), strict, _cell(findings.get((label, r.segment_id), "n/a")),
                          _number(r.chrf), glossary, r.calls,
                          _number(r.latency_ms, 0), f"{_known(r.input_tokens, '?')}/{_known(r.output_tokens, '?')}",
                          usd(r.cost_micro_usd), _cell(r.output_text or "")))
    return [*lines, ""]


def render_markdown(info: RunInfo, corpus: Corpus, runs: list[ModelRun], evaluation: Evaluation | None = None) -> str:
    evaluation = evaluation or Evaluation()
    labels = [run.prepared.spec.label for run in runs]
    lines = [f"# Provider evaluation, {info.date[:10]} (run {info.run_id})", "",
             *_warnings(info, corpus, runs, evaluation), "", "## Configuration", "", *_configuration(info, corpus), "",
             "## Models", "", *_models(runs), "", *quality_markdown(evaluation, labels), "## Summary", "",
             "The strict check is Ayvu's own result check on the provider's first answer. Glossary counts are passed "
             "checks of required and forbidden terms, on the provider's output and after Ayvu's glossary step. "
             "pt-PT markers count European Portuguese words and constructions in the outputs (`harness/ptpt.py`); "
             "weak ones also occur in formal Brazilian writing. chrF++ (sacrebleu-compatible, character 6-grams and "
             "word bigrams, beta 2), a secondary measure, covers translated segments with a reference. Latency is per "
             "segment, over translated segments, reused ones included. Tokens and cost are this run's new calls; a "
             "reused segment's earlier tokens and cost are shown apart.", "",
             *_summary(runs), "", *batched_markdown(evaluation), "## Per-segment results", ""]
    findings = segment_mqm(evaluation)
    for run in runs:
        lines += _segments(run, findings)
    return "\n".join(lines).rstrip() + "\n"


def report_stem(info: RunInfo) -> str:
    """``<date>-<run id>``; a rehearsal's ends in ``-fake``, so it is never mistaken for a measurement."""
    return f"{info.date[:10]}-{info.run_id}" + ("" if info.mode == "real" else "-fake")


def write_report(directory: Path, info: RunInfo, corpus: Corpus, runs: list[ModelRun],
                 evaluation: Evaluation | None = None) -> tuple[Path, Path]:
    """``<stem>.md`` and ``<stem>.json``."""
    directory.mkdir(parents=True, exist_ok=True)
    stem = report_stem(info)
    markdown, data = directory / f"{stem}.md", directory / f"{stem}.json"
    markdown.write_text(render_markdown(info, corpus, runs, evaluation), encoding="utf-8")
    data.write_text(json.dumps(report_data(info, corpus, runs, evaluation), ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
    return markdown, data
