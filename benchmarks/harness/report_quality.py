"""The report's quality sections: the MQM judges and their findings, the per-book pass, and their JSON.

The MQM score comes first in a report, as the primary quality measure; chrF++ follows in the summary as a
secondary column. Every number here is computed by ``mqm.py`` from the judgements the JSON also holds.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from .batched import BatchedRun, book_label
from .corpus import KINDS
from .metrics import sum_known, usd
from .mqm import CATEGORIES, NONE, SEVERITY_WEIGHTS, Judgement, ModelQuality, model_quality
from .judge import judge_identity
from .sources import PreparedJudge


@dataclass
class Evaluation:
    """What a run adds to the per-segment results: judges, their judgements, the per-book pass and notes."""

    judges: list[PreparedJudge] = field(default_factory=list)
    judgements: list[Judgement] = field(default_factory=list)
    assignment: dict[str, tuple[str, ...]] = field(default_factory=dict)
    batched: list[BatchedRun] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def qualities(evaluation: Evaluation, labels: list[str]) -> dict[str, ModelQuality]:
    return {label: model_quality(label, evaluation.assignment.get(label, ()), evaluation.judgements, KINDS)
            for label in labels}


def _judge_cost(evaluation: Evaluation, judge: str) -> tuple[int, int | None, int | None, int | None]:
    mine = [item for item in evaluation.judgements if item.judge == judge]
    return (len(mine), sum_known([item.input_tokens for item in mine]), sum_known([item.output_tokens for item in mine]),
            sum_known([item.cost_micro_usd for item in mine]))


def quality_data(evaluation: Evaluation, labels: list[str]) -> dict:
    judges = []
    for judge in evaluation.judges:
        count, inputs, outputs, cost = _judge_cost(evaluation, judge.spec.label)
        judges.append({"identity": judge_identity(judge), "judgements": count, "input_tokens": inputs,
                       "output_tokens": outputs, "cost_micro_usd": cost})
    return {"judges": judges, "assignment": {key: list(value) for key, value in evaluation.assignment.items()},
            "mqm": {label: asdict(quality) for label, quality in qualities(evaluation, labels).items()},
            "judgements": [asdict(item) for item in evaluation.judgements],
            "batched": [asdict(item) for item in evaluation.batched], "notes": list(evaluation.notes)}


def _row(*cells: object) -> str:
    return "| " + " | ".join(str(cell) for cell in cells) + " |"


def _header(*names: str) -> list[str]:
    return [_row(*names), _row(*("---" for _ in names))]


def _score(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def _known(value: int | None) -> str:
    return "unknown" if value is None else str(value)


def _judges_table(evaluation: Evaluation) -> list[str]:
    lines = _header("Judge", "Producer (as served)", "Review prompt", "Price in/out (US$ per M tokens)", "Cap US$",
                    "Consent", "Judgements", "Tokens in", "Tokens out", "Cost US$")
    for judge in evaluation.judges:
        data = judge_identity(judge)
        count, inputs, outputs, cost = _judge_cost(evaluation, judge.spec.label)
        price, consent = data["price"], data["consent"]
        cap = "none" if data["max_cost_micro_usd"] is None else usd(data["max_cost_micro_usd"])
        stopped = " (stopped at the cap)" if judge.stopped_at_cap else ""
        lines.append(_row(f"`{judge.spec.label}`", f"`{data['producer']['provider']}` / `{data['producer']['model']}`",
                          f"v{data['prompt_revision']} `{data['prompt_digest'][:12]}`",
                          "unknown" if price is None else f"{price['input']} / {price['output']}", cap + stopped,
                          "not needed" if consent is None else f"{consent['text_version']} at {consent['given_at']}",
                          count, _known(inputs), _known(outputs), usd(cost)))
    return lines


def quality_markdown(evaluation: Evaluation, labels: list[str]) -> list[str]:
    if not evaluation.judges:
        return ["## Quality (MQM)", "", "No judge ran (`--judges`), so there is no MQM score in this report.", ""]
    found = qualities(evaluation, labels)
    kinds = [kind for kind in KINDS if any(kind in quality.by_kind for quality in found.values())]
    lines = ["## Quality (MQM)", "",
             "Each translation is reviewed by Ayvu's LLM review (AI-10) run by a model of another provider, which sees "
             "only the source and the translation. A segment's penalty is its finding's severity: minor 1, major 5, "
             "critical 10, none 0 (the review gives one finding per segment, its most important). The score is the "
             "penalty per 100 source words, the mean over the model's judges; lower is better.", "",
             *_header("Model", "Judges", "MQM / 100 words", *(f"MQM {kind}" for kind in kinds), "Judged",
                      "Minor", "Major", "Critical", "Judge failures")]
    for label in labels:
        quality = found[label]
        judges = ", ".join(f"`{judge}` {_score(quality.by_judge[judge])}" for judge in quality.judges) or "none"
        lines.append(_row(f"`{label}`", judges, _score(quality.score), *(_score(quality.by_kind.get(kind)) for kind in kinds),
                          quality.judged, *(quality.severities[name] for name in SEVERITY_WEIGHTS), quality.failures))
    lines += ["", "### Findings by category", "",
              "Counts over every judgement, so a model with two judges has two judgements per segment.", "",
              *_header("Model", *CATEGORIES, NONE)]
    for label in labels:
        lines.append(_row(f"`{label}`", *(found[label].categories[name] for name in (*CATEGORIES, NONE))))
    return [*lines, "", "### Judges", "", *_judges_table(evaluation), ""]


def batched_labels(evaluation: Evaluation) -> list[str]:
    """The labels the batched translations are judged under, in the pass's order."""
    return [book_label(run.model) for run in evaluation.batched if book_label(run.model) in evaluation.assignment]


def batched_markdown(evaluation: Evaluation) -> list[str]:
    if not evaluation.batched:
        return []
    found = qualities(evaluation, batched_labels(evaluation)) if evaluation.judges else {}
    lines = ["## Per book (`--batched`)", "",
             "The whole corpus in the LLM core's own batches (`execute_batch`, the model's batch policy), next to the "
             "per-segment default above. Ayvu's book pipeline sends one unit per request today, so this is what the "
             "core's batching would cost. Each segment then goes through the per-segment stages, answered from its "
             "batch; a request the batches did not hold is sent alone (single calls, whose cost is in the model's "
             "summary). With judges, the batched translations get their own MQM score, by the same judges.", "",
             *_header("Model", "Requests (planned)", "Translated", "Failed", "Single calls", "MQM / 100 words",
                      "Tokens in", "Tokens out", "Cost US$", "Wall s")]
    for run in evaluation.batched:
        if not run.applicable:
            lines.append(_row(f"`{run.model}`", "n/a (no batch)", *("n/a" for _ in range(8))))
            continue
        failed = f"{run.failed} ({', '.join(run.failures)})" if run.failures else str(run.failed)
        quality = found.get(book_label(run.model))
        lines.append(_row(f"`{run.model}`", run.batches, f"{run.translated}/{run.segments}", failed, run.single_calls,
                          "n/a" if quality is None else _score(quality.score), _known(run.input_tokens),
                          _known(run.output_tokens), usd(run.cost_micro_usd), f"{run.wall_seconds:.2f}"))
    return [*lines, ""]


def segment_mqm(evaluation: Evaluation) -> dict[tuple[str, str], str]:
    """(model, segment) -> each judge's finding, for the per-segment tables."""
    cells: dict[tuple[str, str], list[str]] = {}
    for item in evaluation.judgements:
        text = item.failure if not item.judged else (NONE if item.finding == NONE else f"{item.finding}/{item.severity}")
        cells.setdefault((item.model, item.segment_id), []).append(text or "failed")
    return {key: "; ".join(value) for key, value in cells.items()}
