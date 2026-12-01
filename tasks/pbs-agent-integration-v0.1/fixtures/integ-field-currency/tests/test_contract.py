from orderpkg.pipeline import process


def test_currency_threaded_through():
    out = process({"item": "pen", "amount_cents": 150, "currency": "USD"})
    assert out == "pen: 150 USD"


def test_currency_varies():
    out = process({"item": "pad", "amount_cents": 900, "currency": "EUR"})
    assert out == "pad: 900 EUR"
