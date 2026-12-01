"""Unit tests for ``BFCLHarnessAdapter._tool_schema_for_lab_surface`` — the
translation of the lab's own FastMCP tool surface (``TOOL_SERVERS``) into
BFCL function-spec JSON, so the lab's real tools can be scored by BFCL's
grader (vs the upstream-dataset path EXP-058 uses).

Covers:
  * a known real lab tool (``fs_read``) translating to a valid BFCL
    function spec with the right name / description / parameters,
  * lab-only / pydantic-noise metadata (``title``, ``side_effect``, …)
    being absent from the output,
  * the empty-server case (a FastMCP server with no tools → no specs),
  * the multi-tool / multi-server case (order + count preserved).
"""

from __future__ import annotations

import sys
import types
from collections.abc import Iterator
from typing import Any

import pytest

from lab.eval.external.bfcl import (
    _LAB_ONLY_SCHEMA_KEYS,
    BFCLHarnessAdapter,
)

pytest.importorskip("mcp.server.fastmcp")
from mcp.server.fastmcp import FastMCP


def _register_module(name: str, server: FastMCP) -> str:
    """Inject a throwaway module exposing ``mcp = server`` into ``sys.modules``.

    ``_tool_schema_for_lab_surface`` resolves servers via
    ``importlib.import_module``; a name already present in ``sys.modules`` is
    returned as-is, so this lets the tests drive synthetic FastMCP servers
    through the real code path without a subprocess.
    """

    module = types.ModuleType(name)
    module.mcp = server  # type: ignore[attr-defined]
    sys.modules[name] = module
    return name


@pytest.fixture
def _cleanup_modules() -> Iterator[None]:
    before = set(sys.modules)
    yield
    for name in set(sys.modules) - before:
        sys.modules.pop(name, None)


# --- real lab tool -------------------------------------------------------


def test_real_fs_read_translates_to_valid_bfcl_spec() -> None:
    specs = BFCLHarnessAdapter._tool_schema_for_lab_surface({"fs_read": "lab.agent.tools.fs_read"})
    assert len(specs) == 1
    spec = specs[0]

    assert spec["name"] == "fs_read"
    assert isinstance(spec["description"], str)
    assert "read a utf-8 file" in spec["description"].lower()

    params = spec["parameters"]
    assert params["type"] == "object"
    assert set(params.keys()) == {"type", "properties", "required"}

    props = params["properties"]
    assert props["path"]["type"] == "string"
    assert props["max_bytes"]["type"] == "integer"
    assert params["required"] == ["path"]

    # Passing the adapter's own validator is the BFCL-shape contract.
    BFCLHarnessAdapter._validate_bfcl_function_spec(spec)


def test_real_tool_strips_pydantic_title_noise() -> None:
    # The raw FastMCP schema for fs_read carries pydantic ``title`` labels
    # ("fs_readArguments", "Path", "Max Bytes"); none may survive.
    from lab.agent.tools import fs_read as fs_read_module

    raw = fs_read_module.mcp._tool_manager.list_tools()[0].parameters
    assert "title" in raw, "precondition: raw FastMCP schema carries a title"

    specs = BFCLHarnessAdapter._tool_schema_for_lab_surface({"fs_read": "lab.agent.tools.fs_read"})
    params = specs[0]["parameters"]
    assert "title" not in params
    for prop in params["properties"].values():
        assert "title" not in prop


# --- lab-only metadata stripping ----------------------------------------


@pytest.mark.usefixtures("_cleanup_modules")
def test_lab_only_metadata_is_stripped() -> None:
    server = FastMCP("lab.test_governed")

    @server.tool()
    def governed(path: str) -> dict[str, Any]:
        """A tool whose arg schema is polluted with lab governance metadata."""
        return {"ok": path}

    # Inject every lab-only key (nested + top level) into the raw schema, the
    # way an ADR-013-annotated tool surface might carry it.
    tool = server._tool_manager.list_tools()[0]
    tool.parameters["side_effect"] = "write"
    tool.parameters["authority_band"] = "elevated"
    tool.parameters["properties"]["path"]["reversibility"] = "irreversible"
    tool.parameters["properties"]["path"]["scopes"] = ["fs"]
    tool.parameters["properties"]["path"]["cost_class"] = "cheap"
    tool.parameters["properties"]["path"]["mcp_server_name"] = "lab.test_governed"

    name = _register_module("_bfcl_test_governed_mod", server)
    specs = BFCLHarnessAdapter._tool_schema_for_lab_surface({"governed": name})

    assert len(specs) == 1
    params = specs[0]["parameters"]
    for banned in _LAB_ONLY_SCHEMA_KEYS:
        assert banned not in params
        assert banned not in params["properties"]["path"]
    # The genuine JSON-Schema content survives.
    assert params["properties"]["path"]["type"] == "string"
    assert params["required"] == ["path"]


# --- empty + multi-tool cases -------------------------------------------


def test_empty_tool_servers_returns_empty_list() -> None:
    assert BFCLHarnessAdapter._tool_schema_for_lab_surface({}) == []


@pytest.mark.usefixtures("_cleanup_modules")
def test_empty_server_yields_no_specs() -> None:
    empty = FastMCP("lab.test_empty")  # a server with zero tools
    name = _register_module("_bfcl_test_empty_mod", empty)
    assert BFCLHarnessAdapter._tool_schema_for_lab_surface({"empty": name}) == []


@pytest.mark.usefixtures("_cleanup_modules")
def test_multi_tool_server_preserves_all_tools() -> None:
    server = FastMCP("lab.test_multi")

    @server.tool()
    def alpha(x: int) -> int:
        """First tool."""
        return x

    @server.tool()
    def beta(y: str, z: bool = False) -> str:
        """Second tool."""
        return y

    name = _register_module("_bfcl_test_multi_mod", server)
    specs = BFCLHarnessAdapter._tool_schema_for_lab_surface({"multi": name})

    names = [s["name"] for s in specs]
    assert names == ["alpha", "beta"]
    for spec in specs:
        BFCLHarnessAdapter._validate_bfcl_function_spec(spec)

    beta_spec = next(s for s in specs if s["name"] == "beta")
    props = beta_spec["parameters"]["properties"]
    assert props["y"]["type"] == "string"
    assert props["z"]["type"] == "boolean"
    assert beta_spec["parameters"]["required"] == ["y"]


@pytest.mark.usefixtures("_cleanup_modules")
def test_multiple_servers_concatenate_in_order() -> None:
    s1 = FastMCP("lab.test_s1")

    @s1.tool()
    def one() -> int:
        """Tool one."""
        return 1

    s2 = FastMCP("lab.test_s2")

    @s2.tool()
    def two() -> int:
        """Tool two."""
        return 2

    n1 = _register_module("_bfcl_test_s1_mod", s1)
    n2 = _register_module("_bfcl_test_s2_mod", s2)
    specs = BFCLHarnessAdapter._tool_schema_for_lab_surface({"a": n1, "b": n2})
    assert [s["name"] for s in specs] == ["one", "two"]


# --- validator + error surfaces -----------------------------------------


@pytest.mark.usefixtures("_cleanup_modules")
def test_missing_mcp_object_fails_loud() -> None:
    module = types.ModuleType("_bfcl_test_nomcp_mod")
    sys.modules["_bfcl_test_nomcp_mod"] = module
    with pytest.raises(RuntimeError, match="no `mcp` FastMCP object"):
        BFCLHarnessAdapter._tool_schema_for_lab_surface({"x": "_bfcl_test_nomcp_mod"})


def test_validator_rejects_required_not_in_properties() -> None:
    bad = {
        "name": "broken",
        "description": "",
        "parameters": {"type": "object", "properties": {}, "required": ["ghost"]},
    }
    with pytest.raises(ValueError, match="not declared in properties"):
        BFCLHarnessAdapter._validate_bfcl_function_spec(bad)


def test_validator_rejects_leaked_lab_metadata() -> None:
    bad = {
        "name": "broken",
        "description": "",
        "parameters": {
            "type": "object",
            "properties": {"p": {"type": "string", "side_effect": "write"}},
            "required": [],
        },
    }
    with pytest.raises(ValueError, match="leaked lab-only metadata"):
        BFCLHarnessAdapter._validate_bfcl_function_spec(bad)
