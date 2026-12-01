from queuepkg.queue import Queue


def dispatch_order(queue: Queue) -> list[str]:
    return [job.name for job in queue.items()]
