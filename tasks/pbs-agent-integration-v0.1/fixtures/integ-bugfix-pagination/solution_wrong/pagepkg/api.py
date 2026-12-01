from pagepkg.paginate import page_count
from pagepkg.slicer import page_slice


def get_page(items: list, page: int, per_page: int) -> dict:
    return {
        "items": page_slice(items, page, per_page),
        "has_next": page < page_count(len(items), per_page),
    }
