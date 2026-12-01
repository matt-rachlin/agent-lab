from tzpkg.model import Event


def earliest(events: list[Event]) -> str:
    # BUG: min by local time, ignoring the tz offset.
    return min(events, key=lambda e: e.local_ts).name
