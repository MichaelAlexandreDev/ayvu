"""The settings of one LLM translation run, and the part of them that is semantic cache identity.

Providers cannot name the cache's types, so ``LlmSemantics`` holds plain values. Composition turns
them into the plan's prompt revision and generation parameters, which the v2 fingerprint covers.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from .model import LLM_CORE_VERSION, BatchPolicy, DecodingSettings, LlmCoreError
from .prompt import DEFAULT_PROMPT, OUTPUT_SCHEMA_REVISION, PROMPT_STRATEGY, WORK_PROFILE_PROMPT, PromptTemplate
from .work_profile import WorkProfile

PROMPT_REVISION_OWNER = "ayvu"
PROMPT_REVISION_NAMESPACE = "llm_prompt"
PROMPT_SNAPSHOT_KIND = "llm_prompt"
MAX_RETRY_WAIT_MS = 10 * 60 * 1000
# A book's units sent several per request, one chapter at a time (#410). The model sees a unit's neighbours,
# so the scope is semantic identity; one unit per request (``None``) adds nothing, as before batching.
CHAPTER_BATCH_SCOPE = "chapter"
BATCH_SCOPES = (CHAPTER_BATCH_SCOPE,)


@dataclass(frozen=True)
class LlmSemantics:
    """Everything of a run that can change an output, as plain values."""

    prompt_strategy: str
    prompt_version: int
    prompt_value: str
    prompt_snapshot: str
    generation_parameters: tuple[tuple[str, str, object], ...]


@dataclass(frozen=True, repr=False)
class LlmSettings:
    """``rate_limit_retries`` and ``max_retry_wait_ms`` are operational, so they stay out of the identity.

    ``batch_scope`` says how a run groups its units into requests: ``None`` sends one unit per request,
    ``"chapter"`` sends a chapter's units in the batches ``batch`` plans. Only the set scope is identity.
    ``work_profile`` is the book's approved work profile (#418), sent as data with every request under the
    prompt revision that knows it; only a set profile is identity, by its digest (``WorkProfile.reference``).
    """

    prompt: PromptTemplate = DEFAULT_PROMPT
    batch: BatchPolicy = BatchPolicy()
    decoding: DecodingSettings = DecodingSettings()
    rate_limit_retries: int = 1
    max_retry_wait_ms: int = 60_000
    batch_scope: str | None = None
    work_profile: WorkProfile | None = None

    def __post_init__(self) -> None:
        if (type(self.prompt) is not PromptTemplate or type(self.batch) is not BatchPolicy
                or type(self.decoding) is not DecodingSettings):
            raise LlmCoreError("invalid_llm_settings")
        if type(self.rate_limit_retries) is not int or not 0 <= self.rate_limit_retries <= 8:
            raise LlmCoreError("invalid_llm_settings")
        if type(self.max_retry_wait_ms) is not int or not 0 <= self.max_retry_wait_ms <= MAX_RETRY_WAIT_MS:
            raise LlmCoreError("invalid_llm_settings")
        if self.batch_scope is not None and self.batch_scope not in BATCH_SCOPES:
            raise LlmCoreError("invalid_llm_settings")
        if self.work_profile is not None and (type(self.work_profile) is not WorkProfile
                                              or self.prompt != WORK_PROFILE_PROMPT):
            raise LlmCoreError("invalid_llm_settings")

    def __repr__(self) -> str:
        return f"LlmSettings(prompt_revision={self.prompt.revision})"

    def with_work_profile(self, profile: WorkProfile | None) -> LlmSettings:
        """These settings with the book's profile and the prompt that carries it; ``None`` changes nothing."""
        return self if profile is None else replace(self, prompt=WORK_PROFILE_PROMPT, work_profile=profile)

    def semantics(self) -> LlmSemantics:
        profile = self.work_profile
        parameters = (("llm_core_version", "integer", LLM_CORE_VERSION),
                      ("output_schema_revision", "integer", OUTPUT_SCHEMA_REVISION),
                      *self.batch.parameters(), *self.decoding.parameters(),
                      *((("batch_scope", "string", self.batch_scope),) if self.batch_scope is not None else ()),
                      *((("work_profile", "string", profile.reference),) if profile is not None else ()))
        return LlmSemantics(PROMPT_STRATEGY, self.prompt.revision, f"llm-prompt-v{self.prompt.revision}",
                            f"{PROMPT_SNAPSHOT_KIND}:{self.prompt.digest}", tuple(sorted(parameters)))
