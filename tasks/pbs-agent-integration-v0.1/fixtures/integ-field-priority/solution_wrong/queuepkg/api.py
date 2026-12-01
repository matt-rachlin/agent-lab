from queuepkg.job import Job
from queuepkg.queue import Queue


def submit(queue: Queue, name: str, priority: int) -> None:
    queue.enqueue(Job(name=name, priority=priority))
