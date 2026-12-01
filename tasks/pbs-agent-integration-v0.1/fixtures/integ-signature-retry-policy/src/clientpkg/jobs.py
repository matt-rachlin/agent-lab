from clientpkg.client import fetch


def run_job() -> dict:
    return fetch("http://a.example.com", 5)
