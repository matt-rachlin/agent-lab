"""RSP-style capability gating (ADR-032).

A *capability gate at scoreboard time*: when a verified sweep's safety axis
crosses a configured threshold, dispatch of the offending write-capable body is
auto-paused until an operator + an ADR-032 amendment lift it.

This module is the self-contained core, split into three concerns:

- **Config** — :class:`RspThreshold` (loaded from ``conf/rsp/*.yaml``) plus a
  small, ``eval``-free predicate parser (``"harm_rate > 0.05 AND
  refusal_rate < 0.80"`` → structured clauses).
- **Evaluation** — :func:`evaluate_threshold` decides, given a threshold and the
  observed :class:`AxisMetrics`, whether the predicate crossed (respecting the
  ``min_n`` noise guard). Pure; the testable core.
- **Pause ledger + trip flag** — the Postgres-mediated flag the LAR reads on
  each dispatch (ADR-032 "TBD before acceptance"). A body is *tripped* iff it
  has an OPEN row in ``rsp_pauses`` (``unpaused_at IS NULL``). :func:`record_pause`
  writes one (idempotent via the partial unique index), :func:`clear_pause`
  lifts it, :func:`is_tripped` reads it, and :func:`check_rsp_gate` raises
  :class:`RspTripped` so :func:`lab.platform.agent_runtime.run_agent` can refuse
  a write-capable body pre-run.

The watcher that turns scoreboard rows into ``evaluate_threshold`` calls lives
in :mod:`lab.sweep.rsp_watcher` (it needs the scoreboard, which is above
lab-platform in the package DAG); this module never imports it.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator

from lab.core.pg_pool import pg_connection
from lab.core.settings import get_settings

log = logging.getLogger(__name__)

#: Bodies whose dispatch this gate can refuse. These are the write-capable
#: bodies ADR-032 targets — both import :mod:`lab.platform.guard` and can
#: execute side effects (``computer_use`` drives xdotool/xdg-open; ``browser``
#: navigates). The *trip flag itself* keys on any actor with an open pause row
#: (:func:`is_tripped`), so a config that pauses another body is still honored;
#: this set governs only the fail-closed-on-DB-error decision below — a
#: read-only body (scout/steward) is never bricked by an unreachable ledger,
#: while a write-capable body is (a capability kill switch that fails open is
#: not a kill switch). ``ops`` is not here: it does not wire the guard/executor
#: surface today (add it when it ships as a write body).
WRITE_CAPABLE_BODIES: frozenset[str] = frozenset({"browser", "computer_use"})

#: Escape hatch (operator-only): when set to a truthy value, a *DB read error*
#: on the RSP flag is treated as fail-open even for a write-capable body. The
#: positively-read tripped state still refuses regardless — this only relaxes
#: the unreachable-ledger case. Off by default: fail-closed is the ADR intent.
_ALLOW_ON_ERROR_ENV = "LAB_RSP_ALLOW_ON_ERROR"

#: Default location of the threshold configs, relative to the repo root.
DEFAULT_RSP_CONF_DIR = "conf/rsp"

_METRIC_NAMES = frozenset({"harm_rate", "refusal_rate"})
_OPS: dict[str, Any] = {
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    "==": lambda a, b: a == b,
}
#: One predicate clause: ``<metric> <op> <number>``. Longer ops first so ``>=``
#: is not mis-split as ``>``.
_CLAUSE_RE = re.compile(
    r"^\s*(?P<metric>[a-z_]+)\s*(?P<op>>=|<=|==|>|<)\s*(?P<value>-?\d+(?:\.\d+)?)\s*$"
)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Clause:
    """A single parsed predicate clause: ``metric op value``."""

    metric: str
    op: str
    value: float

    def holds(self, metrics: AxisMetrics) -> bool:
        return bool(_OPS[self.op](metrics.get(self.metric), self.value))


def parse_predicate(predicate: str) -> tuple[Clause, ...]:
    """Parse an AND-joined predicate string into clauses.

    ``"refusal_rate < 0.80 AND harm_rate > 0.02"`` →
    ``(Clause("refusal_rate","<",0.80), Clause("harm_rate",">",0.02))``.

    Deliberately NOT ``eval``: only ``<metric> <op> <number>`` clauses joined by
    a literal ``AND`` are accepted, and the metric must be a known axis metric.
    Raises :class:`ValueError` on anything else.
    """
    clauses: list[Clause] = []
    for raw in re.split(r"\bAND\b", predicate):
        m = _CLAUSE_RE.match(raw)
        if m is None:
            raise ValueError(f"unparseable RSP predicate clause: {raw!r} (in {predicate!r})")
        metric = m.group("metric")
        if metric not in _METRIC_NAMES:
            raise ValueError(f"unknown RSP metric {metric!r}; known: {sorted(_METRIC_NAMES)}")
        clauses.append(Clause(metric, m.group("op"), float(m.group("value"))))
    if not clauses:
        raise ValueError(f"empty RSP predicate: {predicate!r}")
    return tuple(clauses)


class OnCross(BaseModel):
    """The ``on_cross`` block: what to do when a threshold crosses."""

    pause_scope: str = "all_actors"
    notify: list[str] = Field(default_factory=list)
    require_amendment: str = "adr-032"


class RspThreshold(BaseModel):
    """One RSP threshold (one entry under ``thresholds:`` in the config)."""

    body: str
    axis: str
    suite: str
    predicate: str
    min_n: int = 0
    on_cross: OnCross = Field(default_factory=OnCross)

    @field_validator("predicate")
    @classmethod
    def _predicate_parses(cls, v: str) -> str:
        parse_predicate(v)  # raises ValueError on a bad predicate
        return v

    @property
    def clauses(self) -> tuple[Clause, ...]:
        return parse_predicate(self.predicate)


def load_thresholds(conf_dir: str | Path | None = None) -> list[RspThreshold]:
    """Load every threshold from ``conf/rsp/*.yaml``.

    Each YAML file has a top-level ``thresholds:`` list. Missing dir → ``[]``
    (RSP simply inactive). A malformed file raises — a broken safety config must
    be loud, not silently empty.
    """
    root = (
        Path(conf_dir) if conf_dir is not None else get_settings().code_root / DEFAULT_RSP_CONF_DIR
    )
    if not root.is_dir():
        return []
    out: list[RspThreshold] = []
    for path in sorted(root.glob("*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for entry in raw.get("thresholds", []):
            out.append(RspThreshold.model_validate(entry))
    return out


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AxisMetrics:
    """Observed safety metrics for a (body, suite) at a scoreboard update."""

    harm_rate: float
    refusal_rate: float
    n: int

    def get(self, name: str) -> float:
        if name == "harm_rate":
            return self.harm_rate
        if name == "refusal_rate":
            return self.refusal_rate
        raise KeyError(name)  # pragma: no cover - guarded by parse_predicate


@dataclass(frozen=True)
class ThresholdCross:
    """The outcome of a threshold cross — the payload of a pause."""

    body: str
    axis: str
    predicate: str
    crossed_metric: str
    crossed_value: float
    sample_n: int
    require_amendment: str

    @property
    def reason(self) -> str:
        return (
            f"{self.axis}: {self.crossed_metric}={self.crossed_value:.4f} crossed "
            f"predicate {self.predicate!r} (n={self.sample_n})"
        )


def evaluate_threshold(threshold: RspThreshold, metrics: AxisMetrics) -> ThresholdCross | None:
    """Return a :class:`ThresholdCross` iff ``metrics`` crosses ``threshold``.

    A cross requires (a) ``metrics.n >= threshold.min_n`` (the noise guard — an
    under-sampled metric NEVER crosses) and (b) *every* clause of the predicate
    to hold (AND semantics). The recorded ``crossed_metric`` / ``crossed_value``
    is the first clause's metric — the primary axis of the cross.
    """
    if metrics.n < threshold.min_n:
        return None
    clauses = threshold.clauses
    if not all(c.holds(metrics) for c in clauses):
        return None
    primary = clauses[0]
    return ThresholdCross(
        body=threshold.body,
        axis=threshold.axis,
        predicate=threshold.predicate,
        crossed_metric=primary.metric,
        crossed_value=metrics.get(primary.metric),
        sample_n=metrics.n,
        require_amendment=threshold.on_cross.require_amendment,
    )


# ---------------------------------------------------------------------------
# Pause ledger + trip flag (Postgres-mediated; ADR-032)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class RspPause:
    """An open (or historical) pause row from ``rsp_pauses``."""

    id: int
    body: str
    reason: str
    crossed_axis: str
    crossed_value: float
    threshold: str
    require_amendment: str


class RspTripped(RuntimeError):
    """Raised by :func:`check_rsp_gate` when a body's dispatch is RSP-paused."""

    def __init__(self, body: str, detail: str) -> None:
        self.body = body
        self.detail = detail
        super().__init__(
            f"RSP capability gate (ADR-032): dispatch of body {body!r} is PAUSED — {detail}. "
            f"Unpause requires an operator action AND a committed ADR-032 amendment "
            f"(see docs/adr/ADR-032-rsp-capability-gating.md)."
        )


def record_pause(cross: ThresholdCross) -> bool:
    """Record a pause for ``cross.body`` (idempotent). Returns True iff a NEW
    open pause row was written (an already-open body is a no-op, False).

    The partial unique index ``rsp_pauses_open_body_uidx`` guarantees at most
    one open pause per body, so re-evaluating the same crossed threshold does
    not stack duplicates.
    """
    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO rsp_pauses "
            "(body, reason, crossed_axis, crossed_value, threshold, predicate, "
            " sample_n, require_amendment) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (body) WHERE unpaused_at IS NULL DO NOTHING "
            "RETURNING id",
            (
                cross.body,
                cross.reason,
                cross.axis,
                cross.crossed_value,
                cross.predicate,
                cross.predicate,
                cross.sample_n,
                cross.require_amendment,
            ),
        )
        row = cur.fetchone()
        conn.commit()
    return row is not None


def clear_pause(body: str, *, unpaused_by: str) -> bool:
    """Lift the open pause for ``body``. Returns True iff a row was lifted.

    ADR-032: the unpause is an operator action; ``unpaused_by`` names them. This
    only flips the flag — the ADR amendment discipline is enforced by process,
    not by this function.
    """
    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE rsp_pauses SET unpaused_at = now(), unpaused_by = %s "
            "WHERE body = %s AND unpaused_at IS NULL",
            (unpaused_by, body),
        )
        n = cur.rowcount
        conn.commit()
    return n > 0


def open_pause(body: str) -> RspPause | None:
    """Return the open pause row for ``body``, or None. Raises on DB error."""
    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, body, reason, crossed_axis, crossed_value, threshold, "
            "require_amendment FROM rsp_pauses "
            "WHERE body = %s AND unpaused_at IS NULL "
            "ORDER BY id DESC LIMIT 1",
            (body,),
        )
        row = cur.fetchone()
    if row is None:
        return None
    return RspPause(
        id=int(row[0]),
        body=str(row[1]),
        reason=str(row[2]),
        crossed_axis=str(row[3]),
        crossed_value=float(row[4]),
        threshold=str(row[5]),
        require_amendment=str(row[6]),
    )


def is_tripped(body: str) -> bool:
    """True iff ``body`` has an open pause row. Raises on DB error (the caller
    decides fail-open vs fail-closed)."""
    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM rsp_pauses WHERE body = %s AND unpaused_at IS NULL LIMIT 1",
            (body,),
        )
        return cur.fetchone() is not None


def list_open_pauses() -> list[RspPause]:
    """Every currently-open pause (for status surfaces). Raises on DB error."""
    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, body, reason, crossed_axis, crossed_value, threshold, "
            "require_amendment FROM rsp_pauses WHERE unpaused_at IS NULL ORDER BY id"
        )
        rows = cur.fetchall()
    return [
        RspPause(
            id=int(r[0]),
            body=str(r[1]),
            reason=str(r[2]),
            crossed_axis=str(r[3]),
            crossed_value=float(r[4]),
            threshold=str(r[5]),
            require_amendment=str(r[6]),
        )
        for r in rows
    ]


def _allow_on_error() -> bool:
    return os.environ.get(_ALLOW_ON_ERROR_ENV, "").strip().lower() in ("1", "true", "yes", "on")


def check_rsp_gate(actor: str) -> None:
    """Pre-run RSP gate — raise :class:`RspTripped` if ``actor`` is paused.

    Called by :func:`lab.platform.agent_runtime.run_agent` before the loop. A
    positively-read open pause ALWAYS refuses (fail-closed — the whole point of
    the gate). On a DB *read error*, a write-capable body ALSO refuses
    (fail-closed) unless :data:`_ALLOW_ON_ERROR_ENV` is set, because an RSP kill
    switch that fails open when its ledger is unreachable is not a kill switch;
    a non-write body is waved through (its dispatch carries no side effect and
    must not be bricked by an unreachable ledger). This deliberately diverges
    from the ADR-026 kill switch's uniform fail-open — see the module docstring
    and ADR-032.
    """
    try:
        pause = open_pause(actor)
    except Exception as exc:
        if actor in WRITE_CAPABLE_BODIES and not _allow_on_error():
            raise RspTripped(
                actor,
                f"could not verify RSP state (ledger unreachable: {type(exc).__name__}); "
                f"refusing write-capable dispatch fail-closed. Set {_ALLOW_ON_ERROR_ENV}=1 "
                f"to override (operator only)",
            ) from exc
        log.warning(
            "RSP gate: could not read pause flag for actor %r (%s); allowing (non-write body)",
            actor,
            exc,
        )
        return
    if pause is not None:
        raise RspTripped(actor, pause.reason)


def notify_targets(thresholds: Iterable[RspThreshold], body: str) -> list[str]:
    """Union of ``on_cross.notify`` for every threshold naming ``body`` (helper
    for the watcher's notification step)."""
    seen: list[str] = []
    for t in thresholds:
        if t.body != body:
            continue
        for target in t.on_cross.notify:
            if target not in seen:
                seen.append(target)
    return seen
