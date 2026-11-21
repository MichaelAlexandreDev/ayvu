"""Where the configuration file lives and the profile styles (moved out of ``model``, no change)."""
from __future__ import annotations

DEFAULT_CONFIG_DIR = "ayvu"
DEFAULT_CONFIG_FILE = "config.json"
DEFAULT_GLOSSARIES_DIR = "glossaries"
PROFILE_STYLE_NEUTRAL = "neutral"
PROFILE_STYLE_TECHNICAL = "technical"
PROFILE_STYLE_LITERARY = "literary"
PROFILE_STYLE_ACADEMIC = "academic"
PROFILE_STYLES = {
    PROFILE_STYLE_NEUTRAL,
    PROFILE_STYLE_TECHNICAL,
    PROFILE_STYLE_LITERARY,
    PROFILE_STYLE_ACADEMIC,
}
