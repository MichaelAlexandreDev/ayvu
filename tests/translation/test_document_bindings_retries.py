"""An unusable model answer for one text is asked again, whole, before the book stops (#465).

The run goes through the same door as the CLI with a fake model; only the model is fake.
"""
from __future__ import annotations

import re
from zipfile import ZipFile

from ayvu.jobs.model import JobState
from ayvu.translation.document_bindings import ANSWER_RETRIES
from tests.composition.test_llm_rich_runtime import CHAPTER_TWO, tags, translate
from tests.support.cli_translate_project_support import _book
from tests.support.llm_fakes import FakeModel

MARKER = re.compile(r"__AYVU_[A-Z]+_\d+__")


class DropsMarkers:
    """Loses the markers of ``text_with`` the first ``times`` answers for it, then answers well."""

    def __init__(self, times: int, text_with: str = "Goodbye") -> None:
        self.left = times
        self.text_with = text_with
        self.asked = 0

    def __call__(self, text: str) -> str:
        if self.text_with in text:
            self.asked += 1
            if self.left:
                self.left -= 1
                return f"PT[{MARKER.sub('', text)}]"
        return f"PT[{text}]"


def test_a_text_whose_answer_lost_markers_is_asked_again_whole_and_the_book_completes(tmp_path):
    source = _book(tmp_path / "book.epub", chapter_two=CHAPTER_TWO)
    model = FakeModel(translate=DropsMarkers(times=3))

    result, output = translate(tmp_path, source, model, "out.epub")

    assert result.state is JobState.VALIDATED
    with ZipFile(source) as original, ZipFile(output) as translated:
        assert tags(translated.read("OEBPS/c2.xhtml")) == tags(original.read("OEBPS/c2.xhtml"))
        chapter_two = translated.read("OEBPS/c2.xhtml").decode("utf-8")
    # The whole sentence was translated in one answer, never in pieces.
    assert "PT[Goodbye <em>dear</em> reader" in chapter_two


def test_a_text_that_never_gets_a_usable_answer_still_stops_the_book(tmp_path):
    source = _book(tmp_path / "book.epub", chapter_two=CHAPTER_TWO)
    drops = DropsMarkers(times=1000)
    model = FakeModel(translate=drops)

    result, _ = translate(tmp_path, source, model, "out.epub")

    assert result.state is JobState.FAILED
    # The core retries a broken answer once alone; each of the retries here does the same.
    assert drops.asked <= 2 * (1 + ANSWER_RETRIES) + 1
