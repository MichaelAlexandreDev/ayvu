"""The word-boundary and case rules shared by glossary application and review."""
from __future__ import annotations

import re


def term_pattern(term: str, case_sensitive: bool = False) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(term)}(?!\w)", 0 if case_sensitive else re.IGNORECASE)


def term_occurs_in(term: str, text: str, case_sensitive: bool = False) -> bool:
    """Match a term with the same boundaries and case rules as glossary application."""
    return bool(term_pattern(term, case_sensitive).search(text))
