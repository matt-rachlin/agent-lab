from ledgerpkg.models import POSTING_KIND, Posting


def encode(charge: Posting) -> dict:
    return {
        "kind": POSTING_KIND,
        "account": charge.account,
        "amount_cents": charge.amount_cents,
    }


def decode_posting(rec: dict) -> Posting:
    return Posting(account=rec["account"], amount_cents=rec["amount_cents"])
