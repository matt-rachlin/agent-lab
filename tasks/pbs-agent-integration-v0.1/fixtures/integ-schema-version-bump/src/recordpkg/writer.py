from recordpkg.schema import SCHEMA_VERSION


def serialize(name: str, amount_cents: int) -> dict:
    # v1 wire format: whole dollars under "amount" (lossy below $1).
    return {"v": SCHEMA_VERSION, "name": name, "amount": amount_cents // 100}
