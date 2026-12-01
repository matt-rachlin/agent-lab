from streampkg.record import Record


def to_sorted(records: list[Record]) -> list[Record]:
    # BUG: returns arrival order. The merge step does a linear two-pointer
    # merge that REQUIRES each input already sorted ascending by key.
    return list(records)
