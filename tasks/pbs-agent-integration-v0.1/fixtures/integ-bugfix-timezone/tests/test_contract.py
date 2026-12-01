from tzpkg.model import Event
from tzpkg.order import chronological
from tzpkg.report import earliest

# A is later in local time but EARLIER in UTC (it is +5h east).
# utc(A) = 100 - 5*3600 = -17900 ; utc(B) = 50 - 0 = 50
A = Event(name="A", local_ts=100, tz_offset_h=5)
B = Event(name="B", local_ts=50, tz_offset_h=0)


def test_chronological_uses_utc():
    assert chronological([B, A]) == ["A", "B"]


def test_earliest_uses_utc():
    assert earliest([B, A]) == "A"
