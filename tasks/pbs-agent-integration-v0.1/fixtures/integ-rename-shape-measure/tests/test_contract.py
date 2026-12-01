from shapespkg.circle import Circle
from shapespkg.square import Square
from shapespkg.totals import total_area


def test_each_subclass_measures():
    assert Circle(2).measure() == 12
    assert Square(3).measure() == 9


def test_total_area_polymorphic():
    # total_area calls the renamed method through the base type;
    # a subclass still defining area() would raise NotImplementedError.
    assert total_area([Circle(2), Square(3)]) == 21
