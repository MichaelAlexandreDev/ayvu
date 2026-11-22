"""How an LLM review reads in the terminal and the Markdown report (#384): counts and codes, never book text."""
from __future__ import annotations

from .usage_report import budget_line, estimate_rows, usage_rows

FINDING_ORDER = ("mistranslation", "omission", "addition", "terminology", "fluency", "style", "none")
SEVERITY_ORDER = ("critical", "major", "minor", "")
NOTHING_APPLIED = ("Nothing was applied: the machine translation, the input package and every EPUB are unchanged. "
                   "To accept a suggestion, copy it into reviewed_text, mark the row reviewed, then run apply-review.")


def _finding_rows(counts) -> list[tuple[str, str]]:
    rows = []
    for finding in FINDING_ORDER:
        for severity in SEVERITY_ORDER:
            number = counts.findings.get((finding, severity), 0)
            if number:
                rows.append((f"Finding: {finding}" + (f" ({severity})" if severity else ""), str(number)))
    return rows


def review_rows(run) -> list[tuple[str, str]]:
    counts = run.counts
    rows = [("Reviewer", f"{run.provider}:{run.model}"), ("Output", str(run.output)),
            ("Units in the package", str(counts.units)),
            ("Reviewed", f"{counts.reviewed} ({counts.cached} from the cache)"),
            ("Skipped: already reviewed by a person", str(counts.skipped_reviewed)),
            ("Skipped: no visible text", str(counts.skipped_empty)),
            *_finding_rows(counts),
            ("Suggestions written", str(counts.suggestions)),
            ("Suggestions dropped (failed the strict check)", str(counts.dropped))]
    rows.extend((f"Not reviewed: {code}", str(number)) for code, number in sorted(counts.failures.items()))
    return rows + ([] if run.usage is None else usage_rows(run.usage))


def estimate_report_rows(run) -> list[tuple[str, str]]:
    rows = [("Reviewer", f"{run.provider}:{run.model}")]
    return rows + estimate_rows(run.estimate) + [("Requests sent", "0")]


def stopped_lines(run) -> list[str]:
    if run.stopped == "cost_budget_reached":
        lines = ["The LLM review stopped at its cost cap. Nothing was written.",
                 "The translation, the input package and every EPUB are unchanged. Reviews already paid for are "
                 "cached, so a run with a higher --max-cost continues without paying for them again."]
        return lines + ([] if run.usage is None else [budget_line(run.usage)])
    if run.stopped == "cancelled":
        return ["The LLM review was cancelled. Nothing was written."]
    return [f"No unit could be reviewed ({run.stopped}). Nothing was written.",
            "Check the reviewer, the network policy and the credential, then try again."]


def markdown(run) -> str:
    title = "# LLM review estimate" if run.estimate is not None else "# LLM review report"
    rows = estimate_report_rows(run) if run.estimate is not None else review_rows(run)
    lines = [title, "", *(f"- {name}: {value}" for name, value in rows)]
    if run.estimate is None:
        lines.extend(["", NOTHING_APPLIED])
    return "\n".join(lines) + "\n"
