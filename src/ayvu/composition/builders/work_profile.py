"""Composition of the work profile (#418): where a book's profiles are kept, how a translation finds its approved
profile, and the sample a profile is written from.

A book is known by its SHA-256 and a profile by the target language it is written in, so every translation of
that book into that language sends the same approved profile, whatever its project's configuration. The draft
is never sent. Only an LLM binding carries a profile: LibreTranslate follows the glossary alone, and its runs
are unchanged. A store that cannot be read stops the run before any request, rather than translating without
the profile the reader approved.
"""
from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from ...projects import ProjectError
from ...projects.store import source_digest
from ...projects.work_profile_store import BookProfiles, WorkProfileStore, WorkProfileStoreError
from ...providers.llm import LlmSettings, ProfileSource, WorkProfile, sample_budget, select_sample
from ...translation import BookRefused, PreflightError
from .content import open_content_use_cases, visible_documents
from .llm import LlmBinding

EDITED = "edited"  # ``generated_by`` of a profile the reader edited


@dataclass(frozen=True, repr=False)
class BookKey:
    """A book's identity and the language its profile is written in."""

    book_sha256: str
    target: str

    def __repr__(self) -> str:
        return f"BookKey(target={self.target!r})"


def book_key(epub_path: Path, target: str) -> BookKey:
    try:
        _size, digest = source_digest(Path(epub_path))
    except ProjectError as error:
        raise BookRefused(str(error)) from None
    return BookKey(digest, target)


def _unreadable(error: WorkProfileStoreError) -> PreflightError:
    return PreflightError("Não foi possível ler o perfil da obra deste livro. Nada foi enviado.",
                          "Verifique as permissões da pasta de processamento, ou remova o perfil com "
                          "'ayvu perfil <livro.epub> --clear'.", detail=str(error))


class WorkProfiles:
    """The profiles of one processing folder, for the ``ayvu perfil`` command and the guided offer."""

    def __init__(self, processing_dir: Path) -> None:
        self._store = WorkProfileStore(processing_dir)

    def __repr__(self) -> str:
        return "WorkProfiles()"

    def show(self, key: BookKey) -> BookProfiles:
        return self._store.load(key.book_sha256, key.target)

    def save_draft(self, key: BookKey, profile: WorkProfile, generated_by: str) -> BookProfiles:
        return self._store.save_draft(key.book_sha256, key.target, profile, generated_by)

    def save_edit(self, key: BookKey, text: str) -> BookProfiles:
        """A reader's edit becomes the draft once it follows the schema; otherwise it is refused with the field
        named (``WorkProfileStoreError.field``), and the stored profiles are unchanged."""
        return self._store.save_edit(key.book_sha256, key.target, text, EDITED)

    def approve(self, key: BookKey) -> BookProfiles:
        return self._store.approve(key.book_sha256, key.target)

    def clear(self, key: BookKey) -> bool:
        return self._store.clear(key.book_sha256, key.target)

    @staticmethod
    def edit_text(text: str) -> str | None:
        return edit_in_editor(text)


def edit_in_editor(text: str) -> str | None:
    """The reader's edit in $VISUAL or $EDITOR; None when the editor failed or nothing changed.

    The text is book data, so it lives in a private temporary folder that is removed afterwards.
    """
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or ("notepad" if os.name == "nt" else "vi")
    with tempfile.TemporaryDirectory(prefix="ayvu-perfil-") as folder:
        path = Path(folder) / "perfil.json"
        path.write_text(text, encoding="utf-8")
        try:
            finished = subprocess.run([*shlex.split(editor), str(path)], check=False)
        except (OSError, ValueError):
            return None
        edited = path.read_text(encoding="utf-8") if finished.returncode == 0 else None
    return None if edited is None or edited == text else edited


def approved_profile(processing_dir: Path | None, book_sha256: str | None, target: str) -> WorkProfile | None:
    """The approved profile of this book in this language, or None. A store that cannot be read is refused."""
    if processing_dir is None or book_sha256 is None:
        return None
    try:
        return WorkProfileStore(processing_dir).approved(book_sha256, target)
    except WorkProfileStoreError as error:
        raise _unreadable(error) from None


def with_book_profile(prepared, book):
    """A prepared model translation whose LLM binding carries its book's approved profile (#418). Anything else,
    and a book without an approved profile, is returned as it was."""
    binding = getattr(prepared, "binding", None)
    if not isinstance(binding, LlmBinding) or getattr(book, "options", None) is None:
        return prepared
    profile = approved_profile(getattr(book, "processing_dir", None), getattr(book, "source_sha256", None),
                               book.options.target)
    return prepared if profile is None else replace(prepared, binding=binding.with_work_profile(profile))


def dry_run_profile(book) -> WorkProfile | None:
    """The approved profile a model translator's dry run estimates its requests with: they would carry it."""
    processing_dir = getattr(book, "processing_dir", None)
    if processing_dir is None:
        return None
    try:
        key = book_key(book.epub_path, book.options.target)
    except BookRefused:
        return None  # the dry run's own checks report an unreadable book
    return approved_profile(processing_dir, key.book_sha256, key.target)


def profile_source(epub_path: Path, source: str, target: str, settings: LlmSettings) -> ProfileSource:
    """The title, the authors and the sample, read from the book as ``ayvu extract`` reads it. Nothing is sent."""
    extracted = visible_documents(Path(epub_path))
    if extracted.failure is not None:
        raise BookRefused(extracted.failure.code)
    sample = select_sample(tuple(document.fragments for document in extracted.documents), sample_budget(settings))
    if not sample:
        raise BookRefused("no_visible_text")
    inspected = open_content_use_cases().inspect_path(Path(epub_path))
    title, authors = (None, ()) if inspected.failure is not None else (inspected.title, tuple(inspected.authors))
    return ProfileSource(source, target, sample, title, authors)
