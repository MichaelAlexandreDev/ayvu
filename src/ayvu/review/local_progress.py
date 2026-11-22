"""A review package file as the place a person's decisions are kept (#385).

Every decision rewrites the file atomically: the new bytes go to a temporary file in the same folder, are
flushed to disk, and replace the package in one step, so a stop at any moment leaves the old or the new package,
never half of one. The first write also keeps one ``.bak`` copy of the package as it was; it is never replaced
afterwards. The file stays a valid version 3 package with the same package id and identity columns, so stopping
and resuming is opening the same file, and ``apply-review`` accepts it.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from .acceptance import (
    ProgressCounts, SuggestionCard, accept_units, edit_unit, keep_machine, matching_units, open_cards, progress_counts,
    require_v3,
)
from .exchange_codec import decode_review_package, encode_review_package
from .exchange_model import ReviewExchangeError, ReviewPackage
from .local_files import read_review_input
from . import ReviewApplicationError


def backup_path(path: Path) -> Path:
    return path.with_name(path.name + ".bak")


def write_atomically(path: Path, data: bytes) -> None:
    """Temp file next to the package, fsync, then replace. The first call keeps the original as ``.bak``."""
    directory = path.parent
    backup = backup_path(path)
    try:
        if not backup.exists() and path.exists():
            _write_new(backup, path.read_bytes())
        descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=directory)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        _sync_directory(directory)
    except OSError:
        raise ReviewExchangeError("review_file_unwritable") from None


def _write_new(path: Path, data: bytes) -> None:
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _sync_directory(directory: Path) -> None:
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


class ReviewProgress:
    """Opens a version 3 package and keeps each decision in the same file."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        try:
            self._package = decode_review_package(read_review_input(self._path))
        except ReviewApplicationError as error:
            raise ReviewExchangeError(error.code) from None
        require_v3(self._package)

    def __repr__(self) -> str:
        return "ReviewProgress()"

    @property
    def package(self) -> ReviewPackage:
        return self._package

    def counts(self) -> ProgressCounts:
        return progress_counts(self._package)

    def cards(self) -> tuple[SuggestionCard, ...]:
        return open_cards(self._package)

    def matching(self, findings=(), severities=()) -> tuple[str, ...]:
        return matching_units(self._package, findings, severities)

    def accept(self, unit_ids: tuple[str, ...]) -> int:
        if not unit_ids:
            return 0
        self._save(accept_units(self._package, tuple(unit_ids)))
        return len(unit_ids)

    def edit(self, unit_id: str, local_text: str) -> None:
        self._save(edit_unit(self._package, unit_id, local_text))

    def keep(self, unit_id: str) -> None:
        self._save(keep_machine(self._package, unit_id))

    def _save(self, package: ReviewPackage) -> None:
        write_atomically(self._path, encode_review_package(package))
        self._package = package
