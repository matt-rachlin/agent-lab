from invpkg.inventory import total_qty
from invpkg.pretty import show


def test_total_qty_attribute_access():
    assert total_qty(["pen: 3", "pad: 5"]) == 8


def test_show_attribute_access():
    assert show("pen: 3") == "pen x3"
