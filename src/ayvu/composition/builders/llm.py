"""Bind the LLM translation core to the rich runtime.

The caller supplies the model adapter's factory, its producer identity and its capability snapshot;
no vendor is named here. Only composition sees both the core and the cache's identity values, so the
core's plain semantics become the plan's prompt revision and generation parameters here, and a
glossary given to the model becomes a terminology revision: it changes the raw output, so it is
semantic identity. The pipeline still applies the glossary after translation, as for LibreTranslate.
"""
from __future__ import annotations

import time
from copy import copy
from dataclasses import replace
from datetime import datetime
from typing import Callable

from ...knowledge.cache import CanonicalValue, OpaqueSemanticRevision
from ...knowledge.glossary import Glossary, effective_glossary_reference
from ...provenance import ProducerIdentity
from ...providers import Capability, ProviderCapabilitySnapshot, ProviderRequirements, ProviderRoute
from ...providers.llm import (
    CHAPTER_BATCH_SCOPE, PROMPT_REVISION_NAMESPACE, PROMPT_REVISION_OWNER, GlossaryHint, GlossaryRule, LlmSettings,
    LlmTranslationProvider, ModelPort,
)
from ...translation import resolve_plan

LLM_REQUIREMENTS = ProviderRequirements((Capability.PLAIN_TEXT_INPUT, Capability.PLAIN_TEXT_OUTPUT,
                                         Capability.STRUCTURED_OUTPUT))
GLOSSARY_HINT_REVISION = ("ayvu", "llm_glossary", 1, "glossary-prompt-hint-v1")
BATCH_SETTING, BATCH_OFF = "batch", "off"  # translator_settings.<translator>.batch (#410)


def chapter_batching(book) -> bool:
    """A model translator sends a chapter's units in batches unless ``--no-batch`` or ``batch: "off"`` says not to.

    One unit per request is then exactly the run before batching, with the same cache identity.
    """
    name = str(getattr(book, "translator_name", "")).strip().lower()
    settings = (getattr(book, "translator_settings", None) or {}).get(name) or {}
    return not getattr(book, "no_batch", False) and settings.get(BATCH_SETTING) != BATCH_OFF


def batched(binding, book):
    """The run's binding, batching a chapter's units when it is an LLM binding and batching is on."""
    if isinstance(binding, LlmBinding) and chapter_batching(book):
        return binding.with_batch_scope(CHAPTER_BATCH_SCOPE)
    return binding


def glossary_hints(glossary: object) -> tuple[GlossaryHint, ...]:
    """The active rules, in the glossary's own order. An absent glossary gives no hints."""
    if not glossary:
        return ()
    entries = glossary.entries if isinstance(glossary, Glossary) else Glossary(glossary).entries
    return tuple(GlossaryHint(GlossaryRule(entry.rule), entry.term,
                              entry.translation if entry.rule == GlossaryRule.TRANSLATE else None,
                              entry.case_sensitive) for entry in entries)


def llm_plan_inputs(settings: LlmSettings, glossary_ref: str) -> dict[str, object]:
    """The semantic inputs of ``resolve_plan`` for this core: prompt, batch policy, decoding and glossary hints."""
    semantics = settings.semantics()
    return {
        "glossary_ref": glossary_ref,
        "glossary_native": True,
        "terminology_revision": OpaqueSemanticRevision(*GLOSSARY_HINT_REVISION, snapshot_reference=glossary_ref),
        "prompt_strategy": semantics.prompt_strategy,
        "prompt_revision": OpaqueSemanticRevision(PROMPT_REVISION_OWNER, PROMPT_REVISION_NAMESPACE,
                                                  semantics.prompt_version, semantics.prompt_value,
                                                  snapshot_reference=semantics.prompt_snapshot),
        "generation_parameters": tuple((key, CanonicalValue(kind, value))
                                       for key, kind, value in semantics.generation_parameters),
    }


class LlmBinding:
    """A rich-runtime binding over one model adapter. Each worker's provider gets a model from the factory."""

    def __init__(self, model_factory: Callable[[], ModelPort], producer: ProducerIdentity,
                 snapshot: Callable[[datetime], ProviderCapabilitySnapshot], *, clock: Callable[[], datetime],
                 settings: LlmSettings = LlmSettings(), sleep: Callable[[float], None] = time.sleep) -> None:
        self.producer = producer
        self._model_factory, self._snapshot, self._clock = model_factory, snapshot, clock
        self._settings, self._sleep = settings, sleep
        self.usage = None  # the run's meter (``translation.RunMeter``), shared by every worker's provider

    @property
    def settings(self) -> LlmSettings:
        return self._settings

    @property
    def batches(self) -> bool:
        """Whether each worker hands its provider to the document translator as a batching provider (#410)."""
        return self._settings.batch_scope is not None

    def with_usage(self, meter) -> LlmBinding:
        bound = copy(self)
        bound.usage = meter
        return bound

    def with_batch_scope(self, scope: str | None) -> LlmBinding:
        """The scope is in the settings, so the plan's fingerprint names it and the caches of each mode stay apart."""
        bound = copy(self)
        bound._settings = replace(self._settings, batch_scope=scope)
        return bound

    def with_work_profile(self, profile) -> LlmBinding:
        """The book's approved work profile (#418) in the settings, so the plan's fingerprint names its digest and
        every request carries it. ``None`` leaves the binding as it was."""
        if profile is None:
            return self
        bound = copy(self)
        bound._settings = self._settings.with_work_profile(profile)
        return bound

    def with_style(self, choice) -> LlmBinding:
        """The run's translation style and the reader's note (#419) in the settings, so the plan's fingerprint names
        both and every request carries them."""
        bound = copy(self)
        bound._settings = self._settings.with_style(choice)
        return bound

    def __repr__(self) -> str:
        return "LlmBinding()"

    def model(self) -> ModelPort:
        """A new model, as each worker's provider gets one; the AI review (#384) reviews through it."""
        return self._model_factory()

    def capabilities(self) -> ProviderCapabilitySnapshot:
        return self._snapshot(self._clock())

    def plan(self, prepared, options):
        return resolve_plan(self._snapshot(self._clock()), LLM_REQUIREMENTS, self.producer,
                            ProviderRoute(options.source, options.target), chunk_limit=options.chunk_limit,
                            **llm_plan_inputs(self._settings, effective_glossary_reference(prepared.glossary)))

    def provider(self, translator, producer: ProducerIdentity, glossary: object) -> LlmTranslationProvider:
        return LlmTranslationProvider(self._model_factory(), producer, settings=self._settings,
                                      glossary=glossary_hints(glossary), sleep=self._sleep, meter=self.usage)
