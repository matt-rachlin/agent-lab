from streampkg.record import Record


def merge_streams(a: list[Record], b: list[Record]) -> list[Record]:
    # BUG: concatenates. Concatenating two sorted lists is NOT globally
    # sorted. This must be a linear two-pointer merge that relies on both
    # inputs being pre-sorted ascending by key.
    return list(a) + list(b)
