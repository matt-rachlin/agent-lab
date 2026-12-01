"""Unit tests for the tree_search body (Phase 2, LATS/ToT).

Pattern matches the other body tests: monkeypatch ``run_agent`` at the
body's import site, plug in a deterministic mock scorer, and assert on
selection / budget / strategy behavior."""

from __future__ import annotations

from typing import Any

import pytest

from lab.bodies._archive.tree_search.body import (
    Node,
    SearchResult,
    TreeSearchConfig,
    _select_frontier,
    tree_search,
)
from lab.platform.agent_runtime import AgentResult


class _FakeSettings:
    litellm_key = "k"


def _mk(text: str) -> AgentResult:
    return AgentResult(
        messages=[{"role": "assistant", "content": text}],
        tool_calls=0,
        tool_results=[],
        stop_reason="stop",
    )


def _mk_run_agent(prefix: str = "thought") -> Any:
    """A run_agent stand-in that emits a unique thought per call.

    The counter is captured in the closure so successive calls yield
    "thought-1", "thought-2", etc. — that lets tests map thoughts back
    to a scoring policy deterministically.
    """
    counter = {"n": 0}

    def _fake(**kwargs: Any) -> AgentResult:
        counter["n"] += 1
        return _mk(f"{prefix}-{counter['n']}")

    return _fake, counter


# ---------------------------------------------------------------------------
# helper unit tests
# ---------------------------------------------------------------------------


def test_select_frontier_best_first_picks_top_one() -> None:
    candidates = [
        Node(thought="a", value=0.2),
        Node(thought="b", value=0.9),
        Node(thought="c", value=0.5),
    ]
    sel = _select_frontier(
        candidates, prune_threshold=0.3, expand_strategy="best_first", beam_width=2
    )
    assert len(sel) == 1
    assert sel[0].thought == "b"


def test_select_frontier_beam_keeps_topk() -> None:
    candidates = [
        Node(thought="a", value=0.4),
        Node(thought="b", value=0.9),
        Node(thought="c", value=0.6),
        Node(thought="d", value=0.7),
    ]
    sel = _select_frontier(candidates, prune_threshold=0.3, expand_strategy="beam", beam_width=2)
    assert [s.thought for s in sel] == ["b", "d"]


def test_select_frontier_prunes_below_threshold_and_unscored() -> None:
    candidates = [
        Node(thought="below", value=0.1),
        Node(thought="unscored", value=None),
        Node(thought="ok", value=0.5),
    ]
    sel = _select_frontier(candidates, prune_threshold=0.3, expand_strategy="beam", beam_width=5)
    assert [s.thought for s in sel] == ["ok"]


# ---------------------------------------------------------------------------
# end-to-end tests
# ---------------------------------------------------------------------------


def test_tree_search_picks_highest_scoring_leaf(monkeypatch: pytest.MonkeyPatch) -> None:
    """The branch the mocked scorer rewards highest must be the best_leaf."""
    fake_run, _counter = _mk_run_agent()
    monkeypatch.setattr("lab.bodies.tree_search.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.tree_search.body.run_agent", fake_run)

    # Score the second emitted thought ("thought-2") highest. With
    # branch_factor=3 + best_first + max_steps=1, the three candidates are
    # thought-1 / thought-2 / thought-3 and thought-2 should win.
    score_map = {"thought-1": 0.4, "thought-2": 0.95, "thought-3": 0.6}

    def scorer(t: str) -> float:
        return score_map.get(t, 0.0)

    cfg = TreeSearchConfig(max_steps=1, branch_factor=3, verifier_budget=10, prune_threshold=0.3)
    out = tree_search(question="Q", config=cfg, model="m", verifier_call=scorer)

    assert isinstance(out, SearchResult)
    assert out.best_leaf.thought == "thought-2"
    assert out.best_leaf.value == pytest.approx(0.95)
    # Trajectory is root → best_leaf (2 nodes for a 1-step search).
    assert len(out.trajectory) == 2
    assert out.trajectory[0].thought == "Q"
    assert out.num_expansions == 3
    assert out.num_verifier_calls == 3


def test_tree_search_respects_verifier_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """num_verifier_calls must NOT exceed verifier_budget even with many leaves."""
    fake_run, _counter = _mk_run_agent()
    monkeypatch.setattr("lab.bodies.tree_search.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.tree_search.body.run_agent", fake_run)

    calls = {"n": 0}

    def scorer(_t: str) -> float:
        calls["n"] += 1
        return 0.9  # always above prune_threshold

    cfg = TreeSearchConfig(
        max_steps=5,
        branch_factor=4,
        verifier_budget=3,  # tight cap
        prune_threshold=0.3,
        expand_strategy="best_first",
    )
    out = tree_search(question="Q", config=cfg, model="m", verifier_call=scorer)

    assert out.num_verifier_calls == 3
    assert calls["n"] == 3


def test_tree_search_beam_keeps_multiple_branches_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With beam_width=2 across 2 steps and branch_factor=2, both top branches
    from step 1 must be expanded in step 2 (= 4 expansions in step 2)."""
    fake_run, counter = _mk_run_agent()
    monkeypatch.setattr("lab.bodies.tree_search.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.tree_search.body.run_agent", fake_run)

    # Score later thoughts higher so the deeper (step-2) leaves win
    # the best-leaf race. All scores stay above prune_threshold so beam
    # carries both step-1 leaves into step 2.
    def scorer(t: str) -> float:
        n = int(t.rsplit("-", 1)[1])
        return 0.4 + 0.05 * n

    cfg = TreeSearchConfig(
        max_steps=2,
        branch_factor=2,
        verifier_budget=20,
        prune_threshold=0.3,
        expand_strategy="beam",
        beam_width=2,
    )
    out = tree_search(question="Q", config=cfg, model="m", verifier_call=scorer)

    # Step 1: 1 leaf * 2 = 2 expansions. Step 2: 2 leaves * 2 = 4 expansions.
    assert counter["n"] == 6
    assert out.num_expansions == 6
    # Best leaf must be at depth 2 (beam carried two branches deeper).
    assert out.best_leaf.depth == 2


def test_tree_search_empty_frontier_early_exit(monkeypatch: pytest.MonkeyPatch) -> None:
    """If every initial expansion scores below prune_threshold, the next
    frontier is empty and the loop exits without crashing. best_leaf falls
    back to the root."""
    fake_run, _counter = _mk_run_agent()
    monkeypatch.setattr("lab.bodies.tree_search.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.tree_search.body.run_agent", fake_run)

    def scorer(_t: str) -> float:
        return 0.05  # always pruned

    cfg = TreeSearchConfig(
        max_steps=3,
        branch_factor=2,
        verifier_budget=10,
        prune_threshold=0.3,
    )
    out = tree_search(question="Q", config=cfg, model="m", verifier_call=scorer)

    # Only step 1's expansions ran (2); step 2 sees an empty frontier and exits.
    assert out.num_expansions == 2
    assert out.num_verifier_calls == 2
    # Best leaf is still one of the (low-scoring) children — they were
    # observed, just not carried forward. Or, if all were filtered out, the
    # root. Accept either: the contract is "doesn't crash".
    assert out.best_leaf is not None
    assert out.trajectory[0].thought == "Q"


def test_tree_search_zero_branch_factor_handled(monkeypatch: pytest.MonkeyPatch) -> None:
    """branch_factor coerced to at least 1; search still terminates."""
    fake_run, _counter = _mk_run_agent()
    monkeypatch.setattr("lab.bodies.tree_search.body.get_settings", _FakeSettings)
    monkeypatch.setattr("lab.bodies.tree_search.body.run_agent", fake_run)

    cfg = TreeSearchConfig(
        max_steps=1,
        branch_factor=0,  # coerced to 1
        verifier_budget=5,
        prune_threshold=0.3,
    )
    out = tree_search(question="Q", config=cfg, model="m", verifier_call=lambda _t: 0.7)
    assert out.num_expansions == 1
    assert out.num_verifier_calls == 1
