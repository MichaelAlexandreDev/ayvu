"""The core's strict answer schema, shared by the remote adapters (#381, #382)."""
from __future__ import annotations

import json

from ayvu.providers.llm import OUTPUT_SCHEMA, strict_schema


def test_the_schema_is_strict_and_loses_constraints_without_touching_the_core_copy():
    schema = {"type": "object", "properties": {"n": {"type": "integer", "minimum": 1, "maximum": 3},
                                               "minimum": {"type": "string", "maxLength": 4},
                                               "xs": {"type": "array", "minItems": 1, "uniqueItems": True,
                                                      "items": {"type": "object", "properties": {}}}}}
    original = json.dumps(schema)
    strict = strict_schema(schema)
    assert json.dumps(schema) == original
    assert strict["additionalProperties"] is False and strict["properties"]["xs"]["items"]["additionalProperties"] is False
    assert strict["properties"]["n"] == {"type": "integer"} and strict["properties"]["minimum"] == {"type": "string"}
    assert strict["properties"]["xs"] == {"type": "array", "items": strict["properties"]["xs"]["items"]}


def test_the_cores_schema_already_meets_strict_mode_requirements():
    """Every object forbids extra properties and lists every property as required, so OpenAI's strict mode needs no change."""
    def check(node):
        if isinstance(node, dict):
            if node.get("type") == "object":
                assert node["additionalProperties"] is False and set(node["required"]) == set(node["properties"])
            for value in node.values():
                check(value)
    assert OUTPUT_SCHEMA["type"] == "object"
    check(OUTPUT_SCHEMA)
    assert strict_schema(OUTPUT_SCHEMA) == OUTPUT_SCHEMA
