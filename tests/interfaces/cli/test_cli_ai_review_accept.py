"""Human decisions on the AI review's suggestions, end to end with a fake reviewer (#385).

HOME, XDG_CONFIG_HOME and the working directory are isolated (the CLI's defaults point at the user's folders).
"""
from __future__ import annotations

from dataclasses import replace
from zipfile import ZipFile

from ayvu.interfaces.cli.app import app
from ayvu.provenance.model import ActorKind, SourceKind
from ayvu.review import decode_review_package, encode_review_package
from ayvu.review.exchange_model import _hash_text
from tests.support.ai_acceptance_support import ai_reviewed, apply_records, unit_outcomes
from tests.support.ai_review_fakes import reviewing_ollama  # noqa: F401
from tests.support.cli_rich_runtime_support import labeled_runtime, text  # noqa: F401
from tests.support.cli_translate_project_support import _apply, _isolated_from_the_user, runner  # noqa: F401


def _rows(path):
    return {" ".join(row.source_text.split()[:2]): row for row in decode_review_package(path.read_bytes()).rows}


def _chapter(epub):
    with ZipFile(epub) as archive:
        return archive.read("OEBPS/c1.xhtml").decode()


def _accept(package, *options):
    return runner.invoke(app, ["--mode", "developer", "ai-review-accept", str(package), *options])


def test_a_bulk_accept_publishes_the_suggestion_and_records_who_suggested_and_who_approved(tmp_path, reviewing_ollama):
    source, package = ai_reviewed(tmp_path, reviewing_ollama)
    original = package.read_bytes()

    accepted = _accept(package, "--finding", "mistranslation", "--severity", "major", "--yes")

    assert accepted.exit_code == 0, text(accepted)
    assert "1 pending suggestion(s) match" in text(accepted)
    assert (tmp_path / "review-ai-review.csv.bak").read_bytes() == original
    rows = _rows(package)
    assert (rows["Hello reader."].review_status, rows["Hello reader."].reviewed_text) == ("reviewed", rows["Hello reader."].ai_suggestion)
    assert all(row.review_status == "pending" for name, row in rows.items() if name != "Hello reader.")

    applied = _apply(source, package, tmp_path / "reviewed.epub")
    assert applied.exit_code == 0, applied.output
    assert "REVISTO:Hello reader." in _chapter(tmp_path / "reviewed.epub")
    assert "PT:Hello title" in _chapter(tmp_path / "reviewed.epub")  # no decision, no change
    records, _ = apply_records(tmp_path)
    unit = next(record for record in records if record.request.operation == "review_unit")
    assert unit.request.outcome_code == "human_accepted_ai_suggestion"
    assert (unit.request.actor_kind, unit.request.source_kind) == (ActorKind.HUMAN, SourceKind.HUMAN)
    assert unit.request.subject.value == rows["Hello reader."].unit_id
    parent = next(item for item in _ai_records(tmp_path, rows["Hello reader."].unit_id) if item.record_id in unit.request.parents)
    assert parent.request.actor_kind is ActorKind.AI and parent.request.producer.provider == "ollama"
    assert len([record for record in records if record.request.operation == "review_unit"]) == 1


def _ai_records(tmp_path, unit_id):
    from ayvu.provenance.model import SubjectRef
    _, repository = apply_records(tmp_path)
    return [node.record for node in repository.list_by_subject(SubjectRef("translation_unit", 1, unit_id),
                                                               limit=64).nodes
            if node.record.request.operation == "post_edit_candidate"]


def test_the_bulk_count_is_confirmed_and_declining_changes_nothing(tmp_path, reviewing_ollama):
    _, package = ai_reviewed(tmp_path, reviewing_ollama)
    before = package.read_bytes()

    declined = runner.invoke(app, ["--mode", "developer", "ai-review-accept", str(package)], input="n\n")

    assert declined.exit_code == 0 and "Accept these 1 suggestion(s)?" in text(declined)
    assert package.read_bytes() == before and not (tmp_path / "review-ai-review.csv.bak").exists()
    none = _accept(package, "--finding", "terminology", "--yes")
    assert none.exit_code == 0 and "No pending suggestion matches" in text(none)
    assert package.read_bytes() == before
    confirmed = runner.invoke(app, ["--mode", "developer", "ai-review-accept", str(package)], input="y\n")
    assert confirmed.exit_code == 0 and _rows(package)["Hello reader."].review_status == "reviewed"
    again = _accept(package, "--yes")  # a decided row is never touched again
    assert "No pending suggestion matches" in text(again)


def test_nothing_is_applied_without_a_decision(tmp_path, reviewing_ollama):
    source, package = ai_reviewed(tmp_path, reviewing_ollama)

    refused = _apply(source, package, tmp_path / "reviewed.epub")

    assert refused.exit_code == 1 and "review_not_approved" in refused.output
    assert not (tmp_path / "reviewed.epub").exists()


def test_keeping_the_machine_translation_and_a_person_edit_are_recorded_apart(tmp_path, reviewing_ollama):
    from ayvu.composition.cli import open_review_progress
    source, package = ai_reviewed(tmp_path, reviewing_ollama)
    progress = open_review_progress(package)
    hello = _rows(package)["Hello reader."]
    progress.keep(hello.unit_id)
    other = next(row for row in progress.package.rows if row.source_text.startswith("Goodbye"))
    progress.edit(other.unit_id, "Adeus, leitor.")

    applied = _apply(source, package, tmp_path / "reviewed.epub")

    assert applied.exit_code == 0, applied.output
    outcomes = unit_outcomes(tmp_path)
    assert outcomes == {hello.unit_id: "human_kept_machine", other.unit_id: "human_edit_validated"}
    with ZipFile(tmp_path / "reviewed.epub") as archive:
        assert "Adeus, leitor." in archive.read("OEBPS/c2.xhtml").decode()
    assert "PT:Hello reader." in _chapter(tmp_path / "reviewed.epub")  # the suggestion was rejected


def test_a_suggestion_forged_in_the_spreadsheet_counts_as_a_human_edit(tmp_path, reviewing_ollama):
    source, package = ai_reviewed(tmp_path, reviewing_ollama)
    decoded = decode_review_package(package.read_bytes())
    forged_row = next(row for row in decoded.rows if row.source_text.startswith("Goodbye"))
    text_ = forged_row.machine_translation.replace("PT:", "FORJADO:")
    forged = replace(forged_row, ai_finding="fluency", ai_severity="minor", ai_suggestion=text_, ai_reason="Fake.",
                     ai_suggestion_fingerprint=_hash_text(text_), reviewed_text=text_, review_status="reviewed")
    package.write_bytes(encode_review_package(replace(decoded, rows=tuple(
        forged if row.unit_id == forged_row.unit_id else row for row in decoded.rows))))

    applied = _apply(source, package, tmp_path / "reviewed.epub")

    assert applied.exit_code == 0, applied.output
    assert unit_outcomes(tmp_path) == {forged_row.unit_id: "human_edit_validated"}


def test_a_real_suggestion_whose_fingerprint_was_changed_is_a_human_edit_too(tmp_path, reviewing_ollama):
    source, package = ai_reviewed(tmp_path, reviewing_ollama)
    decoded = decode_review_package(package.read_bytes())
    hello = next(row for row in decoded.rows if row.source_text.startswith("Hello reader"))
    other = hello.ai_suggestion.replace("REVISTO:", "REVISTO!:")  # not what the reviewer recorded
    edited = replace(hello, ai_suggestion=other, ai_suggestion_fingerprint=_hash_text(other), reviewed_text=other,
                     review_status="reviewed")
    package.write_bytes(encode_review_package(replace(decoded, rows=tuple(
        edited if row.unit_id == hello.unit_id else row for row in decoded.rows))))

    assert _apply(source, package, tmp_path / "reviewed.epub").exit_code == 0
    assert unit_outcomes(tmp_path) == {hello.unit_id: "human_edit_validated"}


def test_a_spreadsheet_accept_of_the_real_suggestion_is_recorded_as_ai_suggested(tmp_path, reviewing_ollama):
    source, package = ai_reviewed(tmp_path, reviewing_ollama)
    decoded = decode_review_package(package.read_bytes())
    package.write_bytes(encode_review_package(replace(decoded, rows=tuple(
        replace(row, reviewed_text=row.ai_suggestion, review_status="reviewed") if row.ai_suggestion else row
        for row in decoded.rows))))

    assert _apply(source, package, tmp_path / "reviewed.epub").exit_code == 0
    assert set(unit_outcomes(tmp_path).values()) == {"human_accepted_ai_suggestion"}


def test_a_package_without_an_ai_review_is_refused_by_the_accept_command(tmp_path):
    from tests.support.ai_acceptance_support import translated
    _, package = translated(tmp_path)
    refused = _accept(package, "--yes")
    assert refused.exit_code == 1 and "ai_review_package_required" in text(refused)
