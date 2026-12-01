"""Chapter batches in the LLM binding and the rich runtime (#410): identity, selection and an EPUB run.

The rich runtime runs through ``open_translate_project`` with real project, artifact, provenance and v2 cache
stores; only the model is fake.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from zipfile import ZipFile

import pytest

from ayvu.composition.builders import translate_project as composition
from ayvu.composition.builders.llm import LlmBinding, batched, chapter_batching
from ayvu.composition.builders.rich_provider import LibreTranslateBinding
from ayvu.composition.builders.rich_workers import batching_provider
from ayvu.jobs.model import JobState
from ayvu.providers.anthropic.adapter import AnthropicAdapter
from ayvu.providers.llm import LlmSettings
from tests.composition.test_llm_binding_identity import llm_plan
from tests.composition.test_llm_rich_runtime import translate, v2_rows
from tests.support.cli_translate_project_support import _book
from tests.support.llm_fakes import LLM_PRODUCER, FakeModel, fake_snapshot, segments_of

# The fingerprints of one unit per request: batching adds nothing to them. They were main's (a820320) until #419
# gave every LLM run a style (the balanced one by default), which deliberately changed them once; #444 and #464
# (protection revisions 2 and 3) and #450 (chunking revision 2)
# changed them again.
PER_UNIT_FINGERPRINTS = {
    "default": "sha256:fa21e5fcc895fac221aa431ab07caa3e5235a891c03dca18433158bb644a97cd",
    "anthropic": "sha256:b844a9674f136b4b61775ac8fbeb2e68cd1ab39d4083ac899ee2bfd5c9aa693c",
}


@dataclass(frozen=True)
class Book:
    translator_name: str = "anthropic"
    translator_settings: dict = field(default_factory=dict)
    no_batch: bool = False


def binding(settings=LlmSettings()) -> LlmBinding:
    return LlmBinding(FakeModel, LLM_PRODUCER, fake_snapshot, clock=composition._utc_now, settings=settings)


@pytest.mark.parametrize("name,settings", [("default", LlmSettings()), ("anthropic", AnthropicAdapter().llm_settings({}))])
def test_one_unit_per_request_keeps_the_fingerprint_it_had_before_batching(name, settings):
    assert llm_plan(settings).semantic_fingerprint == PER_UNIT_FINGERPRINTS[name]
    chapter = llm_plan(binding(settings).with_batch_scope("chapter").settings)
    assert chapter.semantic_fingerprint != PER_UNIT_FINGERPRINTS[name]


@pytest.mark.parametrize("book,expected", [
    (Book(), True),
    (Book(translator_name="Ollama "), True),
    (Book(no_batch=True), False),
    (Book(translator_settings={"anthropic": {"batch": "off"}}), False),
    (Book(translator_settings={"anthropic": {"batch": "chapter", "effort": "high"}}), True),
    (Book(translator_settings={"openai": {"batch": "off"}}), True),
], ids=["default", "ollama", "flag", "configuration", "explicit", "another_translator"])
def test_batching_is_on_by_default_and_the_flag_or_the_configuration_turns_it_off(book, expected):
    assert chapter_batching(book) is expected
    assert batched(binding(), book).batches is expected


def test_only_an_llm_binding_batches_and_its_producer_stays_the_same():
    libre = LibreTranslateBinding("label-a", composition._utc_now)
    assert batched(libre, Book()) is libre and batched(None, Book()) is None
    chapter = batched(binding(), Book())
    assert chapter.producer == binding().producer and chapter.settings.batch_scope == "chapter"
    assert binding().settings.batch_scope is None and not binding().batches

    class Runtime:
        def __init__(self, bound):
            self.binding = bound

    provider = object()
    assert batching_provider(Runtime(libre), provider) is None
    assert batching_provider(Runtime(binding()), provider) is None
    assert batching_provider(Runtime(chapter), provider) is provider


def test_an_epub_run_sends_each_chapter_in_one_request_and_the_two_modes_never_share_the_cache(tmp_path):
    source = _book(tmp_path / "book.epub")
    per_unit = FakeModel()
    assert translate(tmp_path, source, per_unit, "unit.epub")[0].state is JobState.VALIDATED
    stored = v2_rows(tmp_path)
    assert all(len(segments_of(request)) == 1 for request in per_unit.requests) and len(per_unit.requests) == stored

    chapter = FakeModel()
    result, output = translate(tmp_path, source, chapter, "chapter.epub", settings=LlmSettings(batch_scope="chapter"))
    assert result.state is JobState.VALIDATED
    assert len(chapter.requests) < len(per_unit.requests)  # a chapter's units share a request
    assert sum(len(segments_of(request)) for request in chapter.requests) == len(per_unit.requests)
    assert v2_rows(tmp_path) == 2 * stored  # nothing was served across modes, in either direction
    assert "<p>PT[Hello reader.]</p>" in ZipFile(output).read("OEBPS/c1.xhtml").decode("utf-8")

    again = FakeModel()
    assert translate(tmp_path, source, again, "again.epub", settings=LlmSettings(batch_scope="chapter"))[0].state \
        is JobState.VALIDATED
    assert again.requests == [] and v2_rows(tmp_path) == 2 * stored
