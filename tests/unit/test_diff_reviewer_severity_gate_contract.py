"""Contract test — diff_reviewer severity gate frozen policy (EXP-027 H3, feeds 2b.3).

Pins the default policy (``docs/**`` and ``*.md`` cap at "low"), the severity
ranking, the ``gate_severity`` signature, and the ``find_definition`` /
``find_references`` tool signatures. Capping + resolver logic are 2b.3 stubs.
"""

from __future__ import annotations

import inspect

from lab.bodies.diff_reviewer.severity_gate import (
    DEFAULT_SEVERITY_POLICY,
    SEVERITY_RANK,
    SeverityCap,
    gate_severity,
)


def test_default_policy_caps_docs_and_markdown_at_low() -> None:
    assert (
        SeverityCap("docs/**", "low"),
        SeverityCap("*.md", "low"),
    ) == DEFAULT_SEVERITY_POLICY
    # every default cap is "low"; source files (no matching rule) stay uncapped
    assert all(cap.max_severity == "low" for cap in DEFAULT_SEVERITY_POLICY)
    assert {cap.pattern for cap in DEFAULT_SEVERITY_POLICY} == {"docs/**", "*.md"}


def test_severity_rank_ordering_frozen() -> None:
    assert SEVERITY_RANK == {"low": 1, "medium": 2, "high": 3}
    assert SEVERITY_RANK["high"] > SEVERITY_RANK["medium"] > SEVERITY_RANK["low"]


def test_gate_severity_signature_frozen() -> None:
    sig = inspect.signature(gate_severity)
    assert list(sig.parameters) == ["path", "proposed_severity", "policy"]
    assert sig.parameters["policy"].default == DEFAULT_SEVERITY_POLICY


def test_code_nav_tool_signatures_frozen() -> None:
    from lab.agent.tools.find_definition import find_definition
    from lab.agent.tools.find_references import find_references

    assert list(inspect.signature(find_definition).parameters) == [
        "symbol",
        "lang",
        "root",
        "max_results",
    ]
    assert list(inspect.signature(find_references).parameters) == [
        "symbol",
        "lang",
        "root",
        "max_results",
    ]
