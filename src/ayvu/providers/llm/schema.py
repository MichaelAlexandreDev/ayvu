"""The core's answer schema, shaped for a provider's strict structured outputs (Anthropic, OpenAI).

These APIs need ``additionalProperties: false`` on every object and refuse numeric and length constraints in
the schema. The core's schema is copied and adjusted here; the core still validates every answer with its own
strict checks, so a dropped constraint is never what protects the book.
"""
from __future__ import annotations

from copy import deepcopy

UNSUPPORTED_KEYWORDS = frozenset({
    "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minLength", "maxLength",
    "minItems", "maxItems", "uniqueItems", "minProperties", "maxProperties",
})


def strict_schema(schema: dict) -> dict:
    """A copy of ``schema`` the API accepts. The argument is never changed."""
    return _strict(deepcopy(schema))


def _strict(node: object) -> object:
    if isinstance(node, list):
        return [_strict(item) for item in node]
    if not isinstance(node, dict):
        return node
    # A property may be named like a keyword; its value is then a schema (a dict), never a scalar constraint.
    cleaned = {key: _strict(value) for key, value in node.items()
               if key not in UNSUPPORTED_KEYWORDS or isinstance(value, (dict, list))}
    if cleaned.get("type") == "object" or "properties" in cleaned:
        cleaned["additionalProperties"] = False
    return cleaned
