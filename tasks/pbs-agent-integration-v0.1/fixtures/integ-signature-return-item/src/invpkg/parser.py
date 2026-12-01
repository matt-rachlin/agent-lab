def parse_line(line: str):
    name, qty = line.split(":")
    return (name.strip(), int(qty))
