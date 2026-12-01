"""Unit tests for ``lab.observability.jobs_status_bridge``.

The bridge mirrors OTel GenAI semconv attrs into the per-job Redis
hash that ``jobs_status.Job`` keeps warm. We assert the right Redis
key is written and that absent / disabled jobs are no-ops.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from lab.observability import jobs_status_bridge as bridge
from lab.observability.otel_genai import (
    ATTR_REQUEST_MODEL,
    ATTR_SYSTEM,
    ATTR_USAGE_INPUT_TOKENS,
    ATTR_USAGE_OUTPUT_TOKENS,
    ATTR_USAGE_TOTAL_TOKENS,
)


class _FakeJob:
    """Minimal stand-in for ``jobs_status.Job``."""

    def __init__(self, *, enabled: bool = True, job_id: str = "job-1") -> None:
        self.enabled = enabled
        self.id = job_id
        self._r = MagicMock()
        # mirror the real Job._r.hset signature
        self._r.hset = MagicMock()


def test_mirror_writes_genai_keys_to_redis_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    proto = MagicMock()
    proto.KEY_JOB_HASH = "jobs-status:job:{job_id}"
    monkeypatch.setattr(bridge, "_try_import_protocol", lambda: proto)

    job = _FakeJob(job_id="job-xyz")
    attrs: dict[str, Any] = {
        ATTR_SYSTEM: "anthropic",
        ATTR_REQUEST_MODEL: "claude-sonnet-4-5",
        ATTR_USAGE_INPUT_TOKENS: 120,
        ATTR_USAGE_OUTPUT_TOKENS: 30,
        ATTR_USAGE_TOTAL_TOKENS: 150,
        "lab.run_id": "r-1",  # non-semconv: should be filtered out
    }
    assert bridge.mirror_genai_to_job(job, attrs) is True

    job._r.hset.assert_called_once()
    args, _ = job._r.hset.call_args
    assert args[0] == "jobs-status:job:job-xyz"
    payload = args[1]
    assert payload[ATTR_SYSTEM] == "anthropic"
    assert payload[ATTR_REQUEST_MODEL] == "claude-sonnet-4-5"
    assert "lab.run_id" not in payload


def test_mirror_with_disabled_job_is_noop() -> None:
    job = _FakeJob(enabled=False)
    assert bridge.mirror_genai_to_job(job, {ATTR_SYSTEM: "x"}) is False
    job._r.hset.assert_not_called()


def test_mirror_with_none_job_is_noop() -> None:
    assert bridge.mirror_genai_to_job(None, {ATTR_SYSTEM: "x"}) is False


def test_mirror_with_no_genai_keys_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    proto = MagicMock()
    proto.KEY_JOB_HASH = "jobs-status:job:{job_id}"
    monkeypatch.setattr(bridge, "_try_import_protocol", lambda: proto)
    job = _FakeJob()
    assert bridge.mirror_genai_to_job(job, {"lab.run_id": "r-1"}) is False
    job._r.hset.assert_not_called()


def test_mirror_with_protocol_missing_is_noop(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bridge, "_try_import_protocol", lambda: None)
    job = _FakeJob()
    assert bridge.mirror_genai_to_job(job, {ATTR_SYSTEM: "x"}) is False


def test_mirror_swallows_redis_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    proto = MagicMock()
    proto.KEY_JOB_HASH = "jobs-status:job:{job_id}"
    monkeypatch.setattr(bridge, "_try_import_protocol", lambda: proto)
    job = _FakeJob()
    job._r.hset.side_effect = RuntimeError("redis down")
    assert bridge.mirror_genai_to_job(job, {ATTR_SYSTEM: "x"}) is False


def test_mirror_to_current_job_no_active_job_returns_false(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_module = MagicMock()
    fake_module.current_job = MagicMock(return_value=None)
    monkeypatch.setattr(bridge, "_try_import_jobs_status", lambda: fake_module)
    assert (
        bridge.mirror_genai_to_current_job(system="anthropic", request_model="claude-sonnet-4-5")
        is False
    )


def test_mirror_to_current_job_resolves_and_mirrors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proto = MagicMock()
    proto.KEY_JOB_HASH = "jobs-status:job:{job_id}"
    monkeypatch.setattr(bridge, "_try_import_protocol", lambda: proto)
    job = _FakeJob(job_id="active-1")
    fake_module = MagicMock()
    fake_module.current_job = MagicMock(return_value=job)
    monkeypatch.setattr(bridge, "_try_import_jobs_status", lambda: fake_module)

    assert (
        bridge.mirror_genai_to_current_job(system="anthropic", request_model="claude-sonnet-4-5")
        is True
    )
    args, _ = job._r.hset.call_args
    assert args[0] == "jobs-status:job:active-1"
    assert args[1][ATTR_SYSTEM] == "anthropic"


def test_mirror_to_current_job_jobs_status_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(bridge, "_try_import_jobs_status", lambda: None)
    assert bridge.mirror_genai_to_current_job(system="anthropic") is False
