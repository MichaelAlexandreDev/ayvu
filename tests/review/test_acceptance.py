"""The human decisions on AI suggestions (#385): accept, edit, keep the machine translation, and bulk accept."""
from __future__ import annotations

from dataclasses import replace

import pytest

from ayvu.review import ReviewExchangeError, decode_review_package, encode_review_package
from ayvu.review.acceptance import (
    accept_units, check_edit, edit_unit, keep_machine, matching_units, open_cards, progress_counts,
)
from tests.review.acceptance_support import by_source, v3_package


NAMES = ("Hello", "Second", "Visit", "Third")


def _row(package, index):
    return by_source(package, NAMES[index])


def test_accepting_a_suggestion_sets_the_reviewed_text_and_marks_only_that_row_reviewed():
    package = v3_package()
    target = _row(package, 0)

    decided = accept_units(package, (target.unit_id,))

    row = _row(decided, 0)
    assert (row.reviewed_text, row.review_status) == (target.ai_suggestion, "reviewed")
    assert row.ai_fields == target.ai_fields and row.machine_translation == target.machine_translation
    assert [r for r in decided.rows if r.unit_id != target.unit_id] == [r for r in package.rows if r.unit_id != target.unit_id] and decided.header == package.header


def test_rejecting_keeps_the_machine_translation_as_a_reviewed_row_never_rejected():
    package = v3_package()
    decided = keep_machine(package, _row(package, 0).unit_id)
    row = _row(decided, 0)
    assert (row.reviewed_text, row.review_status) == (row.machine_translation, "reviewed")
    assert all(item.review_status != "rejected" for item in decided.rows)


def test_an_edit_is_checked_at_once_and_a_bad_one_changes_nothing():
    package = v3_package()
    unit = _row(package, 0).unit_id
    for text, code in (("Olá leitor", "missing_placeholder"),
                       ("__AYVU_TAG_1__ Olá __AYVU_TAG_0__", "invalid_placeholder_order"),
                       ("Olá __AYVU_TAG_0__ __AYVU_TAG_1__ __AYVU_TAG_2__", "unknown_placeholder"),
                       ("   ", "empty_review_text")):
        with pytest.raises(ReviewExchangeError) as error:
            edit_unit(package, unit, text)
        assert error.value.code == code
    decided = edit_unit(package, unit, "Olá __AYVU_TAG_0__leitor__AYVU_TAG_1__ meu")
    row = _row(decided, 0)
    assert row.review_status == "reviewed" and row.reviewed_text.startswith("Olá ")
    assert "__AYVU_REVIEW_PART_" in row.reviewed_text and "__AYVU_TAG_" not in row.reviewed_text
    assert check_edit(_row(package, 1), package.header.package_id, "Segunda linha.") == "Segunda linha."


def test_only_a_pending_row_can_be_decided_and_a_decided_row_is_never_touched():
    package = v3_package()
    unit = _row(package, 0).unit_id
    decided = keep_machine(package, unit)
    for again in (lambda: accept_units(decided, (unit,)), lambda: keep_machine(decided, unit),
                  lambda: edit_unit(decided, unit, "Olá __AYVU_TAG_0__x__AYVU_TAG_1__")):
        with pytest.raises(ReviewExchangeError, match="already_decided"):
            again()
    with pytest.raises(ReviewExchangeError, match="no_suggestion"):
        accept_units(package, (_row(package, 2).unit_id,))
    assert {card.unit_id for card in open_cards(decided)} == {_row(package, 1).unit_id, _row(package, 3).unit_id}


def test_bulk_matching_takes_pending_suggestions_by_finding_and_severity():
    package = v3_package()
    ids = [_row(package, i).unit_id for i in range(4)]
    assert set(matching_units(package)) == {ids[0], ids[1], ids[3]}
    assert set(matching_units(package, ["terminology"])) == {ids[1], ids[3]}
    assert matching_units(package, ["terminology"], ["major"]) == (ids[3],)
    assert matching_units(package, severities=["critical"]) == ()
    decided = keep_machine(package, ids[1])
    assert matching_units(decided, ["terminology"]) == (ids[3],)  # a decided row is never taken again
    with pytest.raises(ReviewExchangeError, match="invalid_ai_filter"):
        matching_units(package, ["nonsense"])


def test_a_confirmed_set_is_fixed_a_later_suggestion_is_not_in_it():
    package = v3_package()
    confirmed = matching_units(package, ["terminology"])
    later = replace(package, rows=tuple(
        replace(row, ai_finding="terminology", ai_severity="minor", ai_suggestion=row.machine_translation + "!",
                ai_suggestion_fingerprint=_fp(row.machine_translation + "!")) if row.source_text.startswith("Visit")
        else row for row in package.rows))
    assert len(matching_units(later, ["terminology"])) == len(confirmed) + 1
    decided = accept_units(later, confirmed)
    assert {row.source_text.split()[0]: row.review_status for row in decided.rows} == {
        "Hello": "pending", "Second": "reviewed", "Visit": "pending", "Third": "reviewed"}


def _fp(text):
    from ayvu.review.exchange_model import _hash_text
    return _hash_text(text)


def test_a_decided_package_is_still_a_valid_v3_package_with_the_same_identity():
    package = v3_package()
    decided = keep_machine(accept_units(package, (_row(package, 0).unit_id,)), _row(package, 1).unit_id)
    again = decode_review_package(encode_review_package(decided))
    assert again == decided and again.header.package_id == package.header.package_id
    counts = progress_counts(again)
    assert (counts.units, counts.reviewed, counts.pending, counts.suggestions_pending) == (4, 2, 2, 1)


def test_the_schema_must_be_v3():
    v2 = replace(v3_package(), header=replace(v3_package().header, schema_version=2))
    with pytest.raises(ReviewExchangeError, match="ai_review_package_required"):
        accept_units(v2, ())
