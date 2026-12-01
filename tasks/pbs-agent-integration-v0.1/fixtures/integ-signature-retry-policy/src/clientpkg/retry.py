from dataclasses import dataclass


@dataclass
class RetryPolicy:
    retries: int
    backoff: float
