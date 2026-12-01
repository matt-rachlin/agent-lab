from tzpkg.model import Event


def chronological(events: list[Event]) -> list[str]:
    # BUG: sorts by local time, ignoring the tz offset.
    ordered = sorted(events, key=lambda e: e.local_ts)
    return [e.name for e in ordered]
