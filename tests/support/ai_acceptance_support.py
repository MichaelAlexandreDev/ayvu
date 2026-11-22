"""A translated book with an AI-reviewed package, and what `apply-review` recorded for it (#385)."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

from ayvu.interfaces.cli.app import app
from ayvu.projects.schema import open_provenance_repository
from ayvu.projects.store import ProjectJsonRepository
from tests.support.cli_translate_project_support import _book, _jobs, _run, runner
from tests.support.ollama_fakes import MODEL


def translated(tmp_path):
    """A LibreTranslate translation and its v2 package."""
    source = _book(tmp_path / "book.epub")
    package = tmp_path / "review.csv"
    with pytest.MonkeyPatch.context() as translation:
        result, _ = _run(tmp_path, translation, "--review-output", str(package), source=source,
                         output=tmp_path / "machine.epub")
    assert result.exit_code == 0, result.output
    return source, package


def ai_reviewed(tmp_path, server):
    """The version 3 package a fake reviewer wrote: one suggestion, for the unit "Hello reader."."""
    source, package = translated(tmp_path)
    result = runner.invoke(app, ["--mode", "developer", "ai-review", str(source), str(package), "--reviewer",
                                 f"ollama:{MODEL}", "--url", server.url, "--cache", str(tmp_path / "cache.sqlite")])
    assert result.exit_code == 0, result.output
    return source, tmp_path / "review-ai-review.csv"


def apply_records(tmp_path):
    """The apply-review job's provenance records, as requests, with their record ids."""
    job = next(job for job in _jobs(tmp_path) if job.request.command_type == "apply_review_package")
    paths = ProjectJsonRepository(tmp_path / "processing").resolve_database_paths(job.request.project_id)
    repository = open_provenance_repository(paths.database, paths.backups, job.request.project_id,
                                            clock=lambda: datetime.now(UTC))
    return [node.record for node in repository.list_by_job(job.job_id, limit=1024).nodes], repository


def unit_outcomes(tmp_path) -> dict[str, str]:
    records, _ = apply_records(tmp_path)
    return {record.request.subject.value: record.request.outcome_code for record in records
            if record.request.operation == "review_unit"}
