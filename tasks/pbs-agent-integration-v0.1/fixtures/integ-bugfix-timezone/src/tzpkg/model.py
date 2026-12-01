from dataclasses import dataclass


@dataclass
class Event:
    name: str
    local_ts: int
    tz_offset_h: int
