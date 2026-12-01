"""Unit tests for `_json_schema_to_tool_params`.

This is the seam that turns a FastMCP JSON-schema (as advertised by a lab MCP
tool server) into an Inspect `ToolParams`. Inspect requires every property to
carry a non-empty ``description``; FastMCP's pydantic-derived schemas often
omit it, so the adapter injects the property's ``title`` (or, failing that, its
name) as a fallback. Getting this wrong makes Inspect reject the tool at
registration time — so the description-injection rule is pinned per branch.

No MCP server is spawned: the function is pure over the schema dict.
"""

from __future__ import annotations

from lab.inspect_bridge.tools import _json_schema_to_tool_params


def test_missing_description_falls_back_to_title() -> None:
    """A property with a title but no description gets the title as description."""
    params = _json_schema_to_tool_params(
        {"type": "object", "properties": {"path": {"type": "string", "title": "File Path"}}}
    )
    assert params.properties["path"].description == "File Path"


def test_missing_description_and_title_falls_back_to_property_name() -> None:
    """No title either → the property name is used so Inspect validation passes."""
    params = _json_schema_to_tool_params(
        {"type": "object", "properties": {"count": {"type": "integer"}}}
    )
    assert params.properties["count"].description == "count"


def test_existing_description_is_preserved() -> None:
    """An already-described property is left untouched (title is not preferred)."""
    params = _json_schema_to_tool_params(
        {
            "type": "object",
            "properties": {"path": {"type": "string", "title": "T", "description": "the real one"}},
        }
    )
    assert params.properties["path"].description == "the real one"


def test_required_list_is_carried_through() -> None:
    """The schema's `required` list survives the conversion."""
    params = _json_schema_to_tool_params(
        {
            "type": "object",
            "properties": {"path": {"type": "string", "title": "P"}},
            "required": ["path"],
        }
    )
    assert params.required == ["path"]


def test_input_schema_dict_is_not_mutated() -> None:
    """The caller's schema dict is copied, not edited in place.

    `discover_tool_schemas` caches these schemas and reuses them for both the
    solver and the CLI; an in-place mutation here would leak the injected
    description back into the cache.
    """
    schema = {"type": "object", "properties": {"path": {"type": "string", "title": "P"}}}
    _json_schema_to_tool_params(schema)
    assert "description" not in schema["properties"]["path"]
