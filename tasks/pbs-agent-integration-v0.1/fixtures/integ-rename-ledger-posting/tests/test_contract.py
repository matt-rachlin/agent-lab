from ledgerpkg.models import POSTING_KIND, Posting
from ledgerpkg.report import total
from ledgerpkg.serializer import encode
from ledgerpkg.store import decode


def test_wire_tag_migrated():
    assert POSTING_KIND == "posting"
    rec = encode(Posting(account="acct-1", amount_cents=100))
    assert rec["kind"] == "posting"


def test_roundtrip_through_store():
    p = Posting(account="acct-2", amount_cents=250)
    back = decode(encode(p))  # store dispatch must know the new tag
    assert back == p


def test_report_totals_new_tag():
    recs = [
        encode(Posting("a", 100)),
        encode(Posting("b", 200)),
    ]
    assert total(recs) == 300
