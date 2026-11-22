"""Human decisions on the LLM review's suggestions in a version 3 review package (#385).

A decision is a person's act (the assistance authority's T2): accept the suggestion, edit it, or keep the
machine translation. Each one sets ``reviewed_text`` and marks the row ``reviewed``; the ``ai_*`` columns, the
identity columns and every other row stay exactly as they were. Only a ``pending`` row can be decided, so a
decision already made is never touched again. Nothing here applies anything: ``apply-review`` does, later.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, replace

from ..content import protected_content_is_intact
from .ai_review import _local, _markers, _outer
from .exchange_model import (
    AI_FINDINGS, AI_SEVERITIES, MAX_REVIEW_CELL_CHARS, REVIEW_PACKAGE_SCHEMA_V3, ReviewExchangeError, ReviewPackage,
    ReviewPackageRow,
)
from .exchange_parts import _machine_review_text, _plain_local_tokens, _validate_review_placeholders

_XML_FORBIDDEN = re.compile(r"[^\x09\x0a\x0d\x20-퟿-�\U00010000-\U0010ffff]")
_TOKEN = re.compile(r"__AYVU_TAG_\d+__")


@dataclass(frozen=True, repr=False)
class SuggestionCard:
    """What a person reads to decide one unit. Texts show the short local tokens ``__AYVU_TAG_n__``."""

    unit_id: str
    source: str
    machine: str
    finding: str
    severity: str
    reason: str
    suggestion: str

    def __repr__(self) -> str:
        return "SuggestionCard(<redacted>)"


@dataclass(frozen=True)
class ProgressCounts:
    units: int
    reviewed: int
    pending: int
    suggestions_pending: int


def require_v3(package: ReviewPackage) -> None:
    if package.header.schema_version != REVIEW_PACKAGE_SCHEMA_V3:
        raise ReviewExchangeError("ai_review_package_required")


def progress_counts(package: ReviewPackage) -> ProgressCounts:
    reviewed = sum(row.review_status == "reviewed" for row in package.rows)
    return ProgressCounts(len(package.rows), reviewed, len(package.rows) - reviewed,
                          sum(_open(row) for row in package.rows))


def _open(row: ReviewPackageRow) -> bool:
    return row.review_status == "pending" and bool(row.ai_suggestion)


def card(row: ReviewPackageRow) -> SuggestionCard:
    return SuggestionCard(row.unit_id, _local(row, row.source_text), _local(row, row.machine_translation),
                          row.ai_finding, row.ai_severity, row.ai_reason, _local(row, row.ai_suggestion))


def open_cards(package: ReviewPackage) -> tuple[SuggestionCard, ...]:
    """The pending units that have a suggestion, in package order."""
    return tuple(card(row) for row in package.rows if _open(row))


def matching_units(package: ReviewPackage, findings: Iterable[str] = (), severities: Iterable[str] = ()
                   ) -> tuple[str, ...]:
    """The unit ids a bulk accept would take: pending rows with a suggestion matching every filter given.

    The result is the set a person confirms. It is a tuple fixed at this call: a suggestion written later is not
    in it (R04), and ``accept_units`` takes exactly these ids.
    """
    wanted_findings, wanted_severities = frozenset(findings), frozenset(severities)
    if not wanted_findings <= AI_FINDINGS or not wanted_severities <= AI_SEVERITIES:
        raise ReviewExchangeError("invalid_ai_filter")
    return tuple(row.unit_id for row in package.rows if _open(row)
                 and (not wanted_findings or row.ai_finding in wanted_findings)
                 and (not wanted_severities or row.ai_severity in wanted_severities))


def check_edit(row: ReviewPackageRow, package_id: str, local_text: str) -> str:
    """The package cell for a person's edit, or ``ReviewExchangeError`` with a bounded code.

    The edit is written with the short local tokens. It passes the strict check a suggestion and a translation
    pass: its tokens exactly and in order, the protected parts and markup of the source, no forbidden characters.
    """
    if not isinstance(local_text, str) or not local_text.strip():
        raise ReviewExchangeError("empty_review_text")
    machine = _local(row, row.machine_translation)
    lead, trail = _outer(machine)
    local = lead + local_text.strip() + trail
    if len(local) > MAX_REVIEW_CELL_CHARS:
        raise ReviewExchangeError("cell_too_large")
    if _XML_FORBIDDEN.search(_TOKEN.sub("", local)):
        raise ReviewExchangeError("invalid_text")
    _plain_local_tokens(local, len(row.protected_parts))
    if not protected_content_is_intact(_local(row, row.source_text), local):
        raise ReviewExchangeError("protected_content_changed")
    cell = _machine_review_text(local, package_id, row.protected_parts, unit_id=row.unit_id)
    _validate_review_placeholders(cell, _markers(row))
    return cell


def _decide(package: ReviewPackage, unit_ids: tuple[str, ...], text_of) -> ReviewPackage:
    wanted = set(unit_ids)
    rows = []
    for row in package.rows:
        if row.unit_id in wanted:
            if row.review_status != "pending":
                raise ReviewExchangeError("already_decided")
            row = replace(row, reviewed_text=text_of(row), review_status="reviewed")
            wanted.discard(row.unit_id)
        rows.append(row)
    if wanted:
        raise ReviewExchangeError("unknown_unit")
    return ReviewPackage(package.header, tuple(rows))


def accept_units(package: ReviewPackage, unit_ids: tuple[str, ...]) -> ReviewPackage:
    """Accept the suggestion of each unit: ``reviewed_text`` becomes the suggestion, the row ``reviewed``."""
    require_v3(package)
    by_id = {row.unit_id: row for row in package.rows}
    if any(unit_id in by_id and not by_id[unit_id].ai_suggestion for unit_id in unit_ids):
        raise ReviewExchangeError("no_suggestion")
    return _decide(package, tuple(unit_ids), lambda row: row.ai_suggestion)


def edit_unit(package: ReviewPackage, unit_id: str, local_text: str) -> ReviewPackage:
    """The person's own text, checked now. A text that fails changes nothing."""
    require_v3(package)
    row = next((item for item in package.rows if item.unit_id == unit_id), None)
    if row is None:
        raise ReviewExchangeError("unknown_unit")
    cell = check_edit(row, package.header.package_id, local_text)
    return _decide(package, (unit_id,), lambda _row: cell)


def keep_machine(package: ReviewPackage, unit_id: str) -> ReviewPackage:
    """Reject the suggestion: the machine translation stays, as a recorded human decision (not ``rejected``)."""
    require_v3(package)
    return _decide(package, (unit_id,), lambda row: row.machine_translation)
