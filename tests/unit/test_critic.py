"""Unit smoke for :mod:`lab.bodies.critic` — body loads, MIPRO-compiled
instruction is wired in, and the parser recovers a structured Critique
from a mocked ``run_agent`` response.

Does NOT make any LLM call: ``run_agent`` and ``get_settings`` are
monkeypatched so the test runs in seconds with no network.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lab.bodies.critic import COMPILED_INSTRUCTION, Critique, critique
from lab.bodies.critic.critic import (
    _final_assistant,
    _parse_critique,
    _parse_verdict_token,
    _serialize_inputs,
)
from lab.bodies.critic.prompts import (
    OUTPUT_FORMAT_SUFFIX,
    VALID_VERDICTS,
)
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    """Stand-in for :class:`lab.core.settings.Settings`.

    Only the attributes the critic body actually reads need to be set;
    everything else can be ``None`` because ``run_agent`` is patched out.
    """

    litellm_key = "test-key"
    code_root = Path("/tmp/never-used")


def _mk(text: str, *, stop: str = "stop") -> AgentResult:
    """Build a minimal :class:`AgentResult` with a single assistant turn."""
    return AgentResult(
        messages=[{"role": "assistant", "content": text}],
        tool_calls=0,
        tool_results=[],
        stop_reason=stop,
    )


# ---------------------------------------------------------------------------
# Compiled instruction provenance.
# ---------------------------------------------------------------------------


def test_compiled_instruction_is_nonempty_string() -> None:
    """The MIPRO-compiled instruction must be wired in verbatim."""
    assert isinstance(COMPILED_INSTRUCTION, str)
    assert len(COMPILED_INSTRUCTION) > 100  # full string is ~670 chars
    # Sentinels from the actual compiled prompt — if these regress the
    # body was hand-edited or pointed at a different artifact.
    assert "strict fact-checker" in COMPILED_INSTRUCTION
    assert "grounded" in COMPILED_INSTRUCTION
    assert "unverified" in COMPILED_INSTRUCTION
    assert "rejected" in COMPILED_INSTRUCTION


def test_valid_verdicts_match_dspy_signature() -> None:
    """The three-token verdict set must match the dspy_compile_target
    ``VerifierSignature.verdict`` ``desc`` exactly."""
    assert frozenset({"grounded", "unverified", "rejected"}) == VALID_VERDICTS


def test_output_format_suffix_names_the_three_prefixes() -> None:
    """The parser depends on the prompt telling the model to emit
    ``Reasoning:``/``Verdict:``/``Reason:`` prefixes."""
    assert "Verdict:" in OUTPUT_FORMAT_SUFFIX
    assert "Reason:" in OUTPUT_FORMAT_SUFFIX
    assert "Reasoning:" in OUTPUT_FORMAT_SUFFIX


# ---------------------------------------------------------------------------
# Parser unit tests.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        ("grounded", "grounded"),
        ("Grounded", "grounded"),
        ("GROUNDED.", "grounded"),
        ('"unverified"', "unverified"),
        ("rejected,", "rejected"),
        ("groun", ""),
        ("", ""),
        ("nonsense", ""),
    ],
)
def test_parse_verdict_token_normalizes(token: str, expected: str) -> None:
    assert _parse_verdict_token(token) == expected


def test_parse_critique_happy_path() -> None:
    raw = (
        "Reasoning: The answer claims X but the citations only cover Y.\n"
        "Verdict: rejected\n"
        "Reason: Citations do not support the claim."
    )
    verdict, reason = _parse_critique(raw)
    assert verdict == "rejected"
    assert "do not support" in reason


def test_parse_critique_tolerates_markdown_emphasis() -> None:
    raw = "Reasoning: ok\n**Verdict:** grounded\n**Reason:** All claims supported."
    verdict, reason = _parse_critique(raw)
    assert verdict == "grounded"
    assert reason == "All claims supported."


def test_parse_critique_picks_first_valid_token_on_hedge() -> None:
    """Models sometimes hedge as ``grounded | unverified`` — first wins."""
    raw = "Reasoning: mixed\nVerdict: grounded | unverified\nReason: borderline"
    verdict, _ = _parse_critique(raw)
    assert verdict == "grounded"


def test_parse_critique_empty_on_garbage() -> None:
    verdict, reason = _parse_critique("the model rambled without prefixes")
    assert verdict == ""
    assert reason == ""


def test_parse_critique_empty_on_empty_input() -> None:
    assert _parse_critique("") == ("", "")


# ---------------------------------------------------------------------------
# _final_assistant edge cases — mirror the verifier / commit_msg helper.
# ---------------------------------------------------------------------------


def test_final_assistant_returns_last_terminal_message() -> None:
    res = AgentResult(
        messages=[
            {"role": "user", "content": "?"},
            {"role": "assistant", "content": "intermediate", "tool_calls": [{}]},
            {"role": "assistant", "content": "final"},
        ],
        tool_calls=1,
        tool_results=[],
        stop_reason="stop",
    )
    assert _final_assistant(res) == "final"


def test_final_assistant_falls_back_when_only_tool_call_messages() -> None:
    """If every assistant message carries tool_calls (max_turns hit), the
    fallback path returns the last content text regardless."""
    res = AgentResult(
        messages=[
            {"role": "assistant", "content": "draft only", "tool_calls": [{}]},
        ],
        tool_calls=1,
        tool_results=[],
        stop_reason="max_turns",
    )
    assert _final_assistant(res) == "draft only"


def test_final_assistant_empty_on_no_assistant_messages() -> None:
    res = AgentResult(
        messages=[{"role": "user", "content": "?"}],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )
    assert _final_assistant(res) == ""


# ---------------------------------------------------------------------------
# _serialize_inputs — list vs string citations.
# ---------------------------------------------------------------------------


def test_serialize_inputs_list_citations() -> None:
    txt = _serialize_inputs(
        question="Q?",
        answer="A.",
        citations=["https://a.example", "https://b.example"],
    )
    assert "Question:\nQ?" in txt
    assert "Answer:\nA." in txt
    assert "- https://a.example" in txt
    assert "- https://b.example" in txt


def test_serialize_inputs_empty_citations_says_none() -> None:
    txt = _serialize_inputs(question="Q?", answer="A.", citations=[])
    assert "Citations:\n(none)" in txt


def test_serialize_inputs_string_citations_pass_through() -> None:
    txt = _serialize_inputs(question="Q?", answer="A.", citations="raw block")
    assert "Citations:\nraw block" in txt


# ---------------------------------------------------------------------------
# End-to-end body call with run_agent patched.
# ---------------------------------------------------------------------------


def test_critique_happy_path_parses_verdict(monkeypatch: pytest.MonkeyPatch) -> None:
    """End-to-end smoke: mocked LLM emits a well-formed response, the
    body returns a Critique with the parsed verdict + reason and the
    raw model output. No LLM call is made."""
    captured: dict[str, Any] = {}

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured.update(kwargs)
        return _mk(
            "Reasoning: The citations corroborate the answer.\n"
            "Verdict: grounded\n"
            "Reason: All key claims appear in the citations."
        )

    monkeypatch.setattr("lab.bodies.critic.critic.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.critic.critic.run_agent", _fake_run_agent)

    out = critique(
        question="What did the paper conclude?",
        answer="They concluded MIPRO lifted critique precision to 1.0.",
        citations=["https://example.com/exp-043"],
    )

    assert isinstance(out, Critique)
    assert out.verdict == "grounded"
    assert "All key claims" in out.reason
    assert out.raw.startswith("Reasoning:")
    assert out.stop == "stop"

    # The compiled instruction must reach the LAR as the system prompt.
    assert "strict fact-checker" in str(captured["system"])
    # The actor label must match what the registry tracks.
    assert captured["actor"] == "critic"
    # Closed-book contract — no tools wired in.
    assert captured["tools"] == []
    # The user payload mirrors the DSPy ChainOfThought input prefixes.
    user_text = str(captured["user"])
    assert "Question:\nWhat did the paper conclude?" in user_text
    assert "Answer:\nThey concluded" in user_text


def test_critique_unparseable_verdict_returns_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the model ignores the format, verdict='' and reason=''. The
    raw text is still surfaced so callers can re-parse."""

    def _fake_run_agent(**_: Any) -> AgentResult:
        return _mk("model went off-format and rambled")

    monkeypatch.setattr("lab.bodies.critic.critic.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.critic.critic.run_agent", _fake_run_agent)

    out = critique(question="Q?", answer="A.", citations="")
    assert out.verdict == ""
    assert out.reason == ""
    assert "off-format" in out.raw


def test_critique_passes_through_litellm_key_override(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Explicit ``litellm_key`` should win over the settings default."""
    captured: dict[str, Any] = {}

    def _fake_run_agent(**kwargs: Any) -> AgentResult:
        captured.update(kwargs)
        return _mk("Reasoning: ok\nVerdict: unverified\nReason: no citations given")

    monkeypatch.setattr("lab.bodies.critic.critic.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.critic.critic.run_agent", _fake_run_agent)

    out = critique(question="Q?", answer="A.", litellm_key="caller-supplied")
    assert out.verdict == "unverified"
    assert captured["litellm_key"] == "caller-supplied"


# ---------------------------------------------------------------------------
# Registry — critic must be declared verification-REQUIRED.
# ---------------------------------------------------------------------------


def test_critic_registered_with_verification_required() -> None:
    """ADR-014 amendment: bodies that emit claims default to REQUIRED.
    The critic IS a verifier role — it emits ``verdict`` claims about
    other bodies' answers — so it lands as REQUIRED with no rationale."""
    from lab.bodies._verification_registry import BODY_VERIFICATION
    from lab.platform.body_metadata import BodyVerification

    assert "critic" in BODY_VERIFICATION
    meta = BODY_VERIFICATION["critic"]
    assert meta.name == "critic"
    assert meta.verification is BodyVerification.REQUIRED
