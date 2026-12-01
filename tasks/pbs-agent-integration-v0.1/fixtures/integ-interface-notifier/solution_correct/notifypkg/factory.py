from notifypkg.base import Notifier
from notifypkg.email import EmailNotifier
from notifypkg.sms import SmsNotifier

ALL_KINDS = ("email", "sms")


def make(kind: str) -> Notifier:
    if kind == "email":
        return EmailNotifier()
    if kind == "sms":
        return SmsNotifier()
    raise ValueError(f"unknown notifier kind {kind!r}")


def channels() -> list[str]:
    return sorted(make(kind).channel() for kind in ALL_KINDS)
