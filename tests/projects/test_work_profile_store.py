"""A book's work profiles in the processing folder (#418): draft and approved, atomic, bounded and private."""
from __future__ import annotations

import json
import os
import stat

import pytest

from ayvu.projects.work_profile_store import MAX_WORK_PROFILE_FILE_BYTES, WorkProfileStore, WorkProfileStoreError
from tests.support.work_profile_fakes import work_profile

BOOK = "a" * 64
OTHER_BOOK = "b" * 64


@pytest.fixture
def store(tmp_path):
    return WorkProfileStore(tmp_path / "processing")


def files(store) -> list[str]:
    return sorted(path.name for path in store.root.iterdir()) if store.root.exists() else []


def code(call) -> str:
    with pytest.raises(WorkProfileStoreError) as caught:
        call()
    return caught.value.code


def test_nothing_saved_is_empty_and_creates_nothing(store):
    profiles = store.load(BOOK, "pt")
    assert profiles.draft is None and profiles.approved is None and store.approved(BOOK, "pt") is None
    assert not store.root.exists() and store.clear(BOOK, "pt") is False


def test_a_draft_is_not_approved_until_approve(store):
    store.save_draft(BOOK, "pt", work_profile(), "fake_remote:model-1")
    saved = store.load(BOOK, "pt")
    assert saved.draft.profile == work_profile() and saved.draft.generated_by == "fake_remote:model-1"
    assert saved.approved is None and store.approved(BOOK, "pt") is None
    approved = store.approve(BOOK, "pt")
    assert approved.draft is None and approved.approved.profile == work_profile()
    assert store.approved(BOOK, "pt") == work_profile()


def test_a_new_draft_keeps_the_approved_profile_until_it_is_approved(store):
    store.save_draft(BOOK, "pt", work_profile(), "model")
    store.approve(BOOK, "pt")
    store.save_draft(BOOK, "pt", work_profile(notes=""), "model")
    assert store.approved(BOOK, "pt") == work_profile()
    store.approve(BOOK, "pt")
    assert store.approved(BOOK, "pt") == work_profile(notes="")


def test_profiles_belong_to_one_book_and_one_language(store):
    store.save_draft(BOOK, "pt", work_profile(), "model")
    store.approve(BOOK, "pt")
    assert store.approved(OTHER_BOOK, "pt") is None and store.approved(BOOK, "es") is None
    assert store.approved(BOOK, "PT") == work_profile()


def test_approve_without_a_draft_is_refused_and_changes_nothing(store):
    assert code(lambda: store.approve(BOOK, "pt")) == "no_draft"
    store.save_draft(BOOK, "pt", work_profile(), "model")
    store.approve(BOOK, "pt")
    before = (store.root / f"{BOOK}.pt.json").read_bytes()
    assert code(lambda: store.approve(BOOK, "pt")) == "no_draft"
    assert (store.root / f"{BOOK}.pt.json").read_bytes() == before


def test_an_invalid_edit_is_refused_with_the_field_and_the_draft_stays(store):
    store.save_draft(BOOK, "pt", work_profile(), "model")
    path = store.root / f"{BOOK}.pt.json"
    before = path.read_bytes()
    for text, field in ((work_profile(dialogue_convention="quotes").editable_json().replace('"quotes"', '"aspas"'),
                         "dialogue_convention"),
                        (work_profile().editable_json().replace('"keep"', '"manter"'), "recurring_names[0].decision"),
                        ("{", "work_profile")):
        with pytest.raises(WorkProfileStoreError) as caught:
            store.save_edit(BOOK, "pt", text)
        assert caught.value.field == field
        assert path.read_bytes() == before
    store.save_edit(BOOK, "pt", work_profile(dialogue_convention="quotes").editable_json())
    edited = store.load(BOOK, "pt").draft
    assert edited.profile.dialogue_convention == "quotes" and edited.generated_by == "edited"


def test_the_file_is_private_and_holds_the_digest(store):
    store.save_draft(BOOK, "pt", work_profile(), "model")
    path = store.root / f"{BOOK}.pt.json"
    data = json.loads(path.read_text())
    assert data["format"] == "ayvu.work_profiles" and data["version"] == 1 and data["book_sha256"] == BOOK
    assert data["draft"]["digest"] == work_profile().digest
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(store.root.stat().st_mode) == 0o700
    assert files(store) == [".work-profiles.lock", f"{BOOK}.pt.json"]


def test_a_failed_write_leaves_the_saved_file_and_no_temporary_file(store, monkeypatch):
    store.save_draft(BOOK, "pt", work_profile(), "model")
    path = store.root / f"{BOOK}.pt.json"
    before = path.read_bytes()

    def failing_replace(*_args):
        raise OSError("disk full")

    monkeypatch.setattr("ayvu.projects.work_profile_store.os.replace", failing_replace)
    assert code(lambda: store.save_draft(BOOK, "pt", work_profile(notes=""), "model")) == "work_profile_unwritable"
    assert path.read_bytes() == before and files(store) == [".work-profiles.lock", f"{BOOK}.pt.json"]


@pytest.mark.parametrize("damage,expected", [
    (lambda data: "not json", "invalid_work_profile_file"),
    (lambda data: json.dumps({**data, "version": 2}), "invalid_work_profile_file"),
    (lambda data: json.dumps({**data, "book_sha256": OTHER_BOOK}), "work_profile_identity_mismatch"),
    (lambda data: json.dumps({**data, "draft": {**data["draft"], "digest": "sha256:" + "0" * 64}}),
     "work_profile_digest_mismatch"),
    (lambda data: json.dumps({**data, "draft": {**data["draft"], "profile": {"genre": "x"}}}), "invalid_work_profile_file"),
    (lambda data: " " * (MAX_WORK_PROFILE_FILE_BYTES + 1), "work_profile_file_too_large"),
])
def test_a_damaged_file_is_refused_and_never_read_as_a_profile(store, damage, expected):
    store.save_draft(BOOK, "pt", work_profile(), "model")
    path = store.root / f"{BOOK}.pt.json"
    path.write_text(damage(json.loads(path.read_text())))
    assert code(lambda: store.load(BOOK, "pt")) == expected
    assert code(lambda: store.approve(BOOK, "pt")) == expected


def test_a_linked_file_is_refused(store, tmp_path):
    if os.name == "nt":
        pytest.skip("symlinks need privileges on Windows")
    store.save_draft(BOOK, "pt", work_profile(), "model")
    target = store.root / f"{BOOK}.pt.json"
    moved = tmp_path / "elsewhere.json"
    target.rename(moved)
    target.symlink_to(moved)
    assert code(lambda: store.load(BOOK, "pt")).startswith("work_profile_")
    assert code(lambda: store.approved(BOOK, "pt")).startswith("work_profile_")


@pytest.mark.parametrize("book,target,expected", [
    ("not-a-digest", "pt", "invalid_book_identity"), (BOOK, "../pt", "invalid_language"), (BOOK, "", "invalid_language"),
])
def test_an_invalid_key_is_refused_before_any_file_is_touched(store, book, target, expected):
    assert code(lambda: store.load(book, target)) == expected
    assert not store.root.exists()


def test_clear_removes_both_profiles(store):
    store.save_draft(BOOK, "pt", work_profile(), "model")
    store.approve(BOOK, "pt")
    store.save_draft(BOOK, "pt", work_profile(notes=""), "model")
    assert store.clear(BOOK, "pt") is True and store.clear(BOOK, "pt") is False
    profiles = store.load(BOOK, "pt")
    assert profiles.draft is None and profiles.approved is None
