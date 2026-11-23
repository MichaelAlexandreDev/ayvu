"""Shared helpers of the chapter batch tests (#410): the real LLM core over a fake model, in a document run."""
from __future__ import annotations

from ayvu.providers.llm import LlmSettings, LlmTranslationProvider
from tests.support.llm_fakes import LLM_PRODUCER, segments_of
from tests.support.translation_document_support import PlanCache, cue, document, plan

LLM_PLAN = plan(producer=LLM_PRODUCER)


class Usage:
    """The run meter's recorder port: one record per provider result."""

    def __init__(self) -> None:
        self.records = []

    def record(self, **values) -> None:
        self.records.append(values)


def llm(model, **settings) -> LlmTranslationProvider:
    return LlmTranslationProvider(model, LLM_PRODUCER, settings=LlmSettings(**settings))


def texts(count: int, start: int = 0) -> tuple[str, ...]:
    return tuple(f"Sentence number {index}." for index in range(start, start + count))


def chapter(*sources: str, key: str = "chapter.vtt"):
    return document(*(cue(f"u{index}", text, index + 1) for index, text in enumerate(sources)), key=key)


def run(env, subject, provider, *, batches=True, cache=None, **options):
    """``batches`` hands the provider to the translator as its batching provider, as composition does."""
    translator = {"exact_cache": PlanCache() if cache is None else cache, "batches": provider if batches else None,
                  **options}
    return env.translate(subject, provider, subject_plan=LLM_PLAN, translator_options=translator)


def sent(model) -> list[list[str]]:
    return [[item["text"] for item in segments_of(request)] for request in model.requests]
