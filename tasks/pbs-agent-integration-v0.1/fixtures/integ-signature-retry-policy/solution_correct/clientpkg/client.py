from clientpkg.retry import RetryPolicy


def fetch(url: str, policy: RetryPolicy) -> dict:
    """Simulate a fetch; returns the resolved retry settings."""
    return {"url": url, "attempts": policy.retries, "backoff": policy.backoff}
