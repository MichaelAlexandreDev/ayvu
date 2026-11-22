"""Values of the LLM review of a review package (#384): the units sent, what came back, and the counts.

Role E of the assistance authority (``PostEditCandidateGenerator``): a reviewer reads a unit's source and
machine translation and may propose a corrected translation. Its findings and suggestions are candidates
only; they land in a new version 3 package and never change the machine translation, the translation
cache, the input package or any EPUB. Text-bearing values have redacted representations.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Protocol

from ..providers.llm import GlossaryHint, ReviewAnswer
from .exchange_model import ReviewPackageRow

ASSISTANCE_ROLE = "PostEditCandidateGenerator"
STOP_CODES = frozenset(("cost_budget_reached", "cancelled_before_request"))


class AiReviewError(ValueError):
    """A bounded code; never a path, a value of the package or a provider's message."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class AiReviewStopped(AiReviewError):
    """The review stopped before its end (the cost cap, a cancellation). Nothing is written."""


@dataclass(frozen=True, repr=False)
class AiReviewUnit:
    """One unit sent to the reviewer. Texts carry the local tokens ``__AYVU_TAG_n__`` the translation used."""

    document_ref: str
    unit_id: str
    source: str
    translation: str
    glossary: tuple[GlossaryHint, ...] = ()
    context: tuple[tuple[str, str], ...] = ()

    def __repr__(self) -> str:
        return "AiReviewUnit(<redacted>)"


@dataclass(frozen=True, repr=False)
class AiReviewOutcome:
    """``answer`` is None exactly when ``failure`` names why. ``cached`` answers cost nothing."""

    answer: ReviewAnswer | None
    failure: str | None = None
    cached: bool = False

    def __post_init__(self) -> None:
        if (self.answer is None) == (self.failure is None):
            raise AiReviewError("invalid_review_outcome")

    def __repr__(self) -> str:
        return f"AiReviewOutcome(failure={self.failure!r}, cached={self.cached})"


class AiReviewerPort(Protocol):
    """Reviews the units of one document, one outcome per unit, in the order given."""

    def review(self, units: tuple[AiReviewUnit, ...]) -> tuple[AiReviewOutcome, ...]: ...


class AiReviewRecorder(Protocol):
    """Records what one unit's review produced (provenance). ``row`` is the v3 row as written."""

    def record(self, unit: AiReviewUnit, outcome: AiReviewOutcome, row: ReviewPackageRow) -> None: ...


@dataclass
class AiReviewCounts:
    """What a report shows: counts and bounded codes only."""

    units: int = 0
    reviewed: int = 0
    skipped_reviewed: int = 0
    skipped_empty: int = 0
    cached: int = 0
    suggestions: int = 0
    dropped: int = 0
    findings: Counter = field(default_factory=Counter)  # (finding, severity or "") -> units
    failures: Counter = field(default_factory=Counter)  # failure code -> units

    def __repr__(self) -> str:
        return f"AiReviewCounts(units={self.units}, reviewed={self.reviewed})"

    @property
    def failed(self) -> int:
        return sum(self.failures.values())
