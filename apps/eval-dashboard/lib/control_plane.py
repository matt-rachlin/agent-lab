"""Control-plane helpers for the web-operator page (M3 human-oversight seed).

Read-only surfaces:
  * ``inflight_runs()``   — in-flight experiment_runs + GPU-lease holder/TTL.
  * ``recent_actions()``  — recent ``agent_action_log`` rows (the audit trail).
  * ``chain_status()``    — tamper-evidence verdict from ``verify_chain`` mapped
                            to a green / yellow / red banner colour.
  * ``pueue_summary()``   — running / queued task counts from ``pueue status``.

One guarded ACTION:
  * ``request_cancel(slug)`` — wraps ``lab.sweep.runner.cancel_sweep`` (SIGTERM +
    lease release). This function does NOT itself prompt; the CALLER (the page)
    MUST gate it behind an explicit confirm. It is the only non-read helper here.

Conventions honoured (see apps/eval-dashboard/CLAUDE.md):
  * `lab.*` is imported LAZILY, inside try/except, so the page keeps rendering
    when the sibling packages are mid-refactor or absent from the venv. The
    read helpers fall back to direct SQL / Valkey where a pure-read fallback is
    faithful; the tamper-evidence verdict and the cancel action have NO fallback
    (never reimplement security-critical logic — report "unavailable" instead).
  * Render-on-failure: every helper catches broadly and returns a sentinel.
  * No writes anywhere except the single guarded ``request_cancel``.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from typing import Any

from . import db, valkey


@dataclass
class InflightView:
    """Snapshot of in-flight runs + GPU lease for the "what's running" panel."""

    in_progress: list[dict[str, Any]] = field(default_factory=list)
    gpu_lease_holder: str | None = None
    gpu_lease_ttl: int | None = None
    sweep_pids: list[tuple[str, int]] = field(default_factory=list)
    source: str = "unavailable"  # "lab.sweep" | "fallback-sql" | "unavailable"
    error: str | None = None

    @property
    def running_slugs(self) -> list[str]:
        """Distinct experiment slugs with at least one in-flight run."""
        seen: list[str] = []
        for row in self.in_progress:
            slug = row.get("experiment_slug")
            if isinstance(slug, str) and slug and slug not in seen:
                seen.append(slug)
        return seen


@dataclass
class ChainStatusView:
    """Tamper-evidence verdict mapped to a banner colour."""

    color: str  # "green" | "yellow" | "red" | "gray"
    label: str
    ok: bool
    rows_checked: int
    detail: str
    available: bool


def inflight_runs() -> InflightView:
    """In-flight runs + GPU lease. Reuses ``get_sweep_status``; SQL fallback.

    Primary path is ``lab.sweep.runner.status.get_sweep_status`` (authoritative:
    it also reads the pidfile dir + the lab GPU lease). If ``lab.*`` can't be
    imported, we fall back to a direct read of ``experiment_runs`` + the Valkey
    lease keys so the panel still renders.
    """
    try:
        from lab.sweep.runner.status import get_sweep_status

        status = get_sweep_status()
        return InflightView(
            in_progress=list(status.in_progress),
            gpu_lease_holder=status.gpu_lease_holder,
            gpu_lease_ttl=status.gpu_lease_ttl,
            sweep_pids=list(status.sweep_pids),
            source="lab.sweep",
        )
    except Exception as exc:  # lab.* unavailable → faithful read-only fallback
        return _inflight_fallback(str(exc))


def _inflight_fallback(import_error: str) -> InflightView:
    """Direct-SQL + Valkey fallback for ``inflight_runs`` (pure reads)."""
    rows: list[dict[str, Any]] = []
    df = db.pg_query(
        """
        SELECT r.run_id, e.slug AS experiment_slug, m.litellm_id AS model,
               r.task_id, r.seed, r.started_at
        FROM experiment_runs r
        JOIN experiments e ON e.experiment_id = r.experiment_id
        LEFT JOIN models m ON m.model_id = r.model_id
        WHERE r.status IN ('running', 'in_progress')
        ORDER BY r.started_at DESC
        LIMIT 50
        """
    )
    if not df.empty and "_error" not in df.columns:
        for rec in df.to_dict(orient="records"):
            rows.append({str(k): v for k, v in rec.items()})

    lease = valkey.gpu_lease()
    ttl_raw = lease.get("ttl_s")
    ttl: int | None = None
    if ttl_raw is not None:
        try:
            ttl = int(ttl_raw)
        except (TypeError, ValueError):
            ttl = None
    return InflightView(
        in_progress=rows,
        gpu_lease_holder=lease.get("holder"),
        gpu_lease_ttl=ttl,
        sweep_pids=[],
        source="fallback-sql",
        error=import_error,
    )


def recent_actions(limit: int = 50) -> Any:
    """Recent ``agent_action_log`` rows as a DataFrame (newest first).

    Pure read against Postgres — no ``lab.*`` needed. Returns the dashboard's
    standard "``_error`` column on failure" DataFrame shape from ``db.pg_query``.
    """
    return db.pg_query(
        """
        SELECT id, actor, action, approved_by, outcome, created_at
        FROM agent_action_log
        ORDER BY id DESC
        LIMIT %(limit)s
        """,
        {"limit": int(limit)},
    )


def chain_status() -> ChainStatusView:
    """Tamper-evidence verdict for ``agent_action_log`` mapped to a colour.

    Reuses ``lab.platform.control.verify_chain`` — we NEVER reimplement the
    hash-chain walk here (single source of truth for a security-critical check).
    Colour mapping:
      * green  — chain fully intact (``ok``).
      * red    — a genuine at/after-epoch break or fork (``post_epoch_failure``).
      * yellow — only historical (pre-serialization-epoch) damage; known/expected.
      * gray   — verifier unavailable (``lab.*`` not importable / DB error).
    """
    try:
        from lab.platform.control import verify_chain

        cv = verify_chain()
    except Exception as exc:
        return ChainStatusView(
            color="gray",
            label="chain verifier unavailable",
            ok=False,
            rows_checked=0,
            detail=str(exc),
            available=False,
        )

    if cv.post_epoch_failure:
        return ChainStatusView(
            color="red",
            label="TAMPER-EVIDENT CHAIN BROKEN",
            ok=False,
            rows_checked=cv.rows_checked,
            detail=cv.detail or f"integrity failure at id={cv.break_id}",
            available=True,
        )
    if cv.ok:
        return ChainStatusView(
            color="green",
            label="chain intact",
            ok=True,
            rows_checked=cv.rows_checked,
            detail=f"{cv.rows_checked} rows verified",
            available=True,
        )
    # Not ok, but not a post-epoch failure → pre-serialization historical damage.
    return ChainStatusView(
        color="yellow",
        label="historical damage (pre-serialization epoch)",
        ok=False,
        rows_checked=cv.rows_checked,
        detail=cv.detail or f"{cv.historical_fork_count} historical fork group(s)",
        available=True,
    )


def _pueue_state_name(status: Any) -> str:
    """Extract the state name from a pueue task ``status`` (string or object).

    pueue ≥3 serializes status as an object (e.g. ``{"Running": {...}}`` or a
    nested ``{"status": ...}``); older versions used a bare string. Matching on
    a bare ``"Running"`` string silently reads 0 on ≥3, so normalise both.
    """
    if isinstance(status, str):
        return status
    if isinstance(status, dict):
        if "status" in status:
            return _pueue_state_name(status["status"])
        if len(status) == 1:
            return str(next(iter(status.keys())))
    return "Unknown"


def pueue_summary() -> dict[str, Any]:
    """Running / queued task counts from ``pueue status --json`` (best-effort)."""
    out: dict[str, Any] = {"available": False, "running": 0, "queued": 0, "other": 0}
    try:
        proc = subprocess.run(
            ["pueue", "status", "--json"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0:
            out["error"] = proc.stderr.strip() or f"exit {proc.returncode}"
            return out
        data = json.loads(proc.stdout)
    except Exception as exc:
        out["error"] = str(exc)
        return out

    tasks = data.get("tasks", {}) if isinstance(data, dict) else {}
    values = tasks.values() if isinstance(tasks, dict) else tasks
    for task in values:
        if not isinstance(task, dict):
            continue
        state = _pueue_state_name(task.get("status"))
        if state == "Running":
            out["running"] += 1
        elif state == "Queued":
            out["queued"] += 1
        else:
            out["other"] += 1
    out["available"] = True
    return out


def request_cancel(slug: str) -> dict[str, Any]:
    """GUARDED ACTION — cancel an in-flight sweep (SIGTERM + GPU-lease release).

    Wraps ``lab.sweep.runner.cancel_sweep``. This is the ONLY state-changing
    helper in this module. It performs no confirmation of its own: the CALLER
    (the Control Plane page) MUST gate it behind an explicit "I understand"
    checkbox + confirm button before invoking. Returns a result dict; never
    raises.
    """
    slug = (slug or "").strip()
    if not slug:
        return {"ok": False, "error": "empty slug"}
    try:
        from lab.sweep.runner.status import cancel_sweep
    except Exception as exc:
        return {"ok": False, "slug": slug, "error": f"lab.sweep not importable: {exc}"}
    try:
        result = cancel_sweep(slug)
    except Exception as exc:
        return {"ok": False, "slug": slug, "error": str(exc)}
    return {"ok": True, "slug": slug, **result}
