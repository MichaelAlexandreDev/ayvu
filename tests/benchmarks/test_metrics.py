"""The harness's pure metrics, on fixed fake results: percentiles, glossary adherence, cost and the summary."""
from __future__ import annotations

import pytest

from benchmarks.harness.metrics import (
    COST_CAP, FAILED, NOT_RUN, TRANSLATED, Adherence, SegmentResult, glossary_adherence, percentile, sum_known,
    summarize, usd,
)


def test_percentiles_interpolate_between_ranks():
    values = [40.0, 10.0, 30.0, 20.0]
    assert percentile(values, 0.5) == 25.0
    assert percentile(values, 0.95) == pytest.approx(38.5)
    assert percentile(values, 0) == 10.0 and percentile(values, 1) == 40.0
    assert percentile([7.0], 0.95) == 7.0
    assert percentile([], 0.5) is None
    with pytest.raises(ValueError):
        percentile(values, 1.5)


def test_glossary_terms_match_whole_words_ignoring_case():
    result = glossary_adherence("Abra um Pull Request no repositório; nada de solicitação de pull.",
                                ("pull request", "repositório", "branch"), ("solicitação de pull", "fork"))
    assert result.missing == ("branch",)
    assert result.found_forbidden == ("solicitação de pull",)
    assert (result.passed, result.checks) == (3, 5)
    assert glossary_adherence("as branches", ("branch",), ()).missing == ("branch",)
    assert glossary_adherence("anything", (), ()).checks == 0


def test_an_unknown_part_makes_a_total_unknown_and_is_never_shown_as_zero():
    assert sum_known([1, 2, 3]) == 6
    assert sum_known([1, None]) is None
    assert usd(None) == "unknown"
    assert usd(0) == "0.000000"
    assert usd(1519) == "0.001519"
    assert usd(2_500_000) == "2.500000"


def _result(segment_id, status, **values):
    defaults = {"calls": 1, "input_tokens": 100, "output_tokens": 20, "cost_micro_usd": 10}
    return SegmentResult(segment_id, "prose", status, **{**defaults, **values})


def test_summary_counts_each_status_once_and_scores_only_translated_references():
    results = [
        _result("a", TRANSLATED, strict_pass=True, latency_ms=10.0, output_text="o gato", reference="o gato",
                glossary_provider=Adherence(("x",), (), 2), glossary_final=Adherence((), (), 2)),
        _result("b", TRANSLATED, strict_pass=False, recovered=True, calls=3, latency_ms=30.0),
        _result("c", FAILED, failure="placeholder_mismatch", strict_pass=False, reference="nunca"),
        _result("d", COST_CAP, failure="cost_budget_reached", calls=0, input_tokens=0, output_tokens=0,
                cost_micro_usd=0),
        _result("e", NOT_RUN, calls=0, input_tokens=None, output_tokens=None, cost_micro_usd=None),
    ]
    summary = summarize(results)
    assert (summary.segments, summary.translated, summary.failed, summary.not_run) == (5, 2, 1, 2)
    assert (summary.strict_passed, summary.strict_attempted) == (1, 3)
    assert summary.strict_rate == pytest.approx(1 / 3)
    assert (summary.chrf, summary.chrf_segments) == (100.0, 1)
    assert summary.glossary_provider == (1, 2) and summary.glossary_final == (2, 2)
    assert (summary.p50_ms, summary.p95_ms) == (20.0, pytest.approx(29.0))
    # A segment that sent nothing adds nothing; it never turns the totals unknown.
    assert (summary.input_tokens, summary.output_tokens, summary.cost_micro_usd) == (300, 60, 30)


def test_an_unknown_price_keeps_the_cost_unknown():
    summary = summarize([_result("a", TRANSLATED, cost_micro_usd=None), _result("b", TRANSLATED)])
    assert summary.cost_micro_usd is None and summary.input_tokens == 200
