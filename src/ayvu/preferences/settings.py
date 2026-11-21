"""The ``translator_settings`` preference (#381): per-translator options, such as Anthropic's reasoning effort.

``config.json`` holds ``{"translator_settings": {"anthropic": {"effort": "low"}}}``. The translators, keys and
values that exist belong to ``providers.translator_settings``; this module only keeps the value immutable and
writes it back unchanged.
"""
from __future__ import annotations

from typing import Callable

from ..providers import ProviderSetupError, validated_translator_settings

# (translator, key, value), sorted.
SettingRows = tuple[tuple[str, str, str], ...]


def settings_from_mapping(data: object, error: Callable[[], Exception]) -> SettingRows:
    """Raises ``error()`` for anything ``providers.translator_settings`` does not accept. Absent or empty is none."""
    if data is None or data == {}:
        return ()
    try:
        parsed = validated_translator_settings(data)
    except ProviderSetupError:
        raise error() from None
    return tuple(sorted((name, key, value) for name, values in parsed.items() for key, value in values.items()))


def check_setting_rows(rows: object, error: Callable[[], Exception]) -> None:
    if type(rows) is not tuple or any(type(row) is not tuple or len(row) != 3 for row in rows):
        raise error()
    settings_from_mapping(settings_to_mapping(rows), error)


def settings_to_mapping(rows: SettingRows) -> dict[str, dict[str, str]]:
    mapping: dict[str, dict[str, str]] = {}
    for translator, key, value in rows:
        mapping.setdefault(translator, {})[key] = value
    return mapping
