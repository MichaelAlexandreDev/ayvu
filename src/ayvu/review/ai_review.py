"""The LLM review of a review package (#384): which units are sent, and what of the answers may be written.

The reviewer is a port; this module decides the rules. Every unit with visible text is reviewed, except a row
a person already marked ``reviewed``. A suggestion passes the strict result check of a translation (its
placeholders, protected parts and markup tokens, exactly and in order) or it is dropped with a warning while
its finding stays. A failed unit gets no finding and Ayvu's own code as the reason. Nothing a reviewer
answers changes ``reviewed_text``, ``review_status`` or a note: the human columns are copied as they were.
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace

from ..content import TAG_TOKEN_PATTERN, protected_content_is_intact
from ..knowledge.glossary import term_occurs_in
from ..providers.llm import GlossaryHint, ReviewAnswer
from .ai_review_model import (
    STOP_CODES, AiReviewCounts, AiReviewerPort, AiReviewError, AiReviewOutcome, AiReviewRecorder, AiReviewStopped,
    AiReviewUnit,
)
from .exchange_model import (
    MAX_AI_REASON_CHARS, MAX_REVIEW_CELL_CHARS, REVIEW_PACKAGE_SCHEMA_V3, ReviewExchangeError, ReviewPackage,
    ReviewPackageRow, _hash_text,
)
from .exchange_parts import _machine_review_text, _plain_local_tokens, _to_local_tokens, _validate_review_placeholders

MAX_CONTEXT_CHARS = 600
_XML_FORBIDDEN = re.compile(r"[^\x09\x0a\x0d\x20-퟿-�\U00010000-\U0010ffff]")


def _markers(row: ReviewPackageRow) -> list[str]:
    return [marker for marker, _kind in row.protected_parts]


def _local(row: ReviewPackageRow, text: str) -> str:
    return _to_local_tokens(text, _markers(row))


def has_text(text: str) -> bool:
    """Visible words: a unit of only markup tokens, spaces or punctuation is not sent."""
    return any(character.isalnum() for character in TAG_TOKEN_PATTERN.sub(" ", text))


def _hints(glossary: tuple[GlossaryHint, ...], source: str, translation: str) -> tuple[GlossaryHint, ...]:
    """The glossary rules whose term occurs in the unit's source or machine translation."""
    haystack = TAG_TOKEN_PATTERN.sub(" ", f"{source}\n{translation}")  # a tag token is not a word
    return tuple(hint for hint in glossary if term_occurs_in(hint.term, haystack, hint.case_sensitive))


def _neighbour(rows: Sequence[ReviewPackageRow], index: int) -> str | None:
    if not 0 <= index < len(rows):
        return None
    text = TAG_TOKEN_PATTERN.sub("", _local(rows[index], rows[index].source_text)).strip()
    return text[:MAX_CONTEXT_CHARS] or None


def review_units(package: ReviewPackage, order: Sequence[str], glossary: tuple[GlossaryHint, ...] = ()
                 ) -> tuple[tuple[AiReviewUnit, ...], ...]:
    """The units to review, one tuple per document, in reading order (``order`` holds every unit id once)."""
    position = {unit_id: index for index, unit_id in enumerate(order)}
    if len(position) != len(order) or set(position) != {row.unit_id for row in package.rows}:
        raise AiReviewError("unit_order_mismatch")
    documents: dict[str, list[ReviewPackageRow]] = {}
    for row in sorted(package.rows, key=lambda item: position[item.unit_id]):
        documents.setdefault(row.document_ref, []).append(row)
    selected = []
    for rows in documents.values():
        units = []
        for index, row in enumerate(rows):
            source, translation = _local(row, row.source_text), _local(row, row.machine_translation)
            if row.review_status == "reviewed" or not has_text(source):
                continue
            context = tuple((role, text) for role, text in (("previous", _neighbour(rows, index - 1)),
                                                             ("next", _neighbour(rows, index + 1))) if text)
            units.append(AiReviewUnit(row.document_ref, row.unit_id, source, translation,
                                      _hints(glossary, source, translation), context))
        if units:
            selected.append(tuple(units))
    return tuple(selected)


def _outer(text: str) -> tuple[str, str]:
    core = text.strip()
    if not core:
        return text, ""
    start = text.index(core)
    return text[:start], text[start + len(core):]


def checked_suggestion(row: ReviewPackageRow, unit: AiReviewUnit, package_id: str, text: str | None
                       ) -> tuple[str | None, bool]:
    """``(the suggestion as a package cell, dropped)``. A suggestion equal to the machine translation is none."""
    if text is None or not text.strip():
        return None, False
    lead, trail = _outer(unit.translation)
    local = lead + text.strip() + trail  # the outer whitespace the pipeline joins chunks with comes back
    if local == unit.translation:
        return None, False
    if len(local) > MAX_REVIEW_CELL_CHARS or _XML_FORBIDDEN.search(TAG_TOKEN_PATTERN.sub("", local)):
        return None, True
    if not protected_content_is_intact(unit.source, local):  # the check a translation of this source passes
        return None, True
    try:
        _plain_local_tokens(local, len(row.protected_parts))
        cell = _machine_review_text(local, package_id, row.protected_parts, unit_id=row.unit_id)
        _validate_review_placeholders(cell, _markers(row))
    except ReviewExchangeError:
        return None, True
    return cell, False


def _reason(text: str | None) -> str:
    if text is None:
        return ""
    plain = " ".join(text.split())
    return plain if len(plain) <= MAX_AI_REASON_CHARS else plain[:MAX_AI_REASON_CHARS - 1] + "…"


def _row(row: ReviewPackageRow, unit: AiReviewUnit, package_id: str, outcome: AiReviewOutcome,
         counts: AiReviewCounts) -> ReviewPackageRow:
    """The v3 row. Only the ai_* columns change; what a person wrote stays exactly as it was."""
    answer = outcome.answer
    if answer is None:
        counts.failures[outcome.failure] += 1
        return replace(row, ai_finding="", ai_severity="", ai_suggestion="", ai_reason=f"ayvu:{outcome.failure}",
                       ai_suggestion_fingerprint="")
    counts.reviewed += 1
    counts.cached += outcome.cached
    counts.findings[(answer.finding, answer.severity or "")] += 1
    cell, dropped = (None, False) if answer.finding == "none" else checked_suggestion(
        row, unit, package_id, answer.suggested_text)
    counts.dropped += dropped
    counts.suggestions += cell is not None
    return replace(row, ai_finding=answer.finding, ai_severity=answer.severity or "", ai_suggestion=cell or "",
                   ai_reason=_reason(answer.reason), ai_suggestion_fingerprint="" if cell is None else _hash_text(cell))


def _outcomes(reviewer: AiReviewerPort, units: tuple[AiReviewUnit, ...]) -> tuple[AiReviewOutcome, ...]:
    outcomes = reviewer.review(units)
    if type(outcomes) is not tuple or len(outcomes) != len(units) or any(
            type(item) is not AiReviewOutcome or (item.answer is not None and type(item.answer) is not ReviewAnswer)
            for item in outcomes):
        raise AiReviewError("invalid_review_outcome")
    stop = next((item.failure for item in outcomes if item.failure in STOP_CODES), None)
    if stop is not None:
        raise AiReviewStopped("cancelled" if stop == "cancelled_before_request" else stop)
    return outcomes


def review_package(package: ReviewPackage, documents: tuple[tuple[AiReviewUnit, ...], ...], reviewer: AiReviewerPort,
                   recorder: AiReviewRecorder) -> tuple[ReviewPackage, AiReviewCounts]:
    """The version 3 package with every document's review. Raises ``AiReviewStopped`` at the cost cap."""
    counts = AiReviewCounts(units=len(package.rows))
    counts.skipped_reviewed = sum(row.review_status == "reviewed" for row in package.rows)
    rows = {row.unit_id: row for row in package.rows}
    counts.skipped_empty = len(rows) - counts.skipped_reviewed - sum(len(units) for units in documents)
    package_id = package.header.package_id
    for units in documents:
        for unit, outcome in zip(units, _outcomes(reviewer, units)):
            row = _row(rows[unit.unit_id], unit, package_id, outcome, counts)
            rows[unit.unit_id] = row
            if outcome.answer is not None:
                recorder.record(unit, outcome, row)
    header = replace(package.header, schema_version=REVIEW_PACKAGE_SCHEMA_V3)
    return ReviewPackage(header, tuple(rows[row.unit_id] for row in package.rows)), counts
