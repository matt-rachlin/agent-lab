"""CI guard for the ExpRun crash-recovery cert.

Runs the REAL cert (a genuine ``ExpRun`` driver subprocess, SIGKILLed mid-sweep)
and asserts it certifies survival + resume. The falsifiability test proves the cert
is not vacuous: the same kill against a driver that buffers cells instead of
flushing per cell LOSES the flushed cells, so the cert goes red.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CERT_PATH = _REPO_ROOT / "scripts" / "certify_exprun_recovery.py"


def _load_cert() -> Any:
    spec = importlib.util.spec_from_file_location("_exprun_recovery_cert", _CERT_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.slow  # spawns real subprocesses (>2s: driver import + mlflow file store)
def test_exprun_recovery_cert_passes(tmp_path: Path) -> None:
    cert = _load_cert()
    verdict = cert.certify(tmp_path)
    assert verdict["passed"], verdict["checks"]

    checks = verdict["checks"]
    # The three invariant properties, asserted individually so a failure names itself.
    assert checks["killed_by_sigkill_midrun"]
    assert checks["flushed_cells_survived_kill"]  # (1) incremental persistence
    assert checks["checkpoint_parseable"]  # (2) atomic checkpoint — no torn file
    assert checks["checkpoint_reflects_flushed_cells"]
    assert checks["resume_completed_all_cells"]  # (3) resumable
    assert checks["resume_did_not_redo_flushed_cells"]
    assert checks["resume_wrote_final_result"]
    # The negative control fired (the environment could have shown the failure).
    assert checks["negative_control_buffered_driver_loses_cells"]
    assert verdict["detail"]["survivors_after_kill"] == [0, 1]
    assert verdict["detail"]["cells_after_resume"] == [0, 1, 2, 3, 4]


@pytest.mark.slow
def test_cert_is_falsifiable_under_buffered_persistence(tmp_path: Path) -> None:
    """Prove the cert goes RED on the exact regression it guards: a driver that
    buffers cells in memory instead of flushing per cell loses everything on the
    SIGKILL, so the survival check fails and ``passed`` is False."""
    cert = _load_cert()
    verdict = cert.certify(tmp_path, simulate_regression=True)

    assert not verdict["passed"], "cert must go red when persistence is broken"
    # The flushed cells were LOST — nothing survived the kill.
    assert verdict["detail"]["survivors_after_kill"] == []
    assert not verdict["checks"]["flushed_cells_survived_kill"]
    assert not verdict["checks"]["resume_completed_all_cells"]


def test_cert_registered_and_resolvable() -> None:
    """The cert self-registers and is reachable via the registry contract."""
    from lab.platform import cert_registry as cr

    cert = cr.get_cert("exprun-crash-recovery")
    assert cert.domain == "experiment"
    assert cert.cadence == "ci"
    assert cert.falsifiable  # declares a falsifiability_ref
    assert cert.run is not None
    assert cert.command is None
