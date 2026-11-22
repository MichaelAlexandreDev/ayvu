"""Read a reviewer's structured answer strictly, mapping it to item ids and never to positions (#384)."""
from __future__ import annotations

from dataclasses import dataclass

from .output import StructuredOutputError, _load
from .review_prompt import FINDINGS, SEVERITIES

_KEYS = frozenset(("id", "finding", "severity", "suggested_text", "reason"))


@dataclass(frozen=True, repr=False)
class ReviewAnswer:
    """One item's review. A finding of ``none`` carries no severity and no suggestion."""

    finding: str
    severity: str | None = None
    suggested_text: str | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        if self.finding not in FINDINGS or (self.severity is None) != (self.finding == "none"):
            raise StructuredOutputError("invalid_shape")
        if self.severity is not None and self.severity not in SEVERITIES:
            raise StructuredOutputError("invalid_shape")
        if self.finding == "none" and self.suggested_text is not None:
            raise StructuredOutputError("invalid_shape")
        if any(value is not None and type(value) is not str for value in (self.suggested_text, self.reason)):
            raise StructuredOutputError("invalid_shape")

    def __repr__(self) -> str:
        return f"ReviewAnswer(finding={self.finding!r}, severity={self.severity!r})"

    def to_mapping(self) -> dict:
        return {"finding": self.finding, "severity": self.severity, "suggested_text": self.suggested_text,
                "reason": self.reason}


def answer_from_mapping(item: object) -> ReviewAnswer:
    """One review object. ``none`` drops whatever severity or suggestion came with it; anything else is checked."""
    if type(item) is not dict or not {"finding"} <= set(item) <= _KEYS - {"id"}:
        raise StructuredOutputError("invalid_shape")
    finding = item["finding"]
    if type(finding) is not str or finding not in FINDINGS:
        raise StructuredOutputError("invalid_shape")
    reason = item.get("reason")
    if finding == "none":
        return ReviewAnswer("none", reason=reason if type(reason) is str else None)
    severity, suggestion = item.get("severity"), item.get("suggested_text")
    if type(severity) is not str or severity not in SEVERITIES:
        raise StructuredOutputError("invalid_shape")
    return ReviewAnswer(finding, severity, suggestion, reason)


def parse_reviews(text: str, expected_ids: tuple[str, ...]) -> dict[str, ReviewAnswer]:
    """``{"reviews": [{"id", "finding", "severity", "suggested_text", "reason"}]}`` with exactly the expected ids.

    Any key outside the schema, such as an ``approved`` or a ``review_status`` a reviewer might add, fails the
    whole answer, as a missing, extra or duplicate id does: such an answer cannot be trusted on any item.
    """
    document = _load(text)
    if type(document) is not dict or set(document) != {"reviews"} or type(document["reviews"]) is not list:
        raise StructuredOutputError("invalid_shape")
    found: dict[str, ReviewAnswer] = {}
    for item in document["reviews"]:
        if type(item) is not dict or not {"id", "finding"} <= set(item) <= _KEYS or type(item["id"]) is not str:
            raise StructuredOutputError("invalid_shape")
        if item["id"] in found:
            raise StructuredOutputError("duplicate_id")
        found[item["id"]] = answer_from_mapping({key: value for key, value in item.items() if key != "id"})
    expected = set(expected_ids)
    if set(found) - expected:
        raise StructuredOutputError("extra_id")
    if expected - set(found):
        raise StructuredOutputError("missing_id")
    return found
