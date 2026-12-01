from shapespkg.base import Shape


class Circle(Shape):
    def __init__(self, r: float) -> None:
        self.r = r

    def measure(self) -> float:
        return 3 * self.r * self.r
