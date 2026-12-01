"""Self-registering cert: serving stack surfaces a reasoning model's answer."""

from __future__ import annotations

from pathlib import Path

from lab.platform.cert_registry import Certifier, register_cert

register_cert(
    Certifier(
        name="serving-health-reasoning-answer",
        domain="exec-fabric",
        cadence="scheduled",  # real completion through the live serving stack
        summary="the serving stack is reachable and a reasoning model's answer is surfaced "
        "(adequate max_tokens + reasoning_content fallback); a tiny budget reproduces the "
        "empty-content failure the fix guards.",
        command=["python", "scripts/certify_serving_health.py"],
        artifact=Path("analysis/serving-health-cert.json"),
        falsifiability_ref="packages/lab-platform/tests/test_serving_health_cert.py::"
        "test_reasoning_content_fallback_is_load_bearing "
        "(+ in-driver tiny_budget_fails positive control)",
    )
)
