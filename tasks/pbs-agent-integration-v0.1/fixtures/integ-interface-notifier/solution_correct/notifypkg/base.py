from abc import ABC, abstractmethod


class Notifier(ABC):
    @abstractmethod
    def send(self, msg: str) -> str: ...

    @abstractmethod
    def channel(self) -> str: ...
