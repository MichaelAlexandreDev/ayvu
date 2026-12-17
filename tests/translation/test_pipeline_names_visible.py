"""A prompted model sees names, may move them, and is only ever asked for whole texts (#465).

The book runs through the same door as the CLI; only the model is fake, and it behaves like a real one: it
moves names where Portuguese puts them, sometimes answers empty, sometimes loses a marker.
"""
from __future__ import annotations

import re
from zipfile import ZipFile

from ayvu.jobs.model import JobState
from ayvu.kernel import LanguagePair
from ayvu.translation.pipeline import LinguisticStages
from tests.composition.test_llm_rich_runtime import tags, translate
from tests.support.cli_translate_project_support import _book
from tests.support.llm_fakes import FakeModel
from tests.support.translation_pipeline_support import Cache, Glossed, Provider

CHAPTER = ('<h2>DATA</h2><p>NVIDIA’s tools for <a href="c1.xhtml">Acme</a> were shown.</p>'
           '<p>When OpenAI’s GPT model shipped, people liked it.</p>')
PORTUGUESE = {
    "NVIDIA’s tools for __AYVU_PROTECTED_0__Acme__AYVU_PROTECTED_1__ were shown.":
        "As ferramentas da NVIDIA para __AYVU_PROTECTED_0__Acme__AYVU_PROTECTED_1__ foram exibidas.",
    "DATA": "DADOS",
    "When OpenAI’s GPT model shipped, people liked it.":
        "Quando o modelo GPT da OpenAI saiu, as pessoas gostaram.",
}
MARKER = re.compile(r"__AYVU_[A-Z]+_\d+__")


class Messy:
    """Translates like a model: names moved, and the first ``empty`` and ``lost`` answers for a text broken."""

    def __init__(self, *, empty: int = 0, lost: int = 0) -> None:
        self.empty, self.lost = empty, lost
        self.asked: list[str] = []

    def __call__(self, text: str) -> str:
        self.asked.append(text)
        if self.empty:
            self.empty -= 1
            return ""
        translated = PORTUGUESE.get(text, f"PT[{text}]")
        if self.lost and MARKER.search(translated):
            self.lost -= 1
            return MARKER.sub("", translated)
        return translated


def _chapter(tmp_path, model):
    source = _book(tmp_path / "book.epub", chapter_two=CHAPTER)
    result, output = translate(tmp_path, source, model, "out.epub")
    if result.state is not JobState.VALIDATED:
        return result, None, source
    with ZipFile(output) as translated:
        return result, translated.read("OEBPS/c2.xhtml").decode("utf-8"), source


def test_the_model_sees_names_and_may_move_them(tmp_path):
    messy = Messy()

    result, chapter, source = _chapter(tmp_path, FakeModel(translate=messy))

    assert result.state is JobState.VALIDATED
    assert set(PORTUGUESE) <= set(messy.asked)  # the names went to the model as written
    assert "As ferramentas da NVIDIA para" in chapter
    assert "Quando o modelo GPT da OpenAI saiu" in chapter
    assert "<h2>DADOS</h2>" in chapter  # a heading word, not an acronym: a model may translate it
    with ZipFile(source) as original:
        assert tags(chapter.encode()) == tags(original.read("OEBPS/c2.xhtml"))


def test_an_empty_answer_and_a_lost_marker_are_asked_again_whole(tmp_path):
    messy = Messy(empty=1, lost=2)

    result, chapter, _ = _chapter(tmp_path, FakeModel(translate=messy))

    assert result.state is JobState.VALIDATED
    assert "As ferramentas da NVIDIA para" in chapter
    # Every request was a whole text: nothing was translated in pieces around the protected parts.
    assert all(text in PORTUGUESE or not text.startswith(("’s", "tools", "were")) for text in messy.asked)


def test_a_model_that_keeps_breaking_a_text_stops_the_book_without_patching_it_from_pieces(tmp_path):
    messy = Messy(lost=1000)

    result, _, _ = _chapter(tmp_path, FakeModel(translate=messy))

    assert result.state is JobState.FAILED
    assert {text for text in messy.asked if "tools" in text} == {next(iter(PORTUGUESE))}


def test_a_translator_without_a_model_still_gets_names_masked():
    provider = Provider()
    stages = LinguisticStages(provider, Cache(), Glossed)

    stages.run("NVIDIA’s tools were shown.", LanguagePair(source="en", target="pt"))

    assert [text for text, _, _ in provider.calls] == ["__AYVU_PROTECTED_0__’s tools were shown."]


def test_a_restored_answer_the_check_refuses_is_asked_again_whole(tmp_path):
    answers = iter(["Veja __AYVU_PROTECTED_0__agora.", "Veja __AYVU_PROTECTED_0__ agora."])

    def glues_once(text: str) -> str:
        return next(answers) if text == "See __AYVU_PROTECTED_0__ now." else f"PT[{text}]"

    source = _book(tmp_path / "book.epub", chapter_two="<p>See http://example.com now.</p>")
    result, output = translate(tmp_path, source, FakeModel(translate=glues_once), "out.epub")

    assert result.state is JobState.VALIDATED
    with ZipFile(output) as translated:
        assert "<p>Veja http://example.com agora.</p>" in translated.read("OEBPS/c2.xhtml").decode("utf-8")
