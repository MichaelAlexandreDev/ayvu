"""The ``translator_settings`` values a translator accepts (#381)."""
from __future__ import annotations

import pytest

from ayvu.providers import ProviderSetupError
from ayvu.providers.translator_settings import DEFAULT_EFFORT, EFFORTS, validated_translator_settings as translator_settings


def test_every_effort_level_is_accepted_and_low_is_the_default():
    assert DEFAULT_EFFORT == "low" and EFFORTS == ("low", "medium", "high", "xhigh", "max")
    for effort in EFFORTS:
        assert translator_settings({"anthropic": {"effort": effort}}) == {"anthropic": {"effort": effort}}


@pytest.mark.parametrize("data", [
    [], {"ollama": {"effort": "low"}}, {"anthropic": []}, {"anthropic": {"temperature": "0"}},
    {"anthropic": {"effort": "ultra"}}, {"anthropic": {"effort": 1}}, {1: {}}])
def test_anything_else_is_a_code_that_never_quotes_the_value(data):
    with pytest.raises(ProviderSetupError) as caught:
        translator_settings(data)
    assert str(caught.value) == "invalid_setting"
