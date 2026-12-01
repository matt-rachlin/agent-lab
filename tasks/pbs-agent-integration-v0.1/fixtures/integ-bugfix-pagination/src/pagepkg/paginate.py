def page_count(total: int, per_page: int) -> int:
    # BUG: floor division drops the final partial page.
    return total // per_page
