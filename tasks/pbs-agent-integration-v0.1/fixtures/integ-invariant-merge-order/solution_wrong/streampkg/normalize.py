from streampkg.record import Record


def to_sorted(records: list[Record]) -> list[Record]:
    # Establish the ascending-by-key invariant the merge step relies on.
    return sorted(records, key=lambda r: r.key)
