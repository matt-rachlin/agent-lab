"""Register the AgentMemory restart-recovery cert (durability, scheduled cadence).

Auto-discovered by ``cert_registry.discover()`` — no shared-file edit needed.
"""

from __future__ import annotations

from pathlib import Path

from lab.platform.cert_registry import Certifier, register_cert

register_cert(
    Certifier(
        name="agent-memory-restart-recovery",
        domain="durability",
        cadence="scheduled",  # kills + restarts a real isolated valkey-server
        summary="AgentMemory TTL-backed session todos survive a REAL valkey-server restart "
        "(same port+dir, new PID) and recover with the TTL intact (CF-08 pattern).",
        command=["python", "scripts/certify_memory_recovery.py"],
        artifact=Path("analysis/memory-recovery-cert.json"),
        falsifiability_ref="scripts/certify_memory_recovery.py::run_cert "
        "(negative control: a session written with the tier DOWN does NOT recover across the "
        "restart -> recovery genuinely requires the durable session tier)",
    )
)
