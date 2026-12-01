"""Cert: every eval suite with a root provenance block pins its source's sha.

Real-path CI gate. ``run()`` imports the actual ``scripts/lint_dataset_provenance.py``
scanner and runs it over ``docs/exp/_data/*.yaml``; ``passed`` is the true gate verdict.
Falsifiability is proven in
``packages/lab-platform/tests/test_dataset_provenance_gate_cert.py`` — a synthetic
root provenance block that names a source but pins no sha drives ``_scan`` RED.
"""

from __future__ import annotations

import importlib.util
from types import ModuleType

from lab.platform.cert_registry import REPO_ROOT, Certifier, CertResult, register_cert

_LINT_PATH = REPO_ROOT / "scripts" / "lint_dataset_provenance.py"


def _load_lint() -> ModuleType:
    spec = importlib.util.spec_from_file_location("_lint_dataset_provenance", _LINT_PATH)
    if spec is None or spec.loader is None:  # pragma: no cover - import wiring
        raise ImportError(f"cannot load {_LINT_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _scan(targets: list[str] | None = None) -> CertResult:
    """Run the real scanner. ``targets=None`` scans every docs/exp/_data/*.yaml suite."""
    if not _LINT_PATH.is_file():
        return CertResult(
            "dataset-provenance-sha",
            passed=False,
            ran=False,
            error=f"lint script absent: {_LINT_PATH}",
        )
    lint = _load_lint()
    files = lint._collect_files(targets or [])
    findings = [f for f in (lint.scan_file(file) for file in files) if f is not None]
    unpinned = [{"path": str(lint._rel(f.path)), "reason": f.reason} for f in findings]
    return CertResult(
        name="dataset-provenance-sha",
        passed=not findings,
        checks={"all_sources_sha_pinned": not findings},
        detail={"files_scanned": len(files), "unpinned": unpinned},
    )


register_cert(
    Certifier(
        name="dataset-provenance-sha",
        domain="reproducibility",
        cadence="ci",
        summary="every eval suite with a root provenance block that names a source pins "
        "its source_artifact_sha256 (a derived suite must be rebuildable from pinned inputs).",
        run=_scan,
        falsifiability_ref="packages/lab-platform/tests/test_dataset_provenance_gate_cert.py::"
        "test_cert_is_falsifiable_on_unpinned_source",
    )
)
