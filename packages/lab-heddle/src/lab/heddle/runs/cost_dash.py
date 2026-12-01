"""Cost / token / latency aggregation over deployed interactions (Wave-4
assurance, roadmap §47 — *cost-dash*).

The per-interaction trace (:mod:`lab.heddle.runs.interaction`) records, for every
deployed request→response cycle, each LM call's tokens, cost, and latency at full
fidelity — and crucially whether the cost/usage was **provider-exact** or
**estimated** from text length (the :attr:`~lab.heddle.runs.interaction.LLMCall.exact`
flag). This module is the read-side roll-up over that trace: it answers *"what did
agent X / model Y / this time window / this interaction cost, in tokens, dollars,
and latency?"* — while preserving the exact-vs-estimated honesty end-to-end, so a
dashboard never presents an estimate as a billed number.

Two layers:

* :func:`summarize_interactions` — the PURE aggregation core. Folds a list of
  :class:`~lab.heddle.runs.interaction.InteractionRecord` (already-projected read
  models) into a :class:`CostSummary`: a total roll-up plus a per-group breakdown
  by ``agent`` / ``model`` / ``interaction`` / time ``window``. Cost is split into
  a **billed** (provider-exact) and an **estimated** bucket that are never merged;
  latency is reported as p50/p95 with an explicit :attr:`CostRollup.latency_unit`
  so the reader knows whether the percentiles are over whole-interaction durations
  or individual LM-call latencies. No I/O — this is what the tests hammer.

  The per-group token/cost summation is NOT re-implemented here: it folds through
  :class:`lab.heddle.runs.stats.TokenTally` — the identical accumulator the metrics
  exporter (:mod:`lab.heddle.runs.metrics`) and the sentinel budgets fold over the
  raw event log — so a cost panel and a budget trip can never disagree about a
  run's spend. The billed-vs-estimated split is made *structural* over that one
  type: each group keeps two tallies partitioned on call exactness, and the
  latency percentiles use the same ``stats`` helper the reliability estimators do.
  The genuinely-additive value this module adds — the exact-vs-estimated cost
  honesty, the interaction/agent/window grouping, and the text rendering — sits
  *around* that shared accumulator, never a second copy of it.
* :func:`cost_summary` — the store-backed entry point. Gathers the interaction
  records across runs (via :func:`lab.heddle.runs.query.find_runs` for candidate
  selection + :func:`lab.heddle.runs.interaction.list_interactions` per run) and
  hands them to :func:`summarize_interactions`.

Plus :func:`render_summary` — a plain-text table (also a TUI-ready structure via
:meth:`CostSummary.as_dict`) that a control-room view or another consumer renders
without a web stack.

DAG (ADR-017): this lives in ``lab.heddle`` — the TOP of the package DAG —
*because* it reads :mod:`lab.heddle.runs.interaction`, the trace read-model, which
is itself top-of-DAG. An observability-layer home would need an upward
``lab.observability → lab.heddle`` edge (a DAG violation); nothing sits above
heddle, so the aggregation that consumes the trace must live here. It imports only
sideways within ``lab.heddle`` (interaction, query, store) — never up.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

import typer
from lab.heddle.runs.interaction import InteractionRecord, LLMCall, list_interactions
from lab.heddle.runs.stats import TokenTally, _percentile

if TYPE_CHECKING:
    from lab.heddle.runs.commands import FactStore

#: The dimensions a summary can break down by. ``None`` yields the total only.
GroupBy = Literal["agent", "model", "interaction", "window"]
_GROUP_BYS: frozenset[str] = frozenset({"agent", "model", "interaction", "window"})

#: ``latency_unit`` values. Latency percentiles are over per-interaction
#: durations for every grouping EXCEPT ``model`` (where the natural unit is the
#: individual LM call, since one interaction spans several models).
LAT_INTERACTION = "interaction"
LAT_LLM_CALL = "llm_call"

_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


# --------------------------------------------------------------------------- #
# Value objects — the roll-up shapes
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class CostRollup:
    """Aggregated cost/token/latency for one group (or the grand total).

    The exact-vs-estimated honesty is structural: :attr:`cost_usd_exact` is the
    portion whose usage/cost came from the provider (billable), and
    :attr:`cost_usd_estimated` is the portion derived from the ≈4-chars/token
    heuristic (a signal, never a bill). :attr:`cost_usd` is their sum, given only
    for convenience; a consumer that must not conflate the two reads the split.
    :attr:`exact_cost` is ``True`` iff EVERY LM call in the group was
    provider-exact (and there was at least one call)."""

    key: str
    interactions: int
    llm_calls: int
    cached_calls: int
    tokens_in: int
    tokens_out: int
    total_tokens: int
    cost_usd: float
    cost_usd_exact: float
    cost_usd_estimated: float
    exact_cost: bool
    latency_unit: str
    latency_p50_ms: float
    latency_p95_ms: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "interactions": self.interactions,
            "llm_calls": self.llm_calls,
            "cached_calls": self.cached_calls,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "total_tokens": self.total_tokens,
            "cost_usd": self.cost_usd,
            "cost_usd_exact": self.cost_usd_exact,
            "cost_usd_estimated": self.cost_usd_estimated,
            "exact_cost": self.exact_cost,
            "latency_unit": self.latency_unit,
            "latency_p50_ms": self.latency_p50_ms,
            "latency_p95_ms": self.latency_p95_ms,
        }


@dataclass(frozen=True)
class CostSummary:
    """A total roll-up plus a per-group breakdown, with the query that made it.

    ``group_by`` is ``"total"`` for a summary with no breakdown; otherwise the
    dimension name. ``groups`` is sorted by descending total cost, then key."""

    group_by: str
    agent: str | None
    since: datetime | None
    until: datetime | None
    window: str | None
    total: CostRollup
    groups: list[CostRollup]

    def as_dict(self) -> dict[str, Any]:
        return {
            "group_by": self.group_by,
            "agent": self.agent,
            "since": self.since.isoformat() if self.since else None,
            "until": self.until.isoformat() if self.until else None,
            "window": self.window,
            "total": self.total.as_dict(),
            "groups": [g.as_dict() for g in self.groups],
        }


# --------------------------------------------------------------------------- #
# Internal flat rows — one per LM call, one per interaction
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class _CallRow:
    interaction_id: str
    agent: str
    model: str
    ts: datetime | None
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    exact: bool
    cached: bool
    latency_ms: float


@dataclass(frozen=True)
class _ItxRow:
    interaction_id: str
    agent: str
    ts: datetime | None
    duration_ms: float


@dataclass
class _Acc:
    """Mutable accumulator for one group — folded, then frozen into a CostRollup.

    Token/cost summation folds through :class:`~lab.heddle.runs.stats.TokenTally`
    — the SAME accumulator the metrics exporter and the sentinel budgets fold
    (:mod:`lab.heddle.runs.metrics`, :mod:`lab.heddle.runs.sentinel`), so a
    cost-dash figure and a metrics figure can never drift on the arithmetic.
    The billed-vs-estimated split is made *structural* over that one type by
    partitioning into two tallies keyed on each call's provider-exactness:
    :attr:`exact` holds the calls whose usage/cost the provider reported
    (billable), :attr:`estimated` the ≈4-chars/token estimates (a signal, never
    a bill). Their sum is the group total; neither cost bucket is a private
    re-sum. Only the genuinely-additive dimensions cost-dash owns and metrics
    lacks stay here: the per-group interaction set and the latency sample."""

    latency_unit: str
    interactions: set[str] = field(default_factory=set)
    exact: TokenTally = field(default_factory=TokenTally)
    estimated: TokenTally = field(default_factory=TokenTally)
    latencies: list[float] = field(default_factory=list)

    def add_call(self, c: _CallRow) -> None:
        self.interactions.add(c.interaction_id)
        tally = self.exact if c.exact else self.estimated
        tally.add_call(
            tokens_in=c.prompt_tokens,
            tokens_out=c.completion_tokens,
            cost_usd=c.cost_usd,
            cached=c.cached,
        )
        if self.latency_unit == LAT_LLM_CALL:
            self.latencies.append(c.latency_ms)

    def add_interaction(self, itx: _ItxRow) -> None:
        self.interactions.add(itx.interaction_id)
        if self.latency_unit == LAT_INTERACTION:
            self.latencies.append(itx.duration_ms)

    def freeze(self, key: str, *, interactions_override: int | None = None) -> CostRollup:
        lat = sorted(self.latencies)
        n_itx = (
            interactions_override if interactions_override is not None else len(self.interactions)
        )
        # One call == one response in each tally (see TokenTally.add_call), so the
        # call/cached counts come straight off the two tallies — no parallel sum.
        llm_calls = self.exact.responses + self.estimated.responses
        return CostRollup(
            key=key,
            interactions=n_itx,
            llm_calls=llm_calls,
            cached_calls=self.exact.cached_responses + self.estimated.cached_responses,
            tokens_in=self.exact.tokens_in + self.estimated.tokens_in,
            tokens_out=self.exact.tokens_out + self.estimated.tokens_out,
            total_tokens=self.exact.total_tokens + self.estimated.total_tokens,
            cost_usd=self.exact.cost_usd + self.estimated.cost_usd,
            cost_usd_exact=self.exact.cost_usd,
            cost_usd_estimated=self.estimated.cost_usd,
            # Fully-billed iff no estimated call landed in the group (and it has calls).
            exact_cost=self.estimated.responses == 0 and llm_calls > 0,
            latency_unit=self.latency_unit,
            latency_p50_ms=_percentile(lat, 0.5),
            latency_p95_ms=_percentile(lat, 0.95),
        )


# --------------------------------------------------------------------------- #
# Filtering + row extraction
# --------------------------------------------------------------------------- #


def _in_window(ts: datetime | None, since: datetime | None, until: datetime | None) -> bool:
    """Is ``ts`` within ``[since, until]``? A missing ts fails a bounded query."""
    if since is None and until is None:
        return True
    if ts is None:
        return False
    if since is not None and ts < since:
        return False
    return not (until is not None and ts > until)


def _extract_rows(
    records: list[InteractionRecord],
    *,
    agent: str | None,
    since: datetime | None,
    until: datetime | None,
) -> tuple[list[_CallRow], list[_ItxRow]]:
    """Filter records by agent + time window, then flatten to call + itx rows."""
    calls: list[_CallRow] = []
    itxs: list[_ItxRow] = []
    for rec in records:
        if agent is not None and rec.agent != agent:
            continue
        if not _in_window(rec.started_at, since, until):
            continue
        itxs.append(
            _ItxRow(
                interaction_id=rec.interaction_id,
                agent=rec.agent,
                ts=rec.started_at,
                duration_ms=rec.duration_ms,
            )
        )
        for c in rec.llm_calls:
            calls.append(_row_from_call(rec, c))
    return calls, itxs


def _row_from_call(rec: InteractionRecord, c: LLMCall) -> _CallRow:
    return _CallRow(
        interaction_id=rec.interaction_id,
        agent=rec.agent,
        model=c.model,
        ts=rec.started_at,
        prompt_tokens=c.prompt_tokens,
        completion_tokens=c.completion_tokens,
        cost_usd=c.cost_usd,
        exact=c.exact,
        cached=c.cached,
        latency_ms=c.latency_ms,
    )


def _bucket_key(ts: datetime | None, window: timedelta) -> str:
    """The time-window bucket label ``ts`` falls in (epoch-aligned)."""
    if ts is None:
        return "(no-time)"
    ts = ts.astimezone(UTC)
    n = int((ts - _EPOCH) / window)
    start = _EPOCH + n * window
    if window % timedelta(days=1) == timedelta(0):
        return start.date().isoformat()
    return start.strftime("%Y-%m-%dT%H:%M")


# --------------------------------------------------------------------------- #
# The pure aggregation core
# --------------------------------------------------------------------------- #


def summarize_interactions(
    records: list[InteractionRecord],
    *,
    group_by: GroupBy | None = None,
    agent: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    window: timedelta = timedelta(days=1),
) -> CostSummary:
    """Roll up cost/tokens/latency over ``records`` — the pure aggregation core.

    Filters to ``agent`` (exact interaction-agent match) and the ``[since, until]``
    window (on each interaction's start), then produces a grand-total roll-up plus
    a per-group breakdown along ``group_by``:

    * ``"agent"`` / ``"interaction"`` / ``"window"`` — latency is per-interaction
      duration (``latency_unit == "interaction"``); each interaction is counted
      once in its group.
    * ``"model"`` — an interaction's LM calls are split across the models it used,
      so latency is per-LM-call (``latency_unit == "llm_call"``) and an interaction
      is counted once in EACH model group it touched.
    * ``None`` — total only (``groups == []``).

    Cost is always split billed (:attr:`CostRollup.cost_usd_exact`) vs estimated
    (:attr:`CostRollup.cost_usd_estimated`); the two are never merged. Raises
    :class:`ValueError` for an unknown ``group_by``."""
    if group_by is not None and group_by not in _GROUP_BYS:
        raise ValueError(f"unknown group_by {group_by!r} — one of {sorted(_GROUP_BYS)} or None")
    calls, itxs = _extract_rows(records, agent=agent, since=since, until=until)

    total_unit = LAT_LLM_CALL if group_by == "model" else LAT_INTERACTION
    total = _Acc(latency_unit=total_unit)
    for itx in itxs:
        total.add_interaction(itx)
    for c in calls:
        total.add_call(c)
    total_rollup = total.freeze("total", interactions_override=len(itxs))

    groups: list[CostRollup] = []
    if group_by == "model":
        groups = _group_by_model(calls)
    elif group_by == "agent":
        groups = _group_by_interaction_key(calls, itxs, lambda r: r.agent or "-")
    elif group_by == "interaction":
        groups = _group_by_interaction_key(calls, itxs, lambda r: r.interaction_id)
    elif group_by == "window":
        groups = _group_by_interaction_key(calls, itxs, lambda r: _bucket_key(r.ts, window))

    return CostSummary(
        group_by=group_by or "total",
        agent=agent,
        since=since,
        until=until,
        window=_fmt_window(window) if group_by == "window" else None,
        total=total_rollup,
        groups=groups,
    )


def _group_by_model(calls: list[_CallRow]) -> list[CostRollup]:
    """Break down by model — latency over per-LM-call latencies."""
    accs: dict[str, _Acc] = {}
    for c in calls:
        acc = accs.setdefault(c.model or "-", _Acc(latency_unit=LAT_LLM_CALL))
        acc.add_call(c)
    return _sorted([acc.freeze(key) for key, acc in accs.items()])


def _group_by_interaction_key(
    calls: list[_CallRow],
    itxs: list[_ItxRow],
    key_of: Any,
) -> list[CostRollup]:
    """Break down by an interaction-level key — latency over interaction durations.

    ``key_of`` maps an interaction row to its group key; calls are attributed to
    their interaction's key, so cost/tokens and latency agree on the grouping."""
    accs: dict[str, _Acc] = {}
    itx_key: dict[str, str] = {}
    for itx in itxs:
        key = key_of(itx)
        itx_key[itx.interaction_id] = key
        accs.setdefault(key, _Acc(latency_unit=LAT_INTERACTION)).add_interaction(itx)
    for c in calls:
        key = itx_key.get(c.interaction_id)
        if key is not None:
            accs[key].add_call(c)
    return _sorted([acc.freeze(key) for key, acc in accs.items()])


def _sorted(rollups: list[CostRollup]) -> list[CostRollup]:
    """Descending total cost, then key — the display + stable-test order."""
    return sorted(rollups, key=lambda r: (-r.cost_usd, r.key))


def _fmt_window(window: timedelta) -> str:
    total = int(window.total_seconds())
    for unit, secs in (("w", 604800), ("d", 86400), ("h", 3600), ("m", 60)):
        if total % secs == 0:
            return f"{total // secs}{unit}"
    return f"{total}s"


# --------------------------------------------------------------------------- #
# Store-backed entry point
# --------------------------------------------------------------------------- #


def cost_summary(
    *,
    agent: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    group_by: GroupBy | None = None,
    window: timedelta = timedelta(days=1),
    store: FactStore | None = None,
    dsn: str | None = None,
    run_limit: int = 500,
) -> CostSummary:
    """Roll up cost/tokens/latency across runs from the durable event log.

    Selects candidate runs with :func:`lab.heddle.runs.query.find_runs` (narrowed
    by ``agent`` and, safely, ``since`` — a run holding an in-window interaction
    has last-activity ``>= since``; ``until`` is applied precisely per-interaction,
    not to the candidate set), projects each run's interactions, and delegates to
    :func:`summarize_interactions`. ``run_limit`` caps the candidate runs scanned
    (newest activity first) — raise it for a longer history.

    ``store`` defaults to a fresh :class:`~lab.heddle.runs.store.EventStore`
    (``dsn`` or the ``HEDDLE_PG_DSN`` default)."""
    from lab.heddle.runs.query import find_runs
    from lab.heddle.runs.store import EventStore

    fact_store: FactStore = store if store is not None else EventStore(dsn)
    candidates = find_runs(agent=agent, since=since, limit=run_limit, dsn=dsn)
    records: list[InteractionRecord] = []
    for summary in candidates:
        records.extend(list_interactions(fact_store, summary.run_id))
    return summarize_interactions(
        records,
        group_by=group_by,
        agent=agent,
        since=since,
        until=until,
        window=window,
    )


# --------------------------------------------------------------------------- #
# Rendering — a plain-text table (TUI-ready via CostSummary.as_dict)
# --------------------------------------------------------------------------- #


def _fmt_usd(v: float) -> str:
    return f"{v:.6f}"


def render_summary(summary: CostSummary) -> str:
    """Render a :class:`CostSummary` as a plain-text table.

    Billed (provider-exact) and estimated dollars are separate columns — the
    estimated column is prefixed ``~`` and never conflated with billed spend. A
    fully-exact row shows ``exact=yes``; any estimate makes it ``no``. Latency
    percentiles carry their unit in the header so ``p50/p95`` is never ambiguous."""
    lat_unit = summary.total.latency_unit
    lines: list[str] = []
    filt = []
    if summary.agent:
        filt.append(f"agent={summary.agent}")
    if summary.since:
        filt.append(f"since={summary.since.isoformat()}")
    if summary.until:
        filt.append(f"until={summary.until.isoformat()}")
    if summary.window:
        filt.append(f"window={summary.window}")
    head = f"cost summary — group_by={summary.group_by}"
    if filt:
        head += "  [" + " ".join(filt) + "]"
    head += f"  (latency p50/p95 over {lat_unit})"
    lines.append(head)

    header = (
        f"{'GROUP':28} {'ITX':>5} {'LLM':>5} {'TOK_IN':>9} {'TOK_OUT':>9} "
        f"{'BILLED$':>12} {'~EST$':>12} {'exact':>5} {'p50ms':>9} {'p95ms':>9}"
    )
    lines.append(header)
    lines.append("-" * len(header))

    def _row(r: CostRollup) -> str:
        return (
            f"{_trunc(r.key, 28):28} {r.interactions:>5} {r.llm_calls:>5} "
            f"{r.tokens_in:>9} {r.tokens_out:>9} "
            f"{_fmt_usd(r.cost_usd_exact):>12} {'~' + _fmt_usd(r.cost_usd_estimated):>12} "
            f"{'yes' if r.exact_cost else 'no':>5} "
            f"{r.latency_p50_ms:>9.1f} {r.latency_p95_ms:>9.1f}"
        )

    lines.append(_row(summary.total))
    if summary.groups:
        lines.append("-" * len(header))
        lines.extend(_row(g) for g in summary.groups)
    return "\n".join(lines)


def _trunc(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 1] + "…"


# --------------------------------------------------------------------------- #
# CLI — mounted onto the heddle app via register() (the fork.py seam)
# --------------------------------------------------------------------------- #


def register(app: typer.Typer) -> None:
    """Mount ``heddle cost`` on ``app`` (cost-dash text view)."""

    @app.command()
    def cost(
        group_by: str = typer.Option(
            "", "--group-by", help="Break down by: agent | model | interaction | window."
        ),
        agent: str = typer.Option("", "--agent", help="Filter: exact agent name."),
        since: str = typer.Option(
            "", "--since", help="Interactions started at/after (ISO-8601 or 30m/2h/1d ago)."
        ),
        until: str = typer.Option(
            "", "--until", help="Interactions started at/before (ISO-8601 or 30m/2h/1d ago)."
        ),
        window: str = typer.Option(
            "1d", "--window", help="Bucket size for --group-by window (e.g. 1h/1d/1w)."
        ),
        run_limit: int = typer.Option(500, "--run-limit", help="Max candidate runs to scan."),
        as_json: bool = typer.Option(False, "--json", help="Emit the structured summary as JSON."),
    ) -> None:
        """Aggregate cost / tokens / latency across deployed interactions.

        Billed (provider-exact) and estimated dollars are reported separately — an
        estimate is never presented as billed spend.
        """
        from lab.heddle.runs.query import parse_when

        try:
            gb: GroupBy | None = _parse_group_by(group_by)
            since_dt = parse_when(since) if since else None
            until_dt = parse_when(until) if until else None
            win = _parse_window(window)
            summary = cost_summary(
                agent=agent or None,
                since=since_dt,
                until=until_dt,
                group_by=gb,
                window=win,
                run_limit=run_limit,
            )
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=2) from exc

        if as_json:
            typer.echo(json.dumps(summary.as_dict(), indent=2, default=str))
        else:
            typer.echo(render_summary(summary))


def _parse_group_by(value: str) -> GroupBy | None:
    if not value:
        return None
    if value not in _GROUP_BYS:
        raise ValueError(f"unknown --group-by {value!r} — one of {sorted(_GROUP_BYS)}")
    return value  # type: ignore[return-value]  # membership just checked


def _parse_window(value: str) -> timedelta:
    """Parse a bucket size like ``1h`` / ``2d`` / ``1w`` into a timedelta."""
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
    raw = value.strip()
    if len(raw) >= 2 and raw[-1] in units and raw[:-1].isdigit():
        return timedelta(seconds=int(raw[:-1]) * units[raw[-1]])
    raise ValueError(f"unparseable --window {value!r} — use e.g. 1h / 2d / 1w")
