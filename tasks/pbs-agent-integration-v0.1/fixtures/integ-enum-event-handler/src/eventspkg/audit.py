from eventspkg.handlers import HANDLERS
from eventspkg.types import EventType


def coverage() -> bool:
    # Exhaustiveness invariant: every event kind must be dispatchable.
    return all(event_type in HANDLERS for event_type in EventType)
