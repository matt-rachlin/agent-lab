from pagepkg.slicer import page_slice


def get_page(items: list, page: int, per_page: int) -> dict:
    # BUG: recomputes with floor division instead of page_count.
    last_page = len(items) // per_page
    return {
        "items": page_slice(items, page, per_page),
        "has_next": page < last_page,
    }
