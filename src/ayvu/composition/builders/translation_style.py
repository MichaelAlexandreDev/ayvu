"""Composition of the translation style (#419): the choice a book keeps, and the style each LLM run translates in.

A run's style follows a fixed precedence: the run's own ``--style`` and ``--style-note``, then the choice saved for
the book and its target language, then ``equilibrado``. The style and the note are independent: a run that gives
only ``--style`` keeps the book's note, and ``--style-note ""`` sends no note. Only an LLM binding carries a style:
LibreTranslate follows the glossary alone, and its runs are unchanged. A saved choice that cannot be read stops the
run before any request, rather than translating in a style the reader did not choose.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from ...projects.translation_style_store import StoredStyle, TranslationStyleStore, TranslationStyleStoreError
from ...providers.llm import LlmCoreError, StyleChoice
from ...translation import BookRefused, PreflightError
from .llm import LlmBinding
from .work_profile import BookKey, book_key


def _unreadable(error: TranslationStyleStoreError) -> PreflightError:
    return PreflightError("Não foi possível ler o estilo de tradução escolhido para este livro. Nada foi enviado.",
                          "Verifique as permissões da pasta de processamento, ou escolha o estilo de novo com "
                          "'ayvu perfil <livro.epub> --style equilibrado'.", detail=str(error))


def stored_style(processing_dir: Path | None, book_sha256: str | None, target: str) -> StyleChoice | None:
    """The choice saved for this book in this language, or None. A file that cannot be read is refused."""
    if processing_dir is None or book_sha256 is None:
        return None
    try:
        stored = TranslationStyleStore(processing_dir).load(book_sha256, target)
    except TranslationStyleStoreError as error:
        raise _unreadable(error) from None
    return None if stored is None else stored.choice


def run_style(book, stored: StyleChoice | None) -> StyleChoice:
    """The run's ``style`` and ``style_note`` (None when not given), over the book's choice, over the default."""
    base = stored or StyleChoice()
    override = getattr(book, "style_note", None)
    try:
        return StyleChoice.of(getattr(book, "style", None) or base.style, base.note if override is None else override)
    except LlmCoreError as error:
        raise PreflightError("O estilo ou a nota de estilo desta execução não é válido. Nada foi enviado.",
                             "Use --style fluente, equilibrado ou epoca, e uma nota de até 500 caracteres.",
                             detail=str(error)) from None


def with_book_style(prepared, book):
    """A prepared model translation whose LLM binding translates in its run's style (#419). Anything else is
    returned as it was."""
    binding = getattr(prepared, "binding", None)
    if not isinstance(binding, LlmBinding) or getattr(book, "options", None) is None:
        return prepared
    stored = stored_style(getattr(book, "processing_dir", None), getattr(book, "source_sha256", None),
                          book.options.target)
    return replace(prepared, binding=binding.with_style(run_style(book, stored)))


def dry_run_style(book) -> StyleChoice:
    """The style a model translator's dry run estimates its requests with: they would carry it."""
    processing_dir = getattr(book, "processing_dir", None)
    stored = None
    if processing_dir is not None:
        try:
            key = book_key(book.epub_path, book.options.target)
        except BookRefused:
            key = None  # the dry run's own checks report an unreadable book
        stored = None if key is None else stored_style(processing_dir, key.book_sha256, key.target)
    return run_style(book, stored)


class TranslationStyles:
    """The saved choices of one processing folder, for ``ayvu perfil`` and the guided screen."""

    def __init__(self, processing_dir: Path) -> None:
        self._store = TranslationStyleStore(processing_dir)

    def __repr__(self) -> str:
        return "TranslationStyles()"

    def choice(self, key: BookKey) -> StoredStyle | None:
        return self._store.load(key.book_sha256, key.target)

    def save_choice(self, key: BookKey, style: str | None, note: str | None) -> StoredStyle:
        """The reader's choice. A part not given keeps what was saved; an empty note removes the note."""
        current = self.choice(key)
        base = StyleChoice() if current is None else current.choice
        try:
            choice = StyleChoice.of(style or base.style, base.note if note is None else note)
        except LlmCoreError as error:
            raise PreflightError("Estilo não salvo: use fluente, equilibrado ou epoca, e uma nota de até 500 "
                                 "caracteres, sem caracteres de controle.", "Escolha de novo.",
                                 detail=str(error)) from None
        return self._store.save(key.book_sha256, key.target, choice)

    def clear_choice(self, key: BookKey) -> bool:
        return self._store.clear(key.book_sha256, key.target)
