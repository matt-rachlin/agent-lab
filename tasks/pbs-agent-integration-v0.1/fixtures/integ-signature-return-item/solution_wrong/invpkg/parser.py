from invpkg.model import Item


def parse_line(line: str) -> Item:
    name, qty = line.split(":")
    return Item(name=name.strip(), qty=int(qty))
