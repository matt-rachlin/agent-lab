"""Per-tool competence scores — how well a given agent uses a given tool, and a
gate that lets a high-stakes tool demand a minimum competence before an agent may
use it (Wave-4 assurance, roadmap §37).

The one-line pitch is **"trusted for calendar, not for email-send."** An agent's
authority to invoke a tool (the :mod:`lab.heddle.toolsdk` scope/authz/container
gates) says nothing about whether it is any *good* at that tool. This module adds
that missing axis: a rolling, per-``(agent, tool)`` **success rate** mined from the
tool's REAL invocation outcomes, so a deployment can allow ``fs_read`` (which the
agent uses cleanly) while withholding ``email_send`` (which it keeps botching) —
without a human hand-writing the trust matrix.

Where the signal comes from
---------------------------
A tool invocation's success/failure is the ground truth. The :mod:`lab.heddle.toolsdk`
gate records each run as a :data:`~lab.platform.tool_result.ToolResult`
(``tool_ok`` / ``tool_err``), and the durable trace
(:mod:`lab.heddle.runs.interaction`) captures every tool call + result on the run's
append-only log as a :class:`~lab.heddle.runs.interaction.ToolCall` carrying an
``ok`` flag. This module **mines those real outcomes** (never a synthetic proxy):
:func:`outcomes_from_record` / :func:`outcomes_from_events` fold an interaction's
``tool_calls`` into per-``(agent, tool)`` :class:`Outcome`s, exactly the shape
:mod:`lab.heddle.runs.online_eval` mines *grades* from the same trace.

The score + the gate
--------------------
* SIGNAL — :class:`CompetenceSignal` is a per-``(agent, tool)`` rolling window
  mirroring :class:`~lab.heddle.runs.online_eval.QualitySignal`: a bounded window of
  the most recent outcomes, a **recency-weighted** success rate (newer invocations
  weigh more, so a tool an agent *recently* started failing is scored down fast even
  while old successes are still in the window), cumulative lifetime counters, and a
  ``min_samples`` warm-up floor. It serializes to/from JSON so the signal is durable
  across process restarts.
* STORE — :class:`CompetenceStore` is the atomic-write JSON store keyed by
  ``agent::tool`` (the :class:`~lab.heddle.runs.online_eval.SignalStore` pattern): a
  rolling trust metric MUST survive a restart.
* GATE — :meth:`CompetenceTracker.require_competence` returns a
  :class:`CompetenceVerdict` (allow/deny + why); :meth:`CompetenceTracker.enforce`
  raises :class:`CompetenceDenied` for the tool-side call site. **Warm-up is
  conservative**: an agent/tool pair with no history — or too few samples to trust —
  is treated as *insufficient data* and DENIED, never silently allowed. A
  high-stakes tool opts in by consulting the gate; a tool that never calls it is
  unaffected, so competence-gating is additive and non-breaking.

DAG: this is ``lab.heddle`` (top of the ADR-017 package DAG). It imports the
interaction read API SIDEWAYS within ``lab.heddle`` and nothing upward — a strict
subset of the edges :mod:`lab.heddle.runs.online_eval` already takes.
"""

from __future__ import annotations

import json
import logging
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from lab.heddle.runs.interaction import InteractionRecord, interactions_for_run

if TYPE_CHECKING:
    from lab.heddle.runs.events import Event

logger = logging.getLogger(__name__)

#: Default bounded window of recent outcomes a competence score is computed over.
DEFAULT_WINDOW = 50

#: Default recency-weight base: the newest outcome in the window has weight ``1.0``
#: and each older one is multiplied by this factor. ``1.0`` recovers a plain,
#: unweighted success rate; ``< 1.0`` makes recent outcomes dominate (a tool an
#: agent has *started* failing scores down before the window has fully turned over).
DEFAULT_DECAY = 0.9

#: Default warm-up floor: fewer than this many recent outcomes is *insufficient
#: data*, which the gate treats conservatively (deny), never as a pass.
DEFAULT_MIN_SAMPLES = 5

#: Default competence floor a high-stakes tool requires when it does not name its own.
DEFAULT_FLOOR = 0.8


# --------------------------------------------------------------------------- #
# Read interface — the OFF-BAND, read-only view the tracker consumes
# --------------------------------------------------------------------------- #


class InteractionSource(Protocol):
    """The read-only handle the tracker consumes — ``replay(run_id) -> list[Event]``.

    Deliberately the READ half of :class:`~lab.heddle.runs.commands.FactStore` with
    no ``append_event`` (the same seam :class:`~lab.heddle.runs.online_eval.OnlineEvalMonitor`
    holds): competence is mined AFTER the fact from the durable log and structurally
    cannot write back to the served run."""

    def replay(self, run_id: str) -> list[Event]: ...


# --------------------------------------------------------------------------- #
# Outcome — one tool invocation's success/failure, mined from the real trace
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Outcome:
    """One tool invocation's outcome — the ground-truth competence signal.

    ``ok`` is the tool's own success/failure (the ``tool_ok`` / ``tool_err`` split,
    surfaced on the trace as :attr:`~lab.heddle.runs.interaction.ToolCall.ok`). Never
    a proxy for it: an outcome exists only because a real invocation completed."""

    agent: str
    tool: str
    ok: bool
    at: datetime
    interaction_id: str = ""
    run_id: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent,
            "tool": self.tool,
            "ok": self.ok,
            "at": self.at.isoformat(),
            "interaction_id": self.interaction_id,
            "run_id": self.run_id,
        }


def outcomes_from_record(record: InteractionRecord, *, agent: str | None = None) -> list[Outcome]:
    """Mine one interaction's ``tool_calls`` into per-``(agent, tool)`` outcomes.

    The agent is the caller override, else the interaction's recorded agent, else
    ``"unknown"`` — so a tool-only interaction still keys a signal. Outcomes come out
    in the trace's tool-call order (its seq order), which is also newest-last, so
    folding them in order gives the recency weighting its meaning."""
    who = agent or record.agent or "unknown"
    stamp = record.finished_at or record.started_at
    out: list[Outcome] = []
    for call in record.tool_calls:
        out.append(
            Outcome(
                agent=who,
                tool=call.tool,
                ok=call.ok,
                at=stamp or datetime.now(UTC),
                interaction_id=record.interaction_id,
                run_id=record.run_id,
            )
        )
    return out


def outcomes_from_events(events: list[Event], *, agent: str | None = None) -> list[Outcome]:
    """Mine every interaction in a run's log into a flat, ordered outcome stream."""
    out: list[Outcome] = []
    for record in interactions_for_run(events):
        out.extend(outcomes_from_record(record, agent=agent))
    return out


# --------------------------------------------------------------------------- #
# Rolling competence signal (per agent/tool), durable + recency-weighted
# --------------------------------------------------------------------------- #


def competence_key(agent: str, tool: str) -> str:
    """The stable per-``(agent, tool)`` key a signal is stored + looked up under."""
    return f"{agent}::{tool}"


@dataclass
class CompetenceSignal:
    """A rolling competence metric for one ``(agent, tool)`` — recency-weighted.

    ``outcomes`` is a bounded window of the most recent invocation results (``True`` =
    ``ok``), newest appended at the right. :attr:`competence` is the recency-weighted
    success rate over that window: the newest outcome weighs ``1.0`` and each older
    one is scaled by ``decay ** age`` (``age`` = positions from the newest). With
    ``decay == 1.0`` this is a plain success rate. ``n_total`` / ``n_ok`` are
    cumulative (survive window eviction) for lifetime reporting. Round-trips through
    :meth:`to_dict` / :meth:`from_dict` so it is durable across process restarts —
    the same shape :class:`~lab.heddle.runs.online_eval.QualitySignal` uses, applied
    to the tool-outcome axis instead of the graded-quality one."""

    agent: str
    tool: str
    window: int = DEFAULT_WINDOW
    decay: float = DEFAULT_DECAY
    min_samples: int = DEFAULT_MIN_SAMPLES
    outcomes: deque[bool] = field(default_factory=deque)
    n_total: int = 0
    n_ok: int = 0
    last_ok: bool | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        # Re-bind the deque with the configured maxlen (a plain deque() has none),
        # and clamp decay to a sane (0, 1] range.
        self.outcomes = deque(self.outcomes, maxlen=self.window)
        if not (0.0 < self.decay <= 1.0):
            raise ValueError(f"decay must be in (0, 1], got {self.decay!r}")

    def observe(self, outcome: Outcome) -> None:
        """Fold one tool outcome into the rolling window + cumulative counters."""
        self.outcomes.append(outcome.ok)
        self.n_total += 1
        if outcome.ok:
            self.n_ok += 1
        self.last_ok = outcome.ok
        self.updated_at = outcome.at

    @property
    def n_recent(self) -> int:
        return len(self.outcomes)

    @property
    def competence(self) -> float | None:
        """Recency-weighted success rate over the window, or ``None`` if empty.

        The newest outcome carries weight ``1.0``; each step older is multiplied by
        ``decay``. Returns ``num / den`` where ``num`` sums the weights of the ``ok``
        outcomes and ``den`` sums all weights — a value in ``[0.0, 1.0]``."""
        xs = list(self.outcomes)
        if not xs:
            return None
        n = len(xs)
        num = 0.0
        den = 0.0
        for i, ok in enumerate(xs):
            age = (n - 1) - i  # 0 for the newest, n-1 for the oldest
            weight = self.decay**age
            den += weight
            if ok:
                num += weight
        return num / den if den else None

    @property
    def success_rate_lifetime(self) -> float | None:
        return self.n_ok / self.n_total if self.n_total else None

    @property
    def warm(self) -> bool:
        """True once enough recent samples exist to trust the score for a gate."""
        return self.n_recent >= self.min_samples

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent,
            "tool": self.tool,
            "window": self.window,
            "decay": self.decay,
            "min_samples": self.min_samples,
            "outcomes": [bool(o) for o in self.outcomes],
            "n_total": self.n_total,
            "n_ok": self.n_ok,
            "last_ok": self.last_ok,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            # Derived, for glance-ability of the persisted file (not read back):
            "competence": self.competence,
            "n_recent": self.n_recent,
            "warm": self.warm,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CompetenceSignal:
        updated_raw = data.get("updated_at")
        return cls(
            agent=str(data["agent"]),
            tool=str(data["tool"]),
            window=int(data.get("window", DEFAULT_WINDOW)),
            decay=float(data.get("decay", DEFAULT_DECAY)),
            min_samples=int(data.get("min_samples", DEFAULT_MIN_SAMPLES)),
            outcomes=deque(bool(o) for o in data.get("outcomes", [])),
            n_total=int(data.get("n_total", 0)),
            n_ok=int(data.get("n_ok", 0)),
            last_ok=(bool(data["last_ok"]) if data.get("last_ok") is not None else None),
            updated_at=datetime.fromisoformat(updated_raw) if updated_raw else None,
        )


# --------------------------------------------------------------------------- #
# The gate verdict + its refusal exception
# --------------------------------------------------------------------------- #


class CompetenceDenied(Exception):
    """Raised by :meth:`CompetenceTracker.enforce` when an agent's competence at a
    tool is below the required floor (or there is insufficient data to trust it).

    A high-stakes tool catches nothing and lets this propagate — it is the
    competence-axis analogue of :class:`lab.heddle.toolsdk.errors.ToolDenied`: the
    call never runs because the agent has not earned this tool."""


@dataclass(frozen=True)
class CompetenceVerdict:
    """The allow/deny result of a competence gate check, with its full rationale.

    ``allowed`` is the decision; ``competence`` is the recency-weighted score
    (``None`` when there is no/insufficient history); ``sufficient_data`` is False in
    the warm-up regime. A denied verdict always carries a human-readable ``reason``."""

    allowed: bool
    agent: str
    tool: str
    floor: float
    competence: float | None
    n_recent: int
    sufficient_data: bool
    reason: str

    @property
    def message(self) -> str:
        return (
            f"competence[{self.agent}/{self.tool}] "
            f"{'ALLOW' if self.allowed else 'DENY'}: {self.reason}"
        )


# --------------------------------------------------------------------------- #
# Durable signal store (atomic JSON, keyed by agent::tool)
# --------------------------------------------------------------------------- #


@dataclass
class CompetenceStore:
    """A durable, atomic-write JSON store of :class:`CompetenceSignal`s keyed by
    ``agent::tool``.

    Backed by one JSON file (``path``). ``load`` reads the whole map (missing/corrupt
    file → empty), ``save`` writes it temp-then-rename so a crash mid-write never
    leaves a torn file. A rolling trust metric MUST survive a process restart — this
    is that durability, the :class:`~lab.heddle.runs.online_eval.SignalStore`
    pattern."""

    path: Path

    def load(self) -> dict[str, CompetenceSignal]:
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            logger.warning("competence: unreadable store at %s — starting empty", self.path)
            return {}
        out: dict[str, CompetenceSignal] = {}
        for key, data in raw.items():
            try:
                out[key] = CompetenceSignal.from_dict(data)
            except (KeyError, TypeError, ValueError):
                logger.warning("competence: skipping malformed signal %r in %s", key, self.path)
        return out

    def save(self, signals: dict[str, CompetenceSignal]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {key: sig.to_dict() for key, sig in signals.items()}
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(self.path)


# --------------------------------------------------------------------------- #
# Config + tracker
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class CompetenceConfig:
    """The knobs for a competence tracker."""

    window: int = DEFAULT_WINDOW
    decay: float = DEFAULT_DECAY
    min_samples: int = DEFAULT_MIN_SAMPLES
    #: The floor applied when a caller does not name its own per-tool floor.
    default_floor: float = DEFAULT_FLOOR


class CompetenceTracker:
    """Track per-``(agent, tool)`` competence from real tool outcomes, and gate on it.

    Constructed with a :class:`CompetenceConfig` and a durable :class:`CompetenceStore`.
    Feed it outcomes — directly (:meth:`observe`, for a known history) or by mining a
    run's durable log off-band (:meth:`observe_run`) — and query the score
    (:meth:`competence`) or ask the gate (:meth:`require_competence` /
    :meth:`enforce`). An optional ``ledger_path`` appends every observed outcome as
    JSONL — incremental, crash-survivable evidence of what fed the score (the ExpRun
    persistence property applied to a continuous trust signal)."""

    def __init__(
        self,
        config: CompetenceConfig,
        store: CompetenceStore,
        *,
        ledger_path: Path | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.ledger_path = ledger_path

    def _get_or_make_signal(
        self, signals: dict[str, CompetenceSignal], agent: str, tool: str
    ) -> CompetenceSignal:
        key = competence_key(agent, tool)
        sig = signals.get(key)
        if sig is None:
            sig = CompetenceSignal(
                agent=agent,
                tool=tool,
                window=self.config.window,
                decay=self.config.decay,
                min_samples=self.config.min_samples,
            )
            signals[key] = sig
        return sig

    def _append_ledger(self, outcomes: Sequence[Outcome]) -> None:
        if self.ledger_path is None or not outcomes:
            return
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger_path.open("a", encoding="utf-8") as fh:
            for o in outcomes:
                fh.write(json.dumps(o.as_dict()) + "\n")

    def observe(self, outcomes: Iterable[Outcome]) -> int:
        """Fold a batch of outcomes into the per-``(agent, tool)`` signals, persist,
        and return how many were folded.

        Loads the whole store, updates it in memory, then saves atomically — so a
        crash leaves either the pre-batch or post-batch file, never a torn one."""
        materialized = list(outcomes)
        if not materialized:
            return 0
        signals = self.store.load()
        for outcome in materialized:
            sig = self._get_or_make_signal(signals, outcome.agent, outcome.tool)
            sig.observe(outcome)
        self.store.save(signals)
        self._append_ledger(materialized)
        return len(materialized)

    def observe_run(
        self,
        source: InteractionSource,
        run_id: str,
        *,
        agent: str | None = None,
    ) -> int:
        """Mine ``run_id``'s tool outcomes off-band and fold them into the signals.

        Reads the run's durable log via ``source.replay`` (read-only — no write
        handle is held), mines every interaction's ``tool_calls`` into outcomes, and
        observes them. ``agent`` overrides the interactions' recorded agent for
        keying (a deployment may key on a stable agent name)."""
        outcomes = outcomes_from_events(source.replay(run_id), agent=agent)
        return self.observe(outcomes)

    def observe_runs(
        self,
        source: InteractionSource,
        run_ids: Sequence[str],
        *,
        agent: str | None = None,
        progress: Callable[[int, int, str], None] | None = None,
    ) -> int:
        """Mine many runs in one pass (a continuous competence-refresh batch).

        ``progress(done, total, label)`` is the seam a caller wires to a labjobs
        ``bar.update(...)`` — the module stays free of a hard labjobs dependency,
        matching :func:`lab.heddle.runs.online_eval.OnlineEvalMonitor.process_runs`."""
        total_observed = 0
        total = len(run_ids)
        for i, run_id in enumerate(run_ids, start=1):
            total_observed += self.observe_run(source, run_id, agent=agent)
            if progress is not None:
                progress(i, total, f"mined run {run_id}")
        return total_observed

    # --- query + gate --------------------------------------------------------- #

    def signal(self, agent: str, tool: str) -> CompetenceSignal | None:
        """The stored signal for one ``(agent, tool)``, or ``None`` if never seen."""
        return self.store.load().get(competence_key(agent, tool))

    def competence(self, agent: str, tool: str) -> float | None:
        """The recency-weighted competence score, or ``None`` with no/empty history."""
        sig = self.signal(agent, tool)
        return sig.competence if sig is not None else None

    def require_competence(
        self,
        agent: str,
        tool: str,
        floor: float | None = None,
        *,
        require_warmup: bool = True,
    ) -> CompetenceVerdict:
        """Decide whether ``agent`` is competent enough at ``tool`` to be allowed it.

        The gate a high-stakes tool consults. Conservative by construction:

        * **No history** (this agent has never invoked this tool): insufficient data
          → DENY. An unknown tool is never silently allowed.
        * **Warm-up** (fewer than ``min_samples`` recent outcomes): insufficient data
          → DENY when ``require_warmup`` (the default). Set ``require_warmup=False``
          to allow a warming pair on a still-positive score (an explicit, opt-in
          relaxation — not the default).
        * **Warmed up**: ALLOW iff the recency-weighted competence ``>= floor``.

        ``floor`` defaults to the config's ``default_floor``."""
        eff_floor = self.config.default_floor if floor is None else floor
        sig = self.signal(agent, tool)

        if sig is None or sig.n_recent == 0:
            return CompetenceVerdict(
                allowed=False,
                agent=agent,
                tool=tool,
                floor=eff_floor,
                competence=None,
                n_recent=0,
                sufficient_data=False,
                reason=(
                    f"no competence history for {agent!r} at {tool!r} — insufficient data, "
                    "conservatively denied (an unearned tool is not silently allowed)"
                ),
            )

        score = sig.competence
        assert score is not None  # n_recent > 0 guarantees a score
        warm = sig.warm

        if require_warmup and not warm:
            return CompetenceVerdict(
                allowed=False,
                agent=agent,
                tool=tool,
                floor=eff_floor,
                competence=score,
                n_recent=sig.n_recent,
                sufficient_data=False,
                reason=(
                    f"only {sig.n_recent} of {sig.min_samples} warm-up samples for "
                    f"{agent!r} at {tool!r} — insufficient data, conservatively denied"
                ),
            )

        allowed = score >= eff_floor
        reason = (
            f"competence {score:.3f} {'>=' if allowed else '<'} floor {eff_floor:.3f} "
            f"over last {sig.n_recent} invocations"
        )
        return CompetenceVerdict(
            allowed=allowed,
            agent=agent,
            tool=tool,
            floor=eff_floor,
            competence=score,
            n_recent=sig.n_recent,
            sufficient_data=warm,
            reason=reason,
        )

    def enforce(
        self,
        agent: str,
        tool: str,
        floor: float | None = None,
        *,
        require_warmup: bool = True,
    ) -> CompetenceVerdict:
        """Raise :class:`CompetenceDenied` unless the competence gate allows the call.

        The raising form of :meth:`require_competence`, for a high-stakes tool's own
        call site (mirroring how :func:`lab.heddle.toolsdk.invoke.invoke_tool` raises
        on a refused gate rather than returning a result). Returns the allowing
        :class:`CompetenceVerdict` on success."""
        verdict = self.require_competence(agent, tool, floor, require_warmup=require_warmup)
        if not verdict.allowed:
            raise CompetenceDenied(verdict.message)
        return verdict


__all__ = [
    "DEFAULT_DECAY",
    "DEFAULT_FLOOR",
    "DEFAULT_MIN_SAMPLES",
    "DEFAULT_WINDOW",
    "CompetenceConfig",
    "CompetenceDenied",
    "CompetenceSignal",
    "CompetenceStore",
    "CompetenceTracker",
    "CompetenceVerdict",
    "InteractionSource",
    "Outcome",
    "competence_key",
    "outcomes_from_events",
    "outcomes_from_record",
]
