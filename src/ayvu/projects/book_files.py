"""Small private JSON files kept per book and target language in the processing folder (#418).

A file is named by the book's SHA-256 and the target language, in one folder of the processing root. It is
bounded, read without following links, written atomically under the folder's lock as a project manifest is, and
private (0700 folder): it holds text derived from the book or the reader's own words. Errors carry a bounded code
only, made with the owning store's error type and code prefix.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

from .model import LANGUAGE, ProjectError
from .store import ProjectStoreError, _read_regular, _safe_components, _workspace_lock

_SHA256 = re.compile(r"[0-9a-f]{64}")


class BookFiles:
    """One folder of book files. ``prefix`` starts the codes of the owner's errors, ``error`` makes them."""

    def __init__(self, root: Path, *, lock_name: str, temporary_prefix: str, max_bytes: int, prefix: str,
                 error: Callable[[str], ProjectError]) -> None:
        self.root, self._lock_name, self._temporary_prefix = root, lock_name, temporary_prefix
        self._max_bytes, self._prefix, self._error = max_bytes, prefix, error

    def __repr__(self) -> str:
        return "BookFiles()"

    def path(self, book_sha256: str, target: str) -> Path:
        if not isinstance(book_sha256, str) or not _SHA256.fullmatch(book_sha256):
            raise self._error("invalid_book_identity")
        if not isinstance(target, str) or not LANGUAGE.fullmatch(target):
            raise self._error("invalid_language")
        return self.root / f"{book_sha256}.{target.lower()}.json"

    def read(self, path: Path) -> bytes | None:
        """The file's bytes, or None when there is no file."""
        try:
            return _read_regular(path, self._max_bytes)
        except FileNotFoundError:
            return None
        except ProjectStoreError as error:
            raise self._error(f"{self._prefix}_{error}") from None
        except OSError:
            raise self._error(f"{self._prefix}_unreadable") from None

    def remove(self, path: Path) -> bool:
        """Whether there was a file to remove."""
        if not self.root.exists():
            return False
        with self.locked():
            try:
                _safe_components(path).unlink()
            except FileNotFoundError:
                return False
            self.sync(path.parent)
        return True

    @contextmanager
    def locked(self) -> Iterator[None]:
        """The folder's lock, held for one read-change-write; an owner's error keeps its own code."""
        try:
            root = _safe_components(self.root)
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            if os.name != "nt":
                root.chmod(0o700)
            with _workspace_lock(root / self._lock_name):
                yield
        except ProjectStoreError as error:
            raise self._error(f"{self._prefix}_busy" if str(error) == "workspace_busy"
                              else f"{self._prefix}_unwritable") from None
        except ProjectError:
            raise
        except OSError:
            raise self._error(f"{self._prefix}_unwritable") from None

    def write(self, path: Path, data: dict) -> None:
        payload = (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        if len(payload) > self._max_bytes:
            raise self._error(f"{self._prefix}_too_large")
        _safe_components(path)
        if path.exists() and path.stat().st_nlink != 1:
            raise self._error(f"{self._prefix}_alias")
        fd, name = tempfile.mkstemp(prefix=self._temporary_prefix, suffix=".tmp", dir=path.parent)
        temporary = Path(name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        self.sync(path.parent)

    def sync(self, directory: Path) -> None:
        if os.name != "nt":
            try:
                fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            except OSError:
                raise self._error(f"{self._prefix}_commit_uncertain") from None
