"""Register the fail-soft chaos cert (durability domain, scheduled cadence).

Auto-discovered by ``cert_registry.discover()`` — no shared-file edit needed.
"""

from __future__ import annotations

from pathlib import Path

from lab.platform.cert_registry import Certifier, register_cert

register_cert(
    Certifier(
        name="failsoft-live-layer",
        domain="durability",
        cadence="scheduled",  # starts a real isolated valkey-server for the positive control
        summary="labjobs/approvals/agent_memory Valkey clients degrade gracefully (no raise, no "
        "hang, bounded) when Valkey is DOWN; UP positive control proves the ops are real.",
        command=["python", "scripts/certify_failsoft.py"],
        artifact=Path("analysis/failsoft-cert.json"),
        falsifiability_ref="scripts/certify_failsoft.py::probe_raw_down_raises (raw redis op on "
        "the same DOWN endpoint raises within the watchdog) + "
        "packages/lab-platform/tests/test_failsoft_cert.py::test_bounded_flags_a_raising_op",
    )
)
