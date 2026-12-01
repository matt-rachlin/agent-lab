"""Regression for EXP-028's silent-empty-draft bug.

The drafting bodies bound ``max_turns == max_tool_calls`` when calling
``run_agent``. When the model spends every turn on a tool call, the loop
breaks on the tool-call ceiling BEFORE the model ever gets a free assistant
turn to emit its plain-text final markdown — so ``_final_draft`` returned ""
(64/64 empty drafts in EXP-028, deterministic). Raising ``max_turns`` alone
does NOT help: the ``calls >= max_tool_calls`` break preempts the free turn.

The fix is ``force_final_message=True`` on ``run_agent``: after the tool loop
exhausts without a plain-text final turn, run ONE completion with the tools
removed so the model MUST answer in text. These tests drive the REAL agent
loop (only the LM call + audit sink are faked) so they exercise the exact
path EXP-028 hit.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any, cast

from lab.core.settings import Settings
from lab.platform.agent_runtime import Tool, run_agent


class _FakeSettings:
    litellm_key = "k"


def _settings() -> Settings:
    # Only ``litellm_key`` is read on the code paths under test; a duck-typed
    # stand-in avoids constructing a full Settings (no env / secrets needed).
    return cast(Settings, _FakeSettings())


def _msg(tool_calls: list[dict[str, Any]] | None = None, content: str = "") -> dict[str, Any]:
    m: dict[str, Any] = {"role": "assistant", "content": content}
    if tool_calls:
        m["tool_calls"] = tool_calls
    return {"choices": [{"message": m}], "usage": {}}


def _tc(name: str, args: dict[str, Any], cid: str = "c1") -> dict[str, Any]:
    return {
        "id": cid,
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }


def _tool(name: str) -> Tool:
    return Tool(
        name=name,
        description="d",
        parameters={"type": "object", "properties": {}},
        impl=lambda **kw: {"ok": True},
        side_effect="read",
    )


def _patch(monkeypatch: Any, responses: list[dict[str, Any]], audit: list[dict[str, Any]]) -> None:
    it = iter(responses)

    def _record(**kw: Any) -> str:
        audit.append(kw)
        return ""

    monkeypatch.setattr("lab.platform.agent_runtime.call_litellm_chat", lambda **kw: (next(it), 1))
    monkeypatch.setattr("lab.platform.agent_runtime.record_action", _record)


def _last_assistant_text(res: Any) -> str:
    for msg in reversed(res.messages):
        if msg.get("role") == "assistant":
            content = msg.get("content")
            return content.strip() if isinstance(content, str) else ""
    return ""


def test_forced_final_emits_text_when_tool_budget_exhausted(monkeypatch: Any) -> None:
    """The exact EXP-028 shape: max_turns == max_tool_calls, a tool call every
    turn. With ``force_final_message`` the run still ends with a plain-text
    final turn, and the forced completion is audited."""
    audit: list[dict[str, Any]] = []
    # Two tool-call turns exhaust max_tool_calls=2 (loop breaks on the ceiling);
    # only the forced no-tools completion carries the draft text.
    _patch(
        monkeypatch,
        [
            _msg([_tc("t", {})]),
            _msg([_tc("t", {})]),
            _msg(content="# EXP-999\nThe drafted markdown."),
        ],
        audit,
    )
    res = run_agent(
        settings=_settings(),
        litellm_key="k",
        model="m",
        system="s",
        user="u",
        tools=[_tool("t")],
        max_turns=2,
        max_tool_calls=2,
        force_final_message=True,
    )
    assert res.tool_calls == 2
    assert res.stop_reason == "max_tool_calls"  # stop reason unchanged
    assert _last_assistant_text(res).startswith("# EXP-999")
    assert any(a["action"] == "forced_final_completion" for a in audit)


def test_without_force_final_the_draft_is_empty(monkeypatch: Any) -> None:
    """Control (documents the bug): same budget-exhausting trajectory WITHOUT
    the flag leaves the last assistant turn a tool-call turn — no plain-text
    final, exactly EXP-028's silent-empty output."""
    audit: list[dict[str, Any]] = []
    _patch(monkeypatch, [_msg([_tc("t", {})]) for _ in range(4)], audit)
    res = run_agent(
        settings=_settings(),
        litellm_key="k",
        model="m",
        system="s",
        user="u",
        tools=[_tool("t")],
        max_turns=2,
        max_tool_calls=2,
    )
    assert res.stop_reason == "max_tool_calls"
    assert _last_assistant_text(res) == ""  # the empty draft EXP-028 saw
    assert not any(a["action"] == "forced_final_completion" for a in audit)


def test_forced_final_is_noop_when_model_already_answered(monkeypatch: Any) -> None:
    """When the model volunteers a plain-text final turn on its own, no forced
    completion is made — the flag is a fallback, not an extra always-on call."""
    audit: list[dict[str, Any]] = []
    _patch(monkeypatch, [_msg([_tc("t", {})]), _msg(content="done")], audit)
    res = run_agent(
        settings=_settings(),
        litellm_key="k",
        model="m",
        system="s",
        user="u",
        tools=[_tool("t")],
        max_turns=6,
        max_tool_calls=6,
        force_final_message=True,
    )
    assert res.stop_reason == "stop"
    assert _last_assistant_text(res) == "done"
    assert not any(a["action"] == "forced_final_completion" for a in audit)


def test_drafter_body_gets_nonempty_draft_when_budget_exhausted(monkeypatch: Any) -> None:
    """End-to-end through the drafter BODY (real run_agent loop). This is the
    test that would have caught EXP-028: the model calls a tool every turn
    until ``max_tool_calls`` is hit, and the body still returns a non-empty
    ``draft``."""
    from lab.bodies.drafter import drafter as drafter_mod

    monkeypatch.setattr(drafter_mod, "build_tools", lambda: [_tool("read_pre_reg")])
    monkeypatch.setattr(drafter_mod, "get_settings", _FakeSettings)

    audit: list[dict[str, Any]] = []
    _patch(
        monkeypatch,
        [
            _msg([_tc("read_pre_reg", {})]),
            _msg([_tc("read_pre_reg", {})]),
            _msg(content="# F-999 draft\nThe finding body."),
        ],
        audit,
    )
    out = drafter_mod.draft(slug="exp-000-x", model="m", max_tool_calls=2)
    # Commit 7e2b0f0 (EXP-025 H4 hardening) made the drafter deterministically
    # rebuild the frontmatter block before the model's markdown. The body no
    # longer starts with the `# F-NNN` title — it starts with a closed YAML
    # frontmatter block, THEN the title. Assert that exact contract (see
    # ``drafter._assemble_frontmatter``): opening `---`, model-derived
    # doc_id/title, the four mechanical fields, three same-day date fields, a
    # closing `---`, a blank line, then the model's verbatim markdown.
    today = date.today().isoformat()
    expected_header = (
        "---\n"
        "doc_id: f-nnn-exp-000-x\n"  # slug-derived (model emitted no doc_id)
        "title: 'F-999 draft'\n"  # lifted from the model's `# F-999 draft` H1
        "zone: lab\n"
        "kind: finding\n"
        "status: draft\n"
        "owner: m\n"
        f"created: '{today}'\n"
        f"last_updated: '{today}'\n"
        f"last_verified: '{today}'\n"
        "---\n\n"
    )
    assert out["draft"].startswith(expected_header)
    # The model's markdown is preserved verbatim after the closing delimiter.
    assert out["draft"] == expected_header + "# F-999 draft\nThe finding body.\n"
    assert out["stop"] == "max_tool_calls"
    assert any(a["action"] == "forced_final_completion" for a in audit)
