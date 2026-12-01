"""Judge response parser tests — no network."""

from __future__ import annotations

from typing import Any

import pytest

from lab.eval import judge as judge_mod
from lab.eval.judge import parse_judge_response


def test_clean_json() -> None:
    score, reason = parse_judge_response('{"score": 0.8, "reasoning": "addresses task"}')
    assert score == 0.8
    assert reason == "addresses task"


def test_fenced_json() -> None:
    score, _ = parse_judge_response('```json\n{"score": 0.5}\n```')
    assert score == 0.5


def test_score_colon_pattern() -> None:
    score, _ = parse_judge_response("Score: 0.73 — looks ok")
    assert score == 0.73


def test_leading_number() -> None:
    score, _ = parse_judge_response("0.42 because reasons")
    assert score == 0.42


def test_clamping() -> None:
    score, _ = parse_judge_response('{"score": 1.5}')
    assert score == 1.0
    score, _ = parse_judge_response('{"score": -0.3}')
    assert score == 0.0


def test_unparseable() -> None:
    score, reason = parse_judge_response("haha this is just text")
    assert score == 0.0
    assert reason is not None
    assert "unparseable" in reason


def test_empty() -> None:
    score, reason = parse_judge_response("")
    assert score == 0.0
    assert reason is not None


def test_call_litellm_reasoning_content_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """When content is empty but reasoning_content has JSON, parse it.

    Regression for Phase 17.6 — gpt-oss-120b-cloud burns max_tokens on
    reasoning_content, leaving message.content="". The judge call site
    now falls back to reasoning_content so the parser can still recover
    the embedded JSON object.
    """

    captured: dict[str, Any] = {}

    def fake_lab_chat_completion(**kwargs: Any) -> tuple[dict[str, Any], int]:
        captured["max_tokens"] = kwargs["max_tokens"]
        return (
            {
                "choices": [
                    {
                        "message": {
                            "content": "",
                            "reasoning_content": (
                                "Let me think. The response is faithful. "
                                'Return: {"score": 0.8, "reasoning": "grounded"}.'
                            ),
                        }
                    }
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 80},
            },
            0,
        )

    monkeypatch.setattr(judge_mod, "lab_chat_completion", fake_lab_chat_completion)
    content, usage = judge_mod._call_litellm(model="gpt-oss-120b-cloud", system="sys", user="usr")
    score, _ = parse_judge_response(content)
    assert score == 0.8
    assert usage["prompt_tokens"] == 100


def test_call_litellm_default_max_tokens_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default max_tokens must be >= 1024 so reasoning judges can answer."""

    captured: dict[str, Any] = {}

    def fake_lab_chat_completion(**kwargs: Any) -> tuple[dict[str, Any], int]:
        captured["max_tokens"] = kwargs["max_tokens"]
        return (
            {
                "choices": [{"message": {"content": '{"score": 0.5}'}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
            0,
        )

    monkeypatch.setattr(judge_mod, "lab_chat_completion", fake_lab_chat_completion)
    judge_mod._call_litellm(model="any", system="sys", user="usr")
    assert captured["max_tokens"] >= 1024


# ---------------------------------------------------------------------------
# Phase 0 #3 (2026-06-18 agent-build plan): cache_control on the judge system
# block + capture cache_read / cache_creation tokens to the active span.
# ---------------------------------------------------------------------------


def test_call_litellm_system_block_carries_cache_control(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The judge's system prompt is wrapped as a content list with
    cache_control: ephemeral on the single text block — the judge_ensemble's
    rubric is the static prefix and benefits from Anthropic prompt-caching."""

    captured: dict[str, Any] = {}

    def fake_lab_chat_completion(**kwargs: Any) -> tuple[dict[str, Any], int]:
        captured["body"] = kwargs
        return (
            {
                "choices": [{"message": {"content": '{"score": 0.5}'}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
            0,
        )

    monkeypatch.setattr(judge_mod, "lab_chat_completion", fake_lab_chat_completion)
    judge_mod._call_litellm(model="any", system="JUDGE RUBRIC", user="usr")
    messages = captured["body"]["messages"]
    sys_msg = messages[0]
    assert sys_msg["role"] == "system"
    content = sys_msg["content"]
    assert isinstance(content, list)
    assert len(content) == 1
    block = content[0]
    assert block["type"] == "text"
    assert block["text"] == "JUDGE RUBRIC"
    assert block["cache_control"] == {"type": "ephemeral"}
    # User message unchanged (string content).
    assert messages[1]["role"] == "user"
    assert messages[1]["content"] == "usr"


def test_call_litellm_pushes_cache_usage_to_span(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Anthropic cache usage flows through to current_span_attrs (which
    dual-emits to MLflow Tracing) under the lab.cache_* attribute keys."""

    captured_attrs: dict[str, Any] = {}

    def fake_lab_chat_completion(**_kwargs: Any) -> tuple[dict[str, Any], int]:
        return (
            {
                "choices": [{"message": {"content": '{"score": 0.5}'}}],
                "usage": {
                    "prompt_tokens": 200,
                    "completion_tokens": 30,
                    "cache_read_input_tokens": 5000,
                    "cache_creation_input_tokens": 1500,
                },
            },
            0,
        )

    monkeypatch.setattr(judge_mod, "lab_chat_completion", fake_lab_chat_completion)
    monkeypatch.setattr(
        judge_mod,
        "current_span_attrs",
        lambda **attrs: captured_attrs.update(attrs),
    )
    judge_mod._call_litellm(model="claude-opus", system="s", user="u")
    assert captured_attrs["lab.cache_read_input_tokens"] == 5000
    assert captured_attrs["lab.cache_creation_input_tokens"] == 1500


def test_call_litellm_cache_usage_defaults_to_zero_for_non_anthropic(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When usage lacks cache_* fields (non-Anthropic vendor / older API
    version), the span attrs default to 0 — the call never errors."""

    captured_attrs: dict[str, Any] = {}

    def fake_lab_chat_completion(**_kwargs: Any) -> tuple[dict[str, Any], int]:
        return (
            {
                "choices": [{"message": {"content": '{"score": 0.5}'}}],
                # No cache_* fields at all.
                "usage": {"prompt_tokens": 100, "completion_tokens": 20},
            },
            0,
        )

    monkeypatch.setattr(judge_mod, "lab_chat_completion", fake_lab_chat_completion)
    monkeypatch.setattr(
        judge_mod,
        "current_span_attrs",
        lambda **attrs: captured_attrs.update(attrs),
    )
    judge_mod._call_litellm(model="ollama-local", system="s", user="u")
    assert captured_attrs["lab.cache_read_input_tokens"] == 0
    assert captured_attrs["lab.cache_creation_input_tokens"] == 0
