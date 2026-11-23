"""The work profile of a book (#418): a short, closed description that every LLM translation request of the
book carries as data, so that its chapters agree on voice, forms of address and dialogue punctuation.

It describes the book; it never prescribes a translation style. Every text field is written in the target
language. The profile is private book data: its representation is redacted, and an error names the field and
why, never a value. Nothing here performs I/O.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from .model import LlmCoreError

WORK_PROFILE_FORMAT = "ayvu.work_profile"
WORK_PROFILE_SCHEMA_REVISION = 1
DIALOGUE_CONVENTIONS = ("quotes", "em_dash")
NAME_DECISIONS = ("keep", "translate")
TEXT_FIELDS = ("genre", "period_and_setting", "narrator", "register", "forms_of_address")
FIELDS = (*TEXT_FIELDS, "dialogue_convention", "recurring_names", "notes")
NAME_FIELDS = ("name", "decision", "note")
MAX_TEXT_CHARS = 500
MAX_NOTES_CHARS = 1000
MAX_NAMES = 40
MAX_NAME_CHARS = 100
MAX_NAME_NOTE_CHARS = 300
MAX_PROFILE_BYTES = 16 * 1024
_ALLOWED_CONTROLS = frozenset("\n\t")

# Every property is required, as strict structured outputs need. The length bounds are checked here as well:
# ``strict_schema`` drops them for the APIs that refuse them.
WORK_PROFILE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": list(FIELDS),
    "properties": {
        **{name: {"type": "string", "maxLength": MAX_TEXT_CHARS} for name in TEXT_FIELDS},
        "dialogue_convention": {"type": "string", "enum": list(DIALOGUE_CONVENTIONS)},
        "recurring_names": {"type": "array", "maxItems": MAX_NAMES, "items": {
            "type": "object",
            "additionalProperties": False,
            "required": list(NAME_FIELDS),
            "properties": {
                "name": {"type": "string", "maxLength": MAX_NAME_CHARS},
                "decision": {"type": "string", "enum": list(NAME_DECISIONS)},
                "note": {"type": "string", "maxLength": MAX_NAME_NOTE_CHARS},
            },
        }},
        "notes": {"type": "string", "maxLength": MAX_NOTES_CHARS},
    },
}


class WorkProfileError(LlmCoreError):
    """A profile that breaks the schema. ``field`` names where; neither says what the value was."""

    def __init__(self, code: str, field: str) -> None:
        super().__init__(f"{code}:{field}")
        self.code, self.field = code, field


def _text(value: object, field: str, limit: int, *, required: bool) -> str:
    if type(value) is not str:
        raise WorkProfileError("not_text", field)
    if required and not value.strip():
        raise WorkProfileError("empty", field)
    if len(value) > limit:
        raise WorkProfileError("too_long", field)
    if any(ord(character) < 32 and character not in _ALLOWED_CONTROLS for character in value):
        raise WorkProfileError("control_character", field)
    return value


@dataclass(frozen=True, repr=False)
class RecurringName:
    """A name or term that recurs, and whether a translation keeps it as in the source or translates it."""

    name: str
    decision: str
    note: str = ""

    def __post_init__(self) -> None:
        _text(self.name, "recurring_names.name", MAX_NAME_CHARS, required=True)
        if self.decision not in NAME_DECISIONS:
            raise WorkProfileError("unknown_value", "recurring_names.decision")
        _text(self.note, "recurring_names.note", MAX_NAME_NOTE_CHARS, required=False)

    def __repr__(self) -> str:
        return f"RecurringName(decision={self.decision!r})"

    def to_mapping(self) -> dict:
        return {"name": self.name, "decision": self.decision, "note": self.note}


@dataclass(frozen=True, repr=False)
class WorkProfile:
    genre: str
    period_and_setting: str
    narrator: str
    register: str
    forms_of_address: str
    dialogue_convention: str
    recurring_names: tuple[RecurringName, ...] = ()
    notes: str = ""

    def __post_init__(self) -> None:
        for field in TEXT_FIELDS:
            _text(getattr(self, field), field, MAX_TEXT_CHARS, required=True)
        if self.dialogue_convention not in DIALOGUE_CONVENTIONS:
            raise WorkProfileError("unknown_value", "dialogue_convention")
        names = self.recurring_names
        if type(names) is not tuple or any(type(item) is not RecurringName for item in names):
            raise WorkProfileError("not_a_list", "recurring_names")
        if len(names) > MAX_NAMES:
            raise WorkProfileError("too_many", "recurring_names")
        if len({item.name.strip().casefold() for item in names}) != len(names):
            raise WorkProfileError("duplicate_name", "recurring_names")
        _text(self.notes, "notes", MAX_NOTES_CHARS, required=False)
        if len(self.canonical_json().encode("utf-8")) > MAX_PROFILE_BYTES:
            raise WorkProfileError("too_long", "work_profile")

    def __repr__(self) -> str:
        return f"WorkProfile(dialogue_convention={self.dialogue_convention!r}, names={len(self.recurring_names)})"

    def to_mapping(self) -> dict:
        """The profile as the translation request carries it, in the schema's field order."""
        values = {field: getattr(self, field) for field in FIELDS}
        values["recurring_names"] = [item.to_mapping() for item in self.recurring_names]
        return values

    def canonical_json(self) -> str:
        return json.dumps(self.to_mapping(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def editable_json(self) -> str:
        """The form a reader edits: indented, in the schema's field order."""
        return json.dumps(self.to_mapping(), ensure_ascii=False, indent=2) + "\n"

    @property
    def digest(self) -> str:
        """What identifies the profile in a cache entry, a report or a log; the profile itself never goes there."""
        payload = json.dumps([WORK_PROFILE_FORMAT, WORK_PROFILE_SCHEMA_REVISION, self.to_mapping()],
                             ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()

    @property
    def reference(self) -> str:
        """The digest as an opaque reference (``work_profile:<hex>``), the form a cache identity value takes."""
        return "work_profile:" + self.digest.removeprefix("sha256:")


def _name(value: object, index: int) -> RecurringName:
    if type(value) is not dict:
        raise WorkProfileError("not_an_object", f"recurring_names[{index}]")
    missing = [field for field in NAME_FIELDS if field not in value]
    if missing:
        raise WorkProfileError("missing_field", f"recurring_names[{index}].{missing[0]}")
    if set(value) - set(NAME_FIELDS):
        raise WorkProfileError("unknown_field", f"recurring_names[{index}]")
    try:
        return RecurringName(value["name"], value["decision"], value["note"])
    except WorkProfileError as error:
        raise WorkProfileError(error.code, error.field.replace("recurring_names", f"recurring_names[{index}]")) from None


def profile_from_mapping(value: object) -> WorkProfile:
    """A profile from decoded JSON, refused with the first field that breaks the schema."""
    if type(value) is not dict:
        raise WorkProfileError("not_an_object", "work_profile")
    missing = [field for field in FIELDS if field not in value]
    if missing:
        raise WorkProfileError("missing_field", missing[0])
    if set(value) - set(FIELDS):
        raise WorkProfileError("unknown_field", "work_profile")
    names = value["recurring_names"]
    if type(names) is not list:
        raise WorkProfileError("not_a_list", "recurring_names")
    if len(names) > MAX_NAMES:
        raise WorkProfileError("too_many", "recurring_names")
    return WorkProfile(*(value[field] for field in TEXT_FIELDS), value["dialogue_convention"],
                       tuple(_name(item, index) for index, item in enumerate(names)), value["notes"])


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise WorkProfileError("duplicate_field", "work_profile")
    return dict(pairs)


def profile_from_json(text: str) -> WorkProfile:
    """A profile a reader edited. Anything but one JSON object that follows the schema is refused."""
    if type(text) is not str or len(text.encode("utf-8")) > 4 * MAX_PROFILE_BYTES:
        raise WorkProfileError("too_long", "work_profile")
    try:
        value = json.loads(text, object_pairs_hook=_unique_keys,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except WorkProfileError:
        raise
    except (ValueError, RecursionError):
        raise WorkProfileError("invalid_json", "work_profile") from None
    return profile_from_mapping(value)
