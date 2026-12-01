from dataclasses import dataclass


@dataclass
class Order:
    item: str
    amount_cents: int
    currency: str
