def fetch(url: str, retries: int = 3) -> dict:
    """Simulate a fetch; returns the resolved retry settings."""
    return {"url": url, "attempts": retries, "backoff": 1.0}
