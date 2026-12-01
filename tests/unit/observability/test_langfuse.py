"""Unit tests for the Langfuse client wrapper (langfuse.py).

langfuse is NOT installed in the test env, so the not-installed contract is
tested directly; the installed path is exercised by injecting a fake langfuse
module and a fake client, plus monkeypatching the TCP ping. Asserts: fail-soft
returns (None/False, never raises), key-gating in is_available/init, and the
v3-trace / v2-create_trace method fallback in log_trace.
"""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest

from lab.observability import langfuse as lf


@pytest.fixture(autouse=True)
def _reset() -> Any:
    lf._reset_for_tests()
    yield
    lf._reset_for_tests()


def test_try_import_raises_runtime_error_when_absent() -> None:
    # langfuse genuinely absent in this env.
    with pytest.raises(RuntimeError, match="not installed"):
        lf._try_import_langfuse()


def test_is_available_false_when_not_installed() -> None:
    assert lf.is_available() is False


def test_init_langfuse_raises_when_absent() -> None:
    with pytest.raises(RuntimeError):
        lf.init_langfuse()


def test_ping_closed_port_returns_false() -> None:
    # Port 9 (discard) is not listening on localhost in the sandbox.
    assert lf._ping("http://127.0.0.1:9", timeout=0.2) is False


def _install_fake_langfuse(monkeypatch: pytest.MonkeyPatch, client_cls: Any) -> None:
    fake = types.ModuleType("langfuse")
    fake.Langfuse = client_cls  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "langfuse", fake)


def test_is_available_false_without_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_langfuse(monkeypatch, object)
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    # Installed but no creds -> False, and never pings.
    monkeypatch.setattr(lf, "_ping", lambda *a, **k: pytest.fail("must not ping"))
    assert lf.is_available() is False


def test_is_available_true_with_keys_and_reachable(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_langfuse(monkeypatch, object)
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk")
    monkeypatch.setattr(lf, "_ping", lambda *a, **k: True)
    assert lf.is_available() is True


def test_init_langfuse_missing_keys_returns_false(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_langfuse(monkeypatch, object)
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    assert lf.init_langfuse() is False


def test_init_langfuse_unreachable_returns_false(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_langfuse(monkeypatch, object)
    monkeypatch.setattr(lf, "_ping", lambda *a, **k: False)
    assert lf.init_langfuse(public_key="pk", secret_key="sk", host="http://x:3000") is False


def test_init_langfuse_success_builds_client(monkeypatch: pytest.MonkeyPatch) -> None:
    built: dict[str, Any] = {}

    class FakeClient:
        def __init__(self, **kwargs: Any) -> None:
            built.update(kwargs)

    _install_fake_langfuse(monkeypatch, FakeClient)
    monkeypatch.setattr(lf, "_ping", lambda *a, **k: True)
    ok = lf.init_langfuse(public_key="pk", secret_key="sk", host="http://h:3000")
    assert ok is True
    assert built == {"public_key": "pk", "secret_key": "sk", "host": "http://h:3000"}


def test_log_trace_v3_trace_method(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []

    class Client:
        def trace(self, **kwargs: Any) -> None:
            calls.append(kwargs)

    lf._LANGFUSE_CLIENT = Client()
    tid = lf.log_trace(name="agent_turn", input={"q": 1}, output={"a": 2}, metadata={"run": "r"})
    assert tid is not None
    assert calls[0]["name"] == "agent_turn"
    assert calls[0]["id"] == tid
    assert calls[0]["metadata"] == {"run": "r"}


def test_log_trace_v2_create_trace_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    class Client:  # no `trace`, only v2 `create_trace`
        def create_trace(self, **kwargs: Any) -> None:
            calls.append(kwargs["name"])

    lf._LANGFUSE_CLIENT = Client()
    tid = lf.log_trace(name="litellm_call", input={}, output={})
    assert tid is not None
    assert calls == ["litellm_call"]


def test_log_trace_client_error_returns_none() -> None:
    class Client:
        def trace(self, **kwargs: Any) -> None:
            raise RuntimeError("langfuse 500")

    lf._LANGFUSE_CLIENT = Client()
    assert lf.log_trace(name="x", input={}, output={}) is None


def test_log_trace_no_client_and_no_keys_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    # Absent langfuse -> lazy init raises RuntimeError internally -> None.
    lf._LANGFUSE_CLIENT = None
    assert lf.log_trace(name="x", input={}, output={}) is None
