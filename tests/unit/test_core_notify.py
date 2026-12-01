"""Unit tests for ``lab.core.notify`` — ntfy.sh + notify-send fallback.

Behaviours pinned:

* ``_default_topic`` — obscurity-as-privacy: derived from hostname+user, never
  the literal hostname, ``lab-`` + 16 hex chars, deterministic per seed.
* ``get_ntfy_url`` — env precedence ``LAB_NTFY_URL`` > ``LAB_NTFY_TOPIC`` >
  derived topic, with ``LAB_NTFY_BASE`` overriding the base and stray trailing
  slashes trimmed.
* ``notify`` — header mapping (Priority/Title/Tags/Click), the "True on *any*
  success" contract across the two transports, and False when both fail.

Both transports (httpx network + notify-send subprocess) are mocked at the
module boundary; the tested logic is the routing/headers, not real delivery.
"""

from __future__ import annotations

import re
import socket
import subprocess
from typing import Any

import httpx
import pytest

import lab.core.notify as notify_mod

_NTFY_VARS = ("LAB_NTFY_URL", "LAB_NTFY_TOPIC", "LAB_NTFY_BASE")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for v in _NTFY_VARS:
        monkeypatch.delenv(v, raising=False)


# ---- _default_topic ------------------------------------------------------


def test_default_topic_shape_and_no_hostname_leak(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "secret-box")
    monkeypatch.setenv("USER", "alice")
    topic = notify_mod._default_topic()
    assert re.fullmatch(r"lab-[0-9a-f]{16}", topic)
    assert "secret-box" not in topic  # obscurity-as-privacy


def test_default_topic_is_deterministic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "h")
    monkeypatch.setenv("USER", "u")
    assert notify_mod._default_topic() == notify_mod._default_topic()


def test_default_topic_varies_with_user(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(socket, "gethostname", lambda: "h")
    monkeypatch.setenv("USER", "alice")
    a = notify_mod._default_topic()
    monkeypatch.setenv("USER", "bob")
    b = notify_mod._default_topic()
    assert a != b


# ---- get_ntfy_url --------------------------------------------------------


def test_explicit_url_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_NTFY_URL", "https://ntfy.example/mytopic")
    monkeypatch.setenv("LAB_NTFY_TOPIC", "ignored")
    assert notify_mod.get_ntfy_url() == "https://ntfy.example/mytopic"


def test_topic_env_uses_default_base(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_NTFY_TOPIC", "team-alerts")
    assert notify_mod.get_ntfy_url() == "https://ntfy.sh/team-alerts"


def test_base_override_and_trailing_slash_trim(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_NTFY_TOPIC", "t")
    monkeypatch.setenv("LAB_NTFY_BASE", "https://ntfy.internal/")
    assert notify_mod.get_ntfy_url() == "https://ntfy.internal/t"


def test_falls_back_to_derived_topic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(notify_mod, "_default_topic", lambda: "lab-deadbeefdeadbeef")
    assert notify_mod.get_ntfy_url() == "https://ntfy.sh/lab-deadbeefdeadbeef"


# ---- notify --------------------------------------------------------------


class _FakeResponse:
    def __init__(self, raise_exc: Exception | None = None) -> None:
        self._exc = raise_exc

    def raise_for_status(self) -> None:
        if self._exc:
            raise self._exc


def _mock_post(monkeypatch: pytest.MonkeyPatch, response: Any) -> dict[str, Any]:
    """Patch httpx.post; return a dict populated with the call it received."""
    seen: dict[str, Any] = {}

    def _post(url: str, *, content: bytes, headers: dict[str, str], timeout: int) -> Any:
        seen.update(url=url, content=content, headers=headers, timeout=timeout)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(httpx, "post", _post)
    return seen


def _mock_notify_send(monkeypatch: pytest.MonkeyPatch, result: Any) -> list[list[str]]:
    """Patch subprocess.run used for notify-send; record argv, raise if asked."""
    cmds: list[list[str]] = []

    def _run(cmd: list[str], **kwargs: Any) -> Any:
        cmds.append(cmd)
        if isinstance(result, Exception):
            raise result
        return None

    monkeypatch.setattr(subprocess, "run", _run)
    return cmds


def test_ntfy_success_returns_true_and_maps_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LAB_NTFY_URL", "https://ntfy.example/t")
    seen = _mock_post(monkeypatch, _FakeResponse())
    # notify-send absent — result must still be True from the ntfy leg.
    _mock_notify_send(monkeypatch, FileNotFoundError())
    ok = notify_mod.notify(
        "hello", title="Done", priority="high", tags=["tada", "robot"], click="https://x"
    )
    assert ok is True
    assert seen["url"] == "https://ntfy.example/t"
    assert seen["content"] == b"hello"
    assert seen["headers"]["Priority"] == "high"
    assert seen["headers"]["Title"] == "Done"
    assert seen["headers"]["Tags"] == "tada,robot"
    assert seen["headers"]["Click"] == "https://x"


def test_both_transports_fail_returns_false(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_NTFY_URL", "https://ntfy.example/t")
    _mock_post(monkeypatch, httpx.ConnectError("down"))
    _mock_notify_send(monkeypatch, FileNotFoundError())
    assert notify_mod.notify("msg") is False


def test_notify_send_success_when_ntfy_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LAB_NTFY_URL", "https://ntfy.example/t")
    _mock_post(monkeypatch, httpx.ConnectError("down"))
    cmds = _mock_notify_send(monkeypatch, None)  # notify-send present, succeeds
    assert notify_mod.notify("msg", title="T", priority="max") is True
    # high/max priority maps to notify-send urgency=critical
    (cmd,) = cmds
    assert "-u" in cmd
    assert "critical" in cmd
    assert cmd[-2:] == ["T", "msg"]


def test_http_status_error_is_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A non-2xx from ntfy (raise_for_status) must not crash notify()."""
    monkeypatch.setenv("LAB_NTFY_URL", "https://ntfy.example/t")
    resp = _FakeResponse(httpx.HTTPStatusError("500", request=None, response=None))  # type: ignore[arg-type]
    _mock_post(monkeypatch, resp)
    cmds = _mock_notify_send(monkeypatch, None)
    # ntfy leg raised HTTPError (swallowed), notify-send succeeded → True.
    assert notify_mod.notify("m") is True
    assert cmds  # notify-send still attempted
