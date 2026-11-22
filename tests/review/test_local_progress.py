"""Decisions kept in the review package file (#385): atomic writes, one .bak, stop and resume."""
from __future__ import annotations

import os

import pytest

from ayvu.review import ReviewExchangeError, decode_review_package, encode_review_package
from ayvu.review.local_progress import ReviewProgress, backup_path
from tests.review.acceptance_support import by_source, v3_package


@pytest.fixture
def package_file(tmp_path):
    path = tmp_path / "review.csv"
    path.write_bytes(encode_review_package(v3_package()))
    return path


def test_each_decision_is_saved_and_a_new_session_resumes_from_the_same_file(package_file):
    progress = ReviewProgress(package_file)
    second = by_source(progress.package, "Second").unit_id
    progress.keep(second)
    assert decode_review_package(package_file.read_bytes()) == progress.package

    resumed = ReviewProgress(package_file)  # stop and resume = open the same package
    counts = resumed.counts()
    assert (counts.reviewed, counts.suggestions_pending) == (1, 2)
    assert second not in {card.unit_id for card in resumed.cards()}


def test_the_first_write_keeps_one_backup_of_the_original_and_never_replaces_it(package_file):
    original = package_file.read_bytes()
    progress = ReviewProgress(package_file)
    assert not backup_path(package_file).exists()  # opening writes nothing
    progress.keep(by_source(progress.package, "Second").unit_id)
    progress.accept((by_source(progress.package, "Third").unit_id,))
    progress.edit(by_source(progress.package, "Hello").unit_id, "Olá __AYVU_TAG_0__x__AYVU_TAG_1__")
    assert backup_path(package_file).read_bytes() == original
    assert package_file.read_bytes() != original
    assert sorted(path.name for path in package_file.parent.iterdir()) == ["review.csv", "review.csv.bak"]


def test_a_failed_write_leaves_the_package_and_the_session_unchanged_and_no_temporary_file(package_file, monkeypatch):
    before = package_file.read_bytes()
    progress = ReviewProgress(package_file)
    unit = by_source(progress.package, "Second").unit_id

    def broken(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(ReviewExchangeError, match="review_file_unwritable"):
        progress.keep(unit)
    monkeypatch.undo()
    assert package_file.read_bytes() == before
    assert by_source(progress.package, "Second").review_status == "pending"
    assert not [path for path in package_file.parent.iterdir() if path.suffix == ".tmp"]


def test_the_package_is_written_through_a_temporary_file_in_its_own_folder_and_synced(package_file, monkeypatch):
    seen = []
    real_replace, real_fsync = os.replace, os.fsync
    monkeypatch.setattr(os, "replace", lambda source, target: (seen.append(("replace", os.path.dirname(source),
                                                                            str(target))), real_replace(source, target))[1])
    monkeypatch.setattr(os, "fsync", lambda descriptor: (seen.append(("fsync",)), real_fsync(descriptor))[1])
    backup_path(package_file).write_bytes(b"kept")  # so the only file synced here is the new package
    progress = ReviewProgress(package_file)
    progress.keep(by_source(progress.package, "Second").unit_id)
    kinds = [item[0] for item in seen]
    assert "replace" in kinds and kinds.index("fsync") < kinds.index("replace")
    replaced = next(item for item in seen if item[0] == "replace")
    assert replaced[1] == str(package_file.parent) and replaced[2] == str(package_file)


def test_a_package_without_an_ai_review_is_refused(tmp_path):
    from dataclasses import replace
    package = v3_package()
    path = tmp_path / "v2.csv"
    path.write_bytes(encode_review_package(replace(package, header=replace(package.header, schema_version=2),
                                                   rows=tuple(replace(row, ai_finding="", ai_severity="", ai_suggestion="",
                                                                      ai_reason="", ai_suggestion_fingerprint="")
                                                              for row in package.rows))))
    with pytest.raises(ReviewExchangeError, match="ai_review_package_required"):
        ReviewProgress(path)
