from shapespkg.base import Shape


class Square(Shape):
    def __init__(self, s: float) -> None:
        self.s = s

    def measure(self) -> float:
        return self.s * self.s
