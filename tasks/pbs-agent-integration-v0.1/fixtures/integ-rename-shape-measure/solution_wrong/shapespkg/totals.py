def total_area(shapes: list) -> float:
    return sum(shape.measure() for shape in shapes)
