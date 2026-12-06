import json

from anthropic_client import UNSUPPORTED_KEYWORDS, simplify_schema
from validate import OUTPUT_SCHEMAS, load_schema


# test: unsupported keywords are removed at every level, other keys are kept
def test_simplify_removes_nested_keywords():
    schema = {
        "type": "object",
        "properties": {"confidence": {"type": "number", "minimum": 0, "maximum": 1}},
        "if": {"properties": {"fallback_used": {"const": True}}},
        "then": {"required": ["fallback_reason"]},
    }
    assert simplify_schema(schema) == {
        "type": "object",
        "properties": {"confidence": {"type": "number"}},
    }


# test: none of the real output schemas still contain an unsupported keyword
def test_real_schemas_are_simplified():
    for name in OUTPUT_SCHEMAS.values():
        text = json.dumps(simplify_schema(load_schema(name)))
        for keyword in UNSUPPORTED_KEYWORDS:
            assert f'"{keyword}":' not in text, f"{name} still has {keyword}"


# test: the original schema is left untouched for parse_output
def test_simplify_does_not_change_original():
    schema = {"type": "number", "minimum": 0}
    simplify_schema(schema)
    assert schema == {"type": "number", "minimum": 0}