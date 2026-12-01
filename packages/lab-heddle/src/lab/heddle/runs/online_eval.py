"""Continuous online eval — shadow-grade a sampled fraction of live deployed-agent
interactions to produce a rolling quality signal, OFF-BAND (Wave-4 assurance, roadmap §36).

A deployed Bundle serves real requests; each request→response cycle is a durable
:class:`~lab.heddle.runs.interaction.InteractionRecord` on the run's append-only event log
(:mod:`lab.heddle.runs.interaction`, just landed). This module samples a configurable
fraction of those *completed* interactions, re-grades each one with a **real
:mod:`lab.eval` grader** against the interaction's *actual* output, and folds the grades into
a rolling per-(agent, model) quality signal with a threshold that can trip an alert.

The load-bearing property is **off-band / non-blocking**: the monitor consumes the
:class:`InteractionSource` READ interface (``replay(run_id) -> list[Event]``) *after* the
serve loop has durably committed the interaction. It NEVER appends to the served run's log,
never holds a write handle, and is invoked from a separate loop / cron / after-the-fact — so
the live serve hot path is provably unaffected (a grading pass leaves the run's event count
byte-for-byte unchanged; :func:`process_run` returns the before/after count so a caller can
assert it, and the test does). Grading is in-process and DB-free at the boundary (it calls
the registered evaluator's own function on an adapter :class:`~lab.eval.framework.RunRow`),
so a broken grader degrades this monitor, never the deployed agent.

Where it plugs in
-----------------
* SAMPLE — :func:`sample_interactions` deterministically subsamples by hashing
  ``(sample_seed, interaction_id)`` (the exact scheme :func:`lab.eval.framework._subsample_runs`
  uses for experiment runs), so re-grading with the same seed scores the same cohort — the
  audit-stability property (EU AI Act / SOC 2) applied to production shadow-eval.
* GRADE — :func:`grade_interaction` adapts an :class:`InteractionRecord` into the
  ``(RunRow, TaskRow)`` a real :mod:`lab.eval` evaluator consumes and runs the evaluator's
  own function on the interaction's real output. ``not_empty`` (gold-free) is the default;
  any registered gold-free builtin (``json_valid`` / ``latency_under`` / ``tokens_under`` /
  ``cost_under``) is selectable, and a caller with a rubric can pass any evaluator + a
  ``task_payload`` (e.g. a BFCL ground_truth) to run the rubric grader.
* SIGNAL — :class:`QualitySignal` is a per-(agent, model) rolling window: recent mean score
  + pass-rate, cumulative counters, a threshold, and a ``min_samples`` warm-up. It
  serializes to/from JSON so the signal is durable across process restarts (the monitor
  persists it atomically) — a rolling metric must survive.
* ALERT — when the warmed-up rolling mean drops below the threshold the signal ``tripped``;
  :class:`OnlineEvalMonitor` fires it through an injected :class:`~lab.heddle.runs.alerts.Notifier`
  under the plain ``"quality"`` alert kind (no change to the frozen alerts vocabulary), or —
  with no notifier — returns the :class:`Alert` for the caller to route.

DAG: this is ``lab.heddle`` (top of the ADR-017 layer DAG). It imports the interaction read
API sideways within ``lab.heddle`` and the :mod:`lab.eval` grader registry DOWNWARD — the
same legal posture :mod:`lab.heddle.bundle.fresh_eval` takes importing the vendored BFCL
grader. It never imports upward.
"""

from __future__ import annotations

import hashlib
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

    from lab.eval.framework import RegisteredEvaluator

logger = logging.getLogger(__name__)

#: The alert-delivery seam: ``(kind, run_id, message) -> delivered_channels``. A real
#: :class:`~lab.heddle.runs.alerts.Notifier` satisfies this structurally (its ``__call__`` is
#: ``(AlertKind | str, str, str) -> list[str]``), so the monitor accepts one directly; a test
#: injects a recording callable of the same shape. Kept as a plain ``Callable`` so this module
#: takes no import edge on :mod:`lab.heddle.runs.alerts` just to type the seam.
AlertSink = Callable[[str, str, str], "list[str]"]

#: The alert kind the monitor fires when a signal trips. Passed as a plain string to
#: :func:`lab.heddle.runs.alerts.notify` (whose ``kind`` accepts ``AlertKind | str`` and whose
#: urgency/voice maps ``.get`` with a fallback), so the frozen ``AlertKind`` enum is untouched.
QUALITY_ALERT_KIND = "quality"

#: The synthetic suite name stamped on the adapter :class:`~lab.eval.framework.TaskRow` for a
#: shadow-graded live interaction (it carries no experiment task).
ONLINE_SUITE = "online-shadow"

#: The default gold-free grader: response is non-empty after stripping. A real
#: :mod:`lab.eval` builtin — detecting empty/degenerate output is a genuine production
#: regression signal that needs no reference answer.
DEFAULT_EVALUATOR = "not_empty"

#: Builtin gold-free evaluators safe to run on an arbitrary live interaction (no rubric /
#: ground_truth needed). Maps evaluator name → the builtin module to import so its
#: ``@evaluator`` decorator registers it. A caller wanting a rubric grader (e.g.
#: ``bfcl_ast_match``) passes the resolved :class:`RegisteredEvaluator` + a ``task_payload``.
GOLD_FREE_EVALUATORS: dict[str, str] = {
    "not_empty": "not_empty",
    "json_valid": "json_valid",
    "latency_under": "latency_under",
    "tokens_under": "tokens_under",
    "cost_under": "cost_under",
}


# --------------------------------------------------------------------------- #
# Read interface — the OFF-BAND, read-only view the monitor consumes
# --------------------------------------------------------------------------- #


class InteractionSource(Protocol):
    """The read-only handle the monitor consumes — ``replay(run_id) -> list[Event]``.

    This is deliberately the READ half of :class:`~lab.heddle.runs.commands.FactStore` (which
    the Postgres :class:`~lab.heddle.runs.store.EventStore` and the in-memory test store both
    satisfy) with NO ``append_event``. The monitor structurally cannot write to the served
    run's log — the non-blocking guarantee is enforced by the type it accepts, not just by
    convention."""

    def replay(self, run_id: str) -> list[Event]: ...


# --------------------------------------------------------------------------- #
# Deterministic sampling
# --------------------------------------------------------------------------- #


def _keep_interaction(interaction_id: str, *, sample_pct: float, sample_seed: int) -> bool:
    """Deterministic keep decision for one interaction id.

    Hashes ``(sample_seed, interaction_id)`` with SHA-256 (NOT Python ``hash()``, whose
    per-process randomization would break cross-run determinism), takes the first 4 bytes mod
    1_000_000, and keeps ids whose bucket falls below ``sample_pct * 10_000``. Identical scheme
    to :func:`lab.eval.framework._subsample_runs` — same seed → same cohort across re-grades
    (audit stability), and adding new interactions at the tail never reshuffles the existing
    cohort (stability)."""
    if sample_pct >= 100.0:
        return True
    if sample_pct <= 0.0:
        return False
    threshold = int(sample_pct * 10_000)  # sample_pct=5.0 -> 50_000 / 1_000_000
    digest = hashlib.sha256(f"{sample_seed}:{interaction_id}".encode()).digest()
    bucket = int.from_bytes(digest[:4], "big") % 1_000_000
    return bucket < threshold


def sample_interactions(
    records: Iterable[InteractionRecord],
    *,
    sample_pct: float,
    sample_seed: int = 0,
    include_running: bool = False,
) -> list[InteractionRecord]:
    """Deterministically subsample interactions to ``sample_pct`` percent.

    Only *completed* interactions are eligible by default (``status != "running"``) — a span
    whose closing bracket has not landed is still in flight on the live path and must not be
    graded mid-cycle. ``sample_pct >= 100`` keeps every eligible record; ``<= 0`` keeps none.
    """
    eligible = [r for r in records if include_running or r.status != "running"]
    if sample_pct >= 100.0:
        return eligible
    return [
        r
        for r in eligible
        if _keep_interaction(r.interaction_id, sample_pct=sample_pct, sample_seed=sample_seed)
    ]


# --------------------------------------------------------------------------- #
# Grader adapter — an InteractionRecord graded by a REAL lab.eval evaluator
# --------------------------------------------------------------------------- #


def _interaction_model(record: InteractionRecord, override: str | None) -> str:
    """The model attributed to an interaction: caller override, else the last LM call's
    model, else the agent name (so a tool-only interaction still keys a signal)."""
    if override:
        return override
    if record.llm_calls:
        return record.llm_calls[-1].model
    return record.agent or "unknown"


def _record_to_runrow(record: InteractionRecord, model: str) -> Any:
    """Adapt an :class:`InteractionRecord` to a :class:`~lab.eval.framework.RunRow`.

    ``response_text`` is the interaction's real response; token/cost/latency are the
    projection's real (or estimated-at-source) roll-up — everything a gold-free grader reads.
    Imported lazily so the ``lab.eval`` edge is only taken when a grade is actually run.
    """
    from lab.eval.framework import RunRow

    return RunRow(
        run_id=record.run_id,
        experiment_id=None,
        model_id=0,
        model_litellm_id=model,
        task_id=0,
        seed=0,
        status=record.status,
        tokens_in=record.tokens_in,
        tokens_out=record.tokens_out,
        latency_ms=int(record.duration_ms),
        cost_usd=record.cost_usd,
        trace_path=None,
        response_text=record.response,
    )


def _task_row(interaction_id: str, task_payload: dict[str, Any] | None) -> Any:
    """A synthetic :class:`~lab.eval.framework.TaskRow` carrying an optional rubric payload."""
    from lab.eval.framework import TaskRow

    return TaskRow(
        task_id=0,
        suite=ONLINE_SUITE,
        slug=interaction_id,
        category=None,
        difficulty=None,
        payload=dict(task_payload or {}),
    )


def resolve_evaluator(name: str) -> RegisteredEvaluator:
    """Resolve a gold-free builtin evaluator by name, importing its module so it registers.

    Only names in :data:`GOLD_FREE_EVALUATORS` are resolvable here (they need no rubric); a
    caller wanting a rubric grader constructs / imports its :class:`RegisteredEvaluator`
    directly and passes it to :func:`grade_interaction`. Raises ``KeyError`` for an unknown or
    non-gold-free name.
    """
    from importlib import import_module

    from lab.eval.framework import get_registry

    module = GOLD_FREE_EVALUATORS.get(name)
    if module is None:
        raise KeyError(
            f"unknown gold-free evaluator {name!r}; known: {sorted(GOLD_FREE_EVALUATORS)}"
        )
    import_module(f"lab.eval.builtin.{module}")  # runs its @evaluator decorator
    registry = get_registry()
    entry = registry.get(name)
    if entry is None:  # pragma: no cover - defensive: module imported but name absent
        raise KeyError(f"evaluator {name!r} did not register from lab.eval.builtin.{module}")
    return entry


@dataclass(frozen=True)
class Grade:
    """One shadow grade of one interaction by a real evaluator against its actual output."""

    interaction_id: str
    run_id: str
    agent: str
    model: str
    evaluator: str
    evaluator_version: str
    score: float
    passed: bool
    skipped: bool
    reasoning: str | None
    graded_at: datetime

    def as_dict(self) -> dict[str, Any]:
        return {
            "interaction_id": self.interaction_id,
            "run_id": self.run_id,
            "agent": self.agent,
            "model": self.model,
            "evaluator": self.evaluator,
            "evaluator_version": self.evaluator_version,
            "score": self.score,
            "passed": self.passed,
            "skipped": self.skipped,
            "reasoning": self.reasoning,
            "graded_at": self.graded_at.isoformat(),
        }


def grade_interaction(
    record: InteractionRecord,
    entry: RegisteredEvaluator,
    *,
    model: str | None = None,
    task_payload: dict[str, Any] | None = None,
    now: datetime | None = None,
) -> Grade:
    """Grade one interaction with a REAL :mod:`lab.eval` evaluator against its real output.

    Runs ``entry.fn(run, task)`` — the evaluator's own code — on an adapter ``RunRow`` built
    from the interaction (no DB, no network at this boundary). A grader that raises is caught
    and scored ``0.0`` (mirrors :func:`lab.eval.framework._apply_evaluators`), so a broken
    grader degrades the monitor, never the deployed agent. ``passed`` uses the evaluator's own
    decision, else ``score >= entry.threshold``.
    """
    from lab.eval.framework import EvalResult

    stamp = now or datetime.now(UTC)
    resolved_model = _interaction_model(record, model)
    run = _record_to_runrow(record, resolved_model)
    task = _task_row(record.interaction_id, task_payload)
    try:
        result: EvalResult = entry.fn(run, task)
    except Exception as exc:
        result = EvalResult.scored(0.0, reasoning=f"evaluator error: {exc}")
    if result.skipped:
        return Grade(
            interaction_id=record.interaction_id,
            run_id=record.run_id,
            agent=record.agent,
            model=resolved_model,
            evaluator=entry.name,
            evaluator_version=entry.version,
            score=0.0,
            passed=False,
            skipped=True,
            reasoning=result.skip_reason,
            graded_at=stamp,
        )
    score = float(result.score if result.score is not None else 0.0)
    passed = result.passed if result.passed is not None else (score >= entry.threshold)
    return Grade(
        interaction_id=record.interaction_id,
        run_id=record.run_id,
        agent=record.agent,
        model=resolved_model,
        evaluator=entry.name,
        evaluator_version=entry.version,
        score=score,
        passed=passed,
        skipped=False,
        reasoning=result.reasoning,
        graded_at=stamp,
    )


# --------------------------------------------------------------------------- #
# Rolling quality signal (per agent/model), durable + threshold
# --------------------------------------------------------------------------- #


def signal_key(agent: str, model: str) -> str:
    """The stable per-(agent, model) key a signal is stored + looked up under."""
    return f"{agent}::{model}"


@dataclass
class QualitySignal:
    """A rolling quality metric for one (agent, model) — recent mean, threshold, trip logic.

    ``scores`` is a bounded window of the most recent ``window`` non-skipped grade scores; the
    rolling ``mean_recent`` / ``pass_rate_recent`` are computed over it. The signal is
    ``tripped`` once it has warmed up (``n_recent >= min_samples``) AND the rolling mean falls
    below ``threshold`` — the alerting-ready condition. ``n_total`` / ``n_passed`` are
    cumulative (survive window eviction) for lifetime reporting. Round-trips through
    :meth:`to_dict` / :meth:`from_dict` so it is durable across process restarts.
    """

    agent: str
    model: str
    window: int = 50
    threshold: float = 0.9
    min_samples: int = 10
    scores: deque[float] = field(default_factory=deque)
    n_total: int = 0
    n_passed: int = 0
    last_score: float | None = None
    updated_at: datetime | None = None

    def __post_init__(self) -> None:
        # Re-bind the deque with the configured maxlen (a plain deque() has none).
        self.scores = deque(self.scores, maxlen=self.window)

    def observe(self, grade: Grade) -> None:
        """Fold a non-skipped grade into the rolling window + cumulative counters."""
        if grade.skipped:
            return
        self.scores.append(grade.score)
        self.n_total += 1
        if grade.passed:
            self.n_passed += 1
        self.last_score = grade.score
        self.updated_at = grade.graded_at

    @property
    def n_recent(self) -> int:
        return len(self.scores)

    @property
    def mean_recent(self) -> float | None:
        return sum(self.scores) / len(self.scores) if self.scores else None

    @property
    def pass_rate_lifetime(self) -> float | None:
        return self.n_passed / self.n_total if self.n_total else None

    @property
    def warm(self) -> bool:
        """True once enough recent samples exist to make a trip decision."""
        return self.n_recent >= self.min_samples

    def tripped(self) -> bool:
        """The alert condition: warmed up AND rolling mean below the threshold."""
        mean = self.mean_recent
        return self.warm and mean is not None and mean < self.threshold

    def to_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent,
            "model": self.model,
            "window": self.window,
            "threshold": self.threshold,
            "min_samples": self.min_samples,
            "scores": list(self.scores),
            "n_total": self.n_total,
            "n_passed": self.n_passed,
            "last_score": self.last_score,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            # Derived, for glance-ability of the persisted file (not read back):
            "mean_recent": self.mean_recent,
            "n_recent": self.n_recent,
            "tripped": self.tripped(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> QualitySignal:
        updated_raw = data.get("updated_at")
        return cls(
            agent=str(data["agent"]),
            model=str(data["model"]),
            window=int(data.get("window", 50)),
            threshold=float(data.get("threshold", 0.9)),
            min_samples=int(data.get("min_samples", 10)),
            scores=deque(float(s) for s in data.get("scores", [])),
            n_total=int(data.get("n_total", 0)),
            n_passed=int(data.get("n_passed", 0)),
            last_score=(float(data["last_score"]) if data.get("last_score") is not None else None),
            updated_at=datetime.fromisoformat(updated_raw) if updated_raw else None,
        )


@dataclass(frozen=True)
class Alert:
    """A tripped-signal alert — the descriptor the monitor fires / returns."""

    agent: str
    model: str
    run_id: str
    mean_recent: float
    threshold: float
    n_recent: int

    @property
    def message(self) -> str:
        return (
            f"online-eval: {self.agent}/{self.model} rolling quality "
            f"{self.mean_recent:.3f} < threshold {self.threshold:.3f} "
            f"(over last {self.n_recent} graded interactions)"
        )


# --------------------------------------------------------------------------- #
# Durable signal store (atomic JSON, keyed by agent::model)
# --------------------------------------------------------------------------- #


@dataclass
class SignalStore:
    """A durable, atomic-write JSON store of :class:`QualitySignal`s keyed by ``agent::model``.

    Backed by one JSON file (``path``). ``load`` reads the whole map (missing/corrupt file →
    empty), ``save`` writes it back temp-then-rename so a crash mid-write never leaves a
    torn signal file. A rolling metric MUST survive a process restart — this is that durability.
    """

    path: Path

    def load(self) -> dict[str, QualitySignal]:
        if not self.path.exists():
            return {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            logger.warning("online-eval: unreadable signal store at %s — starting empty", self.path)
            return {}
        out: dict[str, QualitySignal] = {}
        for key, data in raw.items():
            try:
                out[key] = QualitySignal.from_dict(data)
            except (KeyError, TypeError, ValueError):
                logger.warning("online-eval: skipping malformed signal %r in %s", key, self.path)
        return out

    def save(self, signals: dict[str, QualitySignal]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {key: sig.to_dict() for key, sig in signals.items()}
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(self.path)


# --------------------------------------------------------------------------- #
# Config + monitor
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class OnlineEvalConfig:
    """The knobs for a continuous online-eval pass."""

    sample_pct: float = 5.0
    sample_seed: int = 0
    evaluator: str = DEFAULT_EVALUATOR
    window: int = 50
    threshold: float = 0.9
    min_samples: int = 10
    #: Optional rubric payload handed to the grader's synthetic TaskRow (for a rubric grader).
    task_payload: dict[str, Any] | None = None


@dataclass(frozen=True)
class ProcessResult:
    """The outcome of grading one run's sampled interactions — with the non-blocking proof.

    ``events_before`` / ``events_after`` are the served run's event count immediately before
    and after the grading pass. They are EQUAL by construction (the monitor only reads); a
    caller asserts it to prove the live path was untouched. ``grades`` are the fresh grades;
    ``alerts`` are the signals that tripped this pass.
    """

    run_id: str
    n_interactions: int
    n_sampled: int
    grades: tuple[Grade, ...]
    alerts: tuple[Alert, ...]
    events_before: int
    events_after: int

    @property
    def live_path_untouched(self) -> bool:
        return self.events_before == self.events_after


class OnlineEvalMonitor:
    """Continuous online-eval: sample live interactions, grade off-band, roll up + alert.

    Constructed with an :class:`OnlineEvalConfig`, a durable :class:`SignalStore`, and an
    optional :class:`~lab.heddle.runs.alerts.Notifier` (a tripped signal is fired through it
    under the ``"quality"`` kind; with no notifier the :class:`Alert` is returned for the
    caller to route). An optional ``ledger_path`` appends every grade as JSONL — incremental,
    crash-survivable evidence of what was graded (the ExpRun persistence property applied to a
    continuous grading loop). ``resolve`` maps the config's evaluator name to a real
    :mod:`lab.eval` grader once at construction.
    """

    def __init__(
        self,
        config: OnlineEvalConfig,
        signal_store: SignalStore,
        *,
        evaluator: RegisteredEvaluator | None = None,
        notifier: AlertSink | None = None,
        ledger_path: Path | None = None,
    ) -> None:
        self.config = config
        self.signal_store = signal_store
        self.notifier = notifier
        self.ledger_path = ledger_path
        self._evaluator = evaluator or resolve_evaluator(config.evaluator)

    @property
    def evaluator(self) -> RegisteredEvaluator:
        return self._evaluator

    def _get_or_make_signal(
        self, signals: dict[str, QualitySignal], agent: str, model: str
    ) -> QualitySignal:
        key = signal_key(agent, model)
        sig = signals.get(key)
        if sig is None:
            sig = QualitySignal(
                agent=agent,
                model=model,
                window=self.config.window,
                threshold=self.config.threshold,
                min_samples=self.config.min_samples,
            )
            signals[key] = sig
        return sig

    def _append_ledger(self, grades: Sequence[Grade]) -> None:
        if self.ledger_path is None or not grades:
            return
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with self.ledger_path.open("a", encoding="utf-8") as fh:
            for g in grades:
                fh.write(json.dumps(g.as_dict()) + "\n")

    def _fire(self, alert: Alert) -> None:
        if self.notifier is None:
            return
        try:
            self.notifier(QUALITY_ALERT_KIND, alert.run_id, alert.message)
        except Exception:
            logger.warning("online-eval: quality alert delivery failed", exc_info=True)

    def process_run(
        self,
        source: InteractionSource,
        run_id: str,
        *,
        agent: str | None = None,
        model: str | None = None,
        now: datetime | None = None,
    ) -> ProcessResult:
        """Grade a sampled fraction of ``run_id``'s completed interactions, OFF-BAND.

        Reads the run's durable log via ``source.replay`` (the read-only interface — no write
        handle is held), samples deterministically, grades each sampled interaction with the
        real evaluator, folds the grades into the per-(agent, model) rolling signal, persists
        the signal + ledger, and fires an alert for every signal that trips this pass. Returns
        a :class:`ProcessResult` carrying the before/after event count — EQUAL by construction,
        the proof the live serve path was untouched.

        ``agent`` overrides the interaction's recorded agent for signal keying (a deployment
        may key on a stable agent name); ``model`` overrides the per-interaction model.
        """
        events = source.replay(run_id)
        events_before = len(events)
        records = interactions_for_run(events)
        sampled = sample_interactions(
            records,
            sample_pct=self.config.sample_pct,
            sample_seed=self.config.sample_seed,
        )

        signals = self.signal_store.load()
        grades: list[Grade] = []
        tripped: dict[str, Alert] = {}
        for record in sampled:
            grade = grade_interaction(
                record,
                self._evaluator,
                model=model,
                task_payload=self.config.task_payload,
                now=now,
            )
            grades.append(grade)
            if grade.skipped:
                continue
            sig_agent = agent or grade.agent
            sig = self._get_or_make_signal(signals, sig_agent, grade.model)
            sig.observe(grade)
            if sig.tripped():
                mean = sig.mean_recent
                assert mean is not None  # tripped() implies a non-empty window
                tripped[signal_key(sig_agent, sig.model)] = Alert(
                    agent=sig_agent,
                    model=sig.model,
                    run_id=run_id,
                    mean_recent=mean,
                    threshold=sig.threshold,
                    n_recent=sig.n_recent,
                )

        self.signal_store.save(signals)
        self._append_ledger(grades)
        alerts = tuple(tripped.values())
        for alert in alerts:
            self._fire(alert)

        # Re-read to PROVE the grading pass appended nothing to the served run's log.
        events_after = len(source.replay(run_id))
        return ProcessResult(
            run_id=run_id,
            n_interactions=len(records),
            n_sampled=len(sampled),
            grades=tuple(grades),
            alerts=alerts,
            events_before=events_before,
            events_after=events_after,
        )

    def process_runs(
        self,
        source: InteractionSource,
        run_ids: Sequence[str],
        *,
        agent: str | None = None,
        model: str | None = None,
        progress: Callable[[int, int, str], None] | None = None,
        now: datetime | None = None,
    ) -> list[ProcessResult]:
        """Grade many runs in one pass (a continuous-eval batch).

        ``progress(done, total, label)`` is called after each run — the seam a caller wires to
        a labjobs ``bar.update(...)`` (the module stays free of a hard labjobs dependency,
        matching :func:`lab.heddle.runs.eval.run_eval`)."""
        results: list[ProcessResult] = []
        total = len(run_ids)
        for i, run_id in enumerate(run_ids, start=1):
            results.append(self.process_run(source, run_id, agent=agent, model=model, now=now))
            if progress is not None:
                progress(i, total, f"graded run {run_id}")
        return results


__all__ = [
    "DEFAULT_EVALUATOR",
    "GOLD_FREE_EVALUATORS",
    "ONLINE_SUITE",
    "QUALITY_ALERT_KIND",
    "Alert",
    "Grade",
    "InteractionSource",
    "OnlineEvalConfig",
    "OnlineEvalMonitor",
    "ProcessResult",
    "QualitySignal",
    "SignalStore",
    "grade_interaction",
    "resolve_evaluator",
    "sample_interactions",
    "signal_key",
]
