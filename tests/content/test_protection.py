"""The protected-content check reads each internal marker up to its own end, never into the next word."""
from __future__ import annotations

import pytest

from ayvu.content import INTERNAL_MARKER_PATTERN
from ayvu.content.protection import protected_content_is_intact

# Real cases from the provider evaluation (#378): inline markup turns into markers glued to the next word.
GLUED = [
    ("The __AYVU_PROTECTED_0__online library__AYVU_PROTECTED_1__ keeps thousands of books.",
     "A __AYVU_PROTECTED_0__biblioteca online__AYVU_PROTECTED_1__ mantém milhares de livros."),
    ("Press __AYVU_PROTECTED_0__+__AYVU_PROTECTED_1__ to save the file, or choose __AYVU_PROTECTED_2__Save As"
     "__AYVU_PROTECTED_3__ from the __AYVU_PROTECTED_4__File__AYVU_PROTECTED_5__ menu.",
     "Pressione __AYVU_PROTECTED_0__+__AYVU_PROTECTED_1__ para salvar o arquivo ou escolha __AYVU_PROTECTED_2__"
     "Salvar como__AYVU_PROTECTED_3__ no menu __AYVU_PROTECTED_4__Arquivo__AYVU_PROTECTED_5__."),
    ("See __AYVU_PROTECTED_0__the second chapter__AYVU_PROTECTED_1__ for the list.",
     "Veja __AYVU_PROTECTED_0__o segundo capítulo__AYVU_PROTECTED_1__ para a lista."),
    ("An __AYVU_TAG_0__important__AYVU_TAG_1__ word.", "Uma palavra __AYVU_TAG_0__importante__AYVU_TAG_1__."),
]


@pytest.mark.parametrize(("source", "translated"), GLUED)
def test_a_translated_word_glued_to_a_marker_keeps_the_markers_intact(source, translated):
    assert protected_content_is_intact(source, translated)


def test_a_marker_match_stops_at_the_marker_end():
    assert INTERNAL_MARKER_PATTERN.findall("x __AYVU_PROTECTED_0__online y") == ["AYVU_PROTECTED_0__"]
    assert INTERNAL_MARKER_PATTERN.findall("H__AYVU_PROTECTED_0__2__AYVU_PROTECTED_1__O") == [
        "AYVU_PROTECTED_0__", "AYVU_PROTECTED_1__"]


@pytest.mark.parametrize("rewritten", [
    "A AYVU PROTECTED 0 biblioteca online __AYVU_PROTECTED_1__ mantém livros.",
    "A __ayvu_protegido_0__biblioteca online__AYVU_PROTECTED_1__ mantém livros.",
    "A AYVU-TAG-7 biblioteca online__AYVU_PROTECTED_0____AYVU_PROTECTED_1__ mantém livros.",
])
def test_a_rewritten_or_extra_marker_is_still_refused(rewritten):
    source = "The __AYVU_PROTECTED_0__online library__AYVU_PROTECTED_1__ keeps books."
    assert not protected_content_is_intact(source, rewritten)


def test_a_lost_or_reordered_marker_is_still_refused():
    source = "See __AYVU_PROTECTED_0__the chapter__AYVU_PROTECTED_1__ now."
    assert not protected_content_is_intact(source, "Veja o capítulo__AYVU_PROTECTED_1__ agora.")
    assert not protected_content_is_intact(source, "Veja __AYVU_PROTECTED_1__o capítulo__AYVU_PROTECTED_0__ agora.")
