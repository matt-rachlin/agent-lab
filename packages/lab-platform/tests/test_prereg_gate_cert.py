"""CI regression guard + falsifiability proof for the pre-registration gate cert.

Runs ``scripts/certify_prereg_gate.py``'s real-path checks against the actual
ADR-004 numeric validator (:func:`lab.core.experiment.validate_plan`) and proves
non-vacuity: when the N>=8 seed floor is simulated-removed, the cert goes RED.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[3]
_CERT_PATH = _REPO_ROOT / "scripts" / "certify_prereg_gate.py"


def _load_cert() -> ModuleType:
    spec = importlib.util.spec_from_file_location("_prereg_gate_cert", _CERT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_prereg_gate_cert_passes(tmp_path: Path) -> None:
    cert = _load_cert()
    result = cert.run_checks(tmp_path)
    assert result["passed"], result["checks"]
    c = result["checks"]
    assert c["underpowered_refused"]
    assert c["missing_multiplicity_refused"]
    assert c["valid_accepted"]  # non-vacuity: the gate CAN accept
    assert c["grandfathered_not_enforced"]
    assert c["hook_rejects_underpowered"]  # exit code 1 from the real hook
    assert c["hook_accepts_valid"]  # exit code 0 from the real hook


def test_cert_is_falsifiable_when_the_seed_floor_is_removed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Simulate the regression the cert guards: the ADR-004 N>=8 seed floor is
    removed (``_check_seed_declaration`` -> None). The under-powered N=1 plan is
    then no longer refused, so the cert must fail.
    """
    cert = _load_cert()
    import lab.core.experiment as experiment

    monkeypatch.setattr(experiment, "_check_seed_declaration", lambda text: None)

    result = cert.run_checks(tmp_path)

    assert not result["passed"], "cert must go RED when the seed floor is removed"
    c = result["checks"]
    assert not c["underpowered_refused"], "un-gated: the N=1 plan is no longer refused"
    assert not c["hook_rejects_underpowered"], "the hook now accepts the under-powered plan"
    # Control: the valid plan is unaffected by removing the seed floor.
    assert c["valid_accepted"]
