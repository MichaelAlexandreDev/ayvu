"""Local adapters of the LLM review (#384): the package's binding to its book, the review job and its lineage.

The package is checked with the same validation ``apply-review`` uses, on a copy that keeps the machine
translation everywhere, so it must belong to this book, project, machine artifact and extraction before any
text is sent. The review runs as its own durable job (``ai_review_package``), never a translation's, and each
review records one provenance fact: role E, actor ``ai``, the reviewer, the review prompt, the unit and the
fingerprints of the machine translation it reviewed and of the suggestion it made.
"""
from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable
from uuid import uuid4

from ..formats import FormatService
from ..formats.local import LocalFormatSource
from ..jobs import JobRequest, JobState, JobTerminalSummary
from ..projects import ProjectManifest
from ..projects.schema import open_job_repository, open_provenance_repository
from ..projects.store import ProjectJsonRepository
from ..provenance import ActorKind, ConfigurationRef, ProducerIdentity, ProvenanceRequest, SourceKind, SubjectRef
from .ai_review_model import AiReviewError, AiReviewOutcome, AiReviewUnit
from .exchange_codec import encode_review_package
from .exchange_model import REVIEW_PACKAGE_SCHEMA_VERSION, ReviewPackage, ReviewPackageRow
from .local_files import _fingerprint, _safe_code
from .local_packages import LocalReviewPackagePort

AI_REVIEW_COMMAND_TYPE = "ai_review_package"
AI_REVIEW_OPERATION = "post_edit_candidate"
_MACHINE_KINDS = frozenset((SourceKind.PROVIDER, SourceKind.CACHE, SourceKind.TRANSLATION_MEMORY, SourceKind.PIPELINE))


@dataclass(frozen=True, repr=False)
class BoundPackage:
    """A package proven to belong to the book: its project, machine artifact and the units in reading order."""

    project: ProjectManifest
    machine_artifact_id: str
    order: tuple[str, ...]

    def __repr__(self) -> str:
        return f"BoundPackage(units={len(self.order)})"


def _machine_only(package: ReviewPackage) -> ReviewPackage:
    """The package as its export wrote it, every unit approved as the machine translation: what apply-review checks."""
    rows = tuple(replace(row, reviewed_text=row.machine_translation, review_status="reviewed", ai_finding="",
                         ai_severity="", ai_suggestion="", ai_reason="", ai_suggestion_fingerprint="")
                 for row in package.rows)
    return ReviewPackage(replace(package.header, schema_version=REVIEW_PACKAGE_SCHEMA_VERSION), rows)


def bind_package(processing_dir: Path, formats: FormatService, source_path: Path, package: ReviewPackage) -> BoundPackage:
    port = LocalReviewPackagePort(processing_dir, formats, source=LocalFormatSource(source_path))
    raw = encode_review_package(_machine_only(package))
    try:
        identity = port.inspect(raw)
        material = port.validate(raw, identity, None)
    except AiReviewError:
        raise
    except Exception as error:
        raise AiReviewError(_safe_code(error, "review_package_unbound")) from None
    if material.conflicts:
        raise AiReviewError(material.conflicts[0])
    mapped = material.plan
    order = tuple(unit.unit_id for document in mapped.documents for unit in document.units)
    return BoundPackage(mapped.project, mapped.machine_artifact.artifact_id, order)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class LocalAiReviewJob:
    """One review's job in the project database. Only one review of a project runs at a time."""

    def __init__(self, processing_dir: Path, project_id: str, machine_artifact_id: str, *,
                 clock: Callable[[], datetime] = _utc_now, new_id: Callable[[], str] = lambda: str(uuid4())) -> None:
        self._projects = ProjectJsonRepository(processing_dir)
        self._project_id, self._artifact_id = project_id, machine_artifact_id
        paths = self._projects.resolve_database_paths(project_id)
        self.database, self.backups = paths.database, paths.backups
        self._jobs = open_job_repository(paths.database, paths.backups, project_id, clock=clock, new_id=new_id)
        self._provenance = open_provenance_repository(paths.database, paths.backups, project_id, clock=clock,
                                                      new_id=new_id)
        self._stack = ExitStack()
        self.job = None

    def __repr__(self) -> str:
        return "LocalAiReviewJob()"

    @property
    def job_id(self) -> str:
        return self.job.job_id

    def start(self, input_fingerprint: str) -> str:
        alone = self._stack.enter_context(self._projects.run_guard(self._project_id).exclusive(AI_REVIEW_COMMAND_TYPE))
        if not alone:
            self._stack.close()
            raise AiReviewError("review_in_progress")
        # The guard proves no other review is alive: one left running by a killed process ends as interrupted.
        for snapshot in self._jobs.list_jobs(self._project_id, limit=256, newest_first=True):
            stale = snapshot.job
            if stale.request.command_type == AI_REVIEW_COMMAND_TYPE and not stale.terminal:
                self._settle(stale, "interrupted")
        job = self._jobs.create(JobRequest(self._project_id, AI_REVIEW_COMMAND_TYPE, 1, input_fingerprint,
                                           (AI_REVIEW_COMMAND_TYPE,)))
        job = self._jobs.transition(job.job_id, JobState.PREFLIGHT, expected_revision=job.revision)
        self.job = self._jobs.transition(job.job_id, JobState.RUNNING, expected_revision=job.revision)
        return self.job.job_id

    def _settle(self, job, code: str):
        if job.state is JobState.QUEUED:
            job = self._jobs.transition(job.job_id, JobState.PREFLIGHT, expected_revision=job.revision)
        if job.state is JobState.COMPLETED:
            job = self._jobs.transition(job.job_id, JobState.VALIDATING, expected_revision=job.revision)
        target = JobState.PARTIALLY_COMPLETED if job.state is JobState.VALIDATING else JobState.FAILED
        return self._jobs.transition(job.job_id, target, expected_revision=job.revision, summary=JobTerminalSummary(code))

    def finish(self, code: str, counters: tuple[tuple[str, int], ...] = (), *, succeeded: bool) -> None:
        try:
            if self.job is None or self.job.terminal:
                return
            if succeeded:
                job = self._jobs.transition(self.job.job_id, JobState.COMPLETED, expected_revision=self.job.revision)
                job = self._jobs.transition(job.job_id, JobState.VALIDATING, expected_revision=job.revision)
                self.job = self._jobs.transition(job.job_id, JobState.VALIDATED, expected_revision=job.revision,
                                                 summary=JobTerminalSummary(code, counters))
            else:
                self.job = self._jobs.transition(self.job.job_id, JobState.FAILED, expected_revision=self.job.revision,
                                                 summary=JobTerminalSummary(code, counters))
        finally:
            self._stack.close()

    def _machine_record(self, unit_id: str) -> str | None:
        graph = self._provenance.list_by_subject(SubjectRef("translation_unit", 1, unit_id), limit=64)
        return next((node.record.record_id for node in graph.nodes
                     if node.record.request.operation == "translate_unit"
                     and node.record.request.source_kind in _MACHINE_KINDS
                     and self._artifact_id in node.record.request.artifacts), None)

    def recorder(self, producer: ProducerIdentity, prompt_snapshot: str) -> AiReviewProvenance:
        return AiReviewProvenance(self, producer, prompt_snapshot)


class AiReviewProvenance:
    """The use case's recorder: one append-only fact per reviewed unit."""

    def __init__(self, job: LocalAiReviewJob, producer: ProducerIdentity, prompt_snapshot: str) -> None:
        self._job, self._producer, self._prompt = job, producer, prompt_snapshot

    def __repr__(self) -> str:
        return "AiReviewProvenance()"

    def record(self, unit: AiReviewUnit, outcome: AiReviewOutcome, row: ReviewPackageRow) -> None:
        job = self._job
        references = [ConfigurationRef("review_prompt", self._prompt),
                      ConfigurationRef("machine_translation", row.machine_fingerprint)]
        if row.ai_suggestion_fingerprint:
            references.append(ConfigurationRef("suggestion", row.ai_suggestion_fingerprint))
        parent = job._machine_record(unit.unit_id)
        outcome_code = ("ai_suggestion" if row.ai_suggestion else "ai_no_finding" if row.ai_finding == "none"
                        else "ai_finding")
        job._provenance.append(ProvenanceRequest(
            job._project_id, job.job_id, AI_REVIEW_OPERATION, ActorKind.AI,
            SourceKind.CACHE if outcome.cached else SourceKind.AI, self._producer,
            subject=SubjectRef("translation_unit", 1, unit.unit_id), outcome_code=outcome_code,
            configuration_refs=tuple(references), parents=() if parent is None else (parent,),
            artifacts=(job._artifact_id,),
            idempotency_key=_fingerprint(f"{job.job_id}\0{unit.unit_id}".encode("utf-8"))))
