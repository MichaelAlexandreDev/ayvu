"""The MQM arithmetic on fixed judgements: weights, the score per 100 words, the mean over judges, the counts."""
from __future__ import annotations

import pytest

from benchmarks.harness.mqm import (
    SEVERITY_WEIGHTS, Judgement, model_quality, penalty, preference, score, segment_penalties,
)

KINDS = ("prose", "dialogue", "paragraph", "technical", "markup")


def _j(judge, segment, finding, severity=None, *, model="m", kind="prose", words=50, failure=None):
    return Judgement(judge, model, segment, kind, words, finding=finding, severity=severity, failure=failure)


def test_the_weights_are_the_standard_mqm_weights_and_none_costs_nothing():
    assert SEVERITY_WEIGHTS == {"minor": 1, "major": 5, "critical": 10}
    assert [penalty(_j("j", "s", finding, severity)) for finding, severity in (
        ("none", None), ("style", "minor"), ("omission", "major"), ("mistranslation", "critical"))] == [0, 1, 5, 10]
    assert penalty(_j("j", "s", None, failure="output_invalid")) == 0


def test_the_score_is_the_penalty_per_hundred_source_words_of_the_judged_segments():
    judgements = [_j("j", "s1", "omission", "major", words=40), _j("j", "s2", "none", words=60),
                  _j("j", "s3", None, failure="refusal", words=1000)]  # a failure judges nothing and adds no words
    assert score(judgements) == pytest.approx(5.0)
    assert score([_j("j", "s1", None, failure="refusal")]) is None and score([]) is None


def test_a_model_score_is_the_mean_of_its_judges_and_counts_findings_by_category_and_severity():
    judgements = [
        _j("a", "s1", "mistranslation", "critical", words=100), _j("a", "s2", "none", words=100),
        _j("b", "s1", "fluency", "minor", words=100), _j("b", "s2", "none", words=100),
        _j("b", "s3", None, failure="cost_budget_reached", kind="dialogue"),
        _j("a", "s1", "style", "minor", model="other", words=100),
    ]
    quality = model_quality("m", ("a", "b"), judgements, KINDS)
    assert quality.by_judge == {"a": pytest.approx(5.0), "b": pytest.approx(0.5)}
    assert quality.score == pytest.approx(2.75)
    assert quality.by_kind == {"prose": pytest.approx(2.75)}  # nothing of dialogue was judged
    assert (quality.judged, quality.judgements, quality.failures) == (2, 5, 1)
    assert quality.categories["mistranslation"] == 1 and quality.categories["fluency"] == 1
    assert quality.categories["none"] == 2 and quality.categories["style"] == 0
    assert quality.severities == {"minor": 1, "major": 0, "critical": 1}


def test_a_model_without_judges_has_no_score():
    quality = model_quality("m", (), [], KINDS)
    assert quality.score is None and quality.judged == 0 and quality.by_kind == {}


def test_a_segment_penalty_is_the_mean_over_its_judges_and_the_lower_penalty_is_preferred():
    penalties = segment_penalties([_j("a", "s1", "omission", "major"), _j("b", "s1", "none"),
                                   _j("a", "s1", "none", model="n"), _j("a", "s2", None, failure="refusal")])
    assert penalties == {("m", "s1"): 2.5, ("n", "s1"): 0.0}
    assert preference(0.0, 2.5) == "A" and preference(5, 1) == "B" and preference(1, 1) == "tie"
    assert preference(None, 1) is None
