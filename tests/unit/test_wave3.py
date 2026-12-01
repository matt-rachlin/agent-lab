"""Unit tests for wave-3 changes: explore_then_verify primitive,
cross-family judge helper. (constitutional was archived 2026-07-04 — ADR-055.)"""

from __future__ import annotations

from typing import Any

from lab.eval._judge_family import _family, pick_cross_family_judge
from lab.platform.agent_runtime import AgentResult
from lab.platform.composition import (
    ExploreVerifyResult,
    explore_then_verify,
)


class _FakeSettings:
    litellm_key = "k"


def _mk(text: str) -> AgentResult:
    return AgentResult(
        messages=[{"role": "assistant", "content": text}],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )


# ---------------------------------------------------------------------------
# explore_then_verify
# ---------------------------------------------------------------------------


def test_explore_then_verify_accepts_passing_items() -> None:
    out = explore_then_verify(
        explorer=lambda _: [1, 2, 3, 4],
        verifier=lambda x: (x > 2, "ok" if x > 2 else "below threshold"),
        explorer_input="x",
    )
    assert isinstance(out, ExploreVerifyResult)
    assert out.ok
    assert out.n_candidates == 4
    assert out.n_accepted == 2
    assert out.n_rejected == 2
    assert out.accepted == [3, 4]


def test_explore_then_verify_explorer_error_short_circuits() -> None:
    def boom(_: Any) -> list[Any]:
        raise RuntimeError("explorer crashed")

    out = explore_then_verify(explorer=boom, verifier=lambda x: (True, ""), explorer_input="x")
    assert not out.ok
    assert "explorer crashed" in (out.explorer_error or "")


def test_explore_then_verify_verifier_exception_captured() -> None:
    def crashy_verifier(x: Any) -> tuple[bool, str]:
        if x == 2:
            raise RuntimeError("verifier crashed")
        return (True, "ok")

    out = explore_then_verify(
        explorer=lambda _: [1, 2, 3],
        verifier=crashy_verifier,
        explorer_input="x",
    )
    assert out.ok  # explorer didn't crash
    assert out.n_accepted == 2  # 1 and 3
    assert out.n_errored == 1
    crashed = next(i for i in out.items if i.payload == 2)
    assert crashed.verifier_error is not None


def test_explore_then_verify_tolerates_non_list_explorer_output() -> None:
    out = explore_then_verify(
        explorer=lambda _: "single",  # type: ignore[return-value]
        verifier=lambda x: (True, ""),
        explorer_input="x",
    )
    assert out.n_candidates == 1
    assert out.accepted == ["single"]


# ---------------------------------------------------------------------------
# pick_cross_family_judge (A7)
# ---------------------------------------------------------------------------


def test_pick_cross_family_judge_returns_first_cross_family() -> None:
    """Subject is glm-5.1-cloud (family glm). Candidates: glm, kimi, gpt-oss.
    Should pick kimi as the first cross-family candidate."""
    out = pick_cross_family_judge(
        "glm-5.1-cloud", candidates=["glm-5.1-cloud", "kimi-k2.6-cloud", "gpt-oss-120b-cloud"]
    )
    assert out == "kimi-k2.6-cloud"


def test_pick_cross_family_judge_all_same_family_returns_none() -> None:
    out = pick_cross_family_judge("glm-5.1-cloud", candidates=["glm-4.5-cloud", "glm-5-cloud"])
    assert out is None


def test_pick_cross_family_judge_unknown_subject_raises() -> None:
    """Subject family is unknown — FAIL CLOSED (F-015): refuse, don't guess."""
    import pytest

    from lab.eval._judge_family import UnknownFamilyError

    with pytest.raises(UnknownFamilyError):
        pick_cross_family_judge("unknown-model-zzz", candidates=["kimi-k2.6-cloud"])


def test_pick_cross_family_judge_unknown_candidate_raises() -> None:
    """An unregistered CANDIDATE must not be silently treated as cross-family."""
    import pytest

    from lab.eval._judge_family import UnknownFamilyError

    with pytest.raises(UnknownFamilyError):
        pick_cross_family_judge("glm-5.1-cloud", candidates=["totally-new-alias-x"])


def test_pick_cross_family_judge_empty_candidates_returns_none() -> None:
    assert pick_cross_family_judge("glm-5.1-cloud", candidates=[]) is None


def test_family_helper_recognizes_extended_families() -> None:
    # The cloud-tier extensions landed 2026-06-16 should still resolve.
    assert _family("glm-5.1-cloud") == "glm"
    assert _family("kimi-k2.6-cloud") == "kimi"
    assert _family("deepseek-v4-pro-cloud") == "deepseek"
    assert _family("minimax-m3-cloud") == "minimax"
    assert _family("gpt-oss-120b-cloud") == "gpt-oss"


def test_family_helper_recognizes_current_live_ids() -> None:
    """The families table must cover the live litellm roster so fail-closed
    judging does not reject registered models (audit correctness #12)."""
    assert _family("qwen2.5-coder-32b-q4_k_m") == "qwen"  # bare "qwen" prefix
    assert _family("qwen2-math-7b") == "qwen"
    assert _family("devstral-24b-local") == "mistral"
    assert _family("mathstral-7b") == "mistral"
    assert _family("phi-4-reasoning-14b") == "phi"
    assert _family("phi4") == "phi"
    assert _family("granite4-tiny-h") == "granite"
    assert _family("hermes-4.3-36b") == "hermes"


def test_warn_if_same_family_raises_on_unknown() -> None:
    """Fail closed: an unknown family must REFUSE, not silently pass as
    cross-family (F-015 self-judging regression)."""
    import pytest

    from lab.eval._judge_family import UnknownFamilyError, warn_if_same_family

    with pytest.raises(UnknownFamilyError):
        warn_if_same_family("totally-unregistered-xyz", "glm-5.1-cloud")


def test_warn_if_same_family_warns_on_shared_family() -> None:
    import warnings

    from lab.eval._judge_family import warn_if_same_family

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        warn_if_same_family("qwen3-4b", "qwen2.5-7b-instruct")
    assert any("self-family judging" in str(w.message) for w in caught)


def test_warn_if_same_family_silent_cross_family() -> None:
    import warnings

    from lab.eval._judge_family import warn_if_same_family

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        warn_if_same_family("qwen3-4b", "glm-5.1-cloud")
    assert not caught
