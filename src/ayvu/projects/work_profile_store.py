"""The work profiles of a book (#418), kept in the private project workspace: a draft and an approved profile.

One small JSON file per book and target language, named by the book's SHA-256, in the processing folder's
``work-profiles`` directory, beside its ``projects``. A translation of that book into that language finds it
whatever the configuration of its project. A generated or edited profile is a draft; ``approve`` makes it the
approved profile, the only one a translation sends. The file is bounded, written atomically under a lock as a
project manifest is, and private: it holds text derived from the book. Errors carry a bounded code only.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator

from ..providers.llm import WorkProfile, WorkProfileError, profile_from_json, profile_from_mapping
from .model import LANGUAGE, ProjectError
from .store import ProjectStoreError, _read_regular, _safe_components, _workspace_lock

WORK_PROFILE_FILE_FORMAT = "ayvu.work_profiles"
WORK_PROFILE_FILE_VERSION = 1
MAX_WORK_PROFILE_FILE_BYTES = 64 * 1024
MAX_GENERATOR_CHARS = 300
_SHA256 = re.compile(r"[0-9a-f]{64}")
_KEYS = frozenset(("format", "version", "book_sha256", "target", "draft", "approved"))
_ENTRY_KEYS = frozenset(("profile", "digest", "generated_by", "saved_at"))


class WorkProfileStoreError(ProjectError):
    """A bounded code; the message never carries a path, a value or the profile. ``field`` names the field of
    a refused profile, never its value."""

    def __init__(self, code: str, field: str | None = None) -> None:
        super().__init__(code if field is None else f"{code}:{field}")
        self.code, self.field = code, field


@dataclass(frozen=True, repr=False)
class StoredProfile:
    """One saved profile. ``generated_by`` names ``<provider>:<model>``, or ``edited`` for a reader's edit."""

    profile: WorkProfile
    generated_by: str
    saved_at: str

    def __repr__(self) -> str:
        return f"StoredProfile(digest={self.profile.digest!r})"


@dataclass(frozen=True, repr=False)
class BookProfiles:
    draft: StoredProfile | None = None
    approved: StoredProfile | None = None

    def __repr__(self) -> str:
        return f"BookProfiles(draft={self.draft is not None}, approved={self.approved is not None})"


def _entry(value: object) -> StoredProfile | None:
    if value is None:
        return None
    if type(value) is not dict or set(value) != _ENTRY_KEYS:
        raise WorkProfileStoreError("invalid_work_profile_file")
    try:
        profile = profile_from_mapping(value["profile"])
    except WorkProfileError:
        raise WorkProfileStoreError("invalid_work_profile_file") from None
    if value["digest"] != profile.digest:
        raise WorkProfileStoreError("work_profile_digest_mismatch")
    generator, saved_at = value["generated_by"], value["saved_at"]
    if type(generator) is not str or not 1 <= len(generator) <= MAX_GENERATOR_CHARS or type(saved_at) is not str:
        raise WorkProfileStoreError("invalid_work_profile_file")
    return StoredProfile(profile, generator, saved_at)


def _encoded(entry: StoredProfile | None) -> dict | None:
    if entry is None:
        return None
    return {"profile": entry.profile.to_mapping(), "digest": entry.profile.digest, "generated_by": entry.generated_by,
            "saved_at": entry.saved_at}


class WorkProfileStore:
    """The profiles of every book of one processing folder. Nothing is created until a profile is saved."""

    def __init__(self, processing_root: Path, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self.root = Path(os.path.abspath(processing_root.expanduser())) / "work-profiles"
        self._clock = clock

    def __repr__(self) -> str:
        return "WorkProfileStore()"

    def _path(self, book_sha256: str, target: str) -> Path:
        if not isinstance(book_sha256, str) or not _SHA256.fullmatch(book_sha256):
            raise WorkProfileStoreError("invalid_book_identity")
        if not isinstance(target, str) or not LANGUAGE.fullmatch(target):
            raise WorkProfileStoreError("invalid_language")
        return self.root / f"{book_sha256}.{target.lower()}.json"

    def load(self, book_sha256: str, target: str) -> BookProfiles:
        """What is saved for this book and language; nothing saved is an empty ``BookProfiles``."""
        path = self._path(book_sha256, target)
        try:
            payload = _read_regular(path, MAX_WORK_PROFILE_FILE_BYTES)
        except FileNotFoundError:
            return BookProfiles()
        except ProjectStoreError as error:
            raise WorkProfileStoreError("work_profile_" + str(error)) from None
        except OSError:
            raise WorkProfileStoreError("work_profile_unreadable") from None
        try:
            data = json.loads(payload)
        except (ValueError, UnicodeError, RecursionError):
            raise WorkProfileStoreError("invalid_work_profile_file") from None
        if (type(data) is not dict or set(data) != _KEYS or data["format"] != WORK_PROFILE_FILE_FORMAT
                or data["version"] != WORK_PROFILE_FILE_VERSION):
            raise WorkProfileStoreError("invalid_work_profile_file")
        if data["book_sha256"] != book_sha256 or data["target"] != target.lower():
            raise WorkProfileStoreError("work_profile_identity_mismatch")
        return BookProfiles(_entry(data["draft"]), _entry(data["approved"]))

    def approved(self, book_sha256: str, target: str) -> WorkProfile | None:
        stored = self.load(book_sha256, target).approved
        return None if stored is None else stored.profile

    def save_draft(self, book_sha256: str, target: str, profile: WorkProfile, generated_by: str) -> BookProfiles:
        """A new draft; the approved profile, if any, is kept until another is approved."""
        if type(profile) is not WorkProfile or not isinstance(generated_by, str) or not generated_by:
            raise WorkProfileStoreError("invalid_work_profile")
        entry = StoredProfile(profile, generated_by[:MAX_GENERATOR_CHARS], self._now())
        return self._update(book_sha256, target, lambda current: replace(current, draft=entry))

    def save_edit(self, book_sha256: str, target: str, text: str, generated_by: str = "edited") -> BookProfiles:
        """A reader's edit becomes the draft once it follows the schema. Otherwise it is refused with the field
        named, and nothing saved changes."""
        try:
            profile = profile_from_json(text)
        except WorkProfileError as error:
            raise WorkProfileStoreError(error.code, error.field) from None
        return self.save_draft(book_sha256, target, profile, generated_by)

    def approve(self, book_sha256: str, target: str) -> BookProfiles:
        """The draft becomes the approved profile. Without a draft, nothing changes and ``no_draft`` is raised."""
        def promote(current: BookProfiles) -> BookProfiles:
            if current.draft is None:
                raise WorkProfileStoreError("no_draft")
            return BookProfiles(None, replace(current.draft, saved_at=self._now()))

        return self._update(book_sha256, target, promote)

    def clear(self, book_sha256: str, target: str) -> bool:
        """Remove both profiles of this book and language. Returns whether there was a file to remove."""
        path = self._path(book_sha256, target)
        if not self.root.exists():
            return False
        with self._locked():
            try:
                _safe_components(path).unlink()
            except FileNotFoundError:
                return False
            self._sync(path.parent)
        return True

    def _now(self) -> str:
        return self._clock().astimezone(UTC).isoformat(timespec="seconds")

    @contextmanager
    def _locked(self) -> Iterator[None]:
        """The folder's lock, held for one read-change-write; a store error keeps its own code."""
        try:
            root = _safe_components(self.root)
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            if os.name != "nt":
                root.chmod(0o700)
            with _workspace_lock(root / ".work-profiles.lock"):
                yield
        except WorkProfileStoreError:
            raise
        except ProjectStoreError as error:
            raise WorkProfileStoreError("work_profile_busy" if str(error) == "workspace_busy"
                                        else "work_profile_unwritable") from None
        except OSError:
            raise WorkProfileStoreError("work_profile_unwritable") from None

    def _update(self, book_sha256: str, target: str, change: Callable[[BookProfiles], BookProfiles]) -> BookProfiles:
        path = self._path(book_sha256, target)
        with self._locked():
            updated = change(self.load(book_sha256, target))
            self._write(path, {"format": WORK_PROFILE_FILE_FORMAT, "version": WORK_PROFILE_FILE_VERSION,
                               "book_sha256": book_sha256, "target": target.lower(),
                               "draft": _encoded(updated.draft), "approved": _encoded(updated.approved)})
        return updated

    def _write(self, path: Path, data: dict) -> None:
        payload = (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
        if len(payload) > MAX_WORK_PROFILE_FILE_BYTES:
            raise WorkProfileStoreError("work_profile_too_large")
        _safe_components(path)
        if path.exists() and path.stat().st_nlink != 1:
            raise WorkProfileStoreError("work_profile_alias")
        fd, name = tempfile.mkstemp(prefix=".profile-", suffix=".tmp", dir=path.parent)
        temporary = Path(name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
        self._sync(path.parent)

    @staticmethod
    def _sync(directory: Path) -> None:
        if os.name != "nt":
            try:
                fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            except OSError:
                raise WorkProfileStoreError("work_profile_commit_uncertain") from None
