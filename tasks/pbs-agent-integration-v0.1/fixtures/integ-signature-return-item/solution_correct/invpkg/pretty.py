from invpkg.parser import parse_line


def show(line: str) -> str:
    item = parse_line(line)
    return f"{item.name} x{item.qty}"
