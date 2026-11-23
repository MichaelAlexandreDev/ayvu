"""The translation style a reader chose for a book (#419), kept beside its work profiles.

One small JSON file per book and target language, named by the book's SHA-256, in the processing folder's
``translation-styles`` directory, beside ``work-profiles`` and ``projects``: a translation of that book into that
language finds it whatever the configuration of its project. It holds the style and the reader's note, which is
the reader's own words and private, so the file is bounded, written atomically under a lock and private. Errors
carry a bounded code only, never the note.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable

from ..providers.llm import LlmCoreError, StyleChoice
from .book_files import BookFiles
from .model import ProjectError

TRANSLATION_STYLE_FILE_FORMAT = "ayvu.translation_style"
TRANSLATION_STYLE_FILE_VERSION = 1
MAX_TRANSLATION_STYLE_FILE_BYTES = 8 * 1024
_KEYS = frozenset(("format", "version", "book_sha256", "target", "style", "note", "saved_at"))


class TranslationStyleStoreError(ProjectError):
    """A bounded code; the message never carries a path, a value or the note."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, repr=False)
class StoredStyle:
    choice: StyleChoice
    saved_at: str

    def __repr__(self) -> str:
        return f"StoredStyle(choice={self.choice!r})"


class TranslationStyleStore:
    """The style choices of every book of one processing folder. Nothing is created until one is saved."""

    def __init__(self, processing_root: Path, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.root = Path(os.path.abspath(processing_root.expanduser())) / "translation-styles"
        self._clock = clock
        self._files = BookFiles(self.root, lock_name=".translation-styles.lock", temporary_prefix=".style-",
                                max_bytes=MAX_TRANSLATION_STYLE_FILE_BYTES, prefix="translation_style",
                                error=TranslationStyleStoreError)

    def __repr__(self) -> str:
        return "TranslationStyleStore()"

    def load(self, book_sha256: str, target: str) -> StoredStyle | None:
        """The saved choice of this book and language, or None when the reader never chose."""
        payload = self._files.read(self._files.path(book_sha256, target))
        if payload is None:
            return None
        try:
            data = json.loads(payload)
        except (ValueError, UnicodeError, RecursionError):
            raise TranslationStyleStoreError("invalid_translation_style_file") from None
        if (type(data) is not dict or set(data) != _KEYS or data["format"] != TRANSLATION_STYLE_FILE_FORMAT
                or data["version"] != TRANSLATION_STYLE_FILE_VERSION or type(data["saved_at"]) is not str):
            raise TranslationStyleStoreError("invalid_translation_style_file")
        if data["book_sha256"] != book_sha256 or data["target"] != target.lower():
            raise TranslationStyleStoreError("translation_style_identity_mismatch")
        try:
            choice = StyleChoice(data["style"], data["note"])
        except LlmCoreError:
            raise TranslationStyleStoreError("invalid_translation_style_file") from None
        return StoredStyle(choice, data["saved_at"])

    def save(self, book_sha256: str, target: str, choice: StyleChoice) -> StoredStyle:
        if type(choice) is not StyleChoice:
            raise TranslationStyleStoreError("invalid_translation_style")
        path = self._files.path(book_sha256, target)
        stored = StoredStyle(choice, self._clock().astimezone(UTC).isoformat(timespec="seconds"))
        with self._files.locked():
            self._files.write(path, {"format": TRANSLATION_STYLE_FILE_FORMAT,
                                     "version": TRANSLATION_STYLE_FILE_VERSION, "book_sha256": book_sha256,
                                     "target": target.lower(), "style": choice.style, "note": choice.note,
                                     "saved_at": stored.saved_at})
        return stored

    def clear(self, book_sha256: str, target: str) -> bool:
        """Remove the saved choice: the book's translations go back to the default style. Returns whether there
        was one."""
        return self._files.remove(self._files.path(book_sha256, target))
