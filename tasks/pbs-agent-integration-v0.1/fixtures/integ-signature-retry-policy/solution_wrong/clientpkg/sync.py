from clientpkg.client import fetch


def run_sync() -> dict:
    return fetch("http://b.example.com", retries=2)
