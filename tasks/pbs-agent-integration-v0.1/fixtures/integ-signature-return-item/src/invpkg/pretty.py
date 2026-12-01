from invpkg.parser import parse_line


def show(line: str) -> str:
    name, qty = parse_line(line)
    return f"{name} x{qty}"
