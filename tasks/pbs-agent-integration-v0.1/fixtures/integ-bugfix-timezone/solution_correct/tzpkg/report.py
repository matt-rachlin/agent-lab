from tzpkg.model import Event, utc_ts


def earliest(events: list[Event]) -> str:
    return min(events, key=utc_ts).name
