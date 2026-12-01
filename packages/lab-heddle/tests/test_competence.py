"""Per-tool competence scores + the min-competence gate (Wave-4 assurance, roadmap §37).

The headline guarantees, proven end-to-end on REAL tool outcomes (never a proxy):

* **Real outcomes, mined from the trace** — an agent's competence at a tool is folded
  from the interaction trace's ``tool_calls`` (:class:`~lab.heddle.runs.interaction.ToolCall`),
  whose ``ok`` flag IS the ``tool_ok`` / ``tool_err`` split the toolsdk gate records. The
  test drives real interactions through the recorder and mines their tool results.
* **Recency-weighted success rate** — the score weights recent invocations more, so an agent
  that has *started* failing a tool scores down before the window has fully turned over.
* **"Trusted for calendar, not for email-send"** — an agent good at ``fs_read`` and bad at
  ``email_send`` scores high on the first and low on the second; the gate ALLOWS the trusted
  tool and DENIES the low-competence high-stakes one.
* **Conservative warm-up** — an agent/tool pair with no history, or too few samples, is
  *insufficient data* and DENIED — never silently allowed.
* **Durability** — the rolling signal round-trips through the atomic on-disk store, so it
  survives a process restart.

The store is the same per-run gap-free in-memory store the interaction + online-eval suites
use, so the recorder + projection run the identical code path they run on Postgres.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from lab.heddle.runs.competence import (
    CompetenceConfig,
    CompetenceDenied,
    CompetenceSignal,
    CompetenceStore,
    CompetenceTracker,
    CompetenceVerdict,
    Outcome,
    competence_key,
    outcomes_from_events,
    outcomes_from_record,
)
from lab.heddle.runs.events import Event
from lab.heddle.runs.interaction import InteractionTrace, list_interactions

# --------------------------------------------------------------------------- #
# Fixtures — an in-memory served-run log (RunSink + FactStore)
# --------------------------------------------------------------------------- #


@dataclass
class _MemStore:
    """Per-run gap-free in-memory store — RunSink (append_event) + FactStore (replay)."""

    logs: dict[str, list[Event]] = field(default_factory=dict)

    def append_event(self, event: Event) -> Event:
        log = self.logs.setdefault(event.run_id, [])
        stored = event.with_seq(len(log))
        log.append(stored)
        return stored

    def replay(self, run_id: str) -> list[Event]:
        return list(self.logs.get(run_id, []))


@dataclass
class _ReadOnlyView:
    """Wraps a store exposing ONLY replay — the read half the tracker holds."""

    inner: _MemStore

    def replay(self, run_id: str) -> list[Event]:
        return self.inner.replay(run_id)


def _record_tool_interaction(
    store: _MemStore,
    run_id: str,
    iid: str,
    agent: str,
    tool_results: list[tuple[str, bool]],
) -> None:
    """Drive ONE deployed interaction that invokes tools with the given ok/err results.

    ``tool_results`` is a list of ``(tool_name, ok)`` — each is recorded as a real
    ToolRequested→ToolResponded pair on the durable log, exactly as a served run would."""
    trace = InteractionTrace.begin(
        store,
        run_id,
        request="do the thing",
        source=f"worker:{agent}",
        interaction_id=iid,
        agent=agent,
    )
    for tool, ok in tool_results:
        trace.record_tool(
            tool,
            {"q": "x"},
            "ok-result" if ok else "boom",
            ok=ok,
            latency_ms=12.0,
        )
    trace.finish("done")


def _outcome(agent: str, tool: str, ok: bool, i: int) -> Outcome:
    return Outcome(
        agent=agent,
        tool=tool,
        ok=ok,
        at=datetime(2026, 7, 22, tzinfo=UTC) + timedelta(seconds=i),
        interaction_id=f"itx-{i}",
        run_id="r",
    )


# --------------------------------------------------------------------------- #
# 1. mining real tool outcomes from the trace
# --------------------------------------------------------------------------- #


def test_outcomes_mined_from_real_tool_results() -> None:
    store = _MemStore()
    _record_tool_interaction(
        store,
        "run-A",
        "itx-1",
        "assistant",
        [("fs_read", True), ("email_send", False), ("fs_read", True)],
    )
    record = list_interactions(store, "run-A")[0]

    outcomes = outcomes_from_record(record)
    # order preserved (newest-last), agent inherited from the interaction
    assert [(o.tool, o.ok) for o in outcomes] == [
        ("fs_read", True),
        ("email_send", False),
        ("fs_read", True),
    ]
    assert all(o.agent == "assistant" for o in outcomes)

    # same result mining straight from the event log
    from_events = outcomes_from_events(store.replay("run-A"))
    assert [(o.tool, o.ok) for o in from_events] == [(o.tool, o.ok) for o in outcomes]


# --------------------------------------------------------------------------- #
# 2. recency-weighted competence score
# --------------------------------------------------------------------------- #


def test_competence_is_recency_weighted() -> None:
    # decay=1.0 recovers a plain success rate: 3 of 4 ok → 0.75
    flat = CompetenceSignal(agent="a", tool="t", window=10, decay=1.0, min_samples=1)
    for i, ok in enumerate([True, False, True, True]):
        flat.observe(_outcome("a", "t", ok, i))
    assert flat.competence == pytest.approx(0.75)
    assert flat.success_rate_lifetime == pytest.approx(0.75)

    # with decay<1, a RECENT failure weighs more than the same failure long ago.
    recent_fail = CompetenceSignal(agent="a", tool="t", window=10, decay=0.5, min_samples=1)
    for i, ok in enumerate([True, True, True, False]):  # newest = fail
        recent_fail.observe(_outcome("a", "t", ok, i))

    old_fail = CompetenceSignal(agent="a", tool="t", window=10, decay=0.5, min_samples=1)
    for i, ok in enumerate([False, True, True, True]):  # oldest = fail
        old_fail.observe(_outcome("a", "t", ok, i))

    # same 3/4 successes, but the recent failure drags the score down harder.
    assert recent_fail.competence is not None
    assert old_fail.competence is not None
    assert recent_fail.competence < old_fail.competence
    # explicit values: weights newest→oldest are 1, .5, .25, .125 (sum 1.875)
    #   recent_fail ok-weight = .5+.25+.125 = .875 → .875/1.875 ≈ 0.4667
    #   old_fail    ok-weight = 1+.5+.25    = 1.75 → 1.75/1.875 ≈ 0.9333
    assert recent_fail.competence == pytest.approx(0.875 / 1.875)
    assert old_fail.competence == pytest.approx(1.75 / 1.875)


def test_empty_signal_has_no_score() -> None:
    sig = CompetenceSignal(agent="a", tool="t")
    assert sig.competence is None
    assert sig.n_recent == 0
    assert sig.warm is False


# --------------------------------------------------------------------------- #
# 3. durable store round-trip
# --------------------------------------------------------------------------- #


def test_store_roundtrip(tmp_path: Path) -> None:
    store = CompetenceStore(tmp_path / "competence.json")
    sig = CompetenceSignal(agent="assistant", tool="fs_read", window=8, decay=0.9, min_samples=3)
    for i, ok in enumerate([True, True, False, True]):
        sig.observe(_outcome("assistant", "fs_read", ok, i))
    store.save({competence_key("assistant", "fs_read"): sig})

    reloaded = store.load()
    key = competence_key("assistant", "fs_read")
    assert key in reloaded
    restored = reloaded[key]
    assert restored.window == 8
    assert restored.decay == 0.9
    assert restored.min_samples == 3
    assert restored.n_total == 4
    assert restored.n_ok == 3
    assert restored.last_ok is True
    assert list(restored.outcomes) == [True, True, False, True]
    # the score survives the restart byte-for-byte
    assert restored.competence == pytest.approx(sig.competence)


def test_store_missing_and_corrupt_start_empty(tmp_path: Path) -> None:
    assert CompetenceStore(tmp_path / "nope.json").load() == {}
    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("{not json", encoding="utf-8")
    assert CompetenceStore(corrupt).load() == {}


# --------------------------------------------------------------------------- #
# 4. end-to-end: "trusted for calendar, not for email-send"
# --------------------------------------------------------------------------- #


def _tracker(
    tmp_path: Path,
    *,
    window: int = 50,
    decay: float = 1.0,  # flat here so the assertions are exact
    min_samples: int = 5,
    default_floor: float = 0.8,
) -> CompetenceTracker:
    config = CompetenceConfig(
        window=window,
        decay=decay,
        min_samples=min_samples,
        default_floor=default_floor,
    )
    return CompetenceTracker(
        config,
        CompetenceStore(tmp_path / "competence.json"),
        ledger_path=tmp_path / "outcomes.jsonl",
    )


def test_gate_allows_trusted_tool_and_denies_low_competence_high_stakes(tmp_path: Path) -> None:
    store = _MemStore()

    # An agent that is GOOD at fs_read: 8 interactions, all succeed.
    for i in range(8):
        _record_tool_interaction(store, "run-read", f"itx-r{i}", "assistant", [("fs_read", True)])
    # ...and BAD at email_send: 8 interactions, all fail (the high-stakes tool).
    for i in range(8):
        _record_tool_interaction(
            store, "run-mail", f"itx-m{i}", "assistant", [("email_send", False)]
        )

    tracker = _tracker(tmp_path, min_samples=5, default_floor=0.8)
    view = _ReadOnlyView(store)

    # Mine both runs' REAL tool outcomes off-band (no write handle held).
    n = tracker.observe_run(view, "run-read", agent="assistant")
    n += tracker.observe_run(view, "run-mail", agent="assistant")
    assert n == 16

    # The scores reflect reality.
    assert tracker.competence("assistant", "fs_read") == pytest.approx(1.0)
    assert tracker.competence("assistant", "email_send") == pytest.approx(0.0)

    # THE GATE: trusted tool is allowed, low-competence high-stakes tool is denied.
    read_verdict = tracker.require_competence("assistant", "fs_read", floor=0.8)
    mail_verdict = tracker.require_competence("assistant", "email_send", floor=0.8)
    assert isinstance(read_verdict, CompetenceVerdict)
    assert read_verdict.allowed is True
    assert read_verdict.sufficient_data is True
    assert mail_verdict.allowed is False
    assert "< floor" in mail_verdict.reason

    # enforce() raises for the high-stakes tool this agent has not earned...
    with pytest.raises(CompetenceDenied) as exc:
        tracker.enforce("assistant", "email_send", floor=0.8)
    assert "email_send" in str(exc.value)
    # ...and returns the allowing verdict for the trusted one.
    ok = tracker.enforce("assistant", "fs_read", floor=0.8)
    assert ok.allowed is True

    # Durability: the signals survive a fresh tracker over the same file.
    fresh = CompetenceTracker(tracker.config, CompetenceStore(tmp_path / "competence.json"))
    assert fresh.competence("assistant", "fs_read") == pytest.approx(1.0)
    assert fresh.require_competence("assistant", "email_send", floor=0.8).allowed is False

    # The ledger recorded every mined outcome as JSONL evidence.
    ledger_lines = (tmp_path / "outcomes.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(ledger_lines) == 16


# --------------------------------------------------------------------------- #
# 5. conservative warm-up handling
# --------------------------------------------------------------------------- #


def test_warmup_unknown_tool_is_denied_not_silently_allowed(tmp_path: Path) -> None:
    tracker = _tracker(tmp_path, min_samples=5, default_floor=0.8)

    # No history at all → insufficient data → DENY (never silently allowed).
    unknown = tracker.require_competence("assistant", "wire_transfer", floor=0.8)
    assert unknown.allowed is False
    assert unknown.sufficient_data is False
    assert unknown.competence is None
    assert "no competence history" in unknown.reason
    with pytest.raises(CompetenceDenied):
        tracker.enforce("assistant", "wire_transfer", floor=0.8)


def test_warmup_too_few_samples_is_denied_even_when_perfect(tmp_path: Path) -> None:
    store = _MemStore()
    # Only 2 successful invocations — below min_samples=5.
    for i in range(2):
        _record_tool_interaction(store, "run-w", f"itx-w{i}", "assistant", [("fs_read", True)])

    tracker = _tracker(tmp_path, min_samples=5, default_floor=0.8)
    tracker.observe_run(_ReadOnlyView(store), "run-w", agent="assistant")

    # A perfect-but-too-short history is STILL insufficient data → DENY by default.
    verdict = tracker.require_competence("assistant", "fs_read", floor=0.8)
    assert verdict.competence == pytest.approx(1.0)  # the score exists...
    assert verdict.allowed is False  # ...but the gate won't trust 2 samples
    assert verdict.sufficient_data is False
    assert "warm-up" in verdict.reason

    # Opt-in relaxation: a caller may explicitly allow a warming pair on a good score.
    relaxed = tracker.require_competence("assistant", "fs_read", floor=0.8, require_warmup=False)
    assert relaxed.allowed is True


def test_default_floor_used_when_caller_names_none(tmp_path: Path) -> None:
    store = _MemStore()
    # 6 outcomes: 3 ok, 3 fail → flat competence 0.5, below default_floor 0.8.
    pattern = [True, False, True, False, True, False]
    for i, ok in enumerate(pattern):
        _record_tool_interaction(store, "run-h", f"itx-h{i}", "assistant", [("shell_exec", ok)])

    tracker = _tracker(tmp_path, min_samples=5, default_floor=0.8)
    tracker.observe_run(_ReadOnlyView(store), "run-h", agent="assistant")

    assert tracker.competence("assistant", "shell_exec") == pytest.approx(0.5)
    # No explicit floor → the config default (0.8) applies → 0.5 < 0.8 → deny.
    verdict = tracker.require_competence("assistant", "shell_exec")
    assert verdict.floor == pytest.approx(0.8)
    assert verdict.allowed is False
