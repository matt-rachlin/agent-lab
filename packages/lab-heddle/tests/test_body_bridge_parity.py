"""Body-bridge parity gate (HEDDLE-07 / HEDDLE-08).

Structural parity checks over the bridge catalog against the authoritative
``lab.bodies.registry.REGISTRY``:

* every bridged name is a real registry body (no phantom / stale descriptor);
* every bridged spec carries all seven valid ADR-063 fields
  (:meth:`CallableAgentSpec.assert_complete`), its entrypoint resolves, and its
  input/result adapters are callable;
* a tool-bearing body declares a real, on-disk container spec (never the host
  no-tools sentinel), and a tool-free body declares the sentinel.

The FULL-parity target — every one of the 41 active bodies bridged — is a named
sub-campaign (HEDDLE-08). This module measures and asserts the STRUCTURAL
invariants for the bridged front and records the coverage gap explicitly, so a
regression (a phantom body, a broken adapter, a tool-bearing host escape) fails
loudly while the honest 4/41 coverage is documented, not hidden.

Skips entirely when the lab packages are not installed (the ``lab-bridge`` extra).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from lab.heddle.runs.lab_bridge import HOST_NO_TOOLS, build_from_lab, lab_available

pytestmark = pytest.mark.skipif(
    not lab_available(), reason="lab packages not installed (uv sync --extra lab-bridge)"
)

_SEVEN_FIELDS = (
    "name",
    "system_prompt",
    "tools",
    "model_id",
    "tier",
    "verification_posture",
    "container_spec",
)


def _repo_root() -> Path:
    # tests/ -> lab-heddle -> packages -> repo root
    return Path(__file__).resolve().parents[3]


def test_every_bridged_name_is_a_real_registry_body() -> None:
    from lab.bodies.registry import REGISTRY

    specs = build_from_lab()
    assert specs, "the bridge catalog is empty"
    for name in specs:
        assert name in REGISTRY, f"bridged {name!r} is not a declared registry body (stale/phantom)"


def test_bridged_specs_carry_all_seven_fields_and_resolve() -> None:
    specs = build_from_lab()
    for name, spec in specs.items():
        spec.assert_complete()  # all seven fields valid + container/tool coherence
        for field in _SEVEN_FIELDS:
            assert hasattr(spec, field), f"{name}: missing ADR-063 field {field}"
        # the entrypoint + adapters are live and callable
        assert callable(spec.resolve()), f"{name}: entrypoint does not resolve"
        assert callable(spec.input_adapter)
        assert callable(spec.result_adapter)


def test_tool_bearing_bodies_declare_a_real_on_disk_container() -> None:
    specs = build_from_lab()
    root = _repo_root()
    for name, spec in specs.items():
        if spec.tools:
            assert spec.container_spec != HOST_NO_TOOLS, f"{name}: tool-bearing but host-run"
            assert (root / spec.container_spec).is_file(), (
                f"{name}: container_spec {spec.container_spec!r} not found on disk"
            )
        else:
            assert spec.container_spec == HOST_NO_TOOLS, f"{name}: tool-free but not host sentinel"


def test_coverage_gap_is_a_documented_subset() -> None:
    # HEDDLE-08 sub-campaign marker: the bridged set is an HONEST subset of the
    # 41-body registry. This asserts the invariant (bridged ⊆ registry) and pins
    # the current coverage so growth is visible and a regression below it fails.
    from lab.bodies.registry import REGISTRY

    bridged = set(build_from_lab())
    registry = set(REGISTRY.metadata)
    assert bridged <= registry
    # Current front: the four reviewed bodies. Raise this as HEDDLE-08 advances.
    assert bridged == {"critic", "coder", "steward", "drafter"}
    remaining = registry - bridged
    assert len(remaining) == len(registry) - len(bridged)  # no double counting
