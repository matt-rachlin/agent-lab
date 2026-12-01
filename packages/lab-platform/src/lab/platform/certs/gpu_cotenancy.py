"""Self-registering cert: GPU co-tenancy refusal (gpu_probe prevents OOM co-tenancy)."""

from __future__ import annotations

from pathlib import Path

from lab.platform.cert_registry import Certifier, register_cert

register_cert(
    Certifier(
        name="gpu-cotenancy-refusal",
        domain="runtime",
        cadence="scheduled",  # needs a real nvidia-smi read
        summary="gpu_probe.wait_for_gpu_free refuses to co-tenant onto an occupied GPU "
        "(blocks/times-out under a high used-VRAM reading; free reading returns promptly).",
        command=["python", "scripts/certify_gpu_cotenancy.py"],
        artifact=Path("analysis/gpu-cotenancy-cert.json"),
        falsifiability_ref="packages/lab-platform/tests/test_gpu_cotenancy_cert.py::"
        "test_cert_goes_red_when_threshold_check_removed "
        "(+ in-driver falsifiable_regression_detected check)",
    )
)
