from notifypkg.base import Notifier


class EmailNotifier(Notifier):
    def send(self, msg: str) -> str:
        return f"email:{msg}"

    def channel(self) -> str:
        return "email"
