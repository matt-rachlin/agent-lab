from ledgerpkg.models import CHARGE_KIND, Charge


def encode(charge: Charge) -> dict:
    return {
        "kind": CHARGE_KIND,
        "account": charge.account,
        "amount_cents": charge.amount_cents,
    }


def decode_charge(rec: dict) -> Charge:
    return Charge(account=rec["account"], amount_cents=rec["amount_cents"])
