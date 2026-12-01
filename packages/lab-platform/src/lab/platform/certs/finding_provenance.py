"""Cert: every ExpRun stamps COMPLETE reproduction provenance into its result.

The Wave-4 capstone guarantee — a finding is reproducible from its run because ExpRun
records ``{git_sha, git_dirty, env_lock_sha256, python}`` (the sha pins the tracked model/
dataset pins). This cert runs a real ExpRun and asserts the recorded provenance is complete.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from lab.platform.cert_registry import Certifier, CertResult, register_cert


def _run() -> CertResult:
    from lab.platform import provenance as prov
    from lab.platform.exp_persistence import ExpRun

    name = "finding-provenance-complete"
    try:
        with tempfile.TemporaryDirectory(prefix="cert-prov-") as tmp:
            out = Path(tmp) / "run"
            with ExpRun(
                exp_slug="CERT-PROVENANCE",
                out_dir=out,
                run_label="cert",
                params={},
                total_cells=1,
                mlflow_tracking_uri=f"file://{tmp}/mlruns",  # contain MLflow to the tmp dir
            ) as run:
                run.record_cell({"task_slug": "c0", "seed": 0})
                run.write_final({"ok": True})
            recorded = prov.read_run_provenance(out)
    except Exception as exc:  # a crash is a non-result, not a raise
        return CertResult(name, passed=False, ran=False, error=repr(exc))

    checks = {
        "provenance_recorded": recorded is not None,
        "provenance_complete": recorded is not None and not prov.missing_fields(recorded),
        "git_sha_present": bool(
            recorded and recorded.get("git_sha") and recorded["git_sha"] != "unknown"
        ),
        "env_lock_recorded": bool(recorded and recorded.get("env_lock_sha256")),
        # embedded falsifiability evidence: missing_fields correctly flags an incomplete record
        "incompleteness_is_detectable": "git_sha"
        in prov.missing_fields({"git_dirty": False, "env_lock_sha256": "x", "python": "3.12"}),
    }
    return CertResult(name, passed=all(checks.values()), checks=checks)


register_cert(
    Certifier(
        name="finding-provenance-complete",
        domain="reproducibility",
        cadence="ci",
        summary="every ExpRun stamps complete reproduction provenance (git sha + env-lock + "
        "clean-tree flag) into its result — a finding is recreatable from its run.",
        run=_run,
        falsifiability_ref="tests/unit/test_finding_provenance_cert.py::"
        "test_cert_red_when_provenance_incomplete",
    )
)
