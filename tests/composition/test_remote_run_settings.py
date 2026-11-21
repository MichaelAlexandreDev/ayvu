"""A remote model's own limits only lower a run's settings, and a check failure is a refusal (#381)."""
from __future__ import annotations

import pytest

from ayvu.composition.builders.remote import bounded_settings, run_settings
from ayvu.providers import ProviderSetupError, RemoteModelLimits
from ayvu.providers.anthropic.adapter import MAX_OUTPUT_TOKENS, AnthropicAdapter
from ayvu.providers.llm import LlmSettings
from ayvu.translation import PreflightError

ADAPTER = AnthropicAdapter()


def test_limits_lower_but_never_raise_and_an_unstated_limit_changes_nothing():
    settings = ADAPTER.llm_settings()
    assert settings.decoding.max_output_tokens == MAX_OUTPUT_TOKENS
    lowered = bounded_settings(settings, RemoteModelLimits(max_input_tokens=1000, max_output_tokens=100))
    assert (lowered.batch.token_budget, lowered.decoding.max_output_tokens) == (1000, 100)
    assert lowered.decoding.extras == settings.decoding.extras and lowered.decoding.sampling is False
    raised = bounded_settings(settings, RemoteModelLimits(10**9, 10**9))
    assert raised == settings and bounded_settings(settings, RemoteModelLimits()) == settings


def test_the_check_runs_once_and_bounds_the_settings():
    calls = []
    settings = run_settings(ADAPTER, {"anthropic": {"effort": "medium"}},
                            lambda verify: calls.append(verify) or RemoteModelLimits(None, 50))
    assert len(calls) == 1 and settings.decoding.max_output_tokens == 50
    assert dict((k, v) for k, _, v in settings.decoding.extras)["anthropic_effort"] == "medium"


@pytest.mark.parametrize("code,summary", [("model_not_found", "does not know that model"),
                                          ("credential_rejected", "credential was rejected"),
                                          ("provider_unreachable", "could not be checked")])
def test_a_failed_check_is_a_preflight_refusal_with_its_code(code, summary):
    def fail(verify):
        raise ProviderSetupError(code)

    with pytest.raises(PreflightError) as caught:
        run_settings(ADAPTER, None, fail)
    assert summary in caught.value.summary and caught.value.detail == code and "sk-" not in caught.value.next_step


def test_an_adapter_without_the_optional_methods_keeps_the_core_defaults():
    bare = type("Bare", (), {"ADAPTER_ID": "bare"})()
    assert run_settings(bare, None, lambda verify: pytest.fail("no check")) == LlmSettings()
