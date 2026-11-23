"""The work profile's closed schema (#418): its fields, the dialogue convention enum, its bounds and its digest."""
from __future__ import annotations

import json

import pytest

from ayvu.providers.llm import (
    DIALOGUE_CONVENTIONS, WORK_PROFILE_SCHEMA, RecurringName, WorkProfile, WorkProfileError, profile_from_json,
    profile_from_mapping, strict_schema,
)
from tests.support.work_profile_fakes import PROFILE, profile_mapping, work_profile


def refused(value) -> WorkProfileError:
    with pytest.raises(WorkProfileError) as caught:
        profile_from_mapping(value)
    return caught.value


def test_a_profile_keeps_its_fields_in_the_schema_order_and_reads_back():
    profile = work_profile()
    assert list(profile.to_mapping()) == list(WORK_PROFILE_SCHEMA["required"]) == [
        "genre", "period_and_setting", "narrator", "register", "forms_of_address", "dialogue_convention",
        "recurring_names", "notes"]
    assert profile.to_mapping() == PROFILE
    assert profile_from_json(profile.editable_json()) == profile
    assert profile.recurring_names[1] == RecurringName("Humbug", "translate", "Interjeição de desprezo: 'Balela!'.")


def test_the_dialogue_convention_is_an_explicit_enum():
    assert DIALOGUE_CONVENTIONS == ("quotes", "em_dash")
    assert work_profile(dialogue_convention="quotes").dialogue_convention == "quotes"
    for value in ("aspas", "travessão ou aspas", "", None, "EM_DASH"):
        error = refused(profile_mapping(dialogue_convention=value))
        assert (error.code, error.field) == ("unknown_value", "dialogue_convention")


def test_a_name_decision_is_keep_or_translate_and_the_refusal_names_the_item():
    names = [{"name": "Scrooge", "decision": "keep", "note": ""}, {"name": "Marley", "decision": "manter", "note": ""}]
    error = refused(profile_mapping(recurring_names=names))
    assert (error.code, error.field) == ("unknown_value", "recurring_names[1].decision")
    error = refused(profile_mapping(recurring_names=[{"name": "Scrooge", "decision": "keep"}]))
    assert (error.code, error.field) == ("missing_field", "recurring_names[0].note")


@pytest.mark.parametrize("changes,code,field", [
    ({"genre": "x" * 501}, "too_long", "genre"),
    ({"notes": "x" * 1001}, "too_long", "notes"),
    ({"narrator": "   "}, "empty", "narrator"),
    ({"register": 3}, "not_text", "register"),
    ({"period_and_setting": "linha\x00"}, "control_character", "period_and_setting"),
    ({"recurring_names": "Scrooge"}, "not_a_list", "recurring_names"),
    ({"recurring_names": [{"name": f"N{index}", "decision": "keep", "note": ""} for index in range(41)]},
     "too_many", "recurring_names"),
    ({"recurring_names": [{"name": "Scrooge", "decision": "keep", "note": ""},
                          {"name": " scrooge", "decision": "translate", "note": ""}]}, "duplicate_name", "recurring_names"),
    ({"recurring_names": [{"name": "N" * 101, "decision": "keep", "note": ""}]}, "too_long", "recurring_names[0].name"),
])
def test_each_bound_is_refused_with_the_field_named(changes, code, field):
    error = refused(profile_mapping(**changes))
    assert (error.code, error.field) == (code, field)
    assert str(error) == f"{code}:{field}"


def test_the_whole_profile_is_bounded_too():
    huge = profile_mapping(**{field: "x" * 500 for field in ("genre", "period_and_setting", "narrator", "register",
                                                            "forms_of_address")}, notes="x" * 1000,
                           recurring_names=[{"name": f"Nome {index}", "decision": "keep", "note": "n" * 300}
                                            for index in range(40)])
    error = refused(huge)
    assert (error.code, error.field) == ("too_long", "work_profile")


@pytest.mark.parametrize("text,code,field", [
    ("not json", "invalid_json", "work_profile"),
    ("[]", "not_an_object", "work_profile"),
    ('{"genre": "a", "genre": "b"}', "duplicate_field", "work_profile"),
    (json.dumps({key: value for key, value in PROFILE.items() if key != "notes"}), "missing_field", "notes"),
    (json.dumps({**PROFILE, "style": "modernise"}), "unknown_field", "work_profile"),
    ('{"genre": NaN}', "invalid_json", "work_profile"),
])
def test_an_edit_that_is_not_one_valid_object_is_refused(text, code, field):
    with pytest.raises(WorkProfileError) as caught:
        profile_from_json(text)
    assert (caught.value.code, caught.value.field) == (code, field)


def test_the_digest_is_stable_and_follows_every_value():
    profile = work_profile()
    assert profile.digest == work_profile().digest and profile.digest.startswith("sha256:")
    assert profile.reference == "work_profile:" + profile.digest.removeprefix("sha256:")
    for changes in ({"genre": "Romance."}, {"dialogue_convention": "quotes"}, {"notes": ""},
                    {"recurring_names": PROFILE["recurring_names"][:1]}):
        assert work_profile(**changes).digest != profile.digest


def test_nothing_of_the_profile_is_in_its_representation_or_its_errors():
    profile = work_profile()
    assert "Scrooge" not in repr(profile) and "Londres" not in repr(profile)
    assert "Scrooge" not in repr(profile.recurring_names[0])
    error = refused(profile_mapping(dialogue_convention="Londres secreta"))
    assert "Londres" not in str(error)


def test_the_schema_is_strict_and_the_api_copy_drops_only_the_bounds():
    strict = strict_schema(WORK_PROFILE_SCHEMA)
    assert strict["additionalProperties"] is False and set(strict["required"]) == set(strict["properties"])
    assert strict["properties"]["dialogue_convention"]["enum"] == ["quotes", "em_dash"]
    assert "maxLength" not in json.dumps(strict) and "maxItems" not in json.dumps(strict)
    assert "maxLength" in json.dumps(WORK_PROFILE_SCHEMA)


def test_a_profile_built_directly_is_checked_as_well():
    with pytest.raises(WorkProfileError):
        WorkProfile("g", "p", "n", "r", "f", "travessão")
    with pytest.raises(WorkProfileError):
        WorkProfile("g", "p", "n", "r", "f", "quotes", recurring_names=[RecurringName("A", "keep")])
