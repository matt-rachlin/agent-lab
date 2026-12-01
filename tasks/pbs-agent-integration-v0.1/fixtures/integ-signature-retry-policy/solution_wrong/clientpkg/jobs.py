from clientpkg.client import fetch
from clientpkg.retry import RetryPolicy


def run_job() -> dict:
    return fetch("http://a.example.com", RetryPolicy(retries=5, backoff=2.0))
