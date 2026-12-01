import math


def page_count(total: int, per_page: int) -> int:
    return math.ceil(total / per_page)
