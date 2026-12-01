"""Self-registering cert: the ExpRun crash-recovery invariant.

Certifies that a sweep wrapped in :class:`lab.platform.exp_persistence.ExpRun`
survives a mid-run ``SIGKILL`` — the flushed cells are on disk, the checkpoint is
intact, and the run is RESUMABLE. The real driver + orchestration live in
``scripts/certify_exprun_recovery.py``; this module only wires it into the
registry (``ci`` cadence — pure local disk, no GPU/PG/podman).
"""

from __future__ import annotations

import importlib.util
import json
import tempfile
from pathlib import Path
from typing import Any

from lab.platform.cert_registry import REPO_ROOT, Certifier, CertResult, register_cert

_DRIVER = REPO_ROOT / "scripts" / "certify_exprun_recovery.py"
_ARTIFACT = REPO_ROOT / "analysis" / "exprun-recovery-cert.json"


def _load_driver() -> Any:
    spec = importlib.util.spec_from_file_location("_certify_exprun_recovery", _DRIVER)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load cert driver at {_DRIVER}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run() -> CertResult:
    if not _DRIVER.is_file():  # fail closed — never a silent pass
        return CertResult(
            "exprun-crash-recovery",
            passed=False,
            ran=False,
            error=f"cert driver missing: {_DRIVER}",
        )
    driver = _load_driver()
    with tempfile.TemporaryDirectory(prefix="exprun-cert-") as tmp:
        verdict = driver.certify(Path(tmp))
    _ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    _ARTIFACT.write_text(json.dumps(verdict, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return CertResult(
        "exprun-crash-recovery",
        passed=bool(verdict["passed"]),
        checks=dict(verdict["checks"]),
        detail=dict(verdict["detail"]),
    )


register_cert(
    Certifier(
        name="exprun-crash-recovery",
        domain="experiment",
        cadence="ci",
        summary="ExpRun survives a SIGKILL mid-cell: cells flushed before the kill are on "
        "disk, the checkpoint parses, and a resumed run completes the rest exactly once.",
        run=_run,
        falsifiability_ref="tests/unit/test_exprun_recovery_cert.py::"
        "test_cert_is_falsifiable_under_buffered_persistence (a buffered driver loses the "
        "flushed cells on the same kill -> the cert's survival check fails, passed=False); "
        "plus the in-driver negative_control_buffered_driver_loses_cells check.",
    )
)
