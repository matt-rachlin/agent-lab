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
