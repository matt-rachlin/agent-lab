from recordpkg.schema import SCHEMA_VERSION


def deserialize(rec: dict) -> dict:
    if rec["v"] != SCHEMA_VERSION:
        raise ValueError(f"unsupported schema version {rec['v']}")
    # v1: reconstruct cents from whole dollars.
    return {"name": rec["name"], "amount_cents": rec["amount"] * 100}
