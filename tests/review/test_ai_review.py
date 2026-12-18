"""The rules of the LLM review of a package (#384): what is sent, and what of an answer may be written."""
from __future__ import annotations

import json
from dataclasses import replace

import pytest

from ayvu.composition.builders.llm import glossary_hints
from ayvu.knowledge.cache import CacheAuthorizationPolicy, exact_entry_key
from ayvu.knowledge.glossary import load_glossary
from ayvu.review.ai_review import _hints
from ayvu.review.ai_review_cache import REVIEW_VALUE_KIND, review_input
from ayvu.review.ai_review_model import AiReviewUnit
from tests.review.test_ai_review_cache import operation

from ayvu.providers.llm import GlossaryHint, GlossaryRule, ReviewAnswer
from ayvu.review import AiReviewStopped, encode_review_package, review_package, review_units
from ayvu.review.ai_review import checked_suggestion
from ayvu.review.ai_review_model import AiReviewOutcome
from tests.review.review_exchange_support import make_context

HTML = (b'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>Hello <em>reader</em></p><p>Second line.</p>'
        b'<p>Visit https://example.org now</p><p>...</p></body></html>')


def context():
    *_, documents, _machine, package = make_context(HTML)
    order = tuple(unit.unit_id for document in documents for unit in document.units)
    return package, order


class Reviewer:
    """Answers each unit through ``answer(unit)``; records what it was sent."""

    def __init__(self, answer=lambda unit: AiReviewOutcome(ReviewAnswer("none"))):
        self.answer, self.sent = answer, []

    def review(self, units):
        self.sent.extend(units)
        return tuple(self.answer(unit) for unit in units)


class Recorder:
    def __init__(self):
        self.records = []

    def record(self, unit, outcome, row):
        self.records.append((unit.unit_id, outcome, row))


def test_units_are_sent_in_reading_order_with_local_tokens_neighbours_and_their_glossary_rules():
    package, order = context()
    glossary = (GlossaryHint(GlossaryRule.TRANSLATE, "reader", "leitor"),
                GlossaryHint(GlossaryRule.PRESERVE, "Ayvu"))
    [units] = review_units(package, order, glossary)
    assert [unit.source for unit in units] == ["Hello __AYVU_TAG_0__reader__AYVU_TAG_1__", "Second line.",
                                               "Visit https://example.org now"]
    assert units[0].translation == "Hello __AYVU_TAG_0__reader__AYVU_TAG_1__ [machine]"
    assert units[0].glossary == glossary[:1] and units[1].glossary == ()
    assert units[0].context == (("next", "Second line."),)
    assert units[1].context == (("previous", "Hello reader"), ("next", "Visit https://example.org now"))


def test_a_row_a_person_reviewed_and_a_row_without_words_are_not_sent():
    package, order = context()
    reviewed = next(row for row in package.rows if row.source_text == "Second line.")
    package = replace(package, rows=tuple(replace(row, review_status="reviewed") if row is reviewed else row
                                          for row in package.rows))
    [units] = review_units(package, order)
    assert "Second line." not in [unit.source for unit in units] and "..." not in [unit.source for unit in units]
    written, counts = review_package(package, (units,), Reviewer(), Recorder())
    assert (counts.units, counts.reviewed, counts.skipped_reviewed, counts.skipped_empty) == (4, 2, 1, 1)
    assert next(row for row in written.rows if row.unit_id == reviewed.unit_id).ai_fields == ("",) * 5


def test_an_order_that_does_not_cover_the_package_is_refused():
    package, order = context()
    with pytest.raises(ValueError, match="unit_order_mismatch"):
        review_units(package, order[:-1])


def _unit_and_row(package, order, source_start):
    [units] = review_units(package, order)
    unit = next(item for item in units if item.source.startswith(source_start))
    return unit, next(row for row in package.rows if row.unit_id == unit.unit_id)


@pytest.mark.parametrize("suggestion", [
    "Olá leitor",  # both markup placeholders dropped
    "Olá __AYVU_TAG_1__leitor__AYVU_TAG_0__",  # reordered
    "Olá __AYVU_TAG_0__leitor__AYVU_TAG_1__ __AYVU_TAG_2__",  # invented
    "Olá __AYVU_TAG_0__leitor__AYVU_TAG_0____AYVU_TAG_1__",  # repeated
    "Olá __AYVU_REVIEW_PART_" + "0" * 32 + "_0000__leitor",  # a package placeholder written by the model
    "Olá __AYVU_TAG_0__leitor__AYVU_TAG_1__\x01",  # a character XML cannot hold
])
def test_a_suggestion_that_fails_the_strict_check_is_dropped(suggestion):
    package, order = context()
    unit, row = _unit_and_row(package, order, "Hello")
    assert checked_suggestion(row, unit, package.header.package_id, suggestion) == (None, True)


def test_a_suggestion_that_drops_a_protected_term_of_the_source_is_dropped():
    package, order = context()
    unit, row = _unit_and_row(package, order, "Visit")
    assert checked_suggestion(row, unit, package.header.package_id, "Visite o site agora") == (None, True)
    cell, dropped = checked_suggestion(row, unit, package.header.package_id, "Visite https://example.org agora")
    assert (cell, dropped) == ("Visite https://example.org agora", False)


def test_a_valid_suggestion_gets_the_packages_placeholders_back_and_one_equal_to_the_translation_is_none():
    package, order = context()
    unit, row = _unit_and_row(package, order, "Hello")
    cell, dropped = checked_suggestion(row, unit, package.header.package_id,
                                       "  Olá __AYVU_TAG_0__leitor__AYVU_TAG_1__  ")
    markers = [marker for marker, _kind in row.protected_parts]
    assert not dropped and cell == f"Olá {markers[0]}leitor{markers[1]}"
    assert checked_suggestion(row, unit, package.header.package_id, unit.translation) == (None, False)
    assert checked_suggestion(row, unit, package.header.package_id, "   ") == (None, False)


def test_findings_suggestions_and_failures_land_in_the_ai_columns_only():
    package, order = context()
    units = review_units(package, order)

    def answer(unit):
        if unit.source.startswith("Hello"):
            return AiReviewOutcome(ReviewAnswer("mistranslation", "major", "Olá __AYVU_TAG_0__leitor__AYVU_TAG_1__",
                                                "  Wrong\nword.  "))
        if unit.source.startswith("Second"):
            return AiReviewOutcome(None, "provider_refusal")
        return AiReviewOutcome(ReviewAnswer("omission", "minor", "Visite agora", None))

    recorder = Recorder()
    written, counts = review_package(package, units, Reviewer(answer), recorder)
    by_source = {row.source_text.split(" ")[0]: row for row in written.rows}
    hello = by_source["Hello"]
    assert (hello.ai_finding, hello.ai_severity, hello.ai_reason) == ("mistranslation", "major", "Wrong word.")
    assert hello.ai_suggestion.startswith("Olá __AYVU_REVIEW_PART_") and hello.ai_suggestion_fingerprint
    assert by_source["Second"].ai_fields == ("", "", "", "ayvu:provider_refusal", "")
    visit = by_source["Visit"]  # the URL is gone, so the suggestion is dropped and the finding kept
    assert (visit.ai_finding, visit.ai_severity, visit.ai_suggestion) == ("omission", "minor", "")
    assert (counts.reviewed, counts.suggestions, counts.dropped, counts.failures["provider_refusal"]) == (2, 1, 1, 1)
    assert counts.findings == {("mistranslation", "major"): 1, ("omission", "minor"): 1}
    # Only the AI columns change; the package's other columns and its header identity are the export's.
    for old, new in zip(package.rows, written.rows):
        assert replace(new, ai_finding="", ai_severity="", ai_suggestion="", ai_reason="",
                       ai_suggestion_fingerprint="") == old
    assert written.header.schema_version == 3 and written.header.package_id == package.header.package_id
    assert [item[0] for item in recorder.records] == [unit.unit_id for unit in units[0] if not unit.source.startswith("Second")]
    encode_review_package(written)  # the v3 codec accepts every row as written


def test_the_cost_cap_stops_the_review_before_anything_is_written():
    package, order = context()
    units = review_units(package, order)
    with pytest.raises(AiReviewStopped, match="cost_budget_reached"):
        review_package(package, units, Reviewer(lambda unit: AiReviewOutcome(None, "cost_budget_reached")), Recorder())


def test_a_reviewer_that_answers_out_of_contract_is_refused():
    package, order = context()
    units = review_units(package, order)

    class Short(Reviewer):
        def review(self, units):
            return ()

    with pytest.raises(ValueError, match="invalid_review_outcome"):
        review_package(package, units, Short(), Recorder())


def test_glossary_hints_match_word_boundaries_and_keep_unchanged_cache_inputs(tmp_path):
    path = tmp_path / "synthetic.json"
    path.write_text(json.dumps({"art": "arte", "Rome": "Roma"}), encoding="utf-8")
    hints = glossary_hints(load_glossary(path))
    party = _hints(hints, "The party was great", "")
    assert party == ()
    unit = AiReviewUnit("doc", "unit", "The party was great", "", party)
    scope = CacheAuthorizationPolicy("00000000-0000-4000-8000-000000000384").resolve()
    key = lambda u: exact_entry_key(scope, REVIEW_VALUE_KIND, operation().fingerprint, review_input(u))
    assert key(unit) != key(replace(unit, glossary=hints[:1]))
    for text in ("Rome,", "ROME"):
        selected = _hints(hints, text, "")
        assert selected == hints[1:]
        unit = AiReviewUnit("doc", "unit", text, "", selected)
        assert key(unit) == key(replace(unit, glossary=hints[1:]))
    assert _hints(hints, "__AYVU_TAG_0__", "art!") == hints[:1]
    token_hint = (GlossaryHint(GlossaryRule.PRESERVE, "__AYVU_TAG_0__"),)
    assert _hints(token_hint, "__AYVU_TAG_0__", "") == ()


def test_case_sensitive_hints_follow_loaded_glossary_rules(tmp_path):
    path = tmp_path / "synthetic.json"
    path.write_text(json.dumps({"Rome": {"rule": "preserve", "case_sensitive": True}}), encoding="utf-8")
    hints = glossary_hints(load_glossary(path))
    assert _hints(hints, "ROME", "") == ()
    assert _hints(hints, "Rome,", "") == hints
