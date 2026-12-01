from invpkg.parser import parse_line


def total_qty(lines: list[str]) -> int:
    return sum(parse_line(line).qty for line in lines)
