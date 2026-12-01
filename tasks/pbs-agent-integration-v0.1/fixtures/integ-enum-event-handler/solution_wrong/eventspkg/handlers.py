from eventspkg.types import EventType


def _on_created(payload: str) -> str:
    return f"create:{payload}"


def _on_updated(payload: str) -> str:
    return f"update:{payload}"


def _on_deleted(payload: str) -> str:
    return f"delete:{payload}"


# Dispatch table. MUST carry an entry for EVERY EventType member, or a
# dispatched event of the missing kind raises KeyError.
HANDLERS = {
    EventType.CREATED: _on_created,
    EventType.UPDATED: _on_updated,
    EventType.DELETED: _on_deleted,
}


def handle(event_type: EventType, payload: str) -> str:
    return HANDLERS[event_type](payload)
