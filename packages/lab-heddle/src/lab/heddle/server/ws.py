"""WebSocket endpoint: sub/unsub frames in, snapshot + batched events + status out.

Frames (design §4.5):
  client → ``{"op": "sub"|"unsub", "topic": str}``
  server → ``{"op": "snapshot", "topic": str, "state": …}`` (on sub, when a
             provider covers the topic)
           ``{"op": "event", "topic": str, "events": [HeddleEvent…]}``
           ``{"op": "status", "sources": {name: FreshnessReport…}, "dropped": int}``
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect
from lab.heddle.server.hub import FLUSH_INTERVAL_S, STATUS_INTERVAL_S, Hub
from ulid import ULID

log = logging.getLogger("lab.heddle.server")

#: Bounds on client-supplied subscription topics — a hostile or buggy client
#: can't force a giant topic string or an unbounded number of subscriptions.
_MAX_TOPIC_LEN = 256
_MAX_TOPICS = 200


async def _snapshot_for(hub: Hub, topic: str) -> object | None:
    for prefix, provider in hub.snapshot_providers.items():
        if topic == prefix or topic.startswith(prefix + ":"):
            try:
                return await provider(topic)
            except Exception:
                log.exception("snapshot provider failed for %s", topic)
                return None
    return None


async def ws_endpoint(ws: WebSocket, hub: Hub) -> None:
    await ws.accept()
    client = hub.register_client(str(ULID()))

    async def sender() -> None:
        last_status = 0.0
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(client.wake.wait(), timeout=STATUS_INTERVAL_S)
            for topic, events in client.drain().items():
                await ws.send_text(
                    json.dumps(
                        {
                            "op": "event",
                            "topic": topic,
                            "events": [e.model_dump(mode="json") for e in events],
                        }
                    )
                )
            now = asyncio.get_running_loop().time()
            if now - last_status >= STATUS_INTERVAL_S:
                last_status = now
                await ws.send_text(
                    json.dumps(
                        {
                            "op": "status",
                            "sources": {
                                r.source: r.model_dump(mode="json") for r in hub.freshness()
                            },
                            "dropped": client.dropped,
                        }
                    )
                )
            await asyncio.sleep(FLUSH_INTERVAL_S)

    send_task = asyncio.create_task(sender())
    try:
        while True:
            try:
                raw = await ws.receive_text()
            except KeyError:
                # Binary frame (no "text" field) — ignore it and keep reading.
                continue
            try:
                frame: Any = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(frame, dict):
                # A bare JSON array / string / number is not a valid command.
                continue
            op, topic = frame.get("op"), frame.get("topic")
            if not isinstance(topic, str) or not topic or len(topic) > _MAX_TOPIC_LEN:
                continue
            if op == "sub":
                # Refuse to grow the subscription set without bound.
                if topic not in client.topics and len(client.topics) >= _MAX_TOPICS:
                    continue
                client.topics.add(topic)
                snap = await _snapshot_for(hub, topic)
                if snap is not None:
                    await ws.send_text(
                        json.dumps({"op": "snapshot", "topic": topic, "state": snap})
                    )
            elif op == "unsub":
                client.topics.discard(topic)
    except WebSocketDisconnect:
        pass
    finally:
        send_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await send_task
        hub.unregister_client(client.client_id)
