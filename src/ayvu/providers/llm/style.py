"""The translation style a reader chooses for a book (#419), and the reader's own note.

A style is fixed instruction text, Ayvu's and never the book's: translation prompt v3 carries the chosen one in
its system text, so the style is part of the prompt's digest. ``equilibrado`` is the style of a reader who never
chose. The note is the reader's own words and travels as data under ``style_note`` in the user JSON, bounded;
only its digest is semantic identity, and only the digest may reach a log, a report or provenance.
"""
from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import dataclass

from .model import LlmCoreError

FLUENTE, EQUILIBRADO, EPOCA = "fluente", "equilibrado", "epoca"
STYLES = (FLUENTE, EQUILIBRADO, EPOCA)
DEFAULT_STYLE = EQUILIBRADO
MAX_STYLE_NOTE_CHARS = 500
STYLE_NOTE_FORMAT = "ayvu.style_note"
STYLE_NOTE_REVISION = 1
# The prototype's wording (#419), validated on two public-domain books; "the target language" keeps it right for
# a target that is not Portuguese, and the rule that carries it names Brazilian Portuguese for Portuguese.
STYLE_TEXT = {
    FLUENTE: (
        "Fluent and contemporary. Write as a good translator would for today's readers: natural, current language"
        " that reads easily, with modern vocabulary and word order and current forms of address. You may split or"
        " reorder long sentences when that reads better, but keep every meaning, event, image and nuance of the"
        " original; never summarise and never add."),
    EQUILIBRADO: (
        "Balanced. Keep the original's tone, and a light period flavour where it carries meaning, in clear and"
        " natural language; avoid both archaisms that sound stilted today and modern slang. Follow the original's"
        " sentence structure unless it would read awkwardly."),
    EPOCA: (
        "Faithful to the period. Keep the original's period voice: a formal, literary register; vocabulary and forms"
        " of address that fit the time of the book (in Portuguese, o senhor and a senhora, and tu or vós where the"
        " original's usage calls for them); and the original's sentence rhythm and long periods. Do not modernise"
        " expressions, but stay correct and readable."),
}
_ALLOWED_CONTROLS = frozenset("\n\t")


def check_style(value: object) -> str:
    if not isinstance(value, str) or value not in STYLES:
        raise LlmCoreError("invalid_style")
    return value


def check_note(value: object) -> str | None:
    """The note as it is sent: trimmed, and None when empty. A longer note or a control character is refused."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise LlmCoreError("invalid_style_note")
    note = value.strip()
    if any(unicodedata.category(character) == "Cc" and character not in _ALLOWED_CONTROLS for character in note):
        raise LlmCoreError("invalid_style_note")
    if len(note) > MAX_STYLE_NOTE_CHARS:
        raise LlmCoreError("style_note_too_long")
    return note or None


def note_reference(note: str) -> str:
    """The note's semantic identity: its digest, never its words."""
    payload = json.dumps([STYLE_NOTE_FORMAT, STYLE_NOTE_REVISION, note], ensure_ascii=False, separators=(",", ":"))
    return "style_note:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True, repr=False)
class StyleChoice:
    """A book's style and the reader's note, as a translation sends them. ``note`` is already checked."""

    style: str = DEFAULT_STYLE
    note: str | None = None

    def __post_init__(self) -> None:
        check_style(self.style)
        if check_note(self.note) != self.note:
            raise LlmCoreError("invalid_style_note")

    def __repr__(self) -> str:
        return f"StyleChoice(style={self.style!r}, note={self.note is not None})"

    @classmethod
    def of(cls, style: object = DEFAULT_STYLE, note: object = None) -> StyleChoice:
        """A choice from what a reader typed: the note is trimmed, and an empty one is no note."""
        return cls(check_style(style), check_note(note))

    @property
    def note_reference(self) -> str | None:
        return None if self.note is None else note_reference(self.note)
