"""Unit tests for the ``prior_memory`` kwarg convention across claim-emitting bodies.

Defined in ``lab.bodies._episodic_types`` (2026-06-19 rollout). For each
migrated body these tests prove:

* ``prior_memory=None`` is byte-identical to the pre-convention prompt
  shape — the body emits the same user prompt to its first stage.
* ``prior_memory=<list>`` prepends the standard preamble to the first-stage
  user prompt, and the rest of the prompt structure is preserved.

Covers ``plan_then_execute`` (planner stage) and ``chain_of_verification``
(writer stage). (``self_discover`` coverage removed 2026-07-04 — archived,
ADR-055.)

Strategy: monkeypatch ``run_agent`` inside each body's module and record
the ``user=`` arg of every call. We never make an LLM request.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies._episodic_types import (
    PriorMemory,
    format_prior_memory_preamble,
)
from lab.platform.agent_runtime import AgentResult
from lab.platform.memory_store import EpisodicEntry


def _mk_ok(text: str = "ok") -> AgentResult:
    return AgentResult(
        messages=[{"role": "assistant", "content": text}],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )


def _sample_memories() -> list[EpisodicEntry]:
    return [
        EpisodicEntry(
            agent="planner_x",
            role="observation",
            content="prior fact about widgets",
        ),
        EpisodicEntry(
            agent="planner_x",
            role="reflection",
            content="prior reflection on widgets",
        ),
    ]


# --- preamble formatter shape ------------------------------------------- #


def test_preamble_empty_for_none() -> None:
    assert format_prior_memory_preamble(None) == ""


def test_preamble_empty_for_empty_list() -> None:
    assert format_prior_memory_preamble([]) == ""


def test_preamble_renders_role_labels_and_indexes() -> None:
    out = format_prior_memory_preamble(_sample_memories())
    assert out.startswith("Prior relevant experience (from episodic memory):\n")
    assert "[1] (role=observation) prior fact about widgets" in out
    assert "[2] (role=reflection) prior reflection on widgets" in out
    # Trailing blank-line separator before the live task.
    assert out.endswith("\n")


def test_preamble_indents_multi_line_content() -> None:
    multi = [
        EpisodicEntry(
            agent="a",
            role="observation",
            content="line one\nline two\nline three",
        )
    ]
    out = format_prior_memory_preamble(multi)
    # Continuation lines indented to 4 spaces so memory boundaries are visible.
    assert "[1] (role=observation) line one\n    line two\n    line three" in out


# --- plan_then_execute -------------------------------------------------- #


class _FakeSettings:
    litellm_key = "k"


@pytest.fixture
def patch_pte_run_agent(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Capture every run_agent call inside plan_then_execute."""
    calls: list[dict[str, Any]] = []

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        calls.append(kwargs)
        # Planner: return a parseable JSON plan with 1 step so the
        # executor + synthesizer paths exercise too.
        actor = kwargs.get("actor", "")
        if actor == "plan_then_execute_planner":
            return _mk_ok('{"steps": [{"id": "s1", "instruction": "do X"}]}')
        return _mk_ok("result")

    monkeypatch.setattr("lab.bodies.plan_then_execute.body.run_agent", _fake_run_agent)
    monkeypatch.setattr("lab.bodies.plan_then_execute.body.get_settings", _FakeSettings)
    return calls


def test_plan_then_execute_none_prior_is_byte_identical(
    patch_pte_run_agent: list[dict[str, Any]],
) -> None:
    from lab.bodies.plan_then_execute.body import plan_then_execute

    plan_then_execute(task="solve widgets", prior_memory=None)
    planner_call = next(c for c in patch_pte_run_agent if c["actor"] == "plan_then_execute_planner")
    assert planner_call["user"] == "Task:\nsolve widgets\n\nReturn the JSON plan."
    assert "Prior relevant experience" not in planner_call["user"]


def test_plan_then_execute_injects_preamble_into_planner(
    patch_pte_run_agent: list[dict[str, Any]],
) -> None:
    from lab.bodies.plan_then_execute.body import plan_then_execute

    memories: PriorMemory = _sample_memories()
    plan_then_execute(task="solve widgets", prior_memory=memories)
    planner_call = next(c for c in patch_pte_run_agent if c["actor"] == "plan_then_execute_planner")
    user = planner_call["user"]
    # Preamble lands first, original prompt structure preserved below it.
    assert user.startswith("Prior relevant experience (from episodic memory):")
    assert "prior fact about widgets" in user
    assert "Task:\nsolve widgets\n\nReturn the JSON plan." in user
    # Preamble precedes the live task — order matters for prompt.
    assert user.index("prior fact about widgets") < user.index("solve widgets")
    # Executor + synthesizer are NOT seeded with the preamble.
    other_calls = [c for c in patch_pte_run_agent if c["actor"] != "plan_then_execute_planner"]
    for c in other_calls:
        assert "Prior relevant experience" not in c.get("user", "")


# --- chain_of_verification --------------------------------------------- #


@pytest.fixture
def patch_cove_run_agent(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        calls.append(kwargs)
        actor = kwargs.get("actor", "")
        if actor == "cove_planner":
            # Empty question list keeps the body off the verifier
            # fan-out path; reviser runs over no Q/A.
            return _mk_ok('{"questions": []}')
        return _mk_ok("draft answer")

    monkeypatch.setattr("lab.bodies.chain_of_verification.body.run_agent", _fake_run_agent)
    monkeypatch.setattr(
        "lab.bodies.chain_of_verification.body.get_settings",
        _FakeSettings,
    )
    return calls


def test_cove_none_prior_is_byte_identical(
    patch_cove_run_agent: list[dict[str, Any]],
) -> None:
    from lab.bodies.chain_of_verification.body import chain_of_verification

    chain_of_verification(question="who founded X?", prior_memory=None)
    writer_call = next(c for c in patch_cove_run_agent if c["actor"] == "cove_writer")
    assert writer_call["user"] == "who founded X?"
    assert "Prior relevant experience" not in writer_call["user"]


def test_cove_injects_preamble_into_writer(
    patch_cove_run_agent: list[dict[str, Any]],
) -> None:
    from lab.bodies.chain_of_verification.body import chain_of_verification

    memories: PriorMemory = _sample_memories()
    chain_of_verification(question="who founded X?", prior_memory=memories)
    writer_call = next(c for c in patch_cove_run_agent if c["actor"] == "cove_writer")
    user = writer_call["user"]
    assert user.startswith("Prior relevant experience (from episodic memory):")
    assert "prior fact about widgets" in user
    assert "who founded X?" in user
    assert user.index("prior fact about widgets") < user.index("who founded X?")
    # Planner / verifier / reviser do NOT see the preamble — verification
    # must remain a fresh look.
    non_writer = [c for c in patch_cove_run_agent if c["actor"] != "cove_writer"]
    for c in non_writer:
        assert "Prior relevant experience" not in c.get("user", "")
