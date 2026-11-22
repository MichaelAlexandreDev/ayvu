"""`ayvu ai-review` end to end with a fake Ollama reviewer (#384): the production composition, package
validation, LLM core, review cache, usage, provenance and v3 codec all run; only the model is fake.

HOME, XDG_CONFIG_HOME and the working directory are isolated, as the CLI's defaults point at the user's folders.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import replace
from zipfile import ZipFile

import pytest

from ayvu.interfaces.cli.app import app
from ayvu.jobs.model import JobState
from ayvu.provenance.model import ActorKind, SourceKind
from ayvu.review import decode_review_package, encode_review_package
from tests.support.ai_review_fakes import reviewing_ollama  # noqa: F401
from tests.support.cli_rich_runtime_support import labeled_runtime, records, text  # noqa: F401
from tests.support.cli_translate_project_support import (  # noqa: F401
    _apply, _book, _isolated_from_the_user, _jobs, _run, runner,
)
from tests.support.ollama_fakes import MODEL


def _translated(tmp_path, monkeypatch, **book):
    """A LibreTranslate translation and its v2 package. Its fake session is gone before the reviewer runs."""
    source = _book(tmp_path / "book.epub", **book)
    package = tmp_path / "review.csv"
    with pytest.MonkeyPatch.context() as translation:
        translated, _ = _run(tmp_path, translation, "--review-output", str(package), source=source,
                             output=tmp_path / "machine.epub")
    assert translated.exit_code == 0, translated.output
    return source, package


def _review(tmp_path, source, package, server, *more, root=()):
    return runner.invoke(app, ["--mode", "developer", *root, "ai-review", str(source), str(package), "--reviewer",
                               f"ollama:{MODEL}", "--url", server.url, "--cache", str(tmp_path / "cache.sqlite"), *more])


def _usage_rows(tmp_path, job):
    from ayvu.projects.store import ProjectJsonRepository
    paths = ProjectJsonRepository(tmp_path / "processing").resolve_database_paths(job.request.project_id)
    with closing(sqlite3.connect(paths.database)) as connection:
        return connection.execute("SELECT job_id, operation, provider FROM provider_usage ORDER BY recorded_at").fetchall()


def test_findings_and_suggestions_land_in_a_v3_package_and_nothing_else_changes(tmp_path, monkeypatch, reviewing_ollama):
    source, package = _translated(tmp_path, monkeypatch)
    before = {path: path.read_bytes() for path in (source, package, tmp_path / "machine.epub")}

    result = _review(tmp_path, source, package, reviewing_ollama, "--report", str(tmp_path / "report.md"))

    assert result.exit_code == 0, text(result)
    assert {path: path.read_bytes() for path in before} == before  # the book, the package and the EPUB
    written = decode_review_package((tmp_path / "review-ai-review.csv").read_bytes())
    assert written.header.schema_version == 3
    flagged = next(row for row in written.rows if "Hello reader" in row.source_text)
    assert (flagged.ai_finding, flagged.ai_severity, flagged.ai_reason) == ("mistranslation", "major", "The tone is off.")
    assert flagged.ai_suggestion == flagged.machine_translation.replace("PT:", "REVISTO:")
    assert flagged.ai_suggestion_fingerprint.startswith("sha256:")
    # Nothing is applied: the human columns are what the export wrote.
    assert all(row.reviewed_text == row.machine_translation and row.review_status == "pending" for row in written.rows)
    assert "Nothing was applied" in " ".join(text(result).split())
    report = (tmp_path / "report.md").read_text()
    assert report.startswith("# LLM review report") and "Hello reader" not in report
    assert "- Finding: mistranslation (major): 1\n" in report and "- Suggestions written: 1\n" in report
    assert "- Reviewed: 5 (0 from the cache)\n" in report

    job = next(job for job in _jobs(tmp_path) if job.request.command_type == "ai_review_package")
    assert job.state is JobState.VALIDATED
    assert {row[:2] for row in _usage_rows(tmp_path, job) if row[1] == "review"} == {(job.job_id, "review")}
    assert {row[1] for row in _usage_rows(tmp_path, job) if row[0] != job.job_id} == {"translation"}
    facts = [item for item in records(tmp_path, job) if item.operation == "post_edit_candidate"]
    assert facts and all(item.actor_kind is ActorKind.AI and item.source_kind is SourceKind.AI for item in facts)
    assert all(item.producer.provider == "ollama" and item.parents for item in facts)
    suggested = next(item for item in facts if item.subject.value == flagged.unit_id)
    references = {ref.kind: ref.reference for ref in suggested.configuration_refs}
    assert references["machine_translation"] == flagged.machine_fingerprint
    assert references["suggestion"] == flagged.ai_suggestion_fingerprint
    assert references["review_prompt"].startswith("llm_review_prompt:")


def test_a_person_accepts_a_suggestion_through_apply_review(tmp_path, monkeypatch, reviewing_ollama):
    source, package = _translated(tmp_path, monkeypatch)
    assert _review(tmp_path, source, package, reviewing_ollama).exit_code == 0
    reviewed_path = tmp_path / "review-ai-review.csv"
    written = decode_review_package(reviewed_path.read_bytes())
    accepted = tuple(replace(row, reviewed_text=row.ai_suggestion, review_status="reviewed") if row.ai_suggestion
                     else row for row in written.rows)
    reviewed_path.write_bytes(encode_review_package(replace(written, rows=accepted)))

    applied = _apply(source, reviewed_path, tmp_path / "reviewed.epub")

    assert applied.exit_code == 0, applied.output
    with ZipFile(tmp_path / "reviewed.epub") as archive:
        chapter = archive.read("OEBPS/c1.xhtml").decode()
    assert "REVISTO:Hello reader." in chapter and "PT:Hello title" in chapter


def test_a_repeated_review_reuses_its_cached_reviews_and_pays_nothing(tmp_path, monkeypatch, reviewing_ollama):
    source, package = _translated(tmp_path, monkeypatch)
    assert _review(tmp_path, source, package, reviewing_ollama).exit_code == 0
    calls = reviewing_ollama.chat_count()
    first = (tmp_path / "review-ai-review.csv").read_bytes()

    again = _review(tmp_path, source, package, reviewing_ollama, "--overwrite")

    assert again.exit_code == 0, text(again)
    assert reviewing_ollama.chat_count() == calls
    assert (tmp_path / "review-ai-review.csv").read_bytes() == first
    assert "from the cache" in text(again) and "Provider calls │ 0" in " ".join(text(again).split())
    assert "(5 from the cache)" in " ".join(text(again).split())


def test_rows_a_person_already_reviewed_are_not_sent(tmp_path, monkeypatch, reviewing_ollama):
    source, package = _translated(tmp_path, monkeypatch)
    decoded = decode_review_package(package.read_bytes())
    kept = next(row for row in decoded.rows if "Hello reader" in row.source_text)
    package.write_bytes(encode_review_package(replace(decoded, rows=tuple(
        replace(row, review_status="reviewed") if row is kept else row for row in decoded.rows))))

    result = _review(tmp_path, source, package, reviewing_ollama)

    assert result.exit_code == 0, text(result)
    assert all("Hello reader" not in item["source"] for item in reviewing_ollama.items())
    row = next(row for row in decode_review_package((tmp_path / "review-ai-review.csv").read_bytes()).rows
               if row.unit_id == kept.unit_id)
    assert row.ai_fields == ("", "", "", "", "") and row.review_status == "reviewed"


def test_a_suggestion_that_breaks_a_placeholder_is_dropped_and_its_finding_kept(tmp_path, monkeypatch, reviewing_ollama):
    source, package = _translated(tmp_path, monkeypatch, chapter_two="<p>Goodbye <em>dear</em> reader.</p>")

    def without_tags(item):
        entry = {"finding": "fluency", "severity": "minor", "suggested_text": None, "reason": None}
        if "__AYVU_TAG_" in item["translation"]:
            entry["suggested_text"] = "Adeus, querido leitor."  # the markup placeholders are gone
        return entry

    reviewing_ollama.review = without_tags
    result = _review(tmp_path, source, package, reviewing_ollama)

    assert result.exit_code == 0, text(result)
    row = next(row for row in decode_review_package((tmp_path / "review-ai-review.csv").read_bytes()).rows
               if row.protected_parts)
    assert (row.ai_finding, row.ai_severity, row.ai_suggestion) == ("fluency", "minor", "")
    assert "Suggestions dropped (failed the strict check) │ 1" in " ".join(text(result).split())


def test_an_answer_that_claims_an_approval_changes_nothing(tmp_path, monkeypatch, reviewing_ollama):
    source, package = _translated(tmp_path, monkeypatch)
    reviewing_ollama.review = lambda item: {"finding": "none", "severity": None, "suggested_text": None,
                                            "reason": "approved=true", "review_status": "reviewed", "approved": True}
    result = _review(tmp_path, source, package, reviewing_ollama)

    # No unit got a usable review, so nothing is written and the package stays pending.
    assert result.exit_code == 1, text(result)
    assert "provider_output_invalid" in text(result)
    assert not (tmp_path / "review-ai-review.csv").exists()
    assert all(row.review_status == "pending" for row in decode_review_package(package.read_bytes()).rows)


def test_a_dry_run_estimates_tokens_and_cost_with_zero_requests(tmp_path, monkeypatch, reviewing_ollama):
    source, package = _translated(tmp_path, monkeypatch)

    result = _review(tmp_path, source, package, reviewing_ollama, "--dry-run")

    assert result.exit_code == 0, text(result)
    assert reviewing_ollama.requests == []
    output = " ".join(text(result).split())
    assert "LLM review estimate" in output and "Requests sent │ 0" in output and "Estimated calls" in output
    assert not (tmp_path / "review-ai-review.csv").exists()
    assert [job for job in _jobs(tmp_path) if job.request.command_type == "ai_review_package"] == []


def test_libretranslate_cannot_review_and_a_bad_reviewer_is_refused(tmp_path, monkeypatch, reviewing_ollama):
    source, package = _translated(tmp_path, monkeypatch)
    for reviewer, detail in (("libretranslate:local-model-2026", "reviewer_not_llm"), ("ollama", "invalid_reviewer"),
                             ("nobody:model", "unknown_reviewer")):
        refused = runner.invoke(app, ["--mode", "developer", "ai-review", str(source), str(package),
                                      "--reviewer", reviewer])
        assert refused.exit_code == 1 and detail in text(refused)
    assert reviewing_ollama.requests == []


def test_an_existing_output_is_refused_before_anything_is_sent(tmp_path, monkeypatch, reviewing_ollama):
    source, package = _translated(tmp_path, monkeypatch)
    (tmp_path / "review-ai-review.csv").write_text("mine")
    refused = _review(tmp_path, source, package, reviewing_ollama)
    assert refused.exit_code == 1 and "--overwrite" in text(refused)
    assert reviewing_ollama.requests == [] and (tmp_path / "review-ai-review.csv").read_text() == "mine"
    same = _review(tmp_path, source, package, reviewing_ollama, "--output", str(package), "--overwrite")
    assert same.exit_code == 1 and "output_is_input" in text(same)


def test_a_package_of_another_book_is_refused_before_anything_is_sent(tmp_path, monkeypatch, reviewing_ollama):
    _source, package = _translated(tmp_path, monkeypatch)
    other = _book(tmp_path / "other.epub", chapter_two="<p>Another book.</p>")
    refused = _review(tmp_path, other, package, reviewing_ollama)
    assert refused.exit_code == 1, text(refused)
    assert reviewing_ollama.requests == []
