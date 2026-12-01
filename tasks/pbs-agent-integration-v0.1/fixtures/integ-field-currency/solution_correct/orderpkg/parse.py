from orderpkg.order import Order


def parse(d: dict) -> Order:
    return Order(
        item=d["item"],
        amount_cents=d["amount_cents"],
        currency=d["currency"],
    )
