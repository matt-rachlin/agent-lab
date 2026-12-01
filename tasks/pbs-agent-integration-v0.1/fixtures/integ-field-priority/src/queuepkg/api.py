from queuepkg.job import Job
from queuepkg.queue import Queue


def submit(queue: Queue, name: str) -> None:
    queue.enqueue(Job(name=name))
