from queuepkg.job import Job


class Queue:
    def __init__(self) -> None:
        self._items: list[Job] = []

    def enqueue(self, job: Job) -> None:
        self._items.append(job)

    def items(self) -> list[Job]:
        return list(self._items)
