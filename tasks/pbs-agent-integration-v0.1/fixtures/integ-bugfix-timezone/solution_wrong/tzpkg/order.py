from tzpkg.model import Event, utc_ts


def chronological(events: list[Event]) -> list[str]:
    ordered = sorted(events, key=utc_ts)
    return [e.name for e in ordered]
