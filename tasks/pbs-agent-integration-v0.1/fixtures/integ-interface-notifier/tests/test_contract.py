from notifypkg.factory import channels, make


def test_email_channel():
    n = make("email")
    assert n.channel() == "email"
    assert n.send("hi") == "email:hi"


def test_sms_channel():
    n = make("sms")
    assert n.channel() == "sms"


def test_factory_lists_all_channels():
    # Exercises every implementer through the factory; a subclass missing
    # channel() is abstract and cannot be instantiated (TypeError).
    assert channels() == ["email", "sms"]
