from eventspkg.audit import coverage
from eventspkg.handlers import HANDLERS, handle
from eventspkg.types import EventType


def test_archived_member_added():
    names = {m.name for m in EventType}
    assert "ARCHIVED" in names
    assert EventType.ARCHIVED.value == "archived"


def test_dispatch_table_exhaustive():
    # Every enum member must have a registered handler (the coupling).
    for event_type in EventType:
        assert event_type in HANDLERS, f"no handler for {event_type}"


def test_archived_dispatch():
    assert handle(EventType.ARCHIVED, "x") == "archive:x"


def test_coverage_holds():
    assert coverage() is True
