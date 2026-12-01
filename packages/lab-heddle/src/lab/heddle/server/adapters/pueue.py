"""pueue adapter — the dispatch queue via ``pueue status --json``.

heddle-server runs host-side and unsandboxed (design D4), so the socket is
reachable directly — no dependency on the mirror sidecar. Handles the pueue ≥3
object-shaped status gotcha (a status may be a string OR ``{"Running": {...}}``).
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from lab.heddle.server.adapters.base import PollingAdapter
from lab.heddle.server.envelope import Fidelity, HeddleEvent, Source

#: systemd user units don't get ~/.local/bin on PATH — resolve the binary once.
_PUEUE_BIN = os.environ.get("HEDDLE_PUEUE_BIN") or (
    str(Path.home() / ".local/bin/pueue")
    if (Path.home() / ".local/bin/pueue").exists()
    else "pueue"
)


def _status_name(status: object) -> str:
    if isinstance(status, str):
        return status
    if isinstance(status, dict) and status:
        key = next(iter(status))
        inner = status[key]
        if isinstance(inner, dict) and "result" in inner:
            result = inner["result"]
            if isinstance(result, str):
                return f"{key}:{result}"
            if isinstance(result, dict) and result:
                return f"{key}:{next(iter(result))}"
        return str(key)
    return "Unknown"


class PueueAdapter(PollingAdapter):
    name = "pueue"
    interval_s = 3.0

    def __init__(self) -> None:
        super().__init__()
        self._seen: dict[str, dict[str, Any]] = {}

    def poll(self) -> list[HeddleEvent]:
        proc = subprocess.run(
            [_PUEUE_BIN, "status", "--json"], capture_output=True, text=True, timeout=10, check=True
        )
        data = json.loads(proc.stdout)
        tasks: dict[str, Any] = data.get("tasks", {})
        current: dict[str, dict[str, Any]] = {}
        for tid, t in tasks.items():
            current[str(tid)] = {
                "status": _status_name(t.get("status")),
                "label": t.get("label"),
                "group": t.get("group"),
                "command": (t.get("command") or "")[:200],
            }
        out: list[HeddleEvent] = []
        for tid, state in current.items():
            if self._seen.get(tid) != state:
                out.append(
                    HeddleEvent(
                        source=Source.PUEUE,
                        entity=f"job:pueue:{tid}",
                        type="pueue.task.update" if tid in self._seen else "pueue.task.add",
                        fidelity=Fidelity.LIVE_EXACT,
                        payload=state,
                    )
                )
        self._seen = current
        return out
