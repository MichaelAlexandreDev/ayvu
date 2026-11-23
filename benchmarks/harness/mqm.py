"""The MQM score of the judges' findings: pure arithmetic, so every number of a report can be checked by hand.

The judge is Ayvu's LLM review (#384), whose answer has exactly one finding per segment: ``none`` or one of
the MQM categories (mistranslation, omission, addition, terminology, fluency, style) with a severity. So a
segment counts the one finding the judge gave, which the review prompt makes its most important one; a
segment with several errors is under-counted, never over-counted.

- A segment's penalty is its severity's weight: minor 1, major 5, critical 10 (the standard MQM weights);
  ``none`` is 0.
- A judge's score of a model is the sum of its penalties per 100 source words of the segments it judged.
- A model's score is the mean of its judges' scores; a segment's penalty for one model is the mean over the
  judges that judged it. Lower is better.
- A judge failure (a refusal, an invalid answer, the cost cap) judges nothing and is counted apart.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

SEVERITY_WEIGHTS = {"minor": 1, "major": 5, "critical": 10}
CATEGORIES = ("mistranslation", "omission", "addition", "terminology", "fluency", "style")
NONE = "none"


@dataclass
class Judgement:
    """One judge's finding on one model's translation of one segment. ``finding`` is None when it failed."""

    judge: str
    model: str
    segment_id: str
    kind: str
    words: int
    finding: str | None = None
    severity: str | None = None
    reason: str | None = None
    failure: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_micro_usd: int | None = None

    @property
    def judged(self) -> bool:
        return self.finding is not None


def penalty(judgement: Judgement) -> int:
    if judgement.finding in (None, NONE):
        return 0
    return SEVERITY_WEIGHTS[judgement.severity]  # type: ignore[index]


def score(judgements: list[Judgement]) -> float | None:
    """Penalty per 100 source words over the judged segments; None when nothing was judged."""
    judged = [item for item in judgements if item.judged]
    words = sum(item.words for item in judged)
    if not judged or words == 0:
        return None
    return 100 * sum(penalty(item) for item in judged) / words


def _mean(values: list[float]) -> float | None:
    return None if not values else sum(values) / len(values)


@dataclass(frozen=True)
class ModelQuality:
    model: str
    judges: tuple[str, ...]
    score: float | None
    by_judge: dict[str, float | None]
    by_kind: dict[str, float | None]
    judged: int  # segments judged by at least one judge
    judgements: int
    failures: int
    categories: dict[str, int] = field(default_factory=dict)
    severities: dict[str, int] = field(default_factory=dict)


def _mean_over_judges(items: list[Judgement], judges: tuple[str, ...]) -> float | None:
    scores = [score([item for item in items if item.judge == judge]) for judge in judges]
    return _mean([value for value in scores if value is not None])


def model_quality(model: str, judges: tuple[str, ...], judgements: list[Judgement], kinds: tuple[str, ...]) -> ModelQuality:
    """Everything a report shows of one model's MQM: the mean over judges, overall and per segment kind."""
    mine = [item for item in judgements if item.model == model]
    judged = [item for item in mine if item.judged]
    by_kind = {kind: _mean_over_judges([item for item in mine if item.kind == kind], judges) for kind in kinds}
    categories = Counter(item.finding for item in judged)
    severities = Counter(item.severity for item in judged if item.finding != NONE)
    return ModelQuality(
        model, judges, _mean_over_judges(mine, judges),
        {judge: score([item for item in mine if item.judge == judge]) for judge in judges},
        {kind: value for kind, value in by_kind.items() if any(item.kind == kind for item in judged)},
        len({item.segment_id for item in judged}), len(mine), sum(1 for item in mine if not item.judged),
        {name: categories.get(name, 0) for name in (*CATEGORIES, NONE)},
        {name: severities.get(name, 0) for name in SEVERITY_WEIGHTS})


def segment_penalties(judgements: list[Judgement]) -> dict[tuple[str, str], float]:
    """(model, segment id) -> the mean penalty over the judges that judged it."""
    grouped: dict[tuple[str, str], list[int]] = {}
    for item in judgements:
        if item.judged:
            grouped.setdefault((item.model, item.segment_id), []).append(penalty(item))
    return {key: sum(values) / len(values) for key, values in grouped.items()}


def preference(penalty_a: float | None, penalty_b: float | None) -> str | None:
    """The judges' choice between two translations of one segment: the lower penalty, ``tie`` when equal."""
    if penalty_a is None or penalty_b is None:
        return None
    if penalty_a == penalty_b:
        return "tie"
    return "A" if penalty_a < penalty_b else "B"
