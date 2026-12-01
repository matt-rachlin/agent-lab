"""Lab Agent Runtime (ADR-012) — loop, audit, side-effect gate, stop conditions.
No network/DB: call_litellm_chat + record_action are monkeypatched."""

import json

from lab.platform.agent_runtime import Tool, run_agent
from lab.platform.tool_result import tool_err, tool_ok


class _FakeSettings:
    litellm_key = "k"


def test_runtime_tool_result_constructors_are_discriminated():
    assert tool_ok({"answer": 42}) == {"ok": True, "value": {"answer": 42}}
    assert tool_err("failed") == {"ok": False, "error": "failed"}


def _msg(tool_calls=None, content=""):
    m = {"role": "assistant", "content": content}
    if tool_calls:
        m["tool_calls"] = tool_calls
    return {"choices": [{"message": m}]}


def _tc(name, args, cid="c1"):
    return {
        "id": cid,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }


def _patch(monkeypatch, responses, audit):
    it = iter(responses)
    monkeypatch.setattr("lab.platform.agent_runtime.call_litellm_chat", lambda **kw: (next(it), 1))
    monkeypatch.setattr(
        "lab.platform.agent_runtime.record_action", lambda **kw: audit.append(kw) or ""
    )


def _tool(name, impl, side_effect="read"):
    return Tool(
        name=name,
        description="d",
        parameters={"type": "object", "properties": {}},
        impl=impl,
        side_effect=side_effect,
    )


def test_dispatch_records_and_stops(monkeypatch):
    seen, audit = [], []
    tool = Tool(
        name="t",
        description="d",
        parameters={"type": "object", "properties": {"x": {"type": "string"}}},
        impl=lambda x: (seen.append(x), {"ok": x})[1],
        side_effect="read",
    )
    _patch(monkeypatch, [_msg([_tc("t", {"x": "hi"})]), _msg()], audit)
    res = run_agent(
        settings=_FakeSettings(),
        litellm_key="k",
        model="m",
        system="s",
        user="u",
        tools=[tool],
        max_turns=5,
    )
    assert seen == ["hi"]
    assert res.tool_calls == 1
    assert res.stop_reason == "stop"
    assert res.tool_results[0]["result"] == {"ok": "hi"}
    assert any(a["action"] == "tool:t" for a in audit)


def test_malformed_tool_args_returns_explicit_error(monkeypatch):
    """Invalid JSON args must surface a tool error, not silently run with {}."""
    called, audit = [], []
    tool = _tool("t", lambda **kw: called.append(kw) or {"ok": True})
    bad_tc = {
        "id": "c1",
        "type": "function",
        "function": {"name": "t", "arguments": "{not valid json"},
    }
    _patch(monkeypatch, [_msg([bad_tc]), _msg()], audit)
    res = run_agent(
        settings=_FakeSettings(), litellm_key="k", model="m", system="s", user="u", tools=[tool]
    )
    # Impl never ran; the model got an explicit JSON error back.
    assert called == []
    err = res.tool_results[0]["result"]["error"]
    assert "arguments were not valid JSON" in err
    assert any(a["action"] == "badargs:t" for a in audit)


def test_large_tool_result_truncated_with_marker(monkeypatch):
    """Oversized tool payloads get a legible truncation marker, not a raw slice."""
    audit = []
    big = "x" * 10_000
    tool = _tool("t", lambda: {"blob": big})
    _patch(monkeypatch, [_msg([_tc("t", {})]), _msg()], audit)

    captured: list[dict] = []

    def _fake_call(**kw):
        captured.append(kw)
        # Second turn: no more tool calls → stop.
        return (_msg(), 1)

    it = iter([_msg([_tc("t", {})]), _msg()])
    monkeypatch.setattr(
        "lab.platform.agent_runtime.call_litellm_chat",
        lambda **kw: (captured.append(kw) or next(it), 1),
    )
    run_agent(
        settings=_FakeSettings(), litellm_key="k", model="m", system="s", user="u", tools=[tool]
    )
    # The second LM call carries the tool message with the truncation marker.
    second_messages = captured[1]["messages"]
    tool_msgs = [m for m in second_messages if m.get("role") == "tool"]
    assert tool_msgs, "expected a tool result message threaded to the model"
    content = tool_msgs[-1]["content"]
    assert "…[truncated" in content
    assert "chars]" in content
    assert len(content) < 10_000  # actually truncated


def test_side_effect_gate_blocks_unauthorized(monkeypatch):
    called, audit = [], []
    tool = _tool("w", lambda: called.append(1), side_effect="write_local")
    _patch(monkeypatch, [_msg([_tc("w", {})]), _msg()], audit)
    res = run_agent(
        settings=_FakeSettings(), litellm_key="k", model="m", system="s", user="u", tools=[tool]
    )  # default allow: read/external_read
    assert called == []  # impl never executed
    assert "blocked" in res.tool_results[0]["result"]["error"]
    assert any(a["action"] == "blocked:w" for a in audit)


def test_write_allowed_when_authorized(monkeypatch):
    called, audit = [], []
    tool = _tool("w", lambda: (called.append(1), {"done": True})[1], side_effect="write_local")
    _patch(monkeypatch, [_msg([_tc("w", {})]), _msg()], audit)
    res = run_agent(
        settings=_FakeSettings(),
        litellm_key="k",
        model="m",
        system="s",
        user="u",
        tools=[tool],
        allow_side_effects=frozenset({"read", "write_local"}),
    )
    assert called == [1]
    assert res.tool_results[0]["result"] == {"done": True}


def test_stop_predicate(monkeypatch):
    audit = []
    tool = _tool("t", lambda: {"r": 1})
    _patch(monkeypatch, [_msg([_tc("t", {})]), _msg([_tc("t", {})]), _msg()], audit)
    res = run_agent(
        settings=_FakeSettings(),
        litellm_key="k",
        model="m",
        system="s",
        user="u",
        tools=[tool],
        stop_predicate=lambda results: len(results) >= 1,
    )
    assert res.stop_reason == "stop_predicate"
    assert res.tool_calls == 1


def test_max_tool_calls(monkeypatch):
    audit = []
    tool = _tool("t", lambda: {"r": 1})
    _patch(monkeypatch, [_msg([_tc("t", {})]) for _ in range(10)], audit)
    res = run_agent(
        settings=_FakeSettings(),
        litellm_key="k",
        model="m",
        system="s",
        user="u",
        tools=[tool],
        max_tool_calls=3,
        max_turns=10,
    )
    assert res.tool_calls == 3
    assert res.stop_reason == "max_tool_calls"


def test_unknown_tool(monkeypatch):
    audit = []
    _patch(monkeypatch, [_msg([_tc("nope", {})]), _msg()], audit)
    res = run_agent(
        settings=_FakeSettings(), litellm_key="k", model="m", system="s", user="u", tools=[]
    )
    assert "unknown tool" in res.tool_results[0]["result"]["error"]
    assert res.stop_reason == "stop"


def test_scout_build_tools_side_effects():
    from lab.bodies.scout.tools import build_tools

    tools = {t.name: t for t in build_tools()}
    assert tools["scout_add"].side_effect == "write_local"
    assert tools["web_search"].side_effect == "external_read"
    assert tools["fetch_url"].side_effect == "external_read"


# ---------------------------------------------------------------------------
# Phase 0 #3 (2026-06-18 agent-build plan): Anthropic prompt-caching wiring.
# Mark static system + last tool with cache_control: ephemeral; pull
# cache_read_input_tokens / cache_creation_input_tokens from usage onto the
# active span (dual-emits to MLflow).
# ---------------------------------------------------------------------------


def _capturing_patch(monkeypatch, response, captured: dict):
    """Patch call_litellm_chat so we can inspect the body it was called with."""

    def _fake_call(**kw):
        captured.update(kw)
        return response, 1

    monkeypatch.setattr("lab.platform.agent_runtime.call_litellm_chat", _fake_call)
    monkeypatch.setattr("lab.platform.agent_runtime.record_action", lambda **kw: "")


def test_cache_control_marker_on_system_block(monkeypatch):
    captured: dict = {}
    _capturing_patch(monkeypatch, _msg(), captured)
    run_agent(
        settings=_FakeSettings(),
        litellm_key="k",
        model="m",
        system="STATIC SYSTEM PROMPT",
        user="u",
        tools=[],
    )
    messages = captured["messages"]
    # System message is now a structured content list (not a bare string) and
    # the single block carries cache_control: ephemeral on it.
    sys_msg = messages[0]
    assert sys_msg["role"] == "system"
    content = sys_msg["content"]
    assert isinstance(content, list)
    assert len(content) == 1
    block = content[0]
    assert block["type"] == "text"
    assert block["text"] == "STATIC SYSTEM PROMPT"
    assert block["cache_control"] == {"type": "ephemeral"}


def test_cache_control_marker_on_last_tool_only(monkeypatch):
    captured: dict = {}
    tools = [
        _tool("alpha", lambda: {"r": 1}),
        _tool("beta", lambda: {"r": 1}),
        _tool("gamma", lambda: {"r": 1}),
    ]
    _capturing_patch(monkeypatch, _msg(), captured)
    run_agent(
        settings=_FakeSettings(),
        litellm_key="k",
        model="m",
        system="s",
        user="u",
        tools=tools,
    )
    schemas = captured["tools"]
    assert len(schemas) == 3
    # Earlier tools have no cache_control marker (they are part of the static
    # prefix; the marker on the LAST tool flags the end of the prefix).
    assert "cache_control" not in schemas[0]
    assert "cache_control" not in schemas[1]
    assert schemas[-1]["cache_control"] == {"type": "ephemeral"}


def test_cache_control_no_tools_emits_empty_schemas(monkeypatch):
    """Empty tool list → no schemas; no marker to place. Doesn't crash."""
    captured: dict = {}
    _capturing_patch(monkeypatch, _msg(), captured)
    run_agent(
        settings=_FakeSettings(),
        litellm_key="k",
        model="m",
        system="s",
        user="u",
        tools=[],
    )
    assert captured["tools"] == []


def test_cache_usage_captured_to_span(monkeypatch):
    """Usage cache fields land on the active span via current_span_attrs."""
    captured_attrs: dict = {}

    def _fake_span_attrs(**attrs):
        captured_attrs.update(attrs)

    monkeypatch.setattr("lab.platform.agent_runtime.current_span_attrs", _fake_span_attrs)
    resp = {
        "choices": [{"message": {"role": "assistant", "content": ""}}],
        "usage": {
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "cache_read_input_tokens": 4096,
            "cache_creation_input_tokens": 1024,
        },
    }
    captured: dict = {}
    _capturing_patch(monkeypatch, resp, captured)
    run_agent(settings=_FakeSettings(), litellm_key="k", model="m", system="s", user="u", tools=[])
    assert captured_attrs["lab.cache_read_input_tokens"] == 4096
    assert captured_attrs["lab.cache_creation_input_tokens"] == 1024


def test_cache_usage_missing_fields_default_to_zero(monkeypatch):
    """Non-Anthropic responses (no cache_* fields) default to 0 — never error."""
    captured_attrs: dict = {}

    def _fake_span_attrs(**attrs):
        captured_attrs.update(attrs)

    monkeypatch.setattr("lab.platform.agent_runtime.current_span_attrs", _fake_span_attrs)
    # Usage block lacks the cache_* keys entirely.
    resp = {
        "choices": [{"message": {"role": "assistant", "content": ""}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20},
    }
    captured: dict = {}
    _capturing_patch(monkeypatch, resp, captured)
    run_agent(settings=_FakeSettings(), litellm_key="k", model="m", system="s", user="u", tools=[])
    assert captured_attrs["lab.cache_read_input_tokens"] == 0
    assert captured_attrs["lab.cache_creation_input_tokens"] == 0


def test_cache_usage_no_usage_block_does_not_raise(monkeypatch):
    """Response with no usage block at all — still defaults to 0, no error."""
    captured_attrs: dict = {}
    monkeypatch.setattr(
        "lab.platform.agent_runtime.current_span_attrs",
        lambda **attrs: captured_attrs.update(attrs),
    )
    resp = {"choices": [{"message": {"role": "assistant", "content": ""}}]}
    captured: dict = {}
    _capturing_patch(monkeypatch, resp, captured)
    run_agent(settings=_FakeSettings(), litellm_key="k", model="m", system="s", user="u", tools=[])
    assert captured_attrs["lab.cache_read_input_tokens"] == 0
    assert captured_attrs["lab.cache_creation_input_tokens"] == 0


def test_max_tool_calls_no_overshoot_within_one_response(monkeypatch):
    """A single assistant response with many tool_calls must not overshoot the
    budget (Codex agent_runtime.py:573): only max_tool_calls execute; the rest get
    an explicit budget-error tool message so the transcript stays API-valid."""
    seen, audit = [], []
    tool = Tool(
        name="t",
        description="d",
        parameters={"type": "object", "properties": {"x": {"type": "string"}}},
        impl=lambda x: (seen.append(x), {"ok": x})[1],
        side_effect="read",
    )
    # ONE response carrying 4 tool calls; budget is 2.
    batch = _msg(
        [
            _tc("t", {"x": "1"}, "c1"),
            _tc("t", {"x": "2"}, "c2"),
            _tc("t", {"x": "3"}, "c3"),
            _tc("t", {"x": "4"}, "c4"),
        ]
    )
    _patch(monkeypatch, [batch, _msg()], audit)
    res = run_agent(
        settings=_FakeSettings(),
        litellm_key="k",
        model="m",
        system="s",
        user="u",
        tools=[tool],
        max_tool_calls=2,
        max_turns=5,
    )
    assert seen == ["1", "2"]  # only 2 executed, not all 4
    assert res.tool_calls == 2
    assert res.stop_reason == "max_tool_calls"
    # the 2 skipped calls surfaced explicit budget errors
    errs = [r for r in res.tool_results if isinstance(r["result"], dict) and "error" in r["result"]]
    assert len(errs) == 2


def test_no_forced_final_completion_after_safety_stop(monkeypatch):
    """force_final_message must NOT issue another paid LM call once the safety
    plane (kill switch / budget cap) has stopped the run (Codex agent_runtime.py:613)."""
    audit = []
    lm_calls = {"n": 0}

    def _counting_call(**kw):
        lm_calls["n"] += 1
        return (_msg(), 1)

    monkeypatch.setattr("lab.platform.agent_runtime.call_litellm_chat", _counting_call)
    monkeypatch.setattr(
        "lab.platform.agent_runtime.record_action", lambda **kw: audit.append(kw) or ""
    )
    monkeypatch.setattr(
        "lab.platform.agent_runtime._control_stop_reason", lambda _actor: "budget_exceeded"
    )
    res = run_agent(
        settings=_FakeSettings(),
        litellm_key="k",
        model="m",
        system="s",
        user="u",
        tools=[_tool("t", lambda **kw: {"ok": True})],
        force_final_message=True,
        max_turns=5,
    )
    assert res.stop_reason == "budget_exceeded"
    assert lm_calls["n"] == 0  # neither the loop turn nor a forced completion spent a call
