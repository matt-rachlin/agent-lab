"""podman adapter — the container fleet via ``podman ps --format json``.

Feeds the indexer's orphan detection (podman running set vs pueue running set,
joined on the deterministic ``lab-pueue-<id>`` naming — spec §4.5.4).
"""

from __future__ import annotations

import json
import subprocess
from typing import Any

from lab.heddle.server.adapters.base import PollingAdapter
from lab.heddle.server.envelope import Fidelity, HeddleEvent, Source


class PodmanAdapter(PollingAdapter):
    name = "podman"
    interval_s = 5.0

    def __init__(self) -> None:
        super().__init__()
        self._seen: dict[str, dict[str, Any]] = {}

    def poll(self) -> list[HeddleEvent]:
        proc = subprocess.run(
            ["podman", "ps", "-a", "--format", "json"],
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        rows = json.loads(proc.stdout or "[]")
        current: dict[str, dict[str, Any]] = {}
        for c in rows:
            names = c.get("Names") or ["?"]
            name = names[0] if isinstance(names, list) else str(names)
            current[name] = {
                "image": c.get("Image", ""),
                "state": c.get("State", ""),
                "status": c.get("Status", ""),
                "started_at": c.get("StartedAt"),
                "networks": c.get("Networks") or [],
            }
        out: list[HeddleEvent] = []
        for name, state in current.items():
            if self._seen.get(name) != state:
                out.append(
                    HeddleEvent(
                        source=Source.PODMAN,
                        entity=f"container:{name}",
                        type="podman.container.update"
                        if name in self._seen
                        else "podman.container.add",
                        fidelity=Fidelity.LIVE_EXACT,
                        payload=state,
                    )
                )
        for name in set(self._seen) - set(current):
            out.append(
                HeddleEvent(
                    source=Source.PODMAN,
                    entity=f"container:{name}",
                    type="podman.container.gone",
                    fidelity=Fidelity.LIVE_EXACT,
                    payload={},
                )
            )
        self._seen = current
        return out
