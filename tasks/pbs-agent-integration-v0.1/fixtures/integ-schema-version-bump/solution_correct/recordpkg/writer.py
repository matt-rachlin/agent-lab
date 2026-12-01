from recordpkg.schema import SCHEMA_VERSION


def serialize(name: str, amount_cents: int) -> dict:
    # v2 wire format: exact cents under "amount_cents".
    return {"v": SCHEMA_VERSION, "name": name, "amount_cents": amount_cents}
