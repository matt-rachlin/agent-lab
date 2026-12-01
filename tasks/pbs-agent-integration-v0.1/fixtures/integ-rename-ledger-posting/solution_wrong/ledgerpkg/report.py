from ledgerpkg.models import POSTING_KIND


def total(records: list[dict]) -> int:
    return sum(r["amount_cents"] for r in records if r["kind"] == POSTING_KIND)
