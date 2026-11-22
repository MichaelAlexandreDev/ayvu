"""A version 3 package with AI suggestions, for the tests of the human decisions (#385)."""
from __future__ import annotations

from dataclasses import replace

from ayvu.review.exchange_model import ReviewPackage, _hash_text
from tests.review.review_exchange_support import make_context

HTML = (b'<html xmlns="http://www.w3.org/1999/xhtml"><body><p>Hello <em>reader</em></p><p>Second line.</p>'
        b'<p>Visit https://example.org now</p><p>Third line.</p></body></html>')


def suggest(row, finding, severity, text, reason="Because."):
    return replace(row, ai_finding=finding, ai_severity=severity, ai_suggestion=text, ai_reason=reason,
                   ai_suggestion_fingerprint=_hash_text(text))


def v3_package() -> ReviewPackage:
    """Hello (markup): mistranslation/major. Second: terminology/minor. Visit: none. Third: terminology/major."""
    *_, package = make_context(HTML)
    rows = {row.source_text.split()[0]: row for row in package.rows}
    rows["Hello"] = suggest(rows["Hello"], "mistranslation", "major",
                            rows["Hello"].machine_translation.replace("[machine]", "[sugerido]"))
    rows["Second"] = suggest(rows["Second"], "terminology", "minor", rows["Second"].machine_translation + " [termo]")
    rows["Visit"] = replace(rows["Visit"], ai_finding="none")
    rows["Third"] = suggest(rows["Third"], "terminology", "major", rows["Third"].machine_translation + " [termo]")
    return ReviewPackage(replace(package.header, schema_version=3),
                         tuple(rows[row.source_text.split()[0]] for row in package.rows))


def by_source(package, start):
    return next(row for row in package.rows if row.source_text.startswith(start))
