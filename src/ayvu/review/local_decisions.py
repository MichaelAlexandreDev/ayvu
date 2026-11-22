"""What each reviewed row of an applied package records in provenance (#385).

A row marked ``reviewed`` is one of three human decisions, told apart by what the file says and by what the
project's own records can prove, never by the ``ai_*`` columns alone (a spreadsheet can be edited):

- ``human_kept_machine``: the reviewed text is the machine translation.
- ``human_accepted_ai_suggestion``: the reviewed text is the row's suggestion, the suggestion's fingerprint is the
  hash of that text, and this project's ``ai-review`` recorded a suggestion with that fingerprint for this unit and
  this machine translation. The record found is the new fact's parent, which names the reviewer.
- ``human_edit_validated``: anything else, including a suggestion that only the spreadsheet claims.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..provenance import ActorKind, ProvenanceError, SubjectRef
from .exchange_model import ReviewPackageRow, _hash_text

KEPT_MACHINE = "human_kept_machine"
ACCEPTED_AI_SUGGESTION = "human_accepted_ai_suggestion"
EDIT_VALIDATED = "human_edit_validated"
AI_REVIEW_OPERATION = "post_edit_candidate"


@dataclass(frozen=True)
class UnitDecision:
    outcome_code: str
    ai_record_id: str | None = None


def _proven_suggestion(provenance, row: ReviewPackageRow, machine_artifact_id: str) -> str | None:
    """The id of the ``ai-review`` record that made this row's suggestion, or None."""
    graph = provenance.list_by_subject(SubjectRef("translation_unit", 1, row.unit_id), limit=64)
    if graph.truncated:
        return None
    wanted = {("suggestion", row.ai_suggestion_fingerprint), ("machine_translation", row.machine_fingerprint)}
    for node in graph.nodes:
        request = node.record.request
        refs = {(ref.kind, ref.reference) for ref in request.configuration_refs}
        if (request.operation == AI_REVIEW_OPERATION and request.actor_kind is ActorKind.AI
                and machine_artifact_id in request.artifacts and wanted <= refs):
            return node.record.record_id
    return None


def decide_unit(provenance, row: ReviewPackageRow, machine_artifact_id: str) -> UnitDecision:
    text = row.reviewed_text
    if text == row.machine_translation:
        return UnitDecision(KEPT_MACHINE)
    if row.ai_suggestion and text == row.ai_suggestion and row.ai_suggestion_fingerprint == _hash_text(text):
        try:
            record_id = _proven_suggestion(provenance, row, machine_artifact_id)
        except ProvenanceError:
            record_id = None
        if record_id is not None:
            return UnitDecision(ACCEPTED_AI_SUGGESTION, record_id)
    return UnitDecision(EDIT_VALIDATED)
