from dataclasses import dataclass


@dataclass
class Event:
    name: str
    local_ts: int
    tz_offset_h: int


def utc_ts(event: Event) -> int:
    return event.local_ts - event.tz_offset_h * 3600
