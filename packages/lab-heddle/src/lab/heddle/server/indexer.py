"""Fleet indexer — the materialized whole-lab index (design §4.3).

Folds every hub event into one entity table so ``/api/fleet`` and the ``fleet``
topic snapshot are O(1) reads — the aggregate the substrate never had (its
``list_runs`` replays full logs). Also computes the joins that exist nowhere
else: ``lab-pueue-<id>`` containers ↔ pueue tasks, and the orphan-container
detector (spec §4.5.4, the #1 documented incident class).
"""

from __future__ import annotations

import threading
import time
from typing import Any

from lab.heddle.runs.query import find_runs
from lab.heddle.server.envelope import HeddleEvent

#: Substrate event type → fleet status.
_RUN_STATUS = {
    "runs.RunStarted": "running",
    "runs.RunResumed": "running",
    "runs.RunPaused": "paused",
    "runs.RunFinished": "finished",
    "runs.RunErrored": "errored",
}
#: Entity kinds (the fleet board's type column).
_KIND_BY_PREFIX = [
    ("run:", "run"),
    ("labjob:", "labjob"),
    ("job:pueue:", "pueue-task"),
    ("container:", "container"),
    ("session:crew:", "crew-session"),
    ("exp:", "experiment"),
    ("gen-job:", "gen-job"),
    ("approval:", "approval"),
]


def _kind(entity: str) -> str:
    for prefix, kind in _KIND_BY_PREFIX:
        if entity.startswith(prefix):
            return kind
    return "other"


class FleetIndexer:
    """Fold events into ``{entity: row}``; thread-safe (hub taps come from the loop)."""

    def __init__(self) -> None:
        self._rows: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    # -- seeding --------------------------------------------------------------
    def seed_runs(self, *, limit: int = 50) -> None:
        """Pre-populate recent substrate runs (adapters only emit deltas)."""
        try:
            summaries = find_runs(limit=limit)
        except Exception:
            return
        with self._lock:
            for s in summaries:
                entity = f"run:{s.run_id}"
                self._rows.setdefault(
                    entity,
                    {
                        "entity": entity,
                        "kind": "run",
                        "label": getattr(s, "agent", "") or s.run_id,
                        "status": str(getattr(s, "status", "")),
                        "attention": [],
                        "updated_at": time.time(),
                        "detail": {},
                    },
                )

    # -- the tap ---------------------------------------------------------------
    def ingest(self, event: HeddleEvent) -> None:
        with self._lock:
            row = self._rows.setdefault(
                event.entity,
                {
                    "entity": event.entity,
                    "kind": _kind(event.entity),
                    "label": event.entity.split(":", 1)[-1],
                    "status": "",
                    "attention": [],
                    "updated_at": 0.0,
                    "detail": {},
                },
            )
            row["updated_at"] = event.ts.timestamp()
            self._fold(row, event)

    def _fold(self, row: dict[str, Any], event: HeddleEvent) -> None:
        t = event.type
        attention: list[str] = list(row["attention"])
        if t in _RUN_STATUS:
            row["status"] = _RUN_STATUS[t]
            if t in ("runs.RunFinished", "runs.RunErrored", "runs.RunResumed", "runs.RunStarted"):
                attention = [a for a in attention if a != "awaiting-confirmation"]
        elif t == "runs.ConfirmationRequested":
            if "awaiting-confirmation" not in attention:
                attention.append("awaiting-confirmation")
        elif t == "runs.ConfirmationResolved":
            attention = [a for a in attention if a != "awaiting-confirmation"]
        elif t == "runs.MessageEmitted":
            row["detail"]["last_message"] = str(event.payload.get("text", ""))[:160]
        elif t.startswith("labjobs.job"):
            if t.endswith("gone"):
                row["status"] = row["status"] or "gone"
            else:
                row["status"] = str(event.payload.get("status", "running"))
                row["label"] = str(event.payload.get("label", row["label"]))
                row["detail"].update(event.payload)
        elif t.startswith("pueue.task"):
            row["status"] = str(event.payload.get("status", ""))
            row["label"] = str(event.payload.get("label") or row["label"])
            row["detail"].update(event.payload)
        elif t.startswith("podman.container"):
            if t.endswith("gone"):
                row["status"] = "removed"
            else:
                row["status"] = str(event.payload.get("state", ""))
                row["detail"].update(event.payload)
        elif t.startswith("crew.session"):
            row["status"] = "gone" if t.endswith("gone") else str(event.payload.get("status", ""))
            row["detail"].update(event.payload)
        elif t == "pg.experiment_runs.insert":
            row["status"] = "sweeping"
            try:
                prior_cells = int(row["detail"].get("cells", 0))
            except (TypeError, ValueError):
                prior_cells = 0
            row["detail"]["cells"] = prior_cells + 1
            row["detail"]["last_cell_status"] = event.payload.get("status")
        elif t == "files.trace.append":
            row["detail"]["trace_bytes"] = event.payload.get("size")
            row["detail"]["trace_path"] = event.payload.get("path")
        elif t.startswith("diffusion.job"):
            # The diffusion adapter carries the real lifecycle status in the
            # payload; without this branch every gen-job showed a blank status.
            row["status"] = str(event.payload.get("status", "")) or row["status"]
            row["detail"].update(event.payload)
        elif t.startswith("approvals."):
            # A pending approval needs the human — flag it so it counts toward
            # attention_total (the Fleet/Ribbon badge). Resolved → clear.
            if t == "approvals.resolved":
                row["status"] = "resolved"
                attention = [a for a in attention if a != "approval"]
            else:
                row["status"] = "pending"
                if "approval" not in attention:
                    attention.append("approval")
        row["attention"] = attention

    # -- reads -------------------------------------------------------------------
    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            rows = [dict(r) for r in self._rows.values()]
        self._mark_orphans(rows)
        rows.sort(key=lambda r: float(r["updated_at"]), reverse=True)
        counts: dict[str, int] = {}
        attention_total = 0
        for r in rows:
            counts[str(r["kind"])] = counts.get(str(r["kind"]), 0) + 1
            attention_total += len(r["attention"])
        return {"entities": rows, "counts": counts, "attention_total": attention_total}

    @staticmethod
    def _mark_orphans(rows: list[dict[str, Any]]) -> None:
        """A running ``lab-pueue-<id>`` container whose pueue task ISN'T running."""
        pueue_running: set[str] = set()
        for r in rows:
            if r["kind"] == "pueue-task" and str(r["status"]).lower().startswith("running"):
                pueue_running.add(str(r["entity"]).rsplit(":", 1)[-1])
        for r in rows:
            entity = str(r["entity"])
            if (
                r["kind"] == "container"
                and str(r["status"]).lower() == "running"
                and entity.startswith("container:lab-pueue-")
            ):
                task_id = entity.rsplit("-", 1)[-1]
                if task_id not in pueue_running and "orphan-container" not in r["attention"]:
                    r["attention"] = [*r["attention"], "orphan-container"]
