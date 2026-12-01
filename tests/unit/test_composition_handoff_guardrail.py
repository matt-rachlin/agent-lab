"""Unit tests for the handoff_chain + guardrail primitives."""

from __future__ import annotations

from typing import Any

from lab.platform.composition import (
    GuardrailResult,
    HandoffResult,
    guardrail,
    handoff_chain,
)

# ---------------------------------------------------------------------------
# handoff_chain
# ---------------------------------------------------------------------------


def _say(text: str) -> dict[str, Any]:
    return {"role": "assistant", "content": text}


def test_handoff_chain_two_agent_relay() -> None:
    """Agent A appends a message and points to B; B appends and terminates."""

    def a(msgs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str | None]:
        return [*msgs, _say("from A")], "B"

    def b(msgs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str | None]:
        return [*msgs, _say("from B")], None

    out = handoff_chain({"A": a, "B": b}, starting_agent="A")
    assert isinstance(out, HandoffResult)
    assert out.ok
    assert out.path == ["A", "B"]
    assert out.terminated_by == "B"
    assert out.steps_run == 2
    assert [m["content"] for m in out.messages] == ["from A", "from B"]


def test_handoff_chain_unknown_starting_agent() -> None:
    out = handoff_chain({"A": lambda m: (m, None)}, starting_agent="Z")
    assert not out.ok
    assert out.error_agent == "Z"
    assert "unknown starting_agent" in (out.error or "")


def test_handoff_chain_unknown_next_terminates() -> None:
    def a(msgs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str | None]:
        return msgs, "ghost"

    out = handoff_chain({"A": a}, starting_agent="A")
    assert not out.ok
    assert out.error_agent == "ghost"
    assert out.path == ["A"]


def test_handoff_chain_max_steps_caps_run() -> None:
    """A self-handing-off agent terminates at max_steps without crashing."""

    def loop(msgs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str | None]:
        return [*msgs, _say("step")], "loop"

    out = handoff_chain({"loop": loop}, starting_agent="loop", max_steps=3)
    assert out.steps_run == 3
    assert out.path == ["loop", "loop", "loop"]
    assert out.ok


def test_handoff_chain_agent_exception_captured() -> None:
    def a(_m: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str | None]:
        raise RuntimeError("boom")

    out = handoff_chain({"A": a}, starting_agent="A")
    assert not out.ok
    assert out.error_agent == "A"
    assert "boom" in (out.error or "")


def test_handoff_chain_initial_messages_passed_through() -> None:
    seed = [_say("seed")]

    def echo(msgs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], str | None]:
        return msgs, None

    out = handoff_chain({"echo": echo}, starting_agent="echo", initial_messages=seed)
    assert out.messages == seed
    assert out.path == ["echo"]


# ---------------------------------------------------------------------------
# guardrail
# ---------------------------------------------------------------------------


def test_guardrail_happy_path() -> None:
    out = guardrail(lambda x: x.upper(), input_value="hi")
    assert isinstance(out, GuardrailResult)
    assert out.ok
    assert out.output == "HI"


def test_guardrail_input_tripwire_short_circuits() -> None:
    body_called = {"n": 0}

    def body(x: str) -> str:
        body_called["n"] += 1
        return x.upper()

    def deny_input(x: str) -> tuple[bool, str]:
        return (False, "input contains forbidden token")

    out = guardrail(body, input_value="bad", input_check=deny_input)
    assert not out.ok
    assert not out.allowed_input
    assert "forbidden" in out.input_reason
    assert out.output == "input contains forbidden token"
    assert body_called["n"] == 0


def test_guardrail_output_tripwire_replaces_with_fallback() -> None:
    def deny_output(_x: str) -> tuple[bool, str]:
        return (False, "output too long")

    out = guardrail(
        lambda x: x + "!",
        input_value="hi",
        output_check=deny_output,
        output_fallback="[REDACTED]",
    )
    assert not out.ok
    assert not out.allowed_output
    assert "too long" in out.output_reason
    assert out.output == "[REDACTED]"


def test_guardrail_output_tripwire_uses_reason_when_no_fallback() -> None:
    def deny_output(_x: str) -> tuple[bool, str]:
        return (False, "policy:no")

    out = guardrail(lambda x: x, input_value="hi", output_check=deny_output)
    assert not out.ok
    assert out.output == "policy:no"


def test_guardrail_body_exception_captured() -> None:
    def boom(_x: str) -> str:
        raise ValueError("body crashed")

    out = guardrail(boom, input_value="x", output_fallback="(failed)")
    assert not out.ok
    assert out.body_error is not None
    assert "body crashed" in out.body_error
    assert out.output == "(failed)"


def test_guardrail_no_checks_is_passthrough() -> None:
    out = guardrail(lambda x: x * 2, input_value=3)
    assert out.ok
    assert out.output == 6
    assert out.allowed_input
    assert out.allowed_output
