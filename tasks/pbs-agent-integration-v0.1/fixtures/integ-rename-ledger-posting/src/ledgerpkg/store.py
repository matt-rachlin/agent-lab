from ledgerpkg.models import CHARGE_KIND
from ledgerpkg.serializer import decode_charge

# Wire tag -> decoder. The dispatch key MUST equal the tag that
# encode() writes, so reference the shared constant.
DECODERS = {CHARGE_KIND: decode_charge}


def decode(rec: dict):
    kind = rec["kind"]
    if kind not in DECODERS:
        raise ValueError(f"no decoder registered for kind {kind!r}")
    return DECODERS[kind](rec)
