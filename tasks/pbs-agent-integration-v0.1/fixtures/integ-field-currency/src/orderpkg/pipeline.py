from orderpkg.format import render
from orderpkg.parse import parse


def process(d: dict) -> str:
    return render(parse(d))
