from streampkg.record import Record


def merge_streams(a: list[Record], b: list[Record]) -> list[Record]:
    # Linear two-pointer merge; relies on a and b being sorted ascending.
    out: list[Record] = []
    i = j = 0
    while i < len(a) and j < len(b):
        if a[i].key <= b[j].key:
            out.append(a[i])
            i += 1
        else:
            out.append(b[j])
            j += 1
    out.extend(a[i:])
    out.extend(b[j:])
    return out
