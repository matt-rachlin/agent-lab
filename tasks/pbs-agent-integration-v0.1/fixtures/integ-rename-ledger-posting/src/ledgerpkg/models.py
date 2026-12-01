from dataclasses import dataclass

# The wire tag identifying this record kind. MUST stay in sync
# with the decoder registry key in store.py and the report filter.
CHARGE_KIND = "charge"


@dataclass
class Charge:
    account: str
    amount_cents: int
