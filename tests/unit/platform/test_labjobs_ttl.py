"""labjobs bar/box writes must carry a TTL so `labjobs:bar:*` / `labjobs:box:*`
keys expire with the job (audit correctness — Redis key growth)."""

from __future__ import annotations

from typing import Any

from lab.platform.labjobs import _protocol as P
from lab.platform.labjobs._client import Job


class _FakeSafeRedis:
    """Records TTLs applied to keys via hset(ttl=...)/expire/rpush_capped(ttl=...)."""

    def __init__(self) -> None:
        self.enabled = True
        self.ttls: dict[str, int] = {}

    def hset(self, key: str, mapping: dict[str, Any], ttl: int | None = None) -> None:
        if ttl is not None:
            self.ttls[key] = ttl

    def sadd(self, key: str, member: str) -> None:
        pass

    def expire(self, key: str, ttl: int) -> None:
        self.ttls[key] = ttl

    def rpush_capped(self, key: str, value: str, cap: int, ttl: int | None = None) -> None:
        if ttl is not None:
            self.ttls[key] = ttl

    def publish(self, channel: str, payload: dict[str, Any]) -> None:
        pass


def _job_with_fake() -> tuple[Job, _FakeSafeRedis]:
    job = Job("ttl-test", listen_terminate=False)
    fake = _FakeSafeRedis()
    job._live = fake  # type: ignore[assignment]
    return job, fake


def test_bar_hash_and_set_get_job_ttl() -> None:
    job, fake = _job_with_fake()
    job.bar("b1", total=10)
    bar_key = P.KEY_BAR_HASH.format(job_id=job.id, bar_id="b1")
    bars_set = P.KEY_BARS_SET.format(job_id=job.id)
    assert fake.ttls.get(bar_key) == P.JOB_TTL_SECONDS
    assert fake.ttls.get(bars_set) == P.JOB_TTL_SECONDS


def test_bar_update_refreshes_ttl() -> None:
    job, fake = _job_with_fake()
    bar = job.bar("b1", total=10)
    fake.ttls.clear()
    bar.update(5)
    bar_key = P.KEY_BAR_HASH.format(job_id=job.id, bar_id="b1")
    assert fake.ttls.get(bar_key) == P.JOB_TTL_SECONDS


def test_box_meta_and_log_get_job_ttl() -> None:
    job, fake = _job_with_fake()
    box = job.box("log")
    box.write("hello")
    meta_key = P.KEY_BOX_META.format(job_id=job.id, box_id="log")
    log_key = P.KEY_BOX_LOG.format(job_id=job.id, box_id="log")
    assert fake.ttls.get(meta_key) == P.JOB_TTL_SECONDS
    assert fake.ttls.get(log_key) == P.JOB_TTL_SECONDS
