from orderpkg.order import Order


def render(order: Order) -> str:
    return f"{order.item}: {order.amount_cents} {order.currency}"
