"""Spell character references so the XML parser keeps every character a reader sees (#443).

Book documents are parsed as XML in recover mode, which drops a reference XML does not define
(``&nbsp;``, ``&mdash;``: valid in EPUB 2 XHTML through its DTD) and a bare ``&`` (``AT&T``), and
with them the text. Before parsing, a known HTML named reference becomes numeric references to
the same characters, and an ``&`` that starts no reference becomes ``&amp;``, so an unknown name
stays visible as written. XML's own references, numeric references, comments, CDATA sections,
processing instructions and the document type declaration are left as they are. A document
without such references is returned unchanged. Only ASCII-compatible encodings are rewritten.
"""
from __future__ import annotations

import re
from html.entities import html5

_XML_NAMES = frozenset({"amp", "lt", "gt", "quot", "apos"})
_SKIP = r"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|<!DOCTYPE(?:[^\[>]|\[.*?\])*>"
_AMPERSAND = r"&(?:#[0-9]+;|#[xX][0-9a-fA-F]+;|([A-Za-z][A-Za-z0-9]*);)?"
_TEXT = re.compile(f"{_SKIP}|{_AMPERSAND}", re.S)
_BYTES = re.compile(f"{_SKIP}|{_AMPERSAND}".encode("ascii"), re.S)


def _reference(name: str | None) -> str | None:
    """The spelling of an ``&`` match; ``None`` keeps the match as written."""
    if name is None:
        return "&amp;"  # a bare ampersand
    if name in _XML_NAMES:
        return None
    characters = html5.get(f"{name};")
    if characters is None:
        return f"&amp;{name};"  # unknown: keep it visible as written
    return "".join(f"&#{ord(character)};" for character in characters)


def _text(match: re.Match) -> str:
    whole = match.group(0)
    if not whole.startswith("&") or whole.startswith("&#"):
        return whole  # a skipped region or a numeric reference
    return _reference(match.group(1)) or whole


def _bytes(match: re.Match) -> bytes:
    whole = match.group(0)
    if not whole.startswith(b"&") or whole.startswith(b"&#"):
        return whole  # a skipped region keeps its exact bytes
    name = match.group(1)
    spelled = _reference(None if name is None else name.decode("ascii"))
    return whole if spelled is None else spelled.encode("ascii")


def spell_references(markup: str | bytes) -> str | bytes:
    """``markup`` with HTML references and bare ampersands spelled for an XML parser."""
    if isinstance(markup, str):
        return markup if "&" not in markup else _TEXT.sub(_text, markup)
    if b"&" not in markup or markup.startswith((b"\xff\xfe", b"\xfe\xff")):
        return markup  # UTF-16 is not ASCII-compatible: leave it to the parser
    return _BYTES.sub(_bytes, markup)
