from pagepkg.api import get_page
from pagepkg.paginate import page_count

ITEMS = list(range(7))  # [0, 1, 2, 3, 4, 5, 6]


def test_page_count_ceils():
    assert page_count(7, 3) == 3


def test_first_page():
    r = get_page(ITEMS, 1, 3)
    assert r["items"] == [0, 1, 2]
    assert r["has_next"] is True


def test_last_page():
    r = get_page(ITEMS, 3, 3)
    assert r["items"] == [6]
    assert r["has_next"] is False
