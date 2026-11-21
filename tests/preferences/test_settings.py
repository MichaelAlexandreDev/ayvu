"""The ``translator_settings`` preference (#381): validated on load, kept immutable and written back unchanged."""
from __future__ import annotations

import json

import pytest

from ayvu.preferences import AyvuConfig, ConfigError
from ayvu.preferences.model import GlobalPreferences, PreferencesError, preferences_from_mapping, preferences_to_mapping


def test_a_setting_round_trips_through_the_preferences_and_the_config():
    data = {"translator_settings": {"anthropic": {"effort": "high"}}, "translator_models": {"anthropic": "claude-sonnet-5-5"}}
    value, unknown = preferences_from_mapping(data)
    assert not unknown and value.translator_settings == (("anthropic", "effort", "high"),)
    assert preferences_to_mapping(value)["translator_settings"] == {"anthropic": {"effort": "high"}}
    config = AyvuConfig.from_dict(data)
    assert config.translator_settings == {"anthropic": {"effort": "high"}}
    assert config.to_dict()["translator_settings"] == {"anthropic": {"effort": "high"}}
    assert AyvuConfig.from_dict(json.loads(json.dumps(config.to_dict()))) == config


def test_an_absent_setting_is_not_written_and_the_default_config_has_none():
    assert "translator_settings" not in AyvuConfig().to_dict() and AyvuConfig().translator_settings == {}
    assert "translator_settings" not in preferences_to_mapping(GlobalPreferences())


@pytest.mark.parametrize("bad", [{"anthropic": {"effort": "ultra"}}, {"ollama": {"effort": "low"}},
                                 {"anthropic": {"temperature": "0"}}, [], {"anthropic": 3}])
def test_an_invalid_setting_is_refused_with_its_field_and_without_the_value(bad):
    with pytest.raises(PreferencesError) as caught:
        preferences_from_mapping({"translator_settings": bad})
    assert (caught.value.code, caught.value.field) == ("invalid", "translator_settings")
    with pytest.raises(ConfigError):
        AyvuConfig.from_dict({"translator_settings": bad})


def test_the_anthropic_translator_takes_a_model_id_like_ollama():
    value, _ = preferences_from_mapping({"translator_models": {"anthropic": "claude-opus-5-5"}})
    assert value.translator_models == (("anthropic", "claude-opus-5-5"),)
    with pytest.raises(PreferencesError):
        preferences_from_mapping({"translator_models": {"anthropic": "bad\nmodel"}})
