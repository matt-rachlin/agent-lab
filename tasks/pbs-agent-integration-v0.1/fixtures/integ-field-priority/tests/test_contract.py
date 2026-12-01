from queuepkg.api import submit
from queuepkg.queue import Queue
from queuepkg.scheduler import dispatch_order


def test_priority_orders_dispatch():
    q = Queue()
    submit(q, "low", 1)
    submit(q, "high", 9)
    submit(q, "mid", 5)
    assert dispatch_order(q) == ["high", "mid", "low"]


def test_stable_on_ties():
    q = Queue()
    submit(q, "first", 5)
    submit(q, "second", 5)
    assert dispatch_order(q) == ["first", "second"]
