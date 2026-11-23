"""Pure metrics over one model's segment results: percentiles, glossary adherence, cost and the summary row.

Nothing here calls a provider or reads a file, so every number in a report can be checked from its inputs.
An unknown value stays ``None`` and is shown as unknown; it is never counted as zero.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from decimal import Decimal

from .chrf import corpus_chrf

TRANSLATED = "translated"
FAILED = "failed"
COST_CAP = "cost_cap"
NOT_RUN = "not_run"


def percentile(values: list[float], fraction: float) -> float | None:
    """Linear interpolation between the closest ranks (numpy's default); ``None`` for no values."""
    if not values:
        return None
    if not 0 <= fraction <= 1:
        raise ValueError("fraction must be between 0 and 1")
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower, upper = math.floor(position), math.ceil(position)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def _term_pattern(term: str) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)" + re.escape(term.casefold()) + r"(?!\w)")


@dataclass(frozen=True)
class Adherence:
    """Required terms that must appear and forbidden terms that must not, matched as whole words, ignoring case."""

    missing: tuple[str, ...] = ()
    found_forbidden: tuple[str, ...] = ()
    checks: int = 0

    @property
    def passed(self) -> int:
        return self.checks - len(self.missing) - len(self.found_forbidden)


def glossary_adherence(text: str, required: tuple[str, ...], forbidden: tuple[str, ...]) -> Adherence:
    folded = text.casefold()
    missing = tuple(term for term in required if not _term_pattern(term).search(folded))
    found = tuple(term for term in forbidden if _term_pattern(term).search(folded))
    return Adherence(missing, found, len(required) + len(forbidden))


def sum_known(values: list[int | None]) -> int | None:
    """A total is unknown as soon as one of its parts is."""
    return None if any(value is None for value in values) else sum(values)  # type: ignore[arg-type]


def usd(micro_usd: int | None) -> str:
    """Micro-dollars as dollars, with every digit; ``unknown`` when the cost is not known."""
    if micro_usd is None:
        return "unknown"
    return f"{Decimal(micro_usd) / Decimal(1_000_000):.6f}"


@dataclass
class SegmentResult:
    """One segment through one model. ``raw_text`` is the provider's output before Ayvu's glossary step."""

    segment_id: str
    kind: str
    status: str
    failure: str | None = None
    strict_pass: bool | None = None
    recovered: bool = False
    calls: int = 0
    latency_ms: float | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_micro_usd: int | None = None
    output_html: str | None = None
    output_text: str | None = None
    raw_text: str | None = None
    reference: str | None = None
    chrf: float | None = None
    glossary_provider: Adherence | None = None
    glossary_final: Adherence | None = None
    request_sha256: str | None = None
    reused_from: str | None = None  # the earlier run whose answer was reused; it was not sent again



@dataclass(frozen=True)
class Summary:
    segments: int
    translated: int
    failed: int
    not_run: int
    strict_passed: int
    strict_attempted: int
    chrf: float | None
    chrf_segments: int
    glossary_provider: tuple[int, int]
    glossary_final: tuple[int, int]
    p50_ms: float | None
    p95_ms: float | None
    input_tokens: int | None
    output_tokens: int | None
    cost_micro_usd: int | None
    reused: int = 0
    reused_input_tokens: int | None = 0
    reused_output_tokens: int | None = 0
    reused_cost_micro_usd: int | None = 0

    @property
    def strict_rate(self) -> float | None:
        return None if self.strict_attempted == 0 else self.strict_passed / self.strict_attempted


def _adherence_total(items: list[Adherence | None]) -> tuple[int, int]:
    known = [item for item in items if item is not None]
    return sum(item.passed for item in known), sum(item.checks for item in known)


def summarize(results: list[SegmentResult]) -> Summary:
    """chrF++ is the corpus score over translated segments that have a reference; latency is over translated ones.

    The strict-check rate counts every segment a provider was asked for, translated or failed; a segment
    the cost cap stopped, or never reached, is not counted. Tokens and cost are this run's new calls; a
    reused segment's earlier tokens and cost are summed apart, so they are never paid for twice.
    """
    translated = [item for item in results if item.status == TRANSLATED]
    attempted = [item for item in results if item.status in (TRANSLATED, FAILED)]
    scored = [(item.output_text or "", item.reference) for item in translated if item.reference is not None]
    latencies = [item.latency_ms for item in translated if item.latency_ms is not None]
    sent = [item for item in results if item.calls > 0 and item.reused_from is None]
    reused = [item for item in results if item.reused_from is not None]
    return Summary(
        len(results), len(translated), sum(1 for item in results if item.status == FAILED),
        sum(1 for item in results if item.status in (NOT_RUN, COST_CAP)),
        sum(1 for item in attempted if item.strict_pass), len(attempted),
        corpus_chrf(scored), len(scored),  # type: ignore[arg-type]
        _adherence_total([item.glossary_provider for item in translated]),
        _adherence_total([item.glossary_final for item in translated]),
        percentile(latencies, 0.5), percentile(latencies, 0.95),
        sum_known([item.input_tokens for item in sent]), sum_known([item.output_tokens for item in sent]),
        sum_known([item.cost_micro_usd for item in sent]), len(reused),
        sum_known([item.input_tokens for item in reused]), sum_known([item.output_tokens for item in reused]),
        sum_known([item.cost_micro_usd for item in reused]))
