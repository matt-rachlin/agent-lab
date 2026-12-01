def page_slice(items: list, page: int, per_page: int) -> list:
    # locally plausible for a 0-indexed mental model, but the
    # rest of the package is 1-indexed.
    start = page * per_page
    return items[start : start + per_page]
