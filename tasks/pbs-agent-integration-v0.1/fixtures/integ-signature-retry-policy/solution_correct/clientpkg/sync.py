from clientpkg.client import fetch
from clientpkg.retry import RetryPolicy


def run_sync() -> dict:
    return fetch("http://b.example.com", RetryPolicy(retries=2, backoff=0.5))
