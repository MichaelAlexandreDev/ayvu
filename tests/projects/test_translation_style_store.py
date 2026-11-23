"""A book's translation style choice in the processing folder (#419): per book and language, atomic, private."""
from __future__ import annotations

import json
import os
import stat

import pytest

from ayvu.projects.translation_style_store import TranslationStyleStore, TranslationStyleStoreError
from ayvu.providers.llm import StyleChoice

BOOK = "a" * 64
NOTE = "diálogos com travessão, sem tu"


@pytest.fixture
def store(tmp_path):
    return TranslationStyleStore(tmp_path / "processing")


def code(call) -> str:
    with pytest.raises(TranslationStyleStoreError) as caught:
        call()
    return caught.value.code


def test_nothing_saved_is_none_and_creates_nothing(store):
    assert store.load(BOOK, "pt") is None and not store.root.exists() and store.clear(BOOK, "pt") is False


def test_a_choice_is_kept_per_book_and_language_and_cleared(store):
    saved = store.save(BOOK, "PT", StyleChoice("epoca", NOTE))
    assert store.load(BOOK, "pt").choice == StyleChoice("epoca", NOTE) and saved.saved_at
    assert store.load("b" * 64, "pt") is None and store.load(BOOK, "es") is None
    store.save(BOOK, "pt", StyleChoice("fluente"))
    assert store.load(BOOK, "pt").choice == StyleChoice("fluente")
    assert store.clear(BOOK, "pt") is True and store.load(BOOK, "pt") is None
    assert NOTE not in repr(saved)


def test_the_file_is_private_and_written_whole(store):
    store.save(BOOK, "pt", StyleChoice("epoca", NOTE))
    path = store.root / f"{BOOK}.pt.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["format"] == "ayvu.translation_style" and data["version"] == 1 and data["note"] == NOTE
    assert sorted(item.name for item in store.root.iterdir()) == [".translation-styles.lock", f"{BOOK}.pt.json"]
    if os.name != "nt":
        assert stat.S_IMODE(store.root.stat().st_mode) == 0o700


@pytest.mark.parametrize("content,expected", [
    ("{", "invalid_translation_style_file"),
    (json.dumps({"format": "other"}), "invalid_translation_style_file"),
])
def test_a_damaged_file_is_refused_with_a_bounded_code(store, content, expected):
    store.save(BOOK, "pt", StyleChoice())
    (store.root / f"{BOOK}.pt.json").write_text(content, encoding="utf-8")
    assert code(lambda: store.load(BOOK, "pt")) == expected


def test_a_file_of_another_book_or_an_invalid_choice_is_refused(store):
    store.save(BOOK, "pt", StyleChoice("fluente", NOTE))
    path = store.root / f"{BOOK}.pt.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(json.dumps({**data, "book_sha256": "c" * 64}), encoding="utf-8")
    assert code(lambda: store.load(BOOK, "pt")) == "translation_style_identity_mismatch"
    path.write_text(json.dumps({**data, "style": "moderno"}), encoding="utf-8")
    assert code(lambda: store.load(BOOK, "pt")) == "invalid_translation_style_file"


def test_invalid_keys_and_values_are_refused_before_any_file(store):
    assert code(lambda: store.load("not-a-digest", "pt")) == "invalid_book_identity"
    assert code(lambda: store.save(BOOK, "../x", StyleChoice())) == "invalid_language"
    assert code(lambda: store.save(BOOK, "pt", "fluente")) == "invalid_translation_style"
    assert not store.root.exists()
