from recordpkg.reader import deserialize
from recordpkg.schema import SCHEMA_VERSION
from recordpkg.writer import serialize


def test_version_bumped():
    assert SCHEMA_VERSION == 2


def test_wire_carries_exact_cents():
    rec = serialize("coffee", 450)
    assert rec["v"] == 2
    assert rec["amount_cents"] == 450
    assert "amount" not in rec


def test_roundtrip_preserves_sub_dollar_cents():
    # 199 cents is not a whole dollar; the lossy v1 format would drop it.
    assert deserialize(serialize("book", 199)) == {"name": "book", "amount_cents": 199}
