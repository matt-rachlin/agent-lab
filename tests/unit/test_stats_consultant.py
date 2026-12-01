"""Unit tests for the stats_consultant body — pure-Python; no LLM, no GPU.

run_agent + get_settings are monkeypatched. Asserts:
1. The body's tool list is ``python_consult`` only, side_effect="read".
2. The JSON parser handles fenced + bare + tail-only JSON shapes.
3. A model answer without a clean JSON block falls through to the prose
   fallback with ``confidence=0.0``.
4. ``data=`` is included verbatim in the user message; ``data=None`` is not.
"""

from __future__ import annotations

from typing import Any

from lab.bodies.stats_consultant.body import (
    DEFAULT_MODEL,
    StatsConsultation,
    _extract_json_block,
    _parse_consultation,
    consult,
)
from lab.bodies.stats_consultant.tools import consult_tools
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


def _patch(monkeypatch: Any, result: AgentResult) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured.update(kwargs)
        return result

    def _fake_get_settings() -> _FakeSettings:
        return _FakeSettings()

    monkeypatch.setattr("lab.bodies.stats_consultant.body.get_settings", _fake_get_settings)
    monkeypatch.setattr("lab.bodies.stats_consultant.body.run_agent", _fake_run_agent)
    return captured


def _trajectory(answer: str) -> AgentResult:
    """One python_consult round, then a final assistant message."""
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "u"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [{"id": "c1", "function": {"name": "python_consult"}}],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "stdout..."},
        {"role": "assistant", "content": answer},
    ]
    tool_results: list[dict[str, Any]] = [
        {
            "name": "python_consult",
            "args": {"code": "import scipy"},
            "result": {"stdout": "", "stderr": "", "exit_code": 0, "timed_out": False},
        },
    ]
    return AgentResult(
        messages=messages, tool_calls=1, tool_results=tool_results, stop_reason="stop"
    )


def test_consult_tools_shape() -> None:
    """Tool list = python_consult only; side_effect=read; capability set."""
    tools = consult_tools()
    assert len(tools) == 1
    t = tools[0]
    assert t.name == "python_consult"
    assert t.side_effect == "read"
    assert t.capability == "stats_compute"


def test_default_model_pinned_to_qwen2_math() -> None:
    """The body defaults to the Wave-2 HF GGUF Qwen2.5-Math lane.

    Pre-Wave-2, this was ``qwen2-math-7b`` (the registry.ollama.ai 7B model
    that 500s with "does not support tools"). Wave-2 pulled
    ``hf.co/bartowski/Qwen2.5-Math-7B-Instruct-GGUF:Q4_K_M`` and exposed it
    via LiteLLM as ``qwen2.5-math-7b``; combined with the prompt-parsing
    TIR fallback this is now the canonical local math lane.
    """
    assert DEFAULT_MODEL == "qwen2.5-math-7b"


def test_extract_json_block_handles_fenced_and_tail_shapes() -> None:
    fenced = (
        "Some reasoning here.\n"
        "```json\n"
        '{"test_used": "ttest_rel", "result": {"p_value": 0.04}, '
        '"interpretation": "borderline; underpowered at N=8", '
        '"assumptions_checked": ["paired", "approx_normal"], '
        '"confidence": 0.6}\n'
        "```\n"
    )
    obj = _extract_json_block(fenced)
    assert obj is not None
    assert obj["test_used"] == "ttest_rel"
    assert obj["confidence"] == 0.6

    tail = (
        "Long chain of thought ... step 1 ... step 2 ...\n"
        '{"test_used": "wilcoxon", "result": {}, '
        '"interpretation": "no detectable difference", '
        '"assumptions_checked": [], "confidence": 0.5}'
    )
    obj2 = _extract_json_block(tail)
    assert obj2 is not None
    assert obj2["test_used"] == "wilcoxon"


def test_extract_json_block_picks_last_top_level_object() -> None:
    """A throwaway ``{example}`` snippet earlier must not shadow the final answer."""
    text = (
        "Earlier I'd write something like {bad: nope} as an example.\n"
        '{"test_used": "real", "interpretation": "this one"}'
    )
    obj = _extract_json_block(text)
    assert obj is not None
    assert obj["test_used"] == "real"


def test_parse_consultation_falls_back_on_prose() -> None:
    """Answer with no JSON → confidence=0.0, interpretation = full text."""
    prose = "I think this is a paired t-test situation but I'm not sure."
    parsed = _parse_consultation(prose)
    assert parsed.confidence == 0.0
    assert parsed.test_used == ""
    assert parsed.interpretation == prose
    assert parsed.raw_answer == prose


def test_consult_with_data_embeds_arrays_in_user_message(monkeypatch: Any) -> None:
    captured = _patch(
        monkeypatch,
        _trajectory(
            '{"test_used": "ttest_rel", "result": {"p_value": 0.03}, '
            '"interpretation": "marginal", "assumptions_checked": ["paired"], '
            '"confidence": 0.7}'
        ),
    )
    out = consult(
        question="Is A different from B paired?",
        data={"A": [0.1, 0.2, 0.3], "B": [0.15, 0.18, 0.32]},
    )
    assert isinstance(out, StatsConsultation)
    assert out.test_used == "ttest_rel"
    assert out.confidence == 0.7
    assert out.tool_calls == 1
    assert out.stop == "stop"
    user_msg = captured["user"]
    assert '"A":' in user_msg
    assert '"B":' in user_msg
    assert "0.32" in user_msg  # data embedded verbatim


def test_consult_without_data_says_design_question(monkeypatch: Any) -> None:
    captured = _patch(
        monkeypatch,
        _trajectory(
            '{"test_used": "power_analysis", "result": {}, '
            '"interpretation": "need N=64", "assumptions_checked": [], '
            '"confidence": 0.5}'
        ),
    )
    out = consult(question="How many seeds do I need to detect a 0.05 effect at 80% power?")
    assert out.test_used == "power_analysis"
    user_msg = captured["user"]
    assert "Data arrays" not in user_msg
    assert "design question" in user_msg or "methodology" in user_msg


# ---------------------------------------------------------------------------
# Prompt-parsing TIR fallback (Wave 2A)
# ---------------------------------------------------------------------------


def test_extract_python_block_basic() -> None:
    from lab.bodies.stats_consultant.body import _extract_python_block

    msg = "Sure, I'll run a t-test.\n<python>\nimport scipy\nprint(1+1)\n</python>\nThen interpret."
    code = _extract_python_block(msg)
    assert code is not None
    assert "scipy" in code
    assert "1+1" in code


def test_extract_python_block_no_block_returns_none() -> None:
    from lab.bodies.stats_consultant.body import _extract_python_block

    assert _extract_python_block("just prose, no code") is None
    # ```python fences are NOT executed — only <python> tags.
    assert _extract_python_block("```python\nprint(1)\n```") is None


def test_extract_python_block_first_block_wins() -> None:
    from lab.bodies.stats_consultant.body import _extract_python_block

    msg = "<python>a=1</python> middle <python>b=2</python>"
    code = _extract_python_block(msg)
    assert code == "a=1"


def test_is_tool_unsupported_error_matches_ollama_payload() -> None:
    import httpx

    from lab.bodies.stats_consultant.body import _is_tool_unsupported_error

    req = httpx.Request("POST", "http://x/v1/chat/completions")
    resp = httpx.Response(
        500,
        request=req,
        text='{"error":{"message":"registry.ollama.ai/library/mathstral:7b does not support tools"}}',
    )
    exc = httpx.HTTPStatusError("500", request=req, response=resp)
    assert _is_tool_unsupported_error(exc) is True

    # Unrelated 500 — fall through.
    resp_other = httpx.Response(500, request=req, text='{"error":"out of memory"}')
    exc_other = httpx.HTTPStatusError("500", request=req, response=resp_other)
    assert _is_tool_unsupported_error(exc_other) is False

    # Non-HTTP error — not our trigger.
    assert _is_tool_unsupported_error(ValueError("nope")) is False


def test_consult_prompt_mode_executes_python_block(monkeypatch: Any) -> None:
    """Prompt-mode loop runs the <python> block via python_consult and re-prompts."""
    from lab.bodies.stats_consultant.body import consult as _consult

    def _settings() -> _FakeSettings:
        return _FakeSettings()

    monkeypatch.setattr("lab.bodies.stats_consultant.body.get_settings", _settings)

    # First turn: model asks for a computation. Second turn: it returns JSON.
    turns = iter(
        [
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": (
                                "I'll run a paired t-test:\n<python>print('computed=42')</python>"
                            ),
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": (
                                '{"test_used": "ttest_rel", '
                                '"result": {"p_value": 0.04}, '
                                '"interpretation": "borderline but trending", '
                                '"assumptions_checked": ["paired"], '
                                '"confidence": 0.7}'
                            ),
                        }
                    }
                ]
            },
        ]
    )

    seen_messages: list[list[dict[str, Any]]] = []

    def _fake_call_litellm_chat(**kwargs: Any) -> tuple[dict[str, Any], int]:
        seen_messages.append([dict(m) for m in kwargs["messages"]])
        return next(turns), 12

    monkeypatch.setattr(
        "lab.bodies.stats_consultant.body.call_litellm_chat",
        _fake_call_litellm_chat,
    )

    # Make python_consult a no-op stub so we don't actually subprocess.
    def _fake_python_consult(code: str, timeout_sec: int = 20) -> dict[str, Any]:
        return {"stdout": "computed=42\n", "stderr": "", "exit_code": 0, "timed_out": False}

    monkeypatch.setattr(
        "lab.bodies.stats_consultant.body.python_consult",
        _fake_python_consult,
    )

    out = _consult(question="paired t-test", mode="prompt")
    assert out.mode == "prompt"
    assert out.test_used == "ttest_rel"
    assert out.confidence == 0.7
    assert out.tool_calls == 1  # one <python> block executed
    assert out.stop == "stop"
    # The second LLM call should have a user message with the stdout from
    # the python_consult call (the tool-result feedback).
    assert any(
        m.get("role") == "user" and "computed=42" in (m.get("content") or "")
        for m in seen_messages[-1]
    )


def test_consult_auto_falls_back_on_tool_unsupported(monkeypatch: Any) -> None:
    """auto mode catches the Ollama 500 and routes to prompt-parsing."""
    import httpx

    from lab.bodies.stats_consultant.body import consult as _consult

    def _settings() -> _FakeSettings:
        return _FakeSettings()

    monkeypatch.setattr("lab.bodies.stats_consultant.body.get_settings", _settings)

    def _fake_run_agent(**_kwargs: Any) -> AgentResult:
        req = httpx.Request("POST", "http://x")
        resp = httpx.Response(
            500,
            request=req,
            text='{"error":{"message":"deepseek-r1:7b does not support tools"}}',
        )
        raise httpx.HTTPStatusError("500", request=req, response=resp)

    monkeypatch.setattr("lab.bodies.stats_consultant.body.run_agent", _fake_run_agent)

    # prompt-mode returns immediately (no <python> block) with a JSON answer.
    def _fake_call_litellm_chat(**_kwargs: Any) -> tuple[dict[str, Any], int]:
        return (
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": (
                                '{"test_used": "fallback", "result": {}, '
                                '"interpretation": "ok", "assumptions_checked": [], '
                                '"confidence": 0.4}'
                            ),
                        }
                    }
                ]
            },
            7,
        )

    monkeypatch.setattr(
        "lab.bodies.stats_consultant.body.call_litellm_chat",
        _fake_call_litellm_chat,
    )

    out = _consult(question="anything", mode="auto")
    assert out.mode == "prompt"
    assert out.test_used == "fallback"
