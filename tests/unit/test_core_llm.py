"""Unit tests for ``lab.core.llm`` — the shared LiteLLM proxy client wrapper.

``call_litellm_chat`` is a thin, single-source-of-truth adapter over
:func:`lab.platform.litellm_client.lab_chat_completion`. Its whole job is to
keep the single-turn sweep runner and the multi-turn agent solver sending the
*same* request shape, so the load-bearing behaviour is the **argument mapping**:

* ``settings.litellm_url`` must land as ``url`` (not the client default),
* ``litellm_key`` must land as ``api_key``,
* ``timeout`` (seconds) must be renamed to ``timeout_sec``,
* the ``(response_json, latency_ms)`` tuple must pass through untouched.

We mock ``lab_chat_completion`` at the module boundary (the network call) and
assert the forwarded kwargs — the logic under test is the wiring, not the HTTP.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

import lab.core.llm as llm


@pytest.fixture
def captured(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Replace the network chokepoint with a kwargs-capturing stub."""
    box: dict[str, Any] = {}

    def _fake(**kwargs: Any) -> tuple[dict[str, Any], int]:
        box["kwargs"] = kwargs
        return {"choices": [{"message": {"content": "hi"}}]}, 4242

    monkeypatch.setattr(llm, "lab_chat_completion", _fake)
    return box


def _settings(url: str = "http://proxy.example:14000") -> SimpleNamespace:
    return SimpleNamespace(litellm_url=url)


def test_settings_url_forwarded_as_url(captured: dict[str, Any]) -> None:
    llm.call_litellm_chat(
        settings=_settings("http://proxy.example:9999"),
        litellm_key="k",
        model="m",
        messages=[{"role": "user", "content": "x"}],
    )
    assert captured["kwargs"]["url"] == "http://proxy.example:9999"


def test_key_forwarded_as_api_key(captured: dict[str, Any]) -> None:
    llm.call_litellm_chat(
        settings=_settings(),
        litellm_key="sk-secret",
        model="m",
        messages=[],
    )
    assert captured["kwargs"]["api_key"] == "sk-secret"


def test_timeout_renamed_to_timeout_sec(captured: dict[str, Any]) -> None:
    """The public kwarg is ``timeout`` but the client expects ``timeout_sec``."""
    llm.call_litellm_chat(
        settings=_settings(),
        litellm_key="k",
        model="m",
        messages=[],
        timeout=37,
    )
    assert captured["kwargs"]["timeout_sec"] == 37
    assert "timeout" not in captured["kwargs"]


def test_default_timeout_is_600(captured: dict[str, Any]) -> None:
    llm.call_litellm_chat(settings=_settings(), litellm_key="k", model="m", messages=[])
    assert captured["kwargs"]["timeout_sec"] == 600


def test_generation_knobs_forwarded_verbatim(captured: dict[str, Any]) -> None:
    tools = [{"type": "function", "function": {"name": "f"}}]
    extra = {"think": False}
    llm.call_litellm_chat(
        settings=_settings(),
        litellm_key="k",
        model="qwen",
        messages=[{"role": "user", "content": "hi"}],
        temperature=0.7,
        top_p=0.9,
        max_tokens=256,
        tools=tools,
        tool_choice="auto",
        extra=extra,
    )
    kw = captured["kwargs"]
    assert kw["model"] == "qwen"
    assert kw["messages"] == [{"role": "user", "content": "hi"}]
    assert kw["temperature"] == 0.7
    assert kw["top_p"] == 0.9
    assert kw["max_tokens"] == 256
    assert kw["tools"] is tools
    assert kw["tool_choice"] == "auto"
    assert kw["extra"] is extra


def test_default_actor_and_purpose(captured: dict[str, Any]) -> None:
    """Legacy callers are tagged so the audit chokepoint can distinguish them."""
    llm.call_litellm_chat(settings=_settings(), litellm_key="k", model="m", messages=[])
    assert captured["kwargs"]["actor"] == "core-llm"
    assert captured["kwargs"]["purpose"] == "legacy"


def test_actor_and_purpose_overridable(captured: dict[str, Any]) -> None:
    llm.call_litellm_chat(
        settings=_settings(),
        litellm_key="k",
        model="m",
        messages=[],
        actor="sweep-runner",
        purpose="eval",
    )
    assert captured["kwargs"]["actor"] == "sweep-runner"
    assert captured["kwargs"]["purpose"] == "eval"


def test_return_tuple_passes_through(captured: dict[str, Any]) -> None:
    data, latency = llm.call_litellm_chat(
        settings=_settings(), litellm_key="k", model="m", messages=[]
    )
    assert data == {"choices": [{"message": {"content": "hi"}}]}
    assert latency == 4242
