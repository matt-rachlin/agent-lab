def page_slice(items: list, page: int, per_page: int) -> list:
    # BUG: pages are 1-indexed, but this uses a 0-indexed offset.
    start = page * per_page
    return items[start : start + per_page]
