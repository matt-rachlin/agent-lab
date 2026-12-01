from queuepkg.queue import Queue


def dispatch_order(queue: Queue) -> list[str]:
    jobs = sorted(queue.items(), key=lambda job: -job.priority)
    return [job.name for job in jobs]
