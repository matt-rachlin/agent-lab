"""approvals adapter — pending lab-body approval requests (migration 021).

The lab-body lane of the Approval Inbox (spec §5 A2). The Loom lane needs no
adapter — substrate ``ConfirmationRequested``/``Resolved`` already flow through
the runs adapter. This one polls ``approval_requests`` for pending rows and
emits add/resolve deltas onto the ``approvals`` topic.
"""

from __future__ import annotations

from typing import Any

from lab.heddle.server.adapters.base import PollingAdapter
from lab.heddle.server.envelope import Fidelity, HeddleEvent, Source

from lab.platform.approvals import list_pending


class ApprovalsAdapter(PollingAdapter):
    name = "approvals"
    interval_s = 2.0

    def __init__(self) -> None:
        super().__init__()
        self._seen: set[int] = set()

    def poll(self) -> list[HeddleEvent]:
        pending = list_pending(limit=200)
        current = {int(p["id"]) for p in pending}
        out: list[HeddleEvent] = []
        for p in pending:
            pid = int(p["id"])
            if pid not in self._seen:
                out.append(
                    HeddleEvent(
                        source=Source.PG,
                        entity=f"approval:{pid}",
                        type="approvals.pending",
                        fidelity=Fidelity.LIVE_EXACT,
                        payload=_json_safe(p),
                    )
                )
        for pid in self._seen - current:
            out.append(
                HeddleEvent(
                    source=Source.PG,
                    entity=f"approval:{pid}",
                    type="approvals.resolved",
                    fidelity=Fidelity.LIVE_EXACT,
                    payload={},
                )
            )
        self._seen = current
        return out


def _json_safe(row: dict[str, Any]) -> dict[str, Any]:
    return dict(row)
