"""One model call of the LLM core: the run's cost cap, the wait on a 429 and cancellation before each try.

Every structured task of the core (translating, reviewing) calls its model through ``call_model``, so the
reservation against the cost cap, the bounded wait on a provider's 429 and the failure mapping are written
once. A call's reported tokens are shared evenly over the units it carried.
"""
from __future__ import annotations

from typing import Callable

from ...kernel import JobFailure, JobFailureFamily, normalize_failure
from ..ports import DeliveryState, ProviderUsage
from .estimate import CostMeter, input_estimate
from .failures import BUDGET_REACHED, retry_after_ms, transport_failure
from .model import ModelCallError, ModelPort, ModelRequest, ModelResponse

Outcome = ModelResponse | tuple[JobFailure, DeliveryState]
NOTHING = ProviderUsage(input_tokens=0, output_tokens=0, cached_input_tokens=0)


def call_model(model: ModelPort, prompt: ModelRequest, settings, *, meter: CostMeter | None,
               sleep: Callable[[float], None], cancelled: Callable[[], bool]) -> Outcome:
    """The model call, inside the run's cost cap: a call whose worst case does not fit is never sent.

    ``settings`` gives the batch policy (for the input estimate) and the 429 bounds.
    """
    if meter is None:
        return attempts(model, prompt, settings, sleep, cancelled)
    reservation = meter.reserve(input_estimate(prompt, settings.batch), prompt.decoding.max_output_tokens)
    if reservation is None:
        return BUDGET_REACHED, DeliveryState.NOT_SENT
    outcome: Outcome | None = None
    try:
        outcome = attempts(model, prompt, settings, sleep, cancelled)
        return outcome
    finally:
        meter.settle(reservation, None if outcome is None else spent(outcome))


def attempts(model: ModelPort, prompt: ModelRequest, settings, sleep: Callable[[float], None],
             cancelled: Callable[[], bool]) -> Outcome:
    """Waiting out a 429 within the configured bounds. Cancellation is seen before each try."""
    tries = 0
    while True:
        if cancelled():
            return JobFailure(JobFailureFamily.CANCELLED, "cancelled_before_request"), DeliveryState.NOT_SENT
        try:
            response = model.complete(prompt)
        except ModelCallError as error:
            wait = retry_after_ms(error)
            if (error.status_code == 429 and wait is not None and tries < settings.rate_limit_retries
                    and wait <= settings.max_retry_wait_ms):
                tries += 1
                sleep(wait / 1000)
                continue
            return transport_failure(error)
        except Exception as error:
            # An adapter's own exception may quote a URL or the book; only its type is kept.
            return normalize_failure(error), DeliveryState.UNKNOWN
        if type(response) is not ModelResponse:
            return JobFailure(JobFailureFamily.PROVIDER_PERMANENT, "malformed_response"), DeliveryState.COMPLETED
        return response


def spent(outcome: Outcome) -> ProviderUsage | None:
    """What one call used: the model's counts, nothing for a call never sent, and unknown otherwise."""
    if type(outcome) is ModelResponse:
        return ProviderUsage(input_tokens=outcome.input_tokens, output_tokens=outcome.output_tokens,
                             cached_input_tokens=outcome.cached_input_tokens)
    return NOTHING if outcome[1] is DeliveryState.NOT_SENT else None


def _split(total: int | None, parts: int) -> list[int | None]:
    if total is None:
        return [None] * parts
    whole, rest = divmod(total, parts)
    return [whole + (1 if index < rest else 0) for index in range(parts)]


def shares(outcome: Outcome, parts: int) -> list[ProviderUsage]:
    used = spent(outcome) or ProviderUsage()
    columns = [_split(value, parts) for value in (used.input_tokens, used.output_tokens, used.cached_input_tokens)]
    return [ProviderUsage(input_tokens=a, output_tokens=b, cached_input_tokens=c) for a, b, c in zip(*columns)]


def _sum(left: int | None, right: int | None) -> int | None:
    return None if left is None or right is None else left + right


def plus(usage: ProviderUsage, share: ProviderUsage, characters: int) -> ProviderUsage:
    """A result's usage before its first share is empty: shares start from zero tokens."""
    first = usage.characters_submitted is None
    base = NOTHING if first else usage
    return ProviderUsage(
        characters_submitted=characters, requests=usage.requests, latency_ms=usage.latency_ms,
        input_tokens=_sum(base.input_tokens, share.input_tokens),
        output_tokens=_sum(base.output_tokens, share.output_tokens),
        cached_input_tokens=_sum(base.cached_input_tokens, share.cached_input_tokens))
