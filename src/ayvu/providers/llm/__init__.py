"""The provider-neutral LLM core: prompt, batching, structured output, validation and failures, for a
translation, for an LLM review of one (#384), for a book's work profile (#418) and for its translation style and
style samples (#419).

A model adapter implements ``ModelPort`` and declares its transport facts; composition wires both.
The core holds no vendor, network or credential.
"""
from __future__ import annotations

from .batching import estimate_tokens, plan_batches
from .core import LLM_SAFE_POINTS, LlmTranslationProvider
from .estimate import OUTPUT_TOKEN_FACTOR, CallEstimate, CostMeter, LlmUsageEstimator, TokenCounter, estimate_call
from .facts import CORE_FACTS, TRANSPORT_CAPABILITIES, llm_snapshot
from .model import (
    LLM_CORE_VERSION, BatchPolicy, DecodingSettings, FinishReason, GlossaryHint, GlossaryRule, LlmCoreError,
    ModelCallError, ModelPort, ModelRequest, ModelResponse, TransportReason,
)
from .output import StructuredOutputError, parse_translations
from .profile_prompt import (
    DEFAULT_PROFILE_PROMPT, PROFILE_PROMPT_V1, ProfilePromptTemplate, ProfileSource, parse_profile, render_profile_prompt,
    select_sample,
)
from .profiler import ProfileOutcome, WorkProfiler, estimate_profile, sample_budget
from .prompt import (
    DEFAULT_PROMPT, OUTPUT_SCHEMA, PROMPT_STRATEGY, PROMPT_V1, PROMPT_V2, REDO_PROMPTS, STYLE_PROMPT_REVISION,
    STYLE_PROMPTS, PromptSegment, PromptTemplate, render_prompt,
)
from .review import LlmReviewEstimator, LlmReviewer, LlmReviewSettings, ReviewResult
from .review_output import ReviewAnswer, answer_from_mapping, parse_reviews
from .review_prompt import (
    DEFAULT_REVIEW_PROMPT, FINDINGS, REVIEW_OUTPUT_SCHEMA, REVIEW_PROMPT_V1, SEVERITIES, ReviewItem, ReviewPromptTemplate,
    render_review_prompt,
)
from .schema import strict_schema
from .style import (
    DEFAULT_STYLE, MAX_STYLE_NOTE_CHARS, STYLE_TEXT, STYLES, StyleChoice, check_note, check_style, note_reference,
)
from .style_passages import SAMPLE_WORDS, SamplePassage, StylePassages, select_passages
from .style_sampler import (
    ACCURACY_FINDINGS, CHECKED, FAILED, GRAVE_SEVERITIES, HIDDEN, REDONE, UNCHECKED, SampleCall, SamplesEstimate,
    SamplesOutcome, SampleVersion, StyleSampler, estimate_samples, hides,
)
from .settings import CHAPTER_BATCH_SCOPE, PROMPT_REVISION_NAMESPACE, PROMPT_REVISION_OWNER, LlmSemantics, LlmSettings
from .work_profile import (
    DIALOGUE_CONVENTIONS, NAME_DECISIONS, WORK_PROFILE_SCHEMA, RecurringName, WorkProfile, WorkProfileError,
    profile_from_json, profile_from_mapping,
)

__all__ = [
    "BatchPolicy", "CHAPTER_BATCH_SCOPE", "CORE_FACTS", "CallEstimate", "CostMeter", "LlmUsageEstimator", "OUTPUT_TOKEN_FACTOR", "TokenCounter",
    "estimate_call", "DEFAULT_PROMPT", "DecodingSettings", "FinishReason", "GlossaryHint", "GlossaryRule",
    "LLM_CORE_VERSION", "LLM_SAFE_POINTS", "LlmCoreError", "LlmSemantics", "LlmSettings", "LlmTranslationProvider",
    "ModelCallError", "ModelPort", "ModelRequest", "ModelResponse", "OUTPUT_SCHEMA", "PROMPT_REVISION_NAMESPACE",
    "PROMPT_REVISION_OWNER", "PROMPT_STRATEGY", "PROMPT_V1", "PromptSegment", "PromptTemplate",
    "StructuredOutputError", "TRANSPORT_CAPABILITIES", "TransportReason", "estimate_tokens", "llm_snapshot",
    "parse_translations", "plan_batches", "render_prompt", "strict_schema",
    # The LLM review (#384): role E's prompt, answer and reviewer.
    "DEFAULT_REVIEW_PROMPT", "FINDINGS", "LlmReviewEstimator", "LlmReviewSettings", "LlmReviewer", "REVIEW_OUTPUT_SCHEMA",
    "REVIEW_PROMPT_V1", "ReviewAnswer", "ReviewItem", "ReviewPromptTemplate", "ReviewResult", "SEVERITIES",
    "answer_from_mapping", "parse_reviews", "render_review_prompt",
    # The work profile (#418): the book's description, the prompt that writes it and the translation revision
    # that carries it.
    "DEFAULT_PROFILE_PROMPT", "DIALOGUE_CONVENTIONS", "NAME_DECISIONS", "PROFILE_PROMPT_V1", "PROMPT_V2",
    "ProfileOutcome", "ProfilePromptTemplate", "ProfileSource", "RecurringName", "WORK_PROFILE_SCHEMA", "WorkProfile", "WorkProfileError", "WorkProfiler", "estimate_profile", "parse_profile",
    "profile_from_json", "profile_from_mapping", "render_profile_prompt", "sample_budget", "select_sample",
    # The translation style (#419): the styles, the reader's note, prompt v3 and the checked style samples.
    "ACCURACY_FINDINGS", "CHECKED", "DEFAULT_STYLE", "FAILED", "GRAVE_SEVERITIES", "HIDDEN", "MAX_STYLE_NOTE_CHARS",
    "REDO_PROMPTS", "REDONE", "SAMPLE_WORDS", "STYLES", "STYLE_PROMPTS", "STYLE_PROMPT_REVISION", "STYLE_TEXT",
    "SampleCall", "SamplePassage", "SampleVersion", "SamplesEstimate", "SamplesOutcome", "StyleChoice",
    "StylePassages", "StyleSampler", "UNCHECKED", "check_note", "check_style", "estimate_samples", "hides",
    "note_reference", "select_passages",
]
