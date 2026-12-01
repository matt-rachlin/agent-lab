"""Read + gated-write helpers over the Wave-4 deployed-agent-ops moat.

This module surfaces the durable, already-shipped Wave-4 run modules to the
Heddle web app so the deployed-agent fleet is observable and (in one gated case)
controllable from the same server that already serves runs/approvals/steer:

- **Interaction trace** — :func:`lab.heddle.runs.interaction.interaction_aggregates`
  (per-interaction LM/tool/decision facts, tokens, cost, timing).
- **Cost** — :func:`lab.heddle.runs.cost_dash.cost_summary` (rollups by
  agent/model/window with the exact-vs-estimated split).
- **Audit feed** — :func:`lab.heddle.runs.audit_feed.audit_feed` (the "while I
  slept" chronological activity timeline, per run or per agent or fleet-wide).
- **Quality** — :mod:`lab.heddle.runs.online_eval` durable
  :class:`~lab.heddle.runs.online_eval.SignalStore` (rolling shadow-eval signal +
  threshold/tripped).
- **Kill-switch + dead-man** — :class:`lab.heddle.runs.killswitch.KillSwitch`
  (fleet emergency stop) + :class:`lab.heddle.runs.deadman.DeadMansSwitch`.

Every read is defensive: a down probe / absent store yields a degraded shape,
never a raised request (the labops/labknow posture). The single WRITE here —
:func:`trigger_killswitch` — is a real ``KillSwitch.trigger`` and is gated in
``rest.py`` behind the loopback control-role guard, an explicit ``confirm``, and
the secure-command-bus assertion (the cooperative interrupt layer publishes onto
the same bus the human's steer does — gate, not bypass).
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from lab.heddle.runs.audit_feed import FeedScope, audit_feed
from lab.heddle.runs.bus import Bus
from lab.heddle.runs.cost_dash import GroupBy, cost_summary
from lab.heddle.runs.deadman import DEFAULT_INTERVAL_S, DEFAULT_NAME, DeadMansSwitch
from lab.heddle.runs.interaction import interaction_aggregates
from lab.heddle.runs.killswitch import KillSwitch
from lab.heddle.runs.online_eval import SignalStore
from lab.heddle.runs.query import find_runs
from lab.heddle.runs.store import EventStore

_VALID_GROUP_BY: frozenset[str] = frozenset({"agent", "model", "interaction", "window"})


# --------------------------------------------------------------------------- #
# Fleet — the live deployed-agent roster (kill-switch enumeration)
# --------------------------------------------------------------------------- #
def deployed_fleet(store: EventStore, *, deployed_only: bool = False) -> dict[str, Any]:
    """The live fleet of steerable/killable agents, folded envelope-only.

    Reuses :meth:`KillSwitch.enumerate` — the same enumeration the emergency stop
    plans against — so the roster the operator SEES is exactly the roster the
    kill switch would ACT on. ``deployed_only`` narrows to ADR-079 deployed runs
    (a RunStarted carrying an ``asb_digest``); the default is the true fleet.
    """
    try:
        switch = KillSwitch(store)
        targets = switch.enumerate(deployed_only=deployed_only)
    except Exception as exc:  # a degraded scan is a shape, never a 500
        return {"targets": [], "counts": {}, "error": str(exc)[:200]}

    rows = [
        {
            "key": t.key,
            "run_id": t.run_id,
            "labjobs_job_id": t.labjobs_job_id,
            "container": t.container,
            "pid": t.pid,
            "host": t.host,
            "agent": t.agent,
            "kind": t.kind,
            "deployed": t.deployed,
            "registry": t.registry,
            "describe": t.describe(),
        }
        for t in targets
    ]
    counts: dict[str, int] = {
        "total": len(rows),
        "deployed": sum(1 for r in rows if r["deployed"]),
        "with_container": sum(1 for r in rows if r["container"]),
        "labjobs": sum(1 for r in rows if r["registry"] == "labjobs"),
    }
    return {"targets": rows, "counts": counts}


# --------------------------------------------------------------------------- #
# Interaction trace (per deployed-agent interaction)
# --------------------------------------------------------------------------- #
def interactions(store: EventStore, run_id: str) -> dict[str, Any]:
    """Per-interaction trace roll-up for one run (LM/tool/decision, cost, timing)."""
    try:
        return interaction_aggregates(store, run_id)
    except Exception as exc:
        return {
            "run_id": run_id,
            "interaction_count": 0,
            "interactions": [],
            "error": str(exc)[:200],
        }


# --------------------------------------------------------------------------- #
# Cost dashboard (rollups + exact/estimated split)
# --------------------------------------------------------------------------- #
def _parse_group_by(value: str | None) -> GroupBy | None:
    if value and value in _VALID_GROUP_BY:
        return value  # type: ignore[return-value]  # narrowed to the GroupBy Literal above
    return None


def cost(
    store: EventStore,
    *,
    group_by: str | None = "agent",
    agent: str | None = None,
    window_hours: float = 24.0,
    since_hours: float | None = None,
) -> dict[str, Any]:
    """Cost/token/latency roll-up over the durable interaction log.

    ``group_by`` ∈ {agent, model, interaction, window} (unknown → grand total).
    ``window_hours`` sizes the time buckets for a ``window`` grouping; ``since_hours``
    bounds the scan to recent activity ("what did the fleet spend overnight").
    """
    since = (
        datetime.now(UTC) - timedelta(hours=since_hours)
        if since_hours and since_hours > 0
        else None
    )
    try:
        summary = cost_summary(
            store=store,
            dsn=store.dsn,
            agent=agent,
            since=since,
            group_by=_parse_group_by(group_by),
            window=timedelta(hours=window_hours if window_hours > 0 else 24.0),
        )
    except Exception as exc:
        return {
            "group_by": group_by or "total",
            "agent": agent,
            "since": since.isoformat() if since else None,
            "until": None,
            "window": None,
            "total": {},
            "groups": [],
            "error": str(exc)[:200],
        }
    return summary.as_dict()


# --------------------------------------------------------------------------- #
# Audit feed ("while I slept" activity timeline)
# --------------------------------------------------------------------------- #
def audit(
    store: EventStore,
    *,
    target: str | None = None,
    since_hours: float | None = None,
    limit: int = 200,
    side_effecting_only: bool = False,
    errors_only: bool = False,
    fleet_scan_limit: int = 50,
) -> dict[str, Any]:
    """Chronological audit timeline of what deployed agents did.

    With ``target`` (a run id or agent name) the feed is scoped to it via
    :meth:`FeedScope.parse`. Without a target it is FLEET-WIDE: the recent runs'
    per-run feeds merged, re-sorted by wall-clock, and capped — the honest "while
    I slept" view across every agent.
    """
    since = (
        datetime.now(UTC) - timedelta(hours=since_hours)
        if since_hours and since_hours > 0
        else None
    )
    try:
        if target:
            feed = audit_feed(
                target,
                store=store,
                since=since,
                side_effecting_only=side_effecting_only,
                errors_only=errors_only,
                limit=limit,
            )
            return feed.as_dict()

        # Fleet-wide: union the recent runs' feeds, then re-sort + cap.
        entries: list[dict[str, Any]] = []
        total_cost = 0.0
        run_ids: set[str] = set()
        interaction_ids: set[str] = set()
        for summary in find_runs(limit=fleet_scan_limit, dsn=store.dsn):
            feed = audit_feed(
                FeedScope.for_run(summary.run_id),
                store=store,
                since=since,
                side_effecting_only=side_effecting_only,
                errors_only=errors_only,
            )
            d = feed.as_dict()
            entries.extend(d["entries"])
            total_cost += float(d["total_cost_usd"])
            for e in d["entries"]:
                run_ids.add(e["run_id"])
                interaction_ids.add(e["interaction_id"])
        entries.sort(key=lambda e: (e["timestamp"], e["run_id"], e["seq"]))
        entries = entries[-limit:] if limit and len(entries) > limit else entries
        return {
            "scope": "fleet (all recent runs)",
            "since": since.isoformat() if since else None,
            "until": None,
            "entry_count": len(entries),
            "interaction_count": len(interaction_ids),
            "run_count": len(run_ids),
            "total_cost_usd": total_cost,
            "entries": entries,
        }
    except Exception as exc:
        return {
            "scope": target or "fleet",
            "entry_count": 0,
            "entries": [],
            "total_cost_usd": 0.0,
            "error": str(exc)[:200],
        }


# --------------------------------------------------------------------------- #
# Quality — rolling shadow-eval signal (online_eval durable SignalStore)
# --------------------------------------------------------------------------- #
def _signal_store_path() -> Path:
    """The durable online-eval signal file (override with ``HEDDLE_ONLINE_EVAL_SIGNALS``).

    Defaults under ``~/.config/heddle/`` — the same home the sentinel config +
    signing keys already live under (``rest.py`` / ``cli.py``).
    """
    override = os.environ.get("HEDDLE_ONLINE_EVAL_SIGNALS")
    if override:
        return Path(override)
    return Path.home() / ".config" / "heddle" / "online_eval" / "signals.json"


def quality() -> dict[str, Any]:
    """The rolling per-(agent, model) quality signals + any-tripped roll-up.

    A pure read of the durable :class:`SignalStore` — an absent/empty file is the
    honest "no shadow-eval has graded a deployed interaction yet" state, not an
    error. ``tripped`` is the online_eval alert condition (warmed up AND rolling
    mean below threshold).
    """
    path = _signal_store_path()
    try:
        signals = SignalStore(path).load()
    except Exception as exc:
        return {"signals": [], "any_tripped": False, "path": str(path), "error": str(exc)[:200]}
    rows = [sig.to_dict() for sig in signals.values()]
    rows.sort(key=lambda r: (not r.get("tripped"), r.get("agent", ""), r.get("model", "")))
    return {
        "signals": rows,
        "any_tripped": any(bool(r.get("tripped")) for r in rows),
        "warm_count": sum(1 for r in rows if r.get("n_recent", 0) >= 1),
        "path": str(path),
    }


# --------------------------------------------------------------------------- #
# Dead-man's-switch status (banner) — pure observation, never fires here
# --------------------------------------------------------------------------- #
def deadman_status(name: str = DEFAULT_NAME) -> dict[str, Any]:
    """Observe the fleet dead-man lease (disarmed / ok / lapsed + seconds left).

    Constructs a switch with NO ``on_lapse`` handler and only calls
    :meth:`DeadMansSwitch.status` — reads the lease, never fires. A Valkey the
    watchdog can't reach reads as ``disarmed`` (the lease is simply absent).
    """
    try:
        switch = DeadMansSwitch(name=name)
        st = switch.status()
    except Exception as exc:
        return {
            "state": "unknown",
            "deadline": None,
            "seconds_remaining": None,
            "armed": False,
            "lapsed": False,
            "name": name,
            "interval_s": DEFAULT_INTERVAL_S,
            "error": str(exc)[:200],
        }
    return {
        "state": st.state.value,
        "deadline": st.deadline.isoformat() if st.deadline else None,
        "seconds_remaining": st.seconds_remaining,
        "armed": st.armed,
        "lapsed": st.lapsed,
        "name": name,
        "interval_s": switch.interval_s,
    }


# --------------------------------------------------------------------------- #
# Kill-switch trigger — the ONE write (gated in rest.py)
# --------------------------------------------------------------------------- #
def trigger_killswitch(
    store: EventStore,
    *,
    reason: str,
    actor: str,
    deployed_only: bool = False,
    dry_run: bool = False,
    bus: Bus | None = None,
) -> dict[str, Any]:
    """Fire (or dry-run) the fleet emergency stop; returns the auditable report.

    The cooperative interrupt layer publishes onto ``bus`` (the same command bus
    the human's steer uses — policy gates it downstream), then escalates to
    ``podman kill`` / ``os.kill`` and logs a ``RunErrored`` per target. ``dry_run``
    enumerates + plans without touching anything. Idempotent and auditable by
    construction (:class:`KillReport`).
    """
    switch = KillSwitch(store, bus=bus)
    report = switch.trigger(
        reason=reason, actor=actor, deployed_only=deployed_only, dry_run=dry_run
    )
    return report.as_dict()
