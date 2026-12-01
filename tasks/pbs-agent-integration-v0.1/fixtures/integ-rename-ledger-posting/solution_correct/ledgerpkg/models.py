from dataclasses import dataclass

# The wire tag identifying this record kind. MUST stay in sync
# with the decoder registry key in store.py and the report filter.
POSTING_KIND = "posting"


@dataclass
class Posting:
    account: str
    amount_cents: int
