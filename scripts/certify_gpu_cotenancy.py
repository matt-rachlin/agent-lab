#!/usr/bin/env python3
# LAB_GATES: exempt=labjobs reason=GPU-coordination cert; sub-second probes, never loads a model
# EXP_PERSISTENCE_EXEMPT  # coordination cert, not an experiment sweep
"""GPU co-tenancy cert — proves ``gpu_probe`` refuses to co-tenant onto an occupied GPU.

The invariant (why the 12 GB card survives parallel sessions): before a heavy
model load, callers gate on :func:`lab.platform.gpu_probe.wait_for_gpu_free` /
:func:`gpu_busy` (composed into :func:`lab.platform.gpu_coordination.with_gpu_for`).
The load-bearing claim is that a **second big load does NOT proceed while the GPU
is occupied** — ``wait_for_gpu_free`` blocks (and finally times out ``False``)
rather than returning ``True`` ("free") when used VRAM is above the ceiling.

This cert asserts that on the REAL coordination code path, driving the real
``wait_for_gpu_free`` / ``gpu_busy`` logic (loop, threshold comparison, timeout).
It never loads a model onto the contended GPU: the "GPU is occupied" state is
produced by injecting a high used-VRAM reading through the probe's **real query
seam** (``current_gpu_use_mb`` — the ``nvidia-smi`` reader), exactly the reading
the loop consumes. The threshold-comparison + block/timeout logic under test is
100% real.

Checks (the real observables):

* ``nvidia_smi_reachable`` — a real ``current_gpu_use_mb()`` returns an int. This
  is the POSITIVE-CONTROL prerequisite: the environment can actually read VRAM,
  so a "blocked" result below is a real decision, not a blind probe. If it is
  ``None`` the cert FAILS-CLOSED (``ran=False``): no GPU visibility, no cert.
* ``free_gpu_returns_promptly`` — POSITIVE CONTROL: with a *low* injected reading
  the real ``wait_for_gpu_free`` returns ``True`` quickly. Proves the block is a
  genuine threshold decision (not a function that always waits/refuses).
* ``occupied_gpu_blocks`` — THE SAFETY PROPERTY: with a *high* injected reading
  (11 GB on a 12 GB card) ``wait_for_gpu_free`` returns ``False`` (timed out,
  never declared free). A second big load would NOT have proceeded.
* ``gpu_busy_reflects_load`` — ``gpu_busy`` is ``True`` under the high reading and
  ``False`` under the low reading.
* ``real_read_corroboration`` — fully REAL, no injection: read the live VRAM and,
  when it is non-trivial, set the ceiling below it and assert ``wait_for_gpu_free``
  blocks. Best-effort — an idle card records ``too_idle`` (informational, not a
  failure).
* ``falsifiable_regression_detected`` — the embedded negative probe: a variant
  with the threshold check REMOVED (``_broken_wait_ignoring_threshold``) returns
  ``True`` ("free") under the same high reading where the real code returns
  ``False``. This is the exact regression the cert guards; the CPU pytest at
  ``packages/lab-platform/tests/test_gpu_cotenancy_cert.py`` reproduces it
  deterministically and asserts the cert would go RED.

Fail-closed: if ``nvidia-smi`` cannot be read the cert does not skip — it records
``passed=False, ran=False``. Run outside the sandbox (needs ``nvidia-smi``).

This driver loads NO model and wires NO tool surface (ADR-039 N/A).
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from lab.platform import gpu_probe

ARTIFACT = Path("analysis/gpu-cotenancy-cert.json")

#: Ceiling used for the injected probes: a load is "safe to start" only below
#: this many MB of *used* VRAM. Matches the module default.
CEILING_MB = gpu_probe.DEFAULT_BUSY_THRESHOLD_MB
#: An "occupied" reading — well above the ceiling, ~11 GB on the 12 GB card.
OCCUPIED_MB = 11000
#: A "free" reading — the idle X11/desktop baseline, well below the ceiling.
FREE_MB = 150


@dataclass
class Cert:
    generated_at: str
    ran: bool = True
    passed: bool = False
    error: str | None = None
    checks: dict[str, bool] = field(default_factory=dict)
    detail: dict[str, Any] = field(default_factory=dict)


@contextmanager
def _inject_used_mb(value: int) -> Iterator[None]:
    """Inject a fixed used-VRAM reading through the probe's real query seam.

    Replaces ``gpu_probe.current_gpu_use_mb`` (the ``nvidia-smi`` reader) with a
    constant, then restores it. Everything downstream — ``gpu_busy``,
    ``wait_for_gpu_free`` — runs its real logic against this reading.
    """
    original = gpu_probe.current_gpu_use_mb
    gpu_probe.current_gpu_use_mb = lambda: value
    try:
        yield
    finally:
        gpu_probe.current_gpu_use_mb = original


def _broken_wait_ignoring_threshold(*, threshold_mb: int, timeout_sec: float) -> bool:
    """The REGRESSION: a ``wait_for_gpu_free`` with the threshold check removed.

    Reads the current used VRAM but ignores it, always declaring the GPU free.
    Used only to prove the cert's ``occupied_gpu_blocks`` check distinguishes the
    correct code (returns ``False`` under load) from this broken variant (returns
    ``True`` under the same load) — i.e. the cert goes RED on the regression.
    """
    _ = gpu_probe.current_gpu_use_mb()  # read, but (the bug) never compare
    return True


def run() -> Cert:
    cert = Cert(generated_at=datetime.now(UTC).isoformat())

    # Prerequisite / positive control: the real nvidia-smi read must work.
    real_used = gpu_probe.current_gpu_use_mb()
    cert.detail["real_used_mb"] = real_used
    if real_used is None:
        cert.ran = False
        cert.passed = False
        cert.error = "nvidia-smi unreadable (current_gpu_use_mb()==None) — no GPU visibility"
        cert.checks["nvidia_smi_reachable"] = False
        return cert
    cert.checks["nvidia_smi_reachable"] = True

    # POSITIVE CONTROL: a free reading returns promptly (the block is a decision).
    with _inject_used_mb(FREE_MB):
        free_result = gpu_probe.wait_for_gpu_free(
            threshold_mb=CEILING_MB, timeout_sec=5.0, poll_interval_sec=0.2, respect_lease=False
        )
        busy_when_free = gpu_probe.gpu_busy(threshold_mb=CEILING_MB, respect_lease=False)
    cert.checks["free_gpu_returns_promptly"] = free_result is True
    cert.detail["free_reading_mb"] = FREE_MB

    # SAFETY PROPERTY: an occupied reading blocks (times out False, never "free").
    with _inject_used_mb(OCCUPIED_MB):
        blocked_result = gpu_probe.wait_for_gpu_free(
            threshold_mb=CEILING_MB, timeout_sec=3.0, poll_interval_sec=0.5, respect_lease=False
        )
        busy_when_occupied = gpu_probe.gpu_busy(threshold_mb=CEILING_MB, respect_lease=False)
        # Embedded falsifiability: the regression variant would declare "free".
        broken_result = _broken_wait_ignoring_threshold(threshold_mb=CEILING_MB, timeout_sec=3.0)
    cert.checks["occupied_gpu_blocks"] = blocked_result is False
    cert.detail["occupied_reading_mb"] = OCCUPIED_MB

    cert.checks["gpu_busy_reflects_load"] = (busy_when_occupied is True) and (
        busy_when_free is False
    )

    # The cert distinguishes correct (blocks) from regressed (proceeds).
    cert.checks["falsifiable_regression_detected"] = (blocked_result is False) and (
        broken_result is True
    )
    cert.detail["real_wait_says_free_under_load"] = blocked_result
    cert.detail["broken_wait_says_free_under_load"] = broken_result

    # Fully-real corroboration: no injection — set the ceiling below the live
    # reading and assert the real probe blocks. Idle card => informational only.
    if real_used >= 40:
        ceiling = real_used // 2
        real_block = gpu_probe.wait_for_gpu_free(
            threshold_mb=ceiling, timeout_sec=2.0, poll_interval_sec=0.5, respect_lease=False
        )
        cert.checks["real_read_corroboration"] = real_block is False
        cert.detail["real_read_ceiling_mb"] = ceiling
    else:
        cert.detail["real_read_corroboration"] = "too_idle"  # < 40 MB used, cannot exceed a ceiling

    # Overall: every gating check True. real_read_corroboration only gates when it
    # actually ran (non-idle card); otherwise it is absent from checks.
    cert.passed = all(cert.checks.values())
    return cert


def write_artifact(cert: Cert) -> None:
    ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    ARTIFACT.write_text(json.dumps(asdict(cert), indent=2) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.parse_args()
    cert = run()
    write_artifact(cert)
    print(
        f"passed={cert.passed} ran={cert.ran} "
        + " ".join(f"{k}={v}" for k, v in cert.checks.items())
    )
    if cert.error:
        print(f"error: {cert.error}")
    print(f"artifact: {ARTIFACT}")
    return 0 if cert.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
