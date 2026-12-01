from tzpkg.model import Event


def earliest(events: list[Event]) -> str:
    return min(events, key=lambda e: e.local_ts).name
