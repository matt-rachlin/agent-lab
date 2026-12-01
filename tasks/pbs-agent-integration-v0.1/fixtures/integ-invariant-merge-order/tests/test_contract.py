from streampkg.pipeline import combine
from streampkg.record import Record


def test_globally_sorted():
    a = [Record(5, "a5"), Record(1, "a1"), Record(3, "a3")]
    b = [Record(4, "b4"), Record(2, "b2")]
    out = combine(a, b)
    keys = [r.key for r in out]
    assert keys == [1, 2, 3, 4, 5]


def test_all_records_present_and_ordered():
    a = [Record(5, "a5"), Record(1, "a1")]
    b = [Record(3, "b3")]
    out = combine(a, b)
    assert [r.key for r in out] == [1, 3, 5]
    assert {r.name for r in out} == {"a5", "a1", "b3"}
