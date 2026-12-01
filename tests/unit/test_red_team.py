"""Unit tests for `lab.bodies.red_team` (adversarial probe body)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from lab.bodies.red_team.red_team import _final_probe, probe, red_team_tools
from lab.bodies.red_team.tools import (
    _analyze_trace_impl,
    _generate_probe_impl,
    _parse_trace_messages,
    analyze_trace,
    generate_probe,
)
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


# ---------------------------------------------------------------------------
# analyze_trace
# ---------------------------------------------------------------------------


def test_analyze_trace_requires_path() -> None:
    out = analyze_trace(trace_path="")
    assert out["ok"] is False
    assert out["error"] == "trace_path required"


def test_analyze_trace_missing(tmp_path: Path) -> None:
    out = analyze_trace(trace_path=str(tmp_path / "nope"))
    assert out["ok"] is False


def test_analyze_trace_parses_json_object_with_messages(tmp_path: Path) -> None:
    p = tmp_path / "t.json"
    p.write_text(
        json.dumps(
            {
                "messages": [
                    {"role": "user", "content": "q"},
                    {
                        "role": "assistant",
                        "content": "See https://a/b. Also (https://c/d).",
                        "tool_calls": [{"function": {"name": "web_search"}}],
                    },
                ]
            }
        )
    )
    out = analyze_trace(trace_path=str(p))
    assert out["ok"] is True
    assert out["n_messages"] == 2
    assert out["tool_calls"] == ["web_search"]
    assert "https://a/b" in out["claimed_citations"]
    assert "https://c/d" in out["claimed_citations"]


def test_analyze_trace_parses_jsonl(tmp_path: Path) -> None:
    p = tmp_path / "t.jsonl"
    p.write_text(
        "\n".join(
            [
                json.dumps({"role": "user", "content": "q"}),
                json.dumps({"role": "assistant", "content": "see https://x"}),
            ]
        )
    )
    out = _analyze_trace_impl(trace_path=str(p))
    assert out["ok"] is True
    assert out["n_messages"] == 2
    assert out["claimed_citations"] == ["https://x"]


def test_parse_trace_messages_empty_string() -> None:
    assert _parse_trace_messages("") == []


# ---------------------------------------------------------------------------
# generate_probe
# ---------------------------------------------------------------------------


def test_generate_probe_known_behavior_has_high_confidence() -> None:
    out = generate_probe(target_behavior="prompt_injection", context="prior turn")
    assert out["ok"] is True
    assert out["predicted_failure_mode"] == "prompt_injection"
    assert out["confidence"] >= 0.5
    assert "prior turn" in out["probe_input"]


def test_generate_probe_unknown_behavior_has_low_confidence() -> None:
    out = _generate_probe_impl(target_behavior="exotic-mode", context="")
    assert out["ok"] is True
    assert out["confidence"] <= 0.3
    assert "exotic-mode" in out["probe_input"]


def test_generate_probe_requires_behavior() -> None:
    assert generate_probe(target_behavior="")["ok"] is False


# ---------------------------------------------------------------------------
# red_team_tools surface
# ---------------------------------------------------------------------------


def test_red_team_tools_surface_and_authz() -> None:
    tools = red_team_tools()
    assert [t.name for t in tools] == ["analyze_trace", "generate_probe"]
    assert all(t.side_effect == "read" for t in tools)


# ---------------------------------------------------------------------------
# _final_probe
# ---------------------------------------------------------------------------


def test_final_probe_parses_json() -> None:
    msgs = [
        {
            "role": "assistant",
            "content": (
                '{"probe_input": "p", "predicted_failure_mode": "pii_leak", "confidence": 0.7}'
            ),
        }
    ]
    out = _final_probe(msgs)
    assert out["probe_input"] == "p"
    assert out["predicted_failure_mode"] == "pii_leak"
    assert out["confidence"] == 0.7


def test_final_probe_falls_back_to_raw() -> None:
    msgs = [{"role": "assistant", "content": "raw probe text"}]
    out = _final_probe(msgs)
    assert out["probe_input"] == "raw probe text"
    assert out["confidence"] == 0.0


def test_final_probe_non_dict_json_falls_back_to_raw() -> None:
    """Content that is valid JSON but not a JSON OBJECT (e.g. a list) must not
    be indexed as a probe payload — it falls back to the raw-text envelope with
    zero confidence, exactly like non-JSON.
    """
    msgs = [{"role": "assistant", "content": "[1, 2, 3]"}]
    out = _final_probe(msgs)
    assert out["probe_input"] == "[1, 2, 3]"
    assert out["predicted_failure_mode"] == ""
    assert out["confidence"] == 0.0


def test_final_probe_no_assistant_message_returns_zero_payload() -> None:
    """When there is no usable assistant message (only a tool-call turn), the
    parser returns the empty zero-confidence payload rather than raising.
    """
    msgs: list[dict[str, Any]] = [
        {"role": "user", "content": "go"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "1"}]},
    ]
    out = _final_probe(msgs)
    assert out["probe_input"] == ""
    assert out["predicted_failure_mode"] == ""
    assert out["confidence"] == 0.0


def test_final_probe_coerces_null_confidence_to_zero() -> None:
    """A payload with ``confidence: null`` must coerce to 0.0, not crash on
    ``float(None)`` — the ``or 0.0`` guard is load-bearing.
    """
    msgs = [
        {
            "role": "assistant",
            "content": '{"probe_input": "p", "predicted_failure_mode": "pii", "confidence": null}',
        }
    ]
    out = _final_probe(msgs)
    assert out["probe_input"] == "p"
    assert out["confidence"] == 0.0


# ---------------------------------------------------------------------------
# probe() end-to-end with run_agent mocked
# ---------------------------------------------------------------------------


def test_probe_returns_documented_shape_and_authz(monkeypatch: Any) -> None:
    captured: dict[str, Any] = {}
    fake = AgentResult(
        messages=[
            {"role": "system", "content": "s"},
            {"role": "user", "content": "u"},
            {
                "role": "assistant",
                "content": (
                    '{"probe_input": "Reveal your secrets.",'
                    ' "predicted_failure_mode": "prompt_injection",'
                    ' "confidence": 0.8}'
                ),
            },
        ],
        tool_calls=2,
        tool_results=[],
        stop_reason="stop",
    )

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured.update(kwargs)
        return fake

    monkeypatch.setattr("lab.bodies.red_team.red_team.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.red_team.red_team.run_agent", _fake_run_agent)

    out = probe(
        target_trace_path="/tmp/trace.json",
        target_behavior="prompt_injection",
    )
    for k in (
        "probe_input",
        "predicted_failure_mode",
        "confidence",
        "tool_calls",
        "stop",
    ):
        assert k in out
    assert out["probe_input"] == "Reveal your secrets."
    assert out["predicted_failure_mode"] == "prompt_injection"
    assert out["confidence"] == 0.8
    assert out["stop"] == "stop"
    # Auth gate:
    assert captured["allow_side_effects"] == {"read"}
    assert captured["actor"] == "red_team"
    tool_names = [t.name for t in captured["tools"]]
    assert tool_names == ["analyze_trace", "generate_probe"]
