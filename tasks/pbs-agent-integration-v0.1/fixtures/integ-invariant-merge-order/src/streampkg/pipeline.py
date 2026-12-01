from streampkg.merge import merge_streams
from streampkg.normalize import to_sorted
from streampkg.record import Record


def combine(raw_a: list[Record], raw_b: list[Record]) -> list[Record]:
    return merge_streams(to_sorted(raw_a), to_sorted(raw_b))
