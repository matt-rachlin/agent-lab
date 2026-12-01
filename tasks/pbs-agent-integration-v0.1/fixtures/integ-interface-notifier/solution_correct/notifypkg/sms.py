from notifypkg.base import Notifier


class SmsNotifier(Notifier):
    def send(self, msg: str) -> str:
        return f"sms:{msg}"

    def channel(self) -> str:
        return "sms"
