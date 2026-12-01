from ledgerpkg.serializer import decode_posting

# Wire tag -> decoder.
DECODERS = {"charge": decode_posting}


def decode(rec: dict):
    kind = rec["kind"]
    if kind not in DECODERS:
        raise ValueError(f"no decoder registered for kind {kind!r}")
    return DECODERS[kind](rec)
