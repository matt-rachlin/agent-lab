"""COMP-14 — structural test of the composition certification driver.

Runs the driver in ``--stub`` mode: this exercises every enforcement probe on the
REAL composition code path (evidence preservation + the four negative probes +
fail-closed dispositions) but honestly records the single real verifier-backed
trust-state mint as GATED on the Trust Spine — it must NOT fake a verified state.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_DRIVER = Path(__file__).resolve().parents[2] / "scripts" / "certify_compositions.py"


def _load_driver():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("certify_compositions", _DRIVER)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["certify_compositions"] = mod
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def driver():  # type: ignore[no-untyped-def]
    return _load_driver()


def test_stub_run_certifies_enforcement_and_gates_the_mint(driver, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    # Ensure the trust gate is closed regardless of ambient env.
    monkeypatch.delenv("LABJOBS_JOB_ID", raising=False)
    monkeypatch.delenv("LAB_AGENT_CONTAINERIZED", raising=False)
    monkeypatch.delenv("LAB_TRUST_CERT_READY", raising=False)

    cert = driver.run(stub=True)
    # Every enforcement probe (positive + negative) passes on the real code path.
    assert cert.enforcement_status == "PASS"
    # The deployable claim is honestly PARTIAL — the trust mint is gated, not faked.
    assert cert.deployable_status == "PARTIAL"
    assert cert.trust_state_mint["status"] == "gated"
    assert "trust-spine" in cert.trust_state_mint["blocker"].lower()


def test_all_enforcement_probes_present(driver) -> None:  # type: ignore[no-untyped-def]
    cert = driver.run(stub=True)
    names = {p["name"] for p in cert.probes}
    # The four required negative probes plus the seven-primitive positive suite.
    for required in [
        "stripped_verifier_refused",
        "stripped_envelope_refused",
        "authority_understatement_refused",
        "deployed_multi_route_is_single",
        "unverifiable_bodies_fail_closed",
        "agent_as_tool_receipts",
        "pipeline_evidence",
        "blackboard_evidence",
        "handoff_evidence",
        "guardrail_evidence",
        "explore_then_verify",
        "escalate_evidence",
        "real_verifier_backed_trust_state",
    ]:
        assert required in names, f"missing probe {required}"


def test_stub_never_mints_a_verified_trust_state(driver) -> None:  # type: ignore[no-untyped-def]
    cert = driver.run(stub=True)
    mint = next(p for p in cert.probes if p["name"] == "real_verifier_backed_trust_state")
    assert mint["kind"] == "gated"
    assert mint["passed"] is False


def test_artifacts_written(driver, tmp_path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.chdir(tmp_path)
    cert = driver.run(stub=True)
    driver.write_artifacts(cert)
    assert (tmp_path / "analysis/layers-to-shipped-2026-07-16/certify-compositions.json").exists()
    assert (tmp_path / "analysis/layers-to-shipped-2026-07-16/certify-compositions.md").exists()
