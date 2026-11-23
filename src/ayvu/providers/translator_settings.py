"""The ``translator_settings`` preference (#381): per-translator options that can change a translation.

``config.json`` holds ``{"translator_settings": {"anthropic": {"effort": "low", "batch": "off"}}}``. Which
translators and keys exist, and which values they accept, is declared here, so the preferences layer validates
without importing an adapter. A setting that changes an output is also part of that translator's semantic identity, which its adapter
builds from the value; an absent setting means the adapter's default.
"""
from __future__ import annotations

from collections.abc import Mapping

from .errors import ProviderSetupError

# Anthropic's ``output_config.effort`` and OpenAI's ``reasoning.effort`` levels (``none`` and ``minimal`` are
# left out: several models refuse them), from the cheapest to the most thorough.
EFFORTS = ("low", "medium", "high", "xhigh", "max")
DEFAULT_EFFORT = "low"

# How a model translator groups a book's units into requests (#410): a chapter's units in batches (the
# default), or ``off``, one unit per request.
BATCH_MODES = ("chapter", "off")

# translator -> key -> accepted values
TRANSLATOR_SETTINGS: Mapping[str, Mapping[str, tuple[str, ...]]] = {
    "anthropic": {"effort": EFFORTS, "batch": BATCH_MODES},
    "openai": {"effort": EFFORTS, "batch": BATCH_MODES},
    "ollama": {"batch": BATCH_MODES},
}


def validated_translator_settings(data: object) -> dict[str, dict[str, str]]:
    """The validated settings, translator by translator. Raises ``ProviderSetupError`` with a code; never quotes the value."""
    if not isinstance(data, Mapping):
        raise ProviderSetupError("invalid_setting")
    parsed: dict[str, dict[str, str]] = {}
    for translator, values in data.items():
        allowed = TRANSLATOR_SETTINGS.get(translator) if isinstance(translator, str) else None
        if allowed is None or not isinstance(values, Mapping):
            raise ProviderSetupError("invalid_setting")
        parsed[translator] = {}
        for key, value in values.items():
            if not isinstance(key, str) or key not in allowed or not isinstance(value, str) or value not in allowed[key]:
                raise ProviderSetupError("invalid_setting")
            parsed[translator][key] = value
    return parsed
