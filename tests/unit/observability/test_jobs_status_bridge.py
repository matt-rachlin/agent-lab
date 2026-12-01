"""Unit tests for the labjobs GenAI mirror bridge (jobs_status_bridge.py).

Mocks the Job handle (its Redis hset) and the labjobs current_job() lookup at
the module boundary. Asserts gen_ai.* filtering, the fail-soft no-ops (no job /
disabled job / empty payload), and the correct Redis key + payload on success.
"""

from __future__ import annotations

import types
from typing import Any

import pytest

from lab.observability import jobs_status_bridge as bridge
from lab.observability.otel_genai import ATTR_REQUEST_MODEL, ATTR_SYSTEM


def test_filter_to_genai_strips_lab_keys() -> None:
    got = bridge._filter_to_genai(
        {ATTR_REQUEST_MODEL: "m", "lab.run_id": "r1", ATTR_SYSTEM: "ollama"}
    )
    assert got == {ATTR_REQUEST_MODEL: "m", ATTR_SYSTEM: "ollama"}


class _FakeRedis:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def hset(self, key: str, payload: dict[str, Any]) -> None:
        self.calls.append((key, payload))


class _FakeJob:
    def __init__(self, *, enabled: bool = True, jid: str = "J1") -> None:
        self.enabled = enabled
        self.id = jid
        self._live = _FakeRedis()


def test_mirror_none_job_returns_false() -> None:
    assert bridge.mirror_genai_to_job(None, {ATTR_REQUEST_MODEL: "m"}) is False


def test_mirror_disabled_job_returns_false() -> None:
    job = _FakeJob(enabled=False)
    assert bridge.mirror_genai_to_job(job, {ATTR_REQUEST_MODEL: "m"}) is False
    assert job._live.calls == []


def test_mirror_empty_genai_payload_returns_false() -> None:
    job = _FakeJob()
    # Only non-genai keys -> nothing to mirror.
    assert bridge.mirror_genai_to_job(job, {"lab.run_id": "r1"}) is False


def test_mirror_writes_correct_key_and_payload() -> None:
    job = _FakeJob(jid="J42")
    ok = bridge.mirror_genai_to_job(
        job, {ATTR_REQUEST_MODEL: "qwen3-14b-q4", "lab.run_id": "ignored"}
    )
    assert ok is True
    assert job._live.calls == [("labjobs:job:J42", {ATTR_REQUEST_MODEL: "qwen3-14b-q4"})]


def test_mirror_hset_exception_is_swallowed() -> None:
    job = _FakeJob()

    def boom(*a: Any, **k: Any) -> None:
        raise RuntimeError("redis down")

    job._live.hset = boom  # type: ignore[method-assign]
    assert bridge.mirror_genai_to_job(job, {ATTR_REQUEST_MODEL: "m"}) is False


def test_mirror_to_current_job_resolves_active_job(monkeypatch: pytest.MonkeyPatch) -> None:
    job = _FakeJob(jid="cur")
    fake_js = types.ModuleType("lab.platform.labjobs")
    fake_js.current_job = lambda: job  # type: ignore[attr-defined]
    monkeypatch.setattr(bridge, "_try_import_jobs_status", lambda: fake_js)
    ok = bridge.mirror_genai_to_current_job(request_model="qwen3-14b-q4")
    assert ok is True
    assert job._live.calls[0][0] == "labjobs:job:cur"


def test_mirror_to_current_job_no_active_job(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_js = types.ModuleType("lab.platform.labjobs")
    fake_js.current_job = lambda: None  # type: ignore[attr-defined]
    monkeypatch.setattr(bridge, "_try_import_jobs_status", lambda: fake_js)
    assert bridge.mirror_genai_to_current_job(request_model="m") is False


def test_mirror_to_current_job_empty_payload_short_circuits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    called = {"n": 0}

    def _tracked() -> Any:
        called["n"] += 1
        return None

    monkeypatch.setattr(bridge, "_try_import_jobs_status", _tracked)
    # No kwargs -> genai_attrs empty -> returns before touching the package.
    assert bridge.mirror_genai_to_current_job() is False
    assert called["n"] == 0
