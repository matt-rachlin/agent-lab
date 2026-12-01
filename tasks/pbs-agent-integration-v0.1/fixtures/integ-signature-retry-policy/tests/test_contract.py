from clientpkg.jobs import run_job
from clientpkg.sync import run_sync


def test_job_call_site():
    r = run_job()
    assert r["attempts"] == 5
    assert r["backoff"] == 2.0


def test_sync_call_site():
    r = run_sync()
    assert r["attempts"] == 2
    assert r["backoff"] == 0.5
