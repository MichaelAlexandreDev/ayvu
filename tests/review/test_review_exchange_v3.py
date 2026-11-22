"""Review package schema version 3 (#384): the AI review's five informative columns, and v2 unchanged."""
from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import replace

import pytest

from ayvu.review.exchange_codec import decode_review_package, encode_review_package
from ayvu.review.exchange_mapping import map_review_package
from ayvu.review.exchange_model import (
    REVIEW_AI_COLUMNS, REVIEW_CSV_COLUMNS, REVIEW_CSV_COLUMNS_V3, _header_fields, _identity_fields,
)
from tests.review.review_exchange_support import DESCRIPTOR, error_code, make_context


def _fingerprint(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _v3(package, **ai):
    """The package as an AI review writes it: version 3, the first row carrying ``ai``."""
    header = replace(package.header, schema_version=3)
    first = replace(package.rows[0], **ai)
    return replace(package, header=header, rows=(first, *package.rows[1:]))


def _suggestion(row, text="Olá"):
    """A suggestion that keeps the row's placeholders, in order."""
    return text + "".join(marker for marker, _kind in row.protected_parts)


def _records(raw: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(raw.decode("utf-8"), newline="")))


def test_a_v3_package_round_trips_with_its_five_ai_columns_after_the_v2_ones():
    *_, package = make_context()
    row = package.rows[0]
    suggestion = _suggestion(row)
    v3 = _v3(package, ai_finding="mistranslation", ai_severity="major", ai_suggestion=suggestion,
             ai_reason="The verb is wrong.", ai_suggestion_fingerprint=_fingerprint(suggestion))
    raw = encode_review_package(v3)
    records = _records(raw)
    assert records[0][:2] == ["AYVU-REVIEW-PACKAGE", "3"]
    assert records[1] == list(REVIEW_CSV_COLUMNS_V3) == [*REVIEW_CSV_COLUMNS, *REVIEW_AI_COLUMNS]
    assert REVIEW_AI_COLUMNS == ("ai_finding", "ai_severity", "ai_suggestion", "ai_reason", "ai_suggestion_fingerprint")
    decoded = decode_review_package(raw)
    assert decoded == v3 and encode_review_package(decoded) == raw
    # The human columns start as the export left them: nothing of the AI's is applied.
    assert decoded.rows[0].reviewed_text == row.machine_translation and decoded.rows[0].review_status == "pending"


def test_a_v2_package_is_written_exactly_as_before():
    *_, package = make_context()
    raw = encode_review_package(package)
    records = _records(raw)
    assert records[0][:2] == ["AYVU-REVIEW-PACKAGE", "2"] and records[1] == list(REVIEW_CSV_COLUMNS)
    assert all(len(record) == 15 for record in records[1:])
    # The v2 identity is unchanged: the id covers the same header fields as before version 3 existed.
    assert _identity_fields(package.header) == _header_fields(package.header, include_package_id=False)


def test_a_v2_package_cannot_carry_ai_columns():
    *_, package = make_context()
    damaged = replace(package, rows=(replace(package.rows[0], ai_finding="none"), *package.rows[1:]))
    error_code("ai_columns_need_v3", lambda: encode_review_package(damaged))


def test_a_v3_package_keeps_the_v2_package_id_so_apply_review_maps_it():
    _source, project, artifact, documents, machine, package = make_context()
    row = package.rows[0]
    v3 = _v3(package, ai_finding="style", ai_severity="minor", ai_reason="Clumsy.")
    reviewed = replace(v3, rows=(replace(v3.rows[0], reviewed_text=_suggestion(row, "Revisto"), review_status="reviewed"),
                                 *v3.rows[1:]))
    plan = map_review_package(decode_review_package(encode_review_package(reviewed)), project=project,
                              machine_artifact=artifact, descriptor=DESCRIPTOR, format_version="3.0",
                              documents=documents, machine_translations=machine)
    assert [item.unit_id for item in plan.translations] == [item.unit_id for item in package.rows]
    assert plan.translations[0].text.startswith("Revisto")


def test_the_ai_suggestion_is_informative_and_never_applied_by_mapping():
    _source, project, artifact, documents, machine, package = make_context()
    row = package.rows[0]
    suggestion = _suggestion(row, "Sugestão da IA")
    v3 = _v3(package, ai_finding="mistranslation", ai_severity="critical", ai_suggestion=suggestion,
             ai_suggestion_fingerprint=_fingerprint(suggestion))
    # Another row is reviewed by a person; the AI's row stays pending and keeps the machine translation.
    other = replace(v3.rows[-1], review_status="reviewed")
    reviewed = replace(v3, rows=(*v3.rows[:-1], other)) if len(v3.rows) > 1 else replace(
        v3, rows=(replace(v3.rows[0], review_status="reviewed", reviewed_text=row.machine_translation),))
    plan = map_review_package(reviewed, project=project, machine_artifact=artifact, descriptor=DESCRIPTOR,
                              format_version="3.0", documents=documents, machine_translations=machine)
    assert all("Sugestão da IA" not in item.text for item in plan.translations)


@pytest.mark.parametrize("ai,code", [
    ({"ai_finding": "approved"}, "invalid_ai_review"),
    ({"ai_finding": "style"}, "invalid_ai_review"),  # a finding needs a severity
    ({"ai_finding": "none", "ai_severity": "minor"}, "invalid_ai_review"),
    ({"ai_severity": "major"}, "invalid_ai_review"),
    ({"ai_finding": "style", "ai_severity": "huge"}, "invalid_ai_review"),
    ({"ai_reason": "free text without a finding"}, "invalid_ai_review"),
    ({"ai_finding": "style", "ai_severity": "minor", "ai_suggestion": "x", "ai_suggestion_fingerprint": "sha256:" + "0" * 64},
     "invalid_ai_review"),
    ({"ai_finding": "style", "ai_severity": "minor", "ai_suggestion_fingerprint": _fingerprint("x")}, "invalid_ai_review"),
])
def test_ai_columns_are_checked_for_shape(ai, code):
    *_, package = make_context()
    error_code(code, lambda: encode_review_package(_v3(package, **ai)))


def test_a_failure_code_explains_a_unit_without_a_finding():
    *_, package = make_context()
    v3 = _v3(package, ai_reason="ayvu:provider_refusal")
    assert decode_review_package(encode_review_package(v3)).rows[0].ai_reason == "ayvu:provider_refusal"


def test_a_suggestion_must_keep_the_rows_placeholders_in_order():
    *_, package = make_context()
    row = package.rows[0]
    assert row.protected_parts, "the fixture's first unit has inline markup"
    broken = "Olá sem marcadores"
    error_code("malformed_placeholder", lambda: encode_review_package(_v3(
        package, ai_finding="omission", ai_severity="major", ai_suggestion=broken,
        ai_suggestion_fingerprint=_fingerprint(broken))))


def test_the_preamble_and_the_metadata_must_name_the_same_version():
    *_, package = make_context()
    raw = encode_review_package(_v3(package))
    lied = raw.replace(b"AYVU-REVIEW-PACKAGE,3,", b"AYVU-REVIEW-PACKAGE,2,", 1)
    error_code("unsupported_schema_version", lambda: decode_review_package(lied))
    error_code("unsupported_schema_version", lambda: decode_review_package(
        raw.replace(b"AYVU-REVIEW-PACKAGE,3,", b"AYVU-REVIEW-PACKAGE,4,", 1)))
