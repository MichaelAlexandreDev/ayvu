"""The work profile request over a model port (#418): one structured call that describes the book.

It reuses the translation core's mechanics through ``call_model``: the run's cost cap, the bounded wait on a
429, cancellation and the transport failure mapping. A refusal, an answer cut short by the length limit or an
answer outside the schema gives a typed failure and no profile; the failure never quotes the answer or the
sample. The profile's dry-run estimate renders the request exactly as the call would send it.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from fractions import Fraction
from typing import Callable

from ...kernel import JobFailure
from ..ports import DeliveryState, ProviderUsage
from .calls import call_model, spent
from .estimate import OUTPUT_TOKEN_FACTOR, CallEstimate, CostMeter, input_estimate
from .failures import OUTPUT_INVALID, OUTPUT_TRUNCATED, REFUSAL
from .model import FinishReason, LlmCoreError, ModelPort
from .output import StructuredOutputError
from .profile_prompt import (
    DEFAULT_PROFILE_PROMPT, PROFILE_SAMPLE_TOKENS, ProfilePromptTemplate, ProfileSource, parse_profile,
    render_profile_prompt,
)
from .settings import LlmSettings
from .work_profile import WorkProfile

# What the estimate assumes a profile answer is: about twice a typical profile, so it does not understate.
ASSUMED_PROFILE_CHARS = 4000


def sample_budget(settings: LlmSettings) -> int:
    """The sample's characters: about ``PROFILE_SAMPLE_TOKENS`` tokens, as the run's batch policy counts them."""
    return PROFILE_SAMPLE_TOKENS * settings.batch.chars_per_token


@dataclass(frozen=True, repr=False)
class ProfileOutcome:
    """``profile`` is None exactly when ``failure`` says why. ``usage`` is what the one call used."""

    profile: WorkProfile | None
    failure: JobFailure | None
    delivery: DeliveryState
    usage: ProviderUsage | None

    def __repr__(self) -> str:
        return f"ProfileOutcome(failure={None if self.failure is None else self.failure.code!r})"


class WorkProfiler:
    """Writes one book's profile with the run's model, settings and meter. It never chooses a model."""

    def __init__(self, model: ModelPort, settings: LlmSettings, *, prompt: ProfilePromptTemplate = DEFAULT_PROFILE_PROMPT,
                 meter: CostMeter | None = None, sleep: Callable[[float], None] = time.sleep) -> None:
        if not callable(getattr(model, "complete", None)) or not callable(getattr(model, "close", None)):
            raise LlmCoreError("invalid_model_port")
        if type(settings) is not LlmSettings or type(prompt) is not ProfilePromptTemplate:
            raise LlmCoreError("invalid_llm_settings")
        self._model, self._settings, self._prompt, self._meter, self._sleep = model, settings, prompt, meter, sleep

    def __repr__(self) -> str:
        return f"WorkProfiler(prompt_revision={self._prompt.revision})"

    def close(self) -> None:
        self._model.close()

    def generate(self, source: ProfileSource, *, cancelled: Callable[[], bool] = lambda: False) -> ProfileOutcome:
        request = render_profile_prompt(self._prompt, source, self._settings.decoding)
        outcome = call_model(self._model, request, self._settings, meter=self._meter, sleep=self._sleep,
                             cancelled=cancelled)
        used = spent(outcome)
        if type(outcome) is tuple:
            failure, delivery = outcome
            return ProfileOutcome(None, failure, delivery, used)
        if outcome.finish is FinishReason.REFUSAL:
            return ProfileOutcome(None, REFUSAL, DeliveryState.COMPLETED, used)
        if outcome.finish is FinishReason.LENGTH:
            return ProfileOutcome(None, OUTPUT_TRUNCATED, DeliveryState.COMPLETED, used)
        try:
            profile = parse_profile(outcome.text)
        except StructuredOutputError:
            return ProfileOutcome(None, OUTPUT_INVALID, DeliveryState.COMPLETED, used)
        return ProfileOutcome(profile, None, DeliveryState.COMPLETED, used)


def estimate_profile(settings: LlmSettings, source: ProfileSource,
                     prompt: ProfilePromptTemplate = DEFAULT_PROFILE_PROMPT) -> CallEstimate:
    """The one request a profile sends, rendered and counted here; nothing is sent."""
    request = render_profile_prompt(prompt, source, settings.decoding)
    output = math.ceil(Fraction(ASSUMED_PROFILE_CHARS, settings.batch.chars_per_token) * OUTPUT_TOKEN_FACTOR)
    return CallEstimate(input_estimate(request, settings.batch), output, request.decoding.max_output_tokens, True)
