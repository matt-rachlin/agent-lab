"""Cert: every external Containerfile/Dockerfile ``FROM`` is pinned by ``@sha256:``.

Real-path CI gate. ``run()`` imports the actual ``scripts/lint_container_digest.py``
scanner and runs it over the repo's real Containerfiles; ``passed`` is the true gate
verdict, not a proxy. Falsifiability is proven in
``packages/lab-platform/tests/test_container_digest_gate_cert.py`` — a synthetic
unpinned ``FROM`` drives ``_scan`` RED.
"""

from __future__ import annotations

import importlib.util
from types import ModuleType

from lab.platform.cert_registry import REPO_ROOT, Certifier, CertResult, register_cert

_LINT_PATH = REPO_ROOT / "scripts" / "lint_container_digest.py"


def _load_lint() -> ModuleType:
    spec = importlib.util.spec_from_file_location("_lint_container_digest", _LINT_PATH)
    if spec is None or spec.loader is None:  # pragma: no cover - import wiring
        raise ImportError(f"cannot load {_LINT_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _scan(targets: list[str] | None = None) -> CertResult:
    """Run the real scanner. ``targets=None`` scans every tracked Container/Dockerfile."""
    if not _LINT_PATH.is_file():
        return CertResult(
            "container-digest-pinning",
            passed=False,
            ran=False,
            error=f"lint script absent: {_LINT_PATH}",
        )
    lint = _load_lint()
    files = lint._collect_files(targets or [])
    findings = [f for file in files for f in lint.scan_file(file)]
    floating = [
        {"path": str(lint._rel(f.path)), "line": f.line, "image": f.image} for f in findings
    ]
    return CertResult(
        name="container-digest-pinning",
        passed=not findings,
        checks={"all_from_pinned": not findings},
        detail={"files_scanned": len(files), "floating": floating},
    )


register_cert(
    Certifier(
        name="container-digest-pinning",
        domain="reproducibility",
        cadence="ci",
        summary="every external Containerfile/Dockerfile FROM is pinned by @sha256: "
        "(tags re-push under the same name; an unpinned base rebuilds a different image).",
        run=_scan,
        falsifiability_ref="packages/lab-platform/tests/test_container_digest_gate_cert.py::"
        "test_cert_is_falsifiable_on_unpinned_from",
    )
)
