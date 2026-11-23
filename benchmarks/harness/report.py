"""The run's report: a Markdown page for people and a JSON file with every per-segment result.

Both are written from the run's own records, field by field; nothing from the environment is copied in,
so a report never holds a credential. Corpus text is public domain or project-authored, so outputs and
references are included.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from .corpus import Corpus
from .execution import ModelRun
from .metrics import Summary, summarize, usd

REPORT_SCHEMA = "ayvu-provider-evaluation"
REPORT_VERSION = 1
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


def report_data(info: RunInfo, corpus: Corpus, runs: list[ModelRun]) -> dict:
    return {
        "schema": REPORT_SCHEMA, "version": REPORT_VERSION, "run": asdict(info),
        "corpus": {"id": corpus.corpus_id, "sha256": corpus.sha256, "segments": len(corpus.segments),
                   "source": corpus.source, "target": corpus.target_variant,
                   "references": len(corpus.references), "draft_references": corpus.draft_references},
        "models": [{"identity": identity(run), "summary": _summary_dict(summarize(run.results)),
                    "wall_seconds": run.wall_seconds, "stopped_at_cost_cap": run.stopped_at_cap,
                    "segments": [asdict(result) for result in run.results]} for run in runs],
    }


def _warnings(info: RunInfo, corpus: Corpus, runs: list[ModelRun]) -> list[str]:
    lines = []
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
    return lines


def _configuration(info: RunInfo, corpus: Corpus) -> list[str]:
    cap = "none" if info.max_cost_micro_usd is None else f"US$ {usd(info.max_cost_micro_usd)} per model run"
    rows = [("Date (UTC)", info.date), ("Run id", info.run_id), ("Mode", info.mode),
            ("Corpus", f"{corpus.corpus_id}, {len(corpus.segments)} segments, sha256 `{corpus.sha256}`"),
            ("Language pair", f"{corpus.source} → {corpus.target_variant}"),
            ("References", f"{len(corpus.references)} ({corpus.draft_references} draft)"),
            ("Price table", info.price_table_version), ("Cost cap", cap), ("Network policy", info.network_policy),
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
    lines = _header("Model", "Translated", "Strict check", "chrF++ (n)", "Glossary, provider", "Glossary, final",
                    "p50 ms", "p95 ms", "Wall s", "Tokens in", "Tokens out", "Cost US$")
    for run in runs:
        s = summarize(run.results)
        lines.append(_row(f"`{run.prepared.spec.label}`", f"{s.translated}/{s.segments}",
                          _ratio(s.strict_passed, s.strict_attempted), f"{_number(s.chrf)} ({s.chrf_segments})",
                          _ratio(*s.glossary_provider), _ratio(*s.glossary_final), _number(s.p50_ms, 0),
                          _number(s.p95_ms, 0), _number(run.wall_seconds, 2), _known(s.input_tokens),
                          _known(s.output_tokens), usd(s.cost_micro_usd)))
    return lines


def _segments(run: ModelRun) -> list[str]:
    lines = [f"### `{run.prepared.spec.label}`", "",
             *_header("Segment", "Kind", "Status", "Strict", "chrF++", "Glossary", "Calls", "ms", "Tokens in/out",
                      "Cost US$", "Output")]
    for r in run.results:
        status = r.status if r.failure is None else f"{r.status} ({r.failure})"
        strict = "n/a" if r.strict_pass is None else ("pass" if r.strict_pass else "fail")
        glossary = "n/a" if r.glossary_final is None or r.glossary_provider is None else (
            f"{r.glossary_provider.passed}/{r.glossary_provider.checks} → "
            f"{r.glossary_final.passed}/{r.glossary_final.checks}")
        lines.append(_row(r.segment_id, r.kind, _cell(status), strict, _number(r.chrf), glossary, r.calls,
                          _number(r.latency_ms, 0), f"{_known(r.input_tokens, '?')}/{_known(r.output_tokens, '?')}",
                          usd(r.cost_micro_usd), _cell(r.output_text or "")))
    return [*lines, ""]


def render_markdown(info: RunInfo, corpus: Corpus, runs: list[ModelRun]) -> str:
    lines = [f"# Provider evaluation, {info.date[:10]} (run {info.run_id})", "", *_warnings(info, corpus, runs), "",
             "## Configuration", "", *_configuration(info, corpus), "", "## Models", "", *_models(runs), "",
             "## Summary", "",
             "The strict check is Ayvu's own result check on the provider's first answer. Glossary counts are passed "
             "checks of required and forbidden terms, on the provider's output and after Ayvu's glossary step. "
             "chrF++ (sacrebleu-compatible, character 6-grams and word bigrams, beta 2) covers translated "
             "segments with a reference. Latency is per segment, over translated segments.", "",
             *_summary(runs), "", "## Per-segment results", ""]
    for run in runs:
        lines += _segments(run)
    return "\n".join(lines).rstrip() + "\n"


def write_report(directory: Path, info: RunInfo, corpus: Corpus, runs: list[ModelRun]) -> tuple[Path, Path]:
    """``<date>-<run id>.md`` and ``.json``; a rehearsal's names end in ``-fake``, so it is never mistaken for one."""
    directory.mkdir(parents=True, exist_ok=True)
    stem = f"{info.date[:10]}-{info.run_id}" + ("" if info.mode == "real" else "-fake")
    markdown, data = directory / f"{stem}.md", directory / f"{stem}.json"
    markdown.write_text(render_markdown(info, corpus, runs), encoding="utf-8")
    data.write_text(json.dumps(report_data(info, corpus, runs), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return markdown, data
