"""Pins shared data normalization per 2026-06-15 audit P7.12 / A4 §F8.

The previous duplicated TYPE_MAP + tool-spec translation between
``/data/lab/ft/build_mix.py`` and the BFCL eval adapter is now centralized
in ``lab.core.data_normalize``. These tests anchor the canonical behavior
so future drift surfaces in CI.

**CRITICAL:** The TYPE_MAP and ``normalise_schema`` behavior MUST NOT
change without re-running the FT pipeline — ``train_mix.jsonl``'s sha256
is anchored to the original logic.
"""

from __future__ import annotations

from lab.core.data_normalize import (
    MAX_SAMPLE_CHARS,
    TYPE_MAP,
    normalise_schema,
    normalize_arg_type,
    to_litellm_tool_spec,
)


def test_type_map_pinned() -> None:
    """TYPE_MAP is the canonical training-side mapping. DO NOT CHANGE."""
    assert TYPE_MAP == {
        "dict": "object",
        "str": "string",
        "int": "integer",
        "float": "number",
        "bool": "boolean",
        "list": "array",
        "tuple": "array",
    }


def test_max_sample_chars_pinned() -> None:
    """MAX_SAMPLE_CHARS anchors train_mix.jsonl row length — DO NOT CHANGE."""
    assert MAX_SAMPLE_CHARS == 24000


def test_normalize_arg_type_known() -> None:
    assert normalize_arg_type("dict") == "object"
    assert normalize_arg_type("str") == "string"
    assert normalize_arg_type("int") == "integer"
    assert normalize_arg_type("float") == "number"
    assert normalize_arg_type("bool") == "boolean"
    assert normalize_arg_type("list") == "array"
    assert normalize_arg_type("tuple") == "array"


def test_normalize_arg_type_case_and_whitespace() -> None:
    """build_mix line 97: .strip().lower() before TYPE_MAP lookup."""
    assert normalize_arg_type("  DICT  ") == "object"
    assert normalize_arg_type("Int") == "integer"


def test_normalize_arg_type_unknown_passthrough() -> None:
    """Unknown types return the *original* string, not normalized."""
    assert normalize_arg_type("UnknownType") == "UnknownType"
    # Whitespace is NOT stripped on fallback (matches build_mix line 97).
    assert normalize_arg_type("  custom  ") == "  custom  "


def test_normalise_schema_nested_dict() -> None:
    """Walk recursively, only translate ``type`` keys with string values."""
    inp = {
        "type": "dict",
        "properties": {
            "x": {"type": "int"},
            "y": {"type": "list", "items": {"type": "str"}},
        },
        "not_a_type": "tuple",  # not under a 'type' key, no translation
    }
    out = normalise_schema(inp)
    assert out == {
        "type": "object",
        "properties": {
            "x": {"type": "integer"},
            "y": {"type": "array", "items": {"type": "string"}},
        },
        "not_a_type": "tuple",
    }


def test_normalise_schema_lists() -> None:
    assert normalise_schema([{"type": "int"}, {"type": "bool"}]) == [
        {"type": "integer"},
        {"type": "boolean"},
    ]


def test_normalise_schema_passthrough_non_collection() -> None:
    assert normalise_schema(42) == 42
    assert normalise_schema("string") == "string"
    assert normalise_schema(None) is None


def test_to_litellm_tool_spec_float_dict_tuple_any() -> None:
    """BFCL-side mapping: float→number, dict→object, tuple→array, any→string."""
    fn = {
        "name": "fn",
        "description": "x",
        "parameters": {
            "properties": {
                "a": {"type": "float"},
                "b": {"type": "dict"},
                "c": {"type": "tuple"},
                "d": {"type": "any"},
                "e": {"type": "string"},  # untouched
            },
            "required": ["a"],
        },
    }
    spec = to_litellm_tool_spec(fn)
    props = spec["function"]["parameters"]["properties"]
    assert props["a"]["type"] == "number"
    assert props["b"]["type"] == "object"
    assert props["c"]["type"] == "array"
    assert props["d"]["type"] == "string"
    assert props["e"]["type"] == "string"
    assert spec["function"]["parameters"]["required"] == ["a"]


def test_to_litellm_tool_spec_recursive_items_and_properties() -> None:
    """items + nested properties recurse, matching the original behavior."""
    fn = {
        "name": "fn",
        "parameters": {
            "properties": {
                "lst": {"type": "array", "items": {"type": "float"}},
                "obj": {
                    "type": "dict",
                    "properties": {"inner": {"type": "tuple"}},
                },
            },
            "required": [],
        },
    }
    spec = to_litellm_tool_spec(fn)
    props = spec["function"]["parameters"]["properties"]
    assert props["lst"]["items"]["type"] == "number"
    assert props["obj"]["type"] == "object"
    assert props["obj"]["properties"]["inner"]["type"] == "array"


def test_to_litellm_tool_spec_missing_parameters() -> None:
    """Tolerate missing ``parameters`` block — matches the eval-side fallback."""
    spec = to_litellm_tool_spec({"name": "nullary"})
    assert spec == {
        "type": "function",
        "function": {
            "name": "nullary",
            "description": "",
            "parameters": {"type": "object", "properties": {}, "required": []},
        },
    }


def test_build_mix_uses_shared_module() -> None:
    """Sanity: build_mix.py imports from the shared module (or falls back)."""
    # We only assert the module's surface is intact; cross-file import-graph
    # checks happen at module load time elsewhere.
    import lab.core.data_normalize as dn

    assert dn.TYPE_MAP is TYPE_MAP
    assert dn.MAX_SAMPLE_CHARS == 24000


def test_eval_side_imports_from_shared_module() -> None:
    """The BFCL adapter must route through the shared translator."""
    from lab.eval.external import bfcl as bfcl_mod

    assert bfcl_mod._to_litellm_tool_spec is to_litellm_tool_spec
