"""The fixed linguistic sequence of one text, independent of any document format.

``LegacyTextPipelineFacade`` serves today's ``translate_text``. It keeps the current v1
cache semantics through a port the caller selects explicitly, and it has no durable
identity by design: it creates no artifact, provenance record or replay key.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Callable, Protocol

from ..knowledge.cache import (
    CacheEligibility,
    CacheLookupState,
    CacheMissReason,
    CacheOnlyRequest,
    ExactCacheLookup,
)
from .chunking import keep_outer_whitespace, split_text
from .stages import MemoryMatch, RetrievalDecision
from ..knowledge.memory import TranslationMemoryMatch
from .plan import LINGUISTIC_STAGES
from ..content import (
    INTERNAL_MARKER_PATTERN, PROTECTED_TOKEN_PATTERN, TAG_TOKEN_PATTERN, ProtectedSpan, TextParts,
    protect_special_terms, protected_content_is_intact, special_term_spans,
)
from ..kernel import LanguagePair

DEFAULT_MAX_RECOVERY_CALLS = 64


class ProtectedContentError(ValueError):
    """Protected content did not survive. The messages are the ones the current CLI shows."""


# Named for the facade that first used them; the stages themselves are shared.
LEGACY_TEXT_STAGES = LINGUISTIC_STAGES


class LinguisticSource(StrEnum):
    BLANK = "blank"
    EXACT_CACHE = "exact_cache"
    APPLIED_MEMORY = "applied_memory"
    APPROVED_MEMORY = "approved_memory"
    CACHE_ONLY_MISSING = "cache_only_missing"
    DRY_RUN = "dry_run"
    PROVIDER = "provider"


class TextProvider(Protocol):
    def translate(self, text: str, source: str, target: str) -> str: ...


class LegacyExactCache(Protocol):
    """Keys on exact text and language pair, as v1 does. A generic plan must not select this port."""

    def get(self, text: str, language_pair: LanguagePair) -> str | None: ...
    def set(self, text: str, language_pair: LanguagePair, translated: str) -> None: ...


class LegacyMemory(Protocol):
    def lookup(self, text: str, language_pair: LanguagePair) -> TranslationMemoryMatch | None: ...


class GlossaryOutcome(Protocol):
    text: str
    usage: object


@dataclass(frozen=True, repr=False)
class LinguisticOutcome:
    text: str
    source: LinguisticSource
    glossary_usage: object | None = None
    memory_suggestion: TranslationMemoryMatch | None = None
    raw_text: str | None = None
    cache_eligibility: CacheEligibility | None = None
    cache_lookup_state: CacheLookupState | None = None
    cache_miss_reason: CacheMissReason | None = None
    retrieval_decision: RetrievalDecision | None = None
    retrieval_suggestions: tuple[MemoryMatch, ...] = ()

    def __repr__(self) -> str:
        return f"LinguisticOutcome(source={self.source.value!r}, cache={None if self.cache_lookup_state is None else self.cache_lookup_state.value!r})"


def _lookup_memory_suggestion(memory: LegacyMemory | None, core: str,
                              language_pair: LanguagePair) -> TranslationMemoryMatch | None:
    """Find a fuzzy match for plain-text segments only.

    Segments carrying inline-tag placeholders are skipped, and matches whose
    stored text carries placeholders are rejected, so a reused translation can
    never inject another segment's markup. This keeps the memory conservative
    and limited to plain prose, where similar phrasing is most common.
    """
    if memory is None or TAG_TOKEN_PATTERN.search(core):
        return None
    match = memory.lookup(core, language_pair)
    if match is None:
        return None
    if TAG_TOKEN_PATTERN.search(match.original) or TAG_TOKEN_PATTERN.search(match.translated):
        return None
    if not protected_content_is_intact(core, match.translated):
        return None
    return match


def _translate_around_protected_terms(text: str, provider: TextProvider, source: str, target: str, chunk_limit: int,
                                      max_recovery_calls: int) -> str:
    """Retry with plain fragments; protected content never reaches the provider.

    This bounded fallback sacrifices some sentence context to preserve technical
    terms and inline markup when the provider cannot preserve our tokens.
    """
    output: list[str] = []
    cursor = 0
    recovery_calls = 0
    for span in [*special_term_spans(text), ProtectedSpan(len(text), len(text))]:
        parts = TextParts.from_text(text[cursor:span.start])
        if parts.core:
            fragments: list[str] = []
            offset = 0
            for chunk in split_text(parts.core, limit=chunk_limit):
                start = parts.core.index(chunk, offset)
                fragments.append(parts.core[offset:start])
                chunk_parts = TextParts.from_text(chunk)
                if not chunk_parts.core:
                    fragments.append(chunk)
                    offset = start + len(chunk)
                    continue
                if recovery_calls >= max_recovery_calls:
                    raise ProtectedContentError(
                        "A recuperação excedeu o limite de chamadas ao tradutor."
                    )
                recovery_calls += 1
                result = provider.translate(chunk_parts.core, source, target)
                if not result.strip():
                    raise ProtectedContentError("O tradutor devolveu texto vazio durante a recuperação.")
                fragments.append(chunk_parts.restore(result.strip()))
                offset = start + len(chunk)
            fragments.append(parts.core[offset:])
            translated = "".join(fragments)
            if INTERNAL_MARKER_PATTERN.search(translated):
                raise ProtectedContentError("O tradutor devolveu marcadores internos durante a recuperação.")
            output.append(parts.restore(translated))
        else:
            output.append(text[cursor:span.start])
        output.append(text[span.start:span.end])
        cursor = span.end
    return "".join(output)


def _tokens_fit(chunks: list[str], expected_tokens: list[str]) -> bool:
    """Small chunk limits can split a token. Never send those broken tokens."""
    return [token for chunk in chunks for token in PROTECTED_TOKEN_PATTERN.findall(chunk)] == expected_tokens


def provider_chunks(core: str, chunk_limit: int, *, names_visible: bool = False) -> tuple[str, ...]:
    """The texts the stages first send to a provider for ``core``, in order (#410).

    Empty when protection cannot keep its tokens whole: the stages then send only the plain fragments of
    their bounded recovery, which depend on the provider's answers and cannot be known beforehand.
    """
    protected = protect_special_terms(core, names=not names_visible)
    chunks = split_text(protected.text, limit=chunk_limit)
    return tuple(chunks) if _tokens_fit(chunks, [token for token, _ in protected.terms]) else ()


# How many more times a model is asked for a whole text whose restored answer was refused (#465).
MODEL_TEXT_RETRIES = 2


class LinguisticStages:
    """Runs the fixed stages for one call. It holds no document, project or job identity."""

    def __init__(self, provider: TextProvider, cache: LegacyExactCache, apply_glossary: Callable[[str], GlossaryOutcome],
                 *, memory: LegacyMemory | None = None, max_recovery_calls: int = DEFAULT_MAX_RECOVERY_CALLS,
                 on_stage: Callable[[str], None] | None = None,
                 approved: Callable[[str, LanguagePair], tuple[MemoryMatch, ...]] | None = None,
                 names_visible: bool = False) -> None:
        self._approved = approved
        # A prompted model sees names and is asked for whole texts only: its answer is never patched together
        # from pieces translated without their sentence (#465).
        self._names_visible = names_visible
        self._suggestions: tuple[MemoryMatch, ...] = ()
        self._provider = provider
        self._cache = cache
        self._apply_glossary = apply_glossary
        self._memory = memory
        self._max_recovery_calls = max_recovery_calls
        self._on_stage = on_stage

    def __repr__(self) -> str:
        return f"{type(self).__name__}()"

    def _enter(self, stage_id: str) -> None:
        if self._on_stage is not None:
            self._on_stage(stage_id)

    def run(self, text: str, language_pair: LanguagePair, *, dry_run: bool = False,
            cache_only: bool | CacheOnlyRequest = False,
            chunk_limit: int = 3000) -> LinguisticOutcome:
        self._suggestions = ()
        self._enter("unit_whitespace")
        parts = TextParts.from_text(text)
        if not parts.core:
            return LinguisticOutcome(text, LinguisticSource.BLANK)

        self._enter("exact_reuse")
        read = self._cache.get(parts.core, language_pair)
        if isinstance(read, ExactCacheLookup):
            cache_state = read.state
            cache_reason = read.reason
            cached = read.value if read.state is CacheLookupState.HIT else None
        else:
            cache_state = None
            cache_reason = None
            cached = read
        if cached is not None and protected_content_is_intact(parts.core, cached, names=not self._names_visible):
            return self._finish(parts, cached, LinguisticSource.EXACT_CACHE, cache_lookup_state=cache_state)

        if isinstance(cache_only, CacheOnlyRequest):
            return LinguisticOutcome(
                text, LinguisticSource.CACHE_ONLY_MISSING, cache_eligibility=getattr(self._cache, "eligibility", None),
                cache_lookup_state=cache_state, cache_miss_reason=cache_reason,
            )

        self._enter("legacy_fuzzy_reuse")
        if self._approved is not None:
            self._suggestions = self._approved(parts.core, language_pair)
            selected = next((match for match in self._suggestions if match.decision.auto_applied), None)
            if selected is not None:
                # A pinned linguistic_final has already received terminology.
                return LinguisticOutcome(parts.restore(selected.target.strip()), LinguisticSource.APPROVED_MEMORY,
                    raw_text=selected.target, retrieval_decision=selected.decision,
                    retrieval_suggestions=tuple(m for m in self._suggestions if not m.decision.auto_applied))
        suggestion = _lookup_memory_suggestion(self._memory, parts.core, language_pair)
        if suggestion is not None and suggestion.applied:
            return self._finish(parts, suggestion.translated, LinguisticSource.APPLIED_MEMORY)

        self._enter("execution_gates")
        if cache_only:
            return LinguisticOutcome(text, LinguisticSource.CACHE_ONLY_MISSING, memory_suggestion=suggestion,
                                     cache_lookup_state=cache_state, cache_miss_reason=cache_reason)
        if dry_run:
            return LinguisticOutcome(text, LinguisticSource.DRY_RUN, memory_suggestion=suggestion)

        translated = self._translate(parts.core, language_pair, chunk_limit)

        self._enter("raw_cache_write")
        self._cache.set(parts.core, language_pair, translated)
        return self._finish(parts, translated, LinguisticSource.PROVIDER, suggestion,
                            cache_lookup_state=cache_state, cache_miss_reason=cache_reason)

    def _translate(self, core: str, language_pair: LanguagePair, chunk_limit: int) -> str:
        source, target = language_pair.source, language_pair.target
        self._enter("protection")
        protected = protect_special_terms(core, names=not self._names_visible)
        chunks = split_text(protected.text, limit=chunk_limit)
        expected_tokens = [token for token, _ in protected.terms]
        tokens_fit = _tokens_fit(chunks, expected_tokens)
        translated = None
        self._enter("provider_chunks")
        # A model answer the restored check refuses (a term glued to the next word) is often chance: a model is
        # asked for the whole text again rather than having it patched from pieces (#465).
        attempts = 1 + MODEL_TEXT_RETRIES if self._names_visible else 1
        while tokens_fit and translated is None and attempts:
            attempts -= 1
            response = "".join(keep_outer_whitespace(chunk, self._provider.translate(chunk, source, target))
                               for chunk in chunks)
            if response.strip() and PROTECTED_TOKEN_PATTERN.findall(response) == expected_tokens:
                restored = protected.restore(response)
                if protected_content_is_intact(core, restored, names=not self._names_visible):
                    translated = restored
        if translated is None and self._names_visible:
            raise ProtectedContentError("O tradutor devolveu marcadores internos ou perdeu termos protegidos.")
        if translated is None:
            translated = _translate_around_protected_terms(
                core, self._provider, source, target, chunk_limit, self._max_recovery_calls
            )
        self._enter("placeholder_restoration")
        if not protected_content_is_intact(core, translated, names=not self._names_visible):
            raise ProtectedContentError("O tradutor devolveu marcadores internos ou perdeu termos protegidos.")
        return translated

    def _finish(self, parts: TextParts, translated: str, source: LinguisticSource,
                suggestion: TranslationMemoryMatch | None = None, *, cache_lookup_state: CacheLookupState | None = None,
                cache_miss_reason: CacheMissReason | None = None) -> LinguisticOutcome:
        """Glossary runs on every reused or new text, and the outer whitespace comes back last."""
        self._enter("post_processing")
        application = self._apply_glossary(translated)
        return LinguisticOutcome(parts.restore(application.text), source, application.usage, suggestion, translated,
                                 getattr(self._cache, "eligibility", None), cache_lookup_state, cache_miss_reason,
                                 retrieval_suggestions=self._suggestions)


class LegacyTextPipelineFacade(LinguisticStages):
    """The stages under ``translate_text``. It stays unable to reach anything durable."""

    def run(self, text: str, language_pair: LanguagePair, *, dry_run: bool = False,
            cache_only: bool = False, chunk_limit: int = 3000) -> LinguisticOutcome:
        if type(cache_only) is not bool:
            raise ValueError("legacy_cache_only_requires_boolean")
        return super().run(text, language_pair, dry_run=dry_run, cache_only=cache_only, chunk_limit=chunk_limit)
