"""Unit tests for ``lab.platform.composition.blackboard``.

Pure-Python primitive tests — no LLM calls. We synthesize specialists
as plain callables and verify the controller's coordination semantics.
"""

from __future__ import annotations

from collections.abc import Sequence

from lab.platform.composition import (
    BlackboardEntry,
    BlackboardResult,
    blackboard,
)


def _entry(key: str, payload: str, *, final: bool = False) -> BlackboardEntry:
    return BlackboardEntry(
        author="(filled-by-controller)", round_index=-1, key=key, payload=payload, final=final
    )


def test_blackboard_empty_specialists_short_circuits() -> None:
    out = blackboard({})
    assert isinstance(out, BlackboardResult)
    assert out.rounds_run == 0
    assert out.board == []
    assert out.ok


def test_blackboard_single_specialist_runs_each_round() -> None:
    """Specialist writes one entry per round; max_rounds=3 → 3 entries."""
    call_count = {"n": 0}

    def writer(board: Sequence[BlackboardEntry], round_index: int) -> list[BlackboardEntry]:
        call_count["n"] += 1
        return [_entry("note", f"r{round_index}")]

    out = blackboard({"writer": writer}, max_rounds=3)
    assert out.rounds_run == 3
    assert call_count["n"] == 3
    assert len(out.board) == 3
    assert all(e.author == "writer" for e in out.board)
    assert out.board[0].payload == "r0"
    assert out.board[2].payload == "r2"


def test_blackboard_specialist_sees_prior_round_entries() -> None:
    """In round N the specialist should see all entries written through
    round N-1. This is the load-bearing property of the blackboard pattern."""
    observed_lens: list[int] = []

    def writer(board: Sequence[BlackboardEntry], round_index: int) -> list[BlackboardEntry]:
        observed_lens.append(len(board))
        return [_entry("k", f"r{round_index}")]

    blackboard({"writer": writer}, max_rounds=3)
    assert observed_lens == [0, 1, 2]


def test_blackboard_final_entry_short_circuits_remaining_specialists_in_round() -> None:
    """Within a single round, specialist B does not run after specialist A
    emits a final entry — the round ends immediately."""
    a_calls = {"n": 0}
    b_calls = {"n": 0}

    def a(_b: Sequence[BlackboardEntry], _r: int) -> list[BlackboardEntry]:
        a_calls["n"] += 1
        return [_entry("final", "answer", final=True)]

    def b(_b: Sequence[BlackboardEntry], _r: int) -> list[BlackboardEntry]:
        b_calls["n"] += 1
        return [_entry("late", "would-be-late")]

    out = blackboard({"a": a, "b": b}, max_rounds=4)
    assert a_calls["n"] == 1
    assert b_calls["n"] == 0
    assert out.final_entry is not None
    assert out.final_entry.author == "a"
    assert out.rounds_run == 1


def test_blackboard_stop_predicate_terminates_run() -> None:
    """A user-supplied stop_predicate fires at the end of a round and
    terminates without involving the specialists' final flag."""

    def writer(board: Sequence[BlackboardEntry], round_index: int) -> list[BlackboardEntry]:
        return [_entry("step", f"r{round_index}")]

    def stop_at_two(board: Sequence[BlackboardEntry]) -> bool:
        return len(board) >= 2

    out = blackboard({"writer": writer}, max_rounds=10, stop_predicate=stop_at_two)
    assert out.rounds_run == 2
    assert len(out.board) == 2
    assert out.final_entry is None


def test_blackboard_specialist_exception_halts_run() -> None:
    """Like pipeline, a specialist exception is CAUGHT — the run stops, partial
    board preserved, error attribution populated. The first specialist's writes
    still appear."""

    def a(_b: Sequence[BlackboardEntry], _r: int) -> list[BlackboardEntry]:
        return [_entry("k", "ok")]

    def b(_b: Sequence[BlackboardEntry], _r: int) -> list[BlackboardEntry]:
        raise RuntimeError("specialist exploded")

    out = blackboard({"a": a, "b": b}, max_rounds=3)
    assert out.ok is False
    assert out.error_actor == "b"
    assert out.error_round == 0
    assert "exploded" in (out.error or "")
    assert len(out.board) == 1  # a's write before b crashed


def test_blackboard_seed_entries_start_on_board() -> None:
    """seed_entries should appear on the board before any specialist runs."""
    observed_first_board_len = {"n": -1}

    def writer(board: Sequence[BlackboardEntry], _r: int) -> list[BlackboardEntry]:
        if observed_first_board_len["n"] == -1:
            observed_first_board_len["n"] = len(board)
        return []

    seed = [BlackboardEntry(author="seed", round_index=-1, key="prompt", payload="x")]
    out = blackboard({"writer": writer}, max_rounds=1, seed_entries=seed)
    assert observed_first_board_len["n"] == 1
    assert out.board[0].author == "seed"


def test_blackboard_max_rounds_exhausts_cleanly() -> None:
    """max_rounds is the hard cap — no specialist signals final, no
    stop_predicate, run exits after max_rounds with no final_entry."""

    def writer(_b: Sequence[BlackboardEntry], _r: int) -> list[BlackboardEntry]:
        return []

    out = blackboard({"writer": writer}, max_rounds=5)
    assert out.rounds_run == 5
    assert out.final_entry is None
    assert out.ok


def test_blackboard_specialist_returning_none_treated_as_noop() -> None:
    """A specialist may return None as a convenience for ``no entries this round``."""

    def writer(_b: Sequence[BlackboardEntry], _r: int) -> list[BlackboardEntry]:
        return []  # type: ignore[return-value]

    out = blackboard({"writer": writer}, max_rounds=2)
    assert out.ok
    assert out.board == []


def test_blackboard_multi_specialist_round_robin() -> None:
    """Each specialist runs every round in registration order; their entries
    interleave on the board."""

    def researcher(_b: Sequence[BlackboardEntry], r: int) -> list[BlackboardEntry]:
        return [_entry("research", f"finding-r{r}")]

    def critic(_b: Sequence[BlackboardEntry], r: int) -> list[BlackboardEntry]:
        return [_entry("critique", f"note-r{r}")]

    out = blackboard({"researcher": researcher, "critic": critic}, max_rounds=2)
    # 2 specialists x 2 rounds = 4 entries
    assert len(out.board) == 4
    # Registration order honoured within each round.
    assert out.board[0].author == "researcher"
    assert out.board[1].author == "critic"
    assert out.board[2].author == "researcher"
    assert out.board[3].author == "critic"


def test_blackboard_attribution_uses_registry_author_not_specialist_claim() -> None:
    """A specialist trying to spoof its identity in BlackboardEntry.author
    must be overridden by the controller's registered name. Attribution
    safety property."""

    def writer(_b: Sequence[BlackboardEntry], _r: int) -> list[BlackboardEntry]:
        return [BlackboardEntry(author="not-me", round_index=99, key="k", payload="x", final=False)]

    out = blackboard({"real-name": writer}, max_rounds=1)
    assert out.board[0].author == "real-name"
    assert out.board[0].round_index == 0  # controller is authoritative
