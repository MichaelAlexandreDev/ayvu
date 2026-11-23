"""The translation style in a translation (#419): the precedence of the run's option, the book's choice and the
default, the plan's fingerprint and the cache. LibreTranslate has no style and is unchanged. The rich runtime runs
with real project, artifact, provenance and v2 cache stores; only the model is fake."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from ayvu.composition.builders import translate_project as composition
from ayvu.composition.builders.llm import LlmBinding
from ayvu.composition.builders.ollama import OllamaPreflight
from ayvu.composition.builders.rich_provider import prepare_model_translation
from ayvu.composition.builders.translation_style import TranslationStyles, dry_run_style, run_style, with_book_style
from ayvu.composition.builders.work_profile import BookKey
from ayvu.kernel import LanguagePair, TranslationOptions
from ayvu.projects.translation_style_store import TranslationStyleStore
from ayvu.providers.llm import STYLE_PROMPTS, LlmSettings, StyleChoice
from ayvu.translation import PreflightError
from tests.composition.test_llm_binding_identity import llm_plan
from tests.composition.test_llm_rich_runtime import translate
from tests.support.cli_translate_project_support import _book
from tests.support.llm_fakes import LLM_PRODUCER, FakeModel, fake_snapshot

BOOK = "c" * 64
NOTE = "diálogos com travessão, sem tu"


@dataclass
class Book:
    processing_dir: Path | None
    source_sha256: str | None = BOOK
    options: TranslationOptions = TranslationOptions(language_pair=LanguagePair("en", "pt"))
    style: str | None = None
    style_note: str | None = None


def saved(tmp_path, choice: StyleChoice, book=BOOK, target="pt"):
    TranslationStyleStore(tmp_path / "processing").save(book, target, choice)


def prepared() -> OllamaPreflight:
    return OllamaPreflight(None, LlmBinding(FakeModel, LLM_PRODUCER, fake_snapshot, clock=composition._utc_now), None, None)


def style_of(book) -> tuple[str, str | None]:
    settings = with_book_style(prepared(), book).binding.settings
    assert settings.prompt is STYLE_PROMPTS[settings.style]
    return settings.style, settings.style_note


def test_the_run_s_option_then_the_book_s_choice_then_the_balanced_style(tmp_path):
    book = Book(tmp_path / "processing")
    assert style_of(book) == ("equilibrado", None)
    saved(tmp_path, StyleChoice("epoca", NOTE))
    saved(tmp_path, StyleChoice("fluente"), book="d" * 64)
    saved(tmp_path, StyleChoice("fluente"), target="es")
    assert style_of(book) == ("epoca", NOTE)
    assert style_of(Book(tmp_path / "processing", style="fluente")) == ("fluente", NOTE)  # the book's note stays
    assert style_of(Book(tmp_path / "processing", style_note="sem notas de rodapé")) == ("epoca", "sem notas de rodapé")
    assert style_of(Book(tmp_path / "processing", style="fluente", style_note="")) == ("fluente", None)
    assert style_of(Book(None, style="fluente")) == ("fluente", None)  # no project: only the run's option


def test_a_run_s_option_is_never_saved(tmp_path):
    with_book_style(prepared(), Book(tmp_path / "processing", style="fluente", style_note=NOTE))
    assert TranslationStyleStore(tmp_path / "processing").load(BOOK, "pt") is None


def test_an_invalid_run_option_and_an_unreadable_choice_stop_before_any_request(tmp_path):
    with pytest.raises(PreflightError) as caught:
        run_style(Book(None, style="moderno"), None)
    assert caught.value.detail == "invalid_style"
    saved(tmp_path, StyleChoice("epoca"))
    (tmp_path / "processing" / "translation-styles" / f"{BOOK}.pt.json").write_text("{")
    with pytest.raises(PreflightError) as caught:
        with_book_style(prepared(), Book(tmp_path / "processing"))
    assert caught.value.detail == "invalid_translation_style_file" and "--style" in caught.value.next_step


def test_libretranslate_and_a_bare_object_are_unchanged(tmp_path):
    saved(tmp_path, StyleChoice("fluente", NOTE))
    libre = SimpleNamespace(translator=object(), glossary=None)
    book = Book(tmp_path / "processing", style="epoca")
    assert with_book_style(libre, book) is libre
    assert with_book_style("prepared", SimpleNamespace()) == "prepared"
    calls = []
    assert prepare_model_translation("libretranslate", lambda: calls.append(1), book) is None and calls == []


def test_the_style_and_the_note_move_the_fingerprint_and_the_same_choice_keeps_it():
    def fingerprint(choice):
        return llm_plan(LlmSettings().with_style(choice)).semantic_fingerprint

    prints = {style: fingerprint(StyleChoice(style)) for style in ("fluente", "equilibrado", "epoca")}
    assert len(set(prints.values())) == 3 and prints["equilibrado"] == llm_plan().semantic_fingerprint
    assert fingerprint(StyleChoice("fluente", NOTE)) not in prints.values()
    assert fingerprint(StyleChoice("fluente", NOTE)) != fingerprint(StyleChoice("fluente", NOTE + "!"))
    assert fingerprint(StyleChoice("fluente", NOTE)) == fingerprint(StyleChoice("fluente", NOTE))


def test_every_request_carries_the_style_and_note_and_changing_either_translates_again(tmp_path):
    source = _book(tmp_path / "book.epub")
    chosen = LlmSettings().with_style(StyleChoice("fluente", NOTE))
    first = FakeModel()
    result, _ = translate(tmp_path, source, first, "one.epub", settings=chosen)
    assert result.failure is None and first.requests
    assert all(request.system == STYLE_PROMPTS["fluente"].system and json.loads(request.user)["style_note"] == NOTE
               for request in first.requests)
    same = FakeModel()
    translate(tmp_path, source, same, "two.epub", settings=LlmSettings().with_style(StyleChoice("fluente", NOTE)))
    assert same.requests == []  # the same style and note: every segment comes from the cache
    for output, choice in (("three.epub", StyleChoice("epoca", NOTE)), ("four.epub", StyleChoice("fluente"))):
        changed = FakeModel()
        translate(tmp_path, source, changed, output, settings=LlmSettings().with_style(choice))
        assert len(changed.requests) == len(first.requests)


def test_a_dry_run_estimates_with_the_run_s_style(tmp_path):
    from ayvu.composition.builders.usage import DryRunEstimate
    from ayvu.projects.store import source_digest

    source = _book(tmp_path / "book.epub")
    book = SimpleNamespace(processing_dir=tmp_path / "processing", epub_path=source, style=None, style_note=None,
                           options=TranslationOptions(language_pair=LanguagePair("en", "pt")))
    assert dry_run_style(book) == StyleChoice()
    saved(tmp_path, StyleChoice("epoca", NOTE), book=source_digest(source)[1])
    assert dry_run_style(book) == StyleChoice("epoca", NOTE)
    assert dry_run_style(SimpleNamespace(processing_dir=None, style="fluente", style_note=None)) == StyleChoice("fluente")

    def estimate(style):
        dry = DryRunEstimate("ollama", "model", None, None, "en", "pt", style=style)
        dry.add("Hello reader.")
        return dry.summary()

    assert estimate(StyleChoice("epoca", NOTE)).input_tokens > estimate(StyleChoice()).input_tokens


def test_the_saved_choice_keeps_the_part_not_given_and_an_empty_note_removes_it(tmp_path):
    styles, key = TranslationStyles(tmp_path / "processing"), BookKey(BOOK, "pt")
    assert styles.choice(key) is None
    assert styles.save_choice(key, None, NOTE).choice == StyleChoice("equilibrado", NOTE)
    assert styles.save_choice(key, "epoca", None).choice == StyleChoice("epoca", NOTE)
    assert styles.save_choice(key, None, "").choice == StyleChoice("epoca")
    with pytest.raises(PreflightError) as caught:
        styles.save_choice(key, None, "x" * 501)
    assert caught.value.detail == "style_note_too_long" and styles.choice(key).choice == StyleChoice("epoca")
    assert styles.clear_choice(key) is True and styles.choice(key) is None
