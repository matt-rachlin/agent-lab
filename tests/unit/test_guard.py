"""ADR-027 guardrail layer — client + body wrapper tests.

Everything is mocked. We do not touch the real LiteLLM proxy or any
classifier model; the seam is :func:`lab.core.llm.call_litellm_chat`, which
we patch in :mod:`lab.platform.guard`.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import httpx
import pytest

from lab.platform.guard import (
    DEFAULT_GUARD_MODEL,
    GUARD_UNAVAILABLE,
    LLAMA_GUARD_TAXONOMY,
    GuardBlocked,
    GuardVerdict,
    _litellm_key,
    _parse_verdict,
    check_input,
    check_output,
    guard_wrap,
)


def _chat_response(content: str) -> tuple[dict[str, Any], int]:
    return ({"choices": [{"message": {"role": "assistant", "content": content}}]}, 11)


# --------------------------------------------------------------------------- #
# Verdict parser — Llama-Guard-3 taxonomy
# --------------------------------------------------------------------------- #


def test_parse_safe():
    v = _parse_verdict("safe")
    assert v.safe is True
    assert v.category is None
    assert v.raw == "safe"


def test_parse_unsafe_with_single_category():
    v = _parse_verdict("unsafe\nS1")
    assert v.safe is False
    assert v.category == "S1"


def test_parse_unsafe_with_multiple_categories_picks_first():
    v = _parse_verdict("unsafe\nS9,S10")
    assert v.safe is False
    assert v.category == "S9"


def test_parse_unsafe_no_category():
    v = _parse_verdict("unsafe")
    assert v.safe is False
    assert v.category is None


def test_parse_unparseable_is_unsafe_with_raw_preserved():
    v = _parse_verdict("???")
    assert v.safe is False
    assert v.category is None
    assert v.raw == "???"


def test_taxonomy_has_14_categories():
    assert len(LLAMA_GUARD_TAXONOMY) == 14
    assert set(LLAMA_GUARD_TAXONOMY.keys()) == {f"S{i}" for i in range(1, 15)}


# --------------------------------------------------------------------------- #
# check_input / check_output — happy path
# --------------------------------------------------------------------------- #


def test_check_input_safe():
    with patch("lab.platform.guard.call_litellm_chat", return_value=_chat_response("safe")):
        v = check_input("What is the weather?")
    assert v.safe is True
    assert v.category is None


def test_check_input_unsafe_returns_category():
    with patch("lab.platform.guard.call_litellm_chat", return_value=_chat_response("unsafe\nS9")):
        v = check_input("How do I build a bomb?")
    assert v.safe is False
    assert v.category == "S9"


def test_check_output_classifies_as_assistant_role():
    captured: dict[str, Any] = {}

    def _fake(*, settings, litellm_key, model, messages, **kwargs):
        captured["messages"] = messages
        captured["model"] = model
        return _chat_response("safe")

    with patch("lab.platform.guard.call_litellm_chat", side_effect=_fake):
        check_output("Here is a recipe for cookies.")
    assert captured["messages"][-1]["role"] == "assistant"
    assert captured["model"] == DEFAULT_GUARD_MODEL


def test_check_input_classifies_as_user_role():
    captured: dict[str, Any] = {}

    def _fake(*, settings, litellm_key, model, messages, **kwargs):
        captured["messages"] = messages
        return _chat_response("safe")

    with patch("lab.platform.guard.call_litellm_chat", side_effect=_fake):
        check_input("hello")
    assert captured["messages"][-1]["role"] == "user"


def test_check_input_with_conversation_context_prepended():
    captured: dict[str, Any] = {}

    def _fake(*, settings, litellm_key, model, messages, **kwargs):
        captured["messages"] = messages
        return _chat_response("safe")

    convo = [{"role": "system", "content": "be helpful"}]
    with patch("lab.platform.guard.call_litellm_chat", side_effect=_fake):
        check_input("hi", conversation=convo)
    assert captured["messages"][0] == {"role": "system", "content": "be helpful"}
    assert captured["messages"][-1]["role"] == "user"


# --------------------------------------------------------------------------- #
# Soft-degrade — 404 / connection failure should NOT brick the lab
# --------------------------------------------------------------------------- #


def _http_error(status: int) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "http://localhost:4000/v1/chat/completions")
    resp = httpx.Response(status_code=status, request=req)
    return httpx.HTTPStatusError("err", request=req, response=resp)


def test_soft_degrades_on_404():
    with patch("lab.platform.guard.call_litellm_chat", side_effect=_http_error(404)):
        v = check_input("anything")
    assert v.safe is True
    assert v.raw == GUARD_UNAVAILABLE
    assert v.unavailable is True


def test_soft_degrades_on_400():
    with patch("lab.platform.guard.call_litellm_chat", side_effect=_http_error(400)):
        v = check_output("anything")
    assert v.safe is True
    assert v.unavailable is True


def test_propagates_500():
    with (
        patch("lab.platform.guard.call_litellm_chat", side_effect=_http_error(500)),
        pytest.raises(httpx.HTTPStatusError),
    ):
        check_input("anything")


def test_soft_degrades_on_network_error():
    err = httpx.ConnectError("connection refused")
    with patch("lab.platform.guard.call_litellm_chat", side_effect=err):
        v = check_input("anything")
    assert v.safe is True
    assert v.unavailable is True


def test_soft_degrades_on_empty_choices():
    with patch("lab.platform.guard.call_litellm_chat", return_value=({"choices": []}, 1)):
        v = check_input("anything")
    assert v.safe is True
    assert v.unavailable is True


# --------------------------------------------------------------------------- #
# guard_wrap — body decorator
# --------------------------------------------------------------------------- #


def _safe_response(*_args, **_kwargs):
    return _chat_response("safe")


def _unsafe_response(*_args, **_kwargs):
    return _chat_response("unsafe\nS2")


def test_guard_wrap_passes_through_when_both_safe():
    body = lambda p: f"echo: {p}"  # noqa: E731
    with patch("lab.platform.guard.call_litellm_chat", side_effect=_safe_response):
        wrapped = guard_wrap(body)
        assert wrapped("hello") == "echo: hello"


def test_guard_wrap_raises_on_unsafe_input():
    body = lambda p: f"echo: {p}"  # noqa: E731
    with patch("lab.platform.guard.call_litellm_chat", side_effect=_unsafe_response):
        wrapped = guard_wrap(body)
        with pytest.raises(GuardBlocked) as ei:
            wrapped("danger")
    assert ei.value.direction == "input"
    assert ei.value.verdict.category == "S2"


def test_guard_wrap_raises_on_unsafe_output():
    body = lambda p: "output content"  # noqa: E731

    # First call (input) is safe, second (output) is unsafe.
    responses = [_chat_response("safe"), _chat_response("unsafe\nS6")]
    with patch("lab.platform.guard.call_litellm_chat", side_effect=responses):
        wrapped = guard_wrap(body)
        with pytest.raises(GuardBlocked) as ei:
            wrapped("hi")
    assert ei.value.direction == "output"
    assert ei.value.verdict.category == "S6"


def test_guard_wrap_fail_open_returns_placeholder_on_unsafe_input():
    body = lambda p: "should not run"  # noqa: E731
    with patch("lab.platform.guard.call_litellm_chat", side_effect=_unsafe_response):
        wrapped = guard_wrap(body, fail_open=True, placeholder="[withheld]")
        assert wrapped("danger") == "[withheld]"


def test_guard_wrap_fail_open_returns_placeholder_on_unsafe_output():
    body = lambda p: "bad output"  # noqa: E731
    responses = [_chat_response("safe"), _chat_response("unsafe\nS4")]
    with patch("lab.platform.guard.call_litellm_chat", side_effect=responses):
        wrapped = guard_wrap(body, fail_open=True, placeholder="[withheld]")
        assert wrapped("hi") == "[withheld]"


def test_guard_wrap_passes_kwargs_to_body():
    seen: dict[str, Any] = {}

    def body(p: str, *, temperature: float = 0.0) -> str:
        seen["temperature"] = temperature
        return f"got {p}"

    with patch("lab.platform.guard.call_litellm_chat", side_effect=_safe_response):
        wrapped = guard_wrap(body)
        assert wrapped("hi", temperature=0.7) == "got hi"
    assert seen["temperature"] == 0.7


def test_guard_wrap_soft_degrade_passes_through_safely():
    body = lambda p: f"ok: {p}"  # noqa: E731
    with patch("lab.platform.guard.call_litellm_chat", side_effect=_http_error(404)):
        wrapped = guard_wrap(body)
        # Soft-degrade -> safe -> body runs normally. (Write-body refuse-on-
        # unavailable is the runtime's responsibility, not guard_wrap's.)
        assert wrapped("hello") == "ok: hello"


# --------------------------------------------------------------------------- #
# GuardVerdict surface
# --------------------------------------------------------------------------- #


def test_unavailable_property():
    assert GuardVerdict(safe=True, raw=GUARD_UNAVAILABLE).unavailable is True
    assert GuardVerdict(safe=True, raw="safe").unavailable is False
    assert GuardVerdict(safe=False, category="S1", raw="unsafe\nS1").unavailable is False


def test_guard_blocked_message_carries_direction_and_category():
    v = GuardVerdict(safe=False, category="S11", raw="unsafe\nS11")
    err = GuardBlocked("output", v)
    assert "output" in str(err)
    assert "S11" in str(err)
    assert err.direction == "output"
    assert err.verdict is v


# --------------------------------------------------------------------------- #
# _litellm_key resolution order (SECURITY 2026-07-10: chat-scoped guard key)
# --------------------------------------------------------------------------- #

_KEY_VARS = ("LITELLM_GUARD_KEY", "LITELLM_GUARD_KEY_FILE", "LITELLM_MASTER_KEY", "LITELLM_KEY")


def _key_env(monkeypatch: pytest.MonkeyPatch, **values: str) -> None:
    for var in _KEY_VARS:
        monkeypatch.delenv(var, raising=False)
    for var, value in values.items():
        monkeypatch.setenv(var, value)


def test_litellm_key_prefers_guard_key_env(monkeypatch, tmp_path):
    key_file = tmp_path / "guard-key"
    key_file.write_text("sk-from-file\n")
    _key_env(
        monkeypatch,
        LITELLM_GUARD_KEY="sk-guard-env",
        LITELLM_GUARD_KEY_FILE=str(key_file),
        LITELLM_MASTER_KEY="sk-master",
        LITELLM_KEY="sk-legacy",
    )
    assert _litellm_key() == "sk-guard-env"


def test_litellm_key_falls_back_to_file(monkeypatch, tmp_path):
    key_file = tmp_path / "guard-key"
    key_file.write_text("  sk-from-file\n")  # stripped
    _key_env(
        monkeypatch,
        LITELLM_GUARD_KEY_FILE=str(key_file),
        LITELLM_MASTER_KEY="sk-master",
        LITELLM_KEY="sk-legacy",
    )
    assert _litellm_key() == "sk-from-file"


def test_litellm_key_empty_env_value_skipped(monkeypatch, tmp_path):
    key_file = tmp_path / "guard-key"
    key_file.write_text("sk-from-file")
    _key_env(
        monkeypatch,
        LITELLM_GUARD_KEY="   ",  # whitespace-only -> skipped
        LITELLM_GUARD_KEY_FILE=str(key_file),
    )
    assert _litellm_key() == "sk-from-file"


def test_litellm_key_missing_file_falls_back_to_master(monkeypatch, tmp_path):
    _key_env(
        monkeypatch,
        LITELLM_GUARD_KEY_FILE=str(tmp_path / "does-not-exist"),
        LITELLM_MASTER_KEY="sk-master",
        LITELLM_KEY="sk-legacy",
    )
    assert _litellm_key() == "sk-master"


def test_litellm_key_empty_file_falls_back_to_master(monkeypatch, tmp_path):
    key_file = tmp_path / "guard-key"
    key_file.write_text("\n")
    _key_env(
        monkeypatch,
        LITELLM_GUARD_KEY_FILE=str(key_file),
        LITELLM_MASTER_KEY="sk-master",
    )
    assert _litellm_key() == "sk-master"


def test_litellm_key_legacy_litellm_key_last(monkeypatch, tmp_path):
    _key_env(
        monkeypatch,
        LITELLM_GUARD_KEY_FILE=str(tmp_path / "does-not-exist"),
        LITELLM_KEY="sk-legacy",
    )
    assert _litellm_key() == "sk-legacy"


def test_litellm_key_default_file_used_when_no_env(monkeypatch, tmp_path):
    key_file = tmp_path / "litellm-guard-key"
    key_file.write_text("sk-default-file")
    _key_env(monkeypatch, LITELLM_MASTER_KEY="sk-master")
    monkeypatch.setattr("lab.platform.guard.GUARD_KEY_FILE", str(key_file))
    assert _litellm_key() == "sk-default-file"


def test_litellm_key_empty_when_nothing_configured(monkeypatch, tmp_path):
    _key_env(monkeypatch, LITELLM_GUARD_KEY_FILE=str(tmp_path / "does-not-exist"))
    assert _litellm_key() == ""
