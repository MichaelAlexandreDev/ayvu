"""The LLM review's local job (#384): its own command type, one at a time, and a killed run settled later."""
from __future__ import annotations

import pytest

from ayvu.jobs.model import JobState
from ayvu.review import AiReviewError, decode_review_package
from ayvu.review.local_ai_review import AI_REVIEW_COMMAND_TYPE, LocalAiReviewJob, bind_package
from ayvu.composition.builders.review import epub_review_formats
from tests.support.cli_rich_runtime_support import labeled_runtime  # noqa: F401
from tests.support.cli_translate_project_support import _book, _isolated_from_the_user, _jobs, _run  # noqa: F401

FINGERPRINT = "sha256:" + "1" * 64


@pytest.fixture
def bound(tmp_path, monkeypatch):
    source = _book(tmp_path / "book.epub")
    package = tmp_path / "review.csv"
    result, _ = _run(tmp_path, monkeypatch, "--review-output", str(package), source=source,
                     output=tmp_path / "machine.epub")
    assert result.exit_code == 0, result.output
    return source, bind_package(tmp_path / "processing", epub_review_formats(), source,
                                decode_review_package(package.read_bytes()))


def test_a_bound_package_names_its_project_and_its_units_in_reading_order(bound):
    _source, binding = bound
    assert binding.project.source == "en" and binding.project.target == "pt" and len(binding.order) == 5


def test_a_review_job_is_its_own_kind_and_a_killed_one_is_settled_by_the_next(tmp_path, bound):
    _source, binding = bound
    killed = LocalAiReviewJob(tmp_path / "processing", binding.project.project_id, binding.machine_artifact_id)
    killed.start(FINGERPRINT)
    with pytest.raises(AiReviewError, match="review_in_progress"):
        LocalAiReviewJob(tmp_path / "processing", binding.project.project_id, binding.machine_artifact_id).start(FINGERPRINT)
    killed._stack.close()  # the process died: its guard is gone, its job is still running

    following = LocalAiReviewJob(tmp_path / "processing", binding.project.project_id, binding.machine_artifact_id)
    following.start(FINGERPRINT)
    following.finish("ai_review_written", (("reviewed", 1),), succeeded=True)

    jobs = {job.job_id: job for job in _jobs(tmp_path) if job.request.command_type == AI_REVIEW_COMMAND_TYPE}
    assert jobs[killed.job_id].state is JobState.FAILED
    assert jobs[killed.job_id].terminal_summary.reason_code == "interrupted"
    assert jobs[following.job_id].state is JobState.VALIDATED
    assert all(job.request.command_type != AI_REVIEW_COMMAND_TYPE or job.terminal for job in _jobs(tmp_path))
