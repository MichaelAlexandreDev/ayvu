"""Matching regressions and compatibility for #456; all glossary data is synthetic."""
import json

import pytest

from ayvu.knowledge.glossary.rules import (
    Glossary, GlossaryEntry, GlossaryError, effective_glossary_reference,
    glossary_to_dict, load_glossary, save_glossary,
)


def test_replacements_never_become_input_to_another_rule(tmp_path):
    path = tmp_path / "chain.json"
    path.write_text('{"cat": "dog", "dog": "cão"}', encoding="utf-8")
    result = load_glossary(path).apply_with_usage("the cat and the dog")
    assert result.text == "the dog and the cão"
    assert result.usage.applied_terms == {"cat": 1, "dog": 1}
    assert result.usage.total_applied == 2


@pytest.mark.parametrize("entries", [
    {"York": "bairro", "New York": "cidade"},
    {"New York": "cidade", "York": "bairro"},
])
def test_longest_overlap_wins_in_either_entry_order(entries):
    result = Glossary(entries).apply_with_usage("New York and York")
    assert result.text == "cidade and Bairro"
    assert result.usage.applied_terms == {"New York": 1, "York": 1}


def test_longest_overlap_keeps_priority_even_at_a_later_start():
    result = Glossary({"red blue": "short", "blue green": "long"}).apply_with_usage("red blue green")
    assert result.text == "red long"
    assert result.usage.applied_terms == {"blue green": 1}


def test_rejected_overlap_does_not_hide_a_later_valid_match_of_the_same_rule():
    result = Glossary({"a a": "b", "xx a": "z"}).apply_with_usage("xx a a a")
    assert result.text == "z b"
    assert result.usage.applied_terms == {"xx a": 1, "a a": 1}


def test_case_adaptation_and_tag_tokens_survive_one_pass():
    glossary = Glossary({"cat": "dog", "dog": "cão", "TAG": "tague", "AYVU": "marcador", "0": "zero"})
    result = glossary.apply_with_usage("__AYVU_TAG_0__ cat Cat CAT __AYVU_TAG_12__ dog")
    assert result.text == "__AYVU_TAG_0__ dog Dog DOG __AYVU_TAG_12__ cão"
    assert result.usage.applied_terms == {"cat": 3, "dog": 1}


@pytest.mark.parametrize("sensitive,expected,count", [
    (False, "Let EUA go to the EUA", 2),
    (True, "Let us go to the EUA", 1),
])
def test_entry_controls_matching_case(tmp_path, sensitive, expected, count):
    path = tmp_path / "case.json"
    path.write_text(json.dumps({"US": {"rule": "translate", "translation": "EUA", "case_sensitive": sensitive}}))
    result = load_glossary(path).apply_with_usage("Let us go to the US")
    assert result.text == expected
    assert result.usage.applied_terms == {"US": count}


def test_mixed_case_modes_and_preserve_case_adaptation():
    glossary = Glossary([
        GlossaryEntry("US", "translate", "eua", case_sensitive=True),
        GlossaryEntry("AI", "preserve", case_sensitive=True),
        GlossaryEntry("cat", "translate", "dog"),
    ])
    assert glossary.apply("US us AI ai CAT Cat cat") == "EUA us AI ai DOG Dog dog"


def test_word_guards_accents_and_unicode_normalization_remain_significant():
    glossary = Glossary({"cat": "dog", "café": "bar"})
    assert glossary.apply("cat catapult _cat cat_ cat2 2cat écat caté (cat) café cafe cafe\u0301") == (
        "dog catapult _cat cat_ cat2 2cat écat caté (dog) bar cafe cafe\u0301"
    )


def test_required_and_forbidden_checks_use_final_text():
    glossary = Glossary([
        GlossaryEntry("cat", "translate", "dog", required=True),
        GlossaryEntry("dog", "translate", "cão", required=True),
        GlossaryEntry("cão", "forbidden"),
    ])
    result = glossary.apply_with_usage("cat dog")
    result.usage.finalize_required_terms(glossary)
    assert result.text == "dog cão"
    assert result.usage.required_terms_present == {"cat": 1, "dog": 1}
    assert result.usage.required_terms_missing == []
    assert result.usage.forbidden_terms_found == {"cão": 1}


@pytest.mark.parametrize("sensitive,present,forbidden", [(True, 1, 1), (False, 2, 2)])
def test_final_checks_respect_case(sensitive, present, forbidden):
    glossary = Glossary([
        GlossaryEntry("US", "preserve", required=True, case_sensitive=sensitive),
        GlossaryEntry("AI", "forbidden", case_sensitive=sensitive),
    ])
    usage = glossary.scan_output("US us AI ai")
    assert usage.required_terms_present == {"US": present}
    assert usage.forbidden_terms_found == {"AI": forbidden}
    assert glossary.forbidden_terms_in("ai") == ([] if sensitive else ["AI"])


@pytest.mark.parametrize("rule", ["translate", "preserve", "forbidden"])
def test_sensitive_entry_serialization_round_trip(tmp_path, rule):
    path = tmp_path / "roundtrip.json"
    entry = GlossaryEntry("US", rule, "EUA" if rule == "translate" else None, case_sensitive=True)
    glossary = Glossary([entry])
    save_glossary(path, glossary)
    assert json.loads(path.read_text())["US"]["case_sensitive"] is True
    assert load_glossary(path).entries == (entry,)


@pytest.mark.parametrize("bad", [0, 1, "true", None, [], {}])
def test_non_boolean_sensitivity_is_rejected(tmp_path, bad):
    path = tmp_path / "bad.json"
    path.write_text(json.dumps({"US": {"rule": "preserve", "case_sensitive": bad}}))
    with pytest.raises(GlossaryError, match="^invalid-case-sensitive$"):
        load_glossary(path)


def test_unknown_fields_are_still_rejected_with_sensitivity(tmp_path):
    path = tmp_path / "unknown.json"
    path.write_text('{"US": {"rule": "preserve", "case_sensitive": true, "unknown": true}}')
    with pytest.raises(GlossaryError, match="unsupported fields: unknown"):
        load_glossary(path)


@pytest.mark.parametrize("sensitive", [(False, False), (True, False), (False, True)])
def test_case_only_duplicates_refused_on_load_and_save(tmp_path, sensitive):
    # One of them matches any case, so the other could never apply.
    path = tmp_path / "duplicates.json"
    path.write_text(json.dumps({term: {"rule": "preserve", "case_sensitive": flag}
                                for term, flag in zip(("Rome", "rome"), sensitive)}))
    before = path.read_bytes()
    with pytest.raises(GlossaryError, match="^duplicate-case-term$"):
        load_glossary(path)
    entries = tuple(GlossaryEntry(term, "preserve", case_sensitive=flag) for term, flag in zip(("Rome", "rome"), sensitive))
    with pytest.raises(GlossaryError, match="^duplicate-case-term$"):
        Glossary(entries)
    # Exercise save's own validation, even if a caller bypasses the constructor.
    invalid = object.__new__(Glossary)
    object.__setattr__(invalid, "entries", entries)
    with pytest.raises(GlossaryError, match="^duplicate-case-term$"):
        save_glossary(path, invalid)
    assert path.read_bytes() == before


def test_legacy_serialization_and_references_remain_unchanged():
    implicit = Glossary({"US": "EUA"})
    explicit = Glossary([GlossaryEntry("US", "translate", "EUA", case_sensitive=False)])
    assert glossary_to_dict(implicit) == glossary_to_dict(explicit) == {"US": {"rule": "translate", "translation": "EUA"}}
    assert effective_glossary_reference(implicit) == effective_glossary_reference(explicit) == (
        "glossary:c19fee31b6d11699e8315d968aefee69b65e47718577c658d0fbf607aa9cc382"
    )
    assert effective_glossary_reference(None) == "glossary:4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945"
    # #456, on purpose: only explicit sensitivity adds a field to the effective reference.
    assert effective_glossary_reference(Glossary([GlossaryEntry("US", "translate", "EUA", case_sensitive=True)])) == (
        "glossary:fcf46d0592007e1508e778a39ce63e6eb577803412a797103b8589acad376cd2"
    )


def test_case_sensitive_terms_that_differ_by_case_both_apply(tmp_path):
    # #456: `US` and `us` may coexist when both match their own case; each applies only to its own spelling.
    path = tmp_path / "sensitive.json"
    path.write_text(json.dumps({"US": {"rule": "translate", "translation": "EUA", "case_sensitive": True},
                                "us": {"rule": "translate", "translation": "nós", "case_sensitive": True}}))
    glossary = load_glossary(path)
    assert glossary.apply_with_usage("Let us visit the US").text == "Let nós visit the EUA"
