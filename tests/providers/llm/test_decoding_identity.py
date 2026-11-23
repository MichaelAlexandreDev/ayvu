"""A model that sends no sampling value keeps them out of its identity; every other provider is unchanged (#381, D9)."""
from __future__ import annotations

import pytest

from ayvu.providers.llm import DecodingSettings, LlmCoreError, LlmSettings


def test_the_default_identity_is_exactly_what_it_was():
    assert DecodingSettings().parameters() == (("decoding_max_output_tokens", "integer", 4096),
                                               ("decoding_temperature", "decimal", "0"))
    assert LlmSettings().semantics().generation_parameters == (
        ("batch_chars_per_token", "integer", 3), ("batch_max_units", "integer", 16),
        ("batch_token_budget", "integer", 2048), ("decoding_max_output_tokens", "integer", 4096),
        ("decoding_temperature", "decimal", "0"), ("llm_core_version", "integer", 1),
        ("output_schema_revision", "integer", 1), ("translation_style", "string", "equilibrado"))  # since #419


def test_without_sampling_there_is_no_temperature_and_the_extras_are_identity():
    decoding = DecodingSettings(sampling=False, extras=(("effort", "string", "low"),))
    assert [key for key, _, _ in decoding.parameters()] == ["decoding_max_output_tokens", "effort"]
    other = DecodingSettings(sampling=False, extras=(("effort", "string", "high"),))
    assert LlmSettings(decoding=decoding).semantics() != LlmSettings(decoding=other).semantics()


@pytest.mark.parametrize("values", [{"temperature": "0.5"}, {"top_p": "0.9"}, {"seed": 1},
                                    {"extras": (("a", "string", "x"), ("a", "string", "y"))}, {"extras": (1,)}])
def test_a_value_that_is_never_sent_cannot_be_set_and_extras_are_well_formed(values):
    with pytest.raises(LlmCoreError):
        DecodingSettings(sampling=False, **values)
