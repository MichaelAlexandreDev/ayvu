"""The work profile call (#418): one structured request through ``call_model``, typed failures and its estimate."""
from __future__ import annotations

import math

import pytest

from ayvu.providers import DeliveryState
from ayvu.providers.llm import (
    BatchPolicy, DecodingSettings, FinishReason, LlmSettings, ModelCallError, ModelResponse, ProfileSource,
    TransportReason, WorkProfiler, estimate_profile, render_profile_prompt, PROFILE_PROMPT_V1, sample_budget,
)
from tests.support.work_profile_fakes import FakeProfileModel, profile_answer, work_profile

SOURCE = ProfileSource("en", "pt", ("SECRET-SAMPLE Marley was dead.",), "Title", ("Author",))


class Meter:
    def __init__(self, fits=True):
        self.fits, self.reserved, self.settled = fits, [], []

    def reserve(self, input_tokens, max_output_tokens):
        self.reserved.append((input_tokens, max_output_tokens))
        return object() if self.fits else None

    def settle(self, reservation, spent):
        self.settled.append(spent)


def generate(*script, meter=None, settings=LlmSettings()):
    model = FakeProfileModel(*script)
    outcome = WorkProfiler(model, settings, meter=meter, sleep=lambda _: None).generate(SOURCE)
    return outcome, model


def test_a_valid_answer_is_the_profile_and_its_usage():
    meter = Meter()
    outcome, model = generate(meter=meter)
    assert outcome.profile == work_profile() and outcome.failure is None
    assert outcome.delivery is DeliveryState.COMPLETED
    assert (outcome.usage.input_tokens, outcome.usage.output_tokens) == (1000, 300)
    assert len(model.requests) == 1 and model.requests[0].system == PROFILE_PROMPT_V1.system
    assert len(meter.reserved) == 1 and meter.settled[0].input_tokens == 1000


@pytest.mark.parametrize("step,code", [
    (ModelResponse(FinishReason.REFUSAL), "provider_refusal"),
    (ModelResponse(FinishReason.LENGTH, profile_answer()[:40]), "provider_output_truncated"),
    ("{not json", "provider_output_invalid"),
    (profile_answer(dialogue_convention="aspas"), "provider_output_invalid"),
    (ModelCallError(TransportReason.HTTP, status_code=500), "provider_server_error"),
    (ModelCallError(TransportReason.POLICY), "provider_policy_refused"),
])
def test_a_refusal_a_cut_short_or_malformed_answer_gives_a_typed_failure_and_no_profile(step, code):
    outcome, model = generate(step)
    assert outcome.profile is None and outcome.failure.code == code
    assert "SECRET-SAMPLE" not in repr(outcome) and "SECRET-SAMPLE" not in repr(outcome.failure)
    assert len(model.requests) == 1


def test_a_call_past_the_cost_cap_is_never_sent():
    outcome, model = generate(meter=Meter(fits=False))
    assert outcome.failure.code == "cost_budget_reached" and outcome.delivery is DeliveryState.NOT_SENT
    assert model.requests == []


def test_a_429_is_waited_out_within_the_bounds():
    outcome, model = generate(ModelCallError(TransportReason.HTTP, status_code=429, retry_after_seconds=1))
    assert outcome.profile == work_profile() and len(model.requests) == 2


def test_the_estimate_renders_the_request_the_call_sends():
    settings = LlmSettings(batch=BatchPolicy(chars_per_token=4), decoding=DecodingSettings(max_output_tokens=2000))
    request = render_profile_prompt(PROFILE_PROMPT_V1, SOURCE, settings.decoding)
    estimate = estimate_profile(settings, SOURCE)
    assert estimate.input_tokens == math.ceil(len(request.system + request.user) / 4)
    assert estimate.worst_output_tokens == 2000 and estimate.output_tokens == 1200 and estimate.approximate
    assert sample_budget(settings) == 24_000 and sample_budget(LlmSettings()) == 18_000


def test_the_profiler_closes_its_model_and_refuses_what_is_not_a_model():
    model = FakeProfileModel()
    WorkProfiler(model, LlmSettings()).close()
    assert model.closed == 1
    with pytest.raises(Exception, match="invalid_model_port"):
        WorkProfiler(object(), LlmSettings())
