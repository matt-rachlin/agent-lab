"""Audit feed — the human-readable "what did my agent do while I slept" timeline
(Wave-4 fusion, roadmap §46).

A *run* (:mod:`lab.heddle.runs.store`) is the event-sourced life of an agent; an
**interaction** (:mod:`lab.heddle.runs.interaction`) is one deployed
request→response cycle within it, captured at full fidelity. This module is the
read-only *timeline* over those interactions: given a deployed agent (an ASB
:class:`~lab.heddle.bundle.manifest.AgentSystemBundle`), an agent name, or a
single run, it produces an **ordered, typed, chronological feed** of everything
the agent actually did — each interaction's start/finish brackets, every LM call
with its cost, every tool call with its args, result, and *reversibility*, every
decision, and every error — queryable by time window and filterable to just the
side-effecting actions or just the errors.

It adds **no new source of truth and no new writes.** It consumes the interaction
read API (:func:`lab.heddle.runs.interaction.interactions_for_run` /
:func:`~lab.heddle.runs.interaction.list_interactions`) and the raw event log for
per-entry timestamps, and it classifies each tool by the authoritative capability
registry (:mod:`lab.heddle.bundle.capabilities`) so a "send an email" reads as
the irreversible, side-effecting action it is. An optional, best-effort
enrichment correlates a tool-call entry to its ADR-013 ``agent_action_log`` row
(the tamper-evident authorization ledger) for real-world-action provenance.

Three surfaces:

* :class:`FeedScope` — *which* activity the feed covers (one run, one agent, or
  one deployed Bundle by digest), plus the interaction-level scope-isolation
  predicate that guarantees agent A's feed never shows agent B's activity.
* :func:`audit_feed` — the query API: ``audit_feed(agent_or_run, since=, until=,
  kinds=, side_effecting_only=, errors_only=)`` → an :class:`AuditFeed` of
  ordered :class:`FeedEntry` objects.
* :meth:`AuditFeed.render` — the rendered human-readable timeline ("at 03:14 the
  agent sent an email to X; at 03:20 it read file Y").

DAG: this is ``lab.heddle`` (top of the ADR-017 package DAG); it imports only
sideways within ``lab.heddle`` and downward — never up.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import typer
from lab.heddle.bundle.capabilities import BUILTIN_CAPABILITIES, ToolCapability
from lab.heddle.runs.events import Event, EventType
from lab.heddle.runs.interaction import (
    InteractionRecord,
    interactions_for_run,
)
from lab.heddle.runs.store import EventStore

if TYPE_CHECKING:
    from lab.heddle.bundle.manifest import AgentSystemBundle, Reversibility
    from lab.heddle.runs.commands import FactStore

#: The Bundle-digest prefix (``sha256:<hex>``) — how a target string is recognized
#: as an Agent-System-Bundle scope rather than a run id or agent name.
DIGEST_PREFIX = "sha256:"


# --------------------------------------------------------------------------- #
# Typed feed entries
# --------------------------------------------------------------------------- #


class FeedEntryKind(StrEnum):
    """The typed rows the timeline is made of.

    ``INTERACTION_START`` / ``INTERACTION_FINISH`` bracket each deployed cycle;
    ``LLM_CALL`` / ``TOOL_CALL`` / ``DECISION`` are the within-cycle facts; and
    ``ERROR`` is an interaction that ended in failure (a *failed tool call* is a
    ``TOOL_CALL`` with ``is_error`` set, not a separate ``ERROR`` row)."""

    INTERACTION_START = "interaction_start"
    INTERACTION_FINISH = "interaction_finish"
    LLM_CALL = "llm_call"
    TOOL_CALL = "tool_call"
    DECISION = "decision"
    ERROR = "error"


@dataclass(frozen=True)
class FeedEntry:
    """One typed, timestamped row in the chronological feed.

    ``timestamp`` is the real wall-clock time the fact landed on the log (so the
    feed sorts by when the agent *did* the thing); ``detail`` carries the full
    structured fidelity of the entry (verbatim args/result, exact tokens/cost,
    latency); ``summary`` is the one-line human phrasing the renderer prints.

    ``side_effecting`` is ``True`` for a tool call whose effect is not
    ``reversible`` (it changed the world — sent mail, wrote a file, moved money);
    ``is_error`` is ``True`` for a failed tool call or an errored interaction —
    the two flags the ``side_effecting_only`` / ``errors_only`` filters key on."""

    timestamp: datetime
    seq: int
    run_id: str
    interaction_id: str
    kind: FeedEntryKind
    agent: str
    summary: str
    detail: dict[str, Any] = field(default_factory=dict)
    side_effecting: bool = False
    is_error: bool = False
    reversibility: str | None = None
    #: ``False`` when the tool was unknown to the capability registry (and the
    #: Bundle, if any) so its reversibility was conservatively assumed dangerous.
    reversibility_known: bool = True
    cost_usd: float = 0.0

    def as_dict(self) -> dict[str, Any]:
        """JSON-serializable view (``--json`` / machine consumers)."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "seq": self.seq,
            "run_id": self.run_id,
            "interaction_id": self.interaction_id,
            "kind": self.kind.value,
            "agent": self.agent,
            "summary": self.summary,
            "detail": self.detail,
            "side_effecting": self.side_effecting,
            "is_error": self.is_error,
            "reversibility": self.reversibility,
            "reversibility_known": self.reversibility_known,
            "cost_usd": self.cost_usd,
        }


# --------------------------------------------------------------------------- #
# Reversibility classification — the side-effect ground truth
# --------------------------------------------------------------------------- #


def resolve_reversibility(
    tool: str,
    *,
    bundle: AgentSystemBundle | None = None,
    registry: dict[str, ToolCapability] | None = None,
) -> tuple[Reversibility, bool]:
    """Authoritative reversibility of ``tool`` + whether it was known.

    The capability registry (:data:`~lab.heddle.bundle.capabilities.BUILTIN_CAPABILITIES`)
    is ground truth (``email_send`` is irreversible no matter what a Bundle
    claims). A tool absent from the registry falls back to the Bundle's *declared*
    grant when one is in scope; a tool unknown to both is conservatively treated
    as ``irreversible`` (``known=False``) — err toward flagging a possible side
    effect rather than hiding it (the capability module's "more dangerous
    classification wins" posture)."""
    reg = registry if registry is not None else BUILTIN_CAPABILITIES
    cap = reg.get(tool)
    if cap is not None:
        return cap.reversibility, True
    if bundle is not None:
        for grant in bundle.tools:
            if grant.name == tool:
                return grant.reversibility, True
    return "irreversible", False


# --------------------------------------------------------------------------- #
# Scope — which activity the feed covers + the isolation predicate
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class FeedScope:
    """*Which* deployed activity a feed covers, and the isolation guarantee.

    Exactly one of the three is set by the constructors: a single ``run_id``, an
    ``agent`` name (all its runs), or an ``asb_digest`` (all runs deployed under
    one Agent-System Bundle). :meth:`matches_interaction` is the load-bearing
    scope-isolation predicate — applied to every candidate interaction so agent
    A's feed can never include agent B's activity even if both ran in the same
    process / were discovered by a coarser query."""

    run_id: str | None = None
    agent: str | None = None
    asb_digest: str | None = None

    @classmethod
    def for_run(cls, run_id: str) -> FeedScope:
        return cls(run_id=run_id)

    @classmethod
    def for_agent(cls, agent: str) -> FeedScope:
        return cls(agent=agent)

    @classmethod
    def for_bundle(cls, asb_digest: str) -> FeedScope:
        return cls(asb_digest=asb_digest)

    @classmethod
    def parse(cls, target: str, *, store: FactStore | None = None) -> FeedScope:
        """Best-effort auto-detection of a bare ``target`` string.

        ``sha256:…`` → a Bundle digest; otherwise the string is a run id when it
        names an existing run (checked against ``store`` when given), else an
        agent name. Prefer the explicit constructors when the intent matters."""
        if target.startswith(DIGEST_PREFIX):
            return cls.for_bundle(target)
        if store is not None and _run_exists(store, target):
            return cls.for_run(target)
        return cls.for_agent(target)

    def matches_interaction(self, rec: InteractionRecord) -> bool:
        """Whether interaction ``rec`` belongs in this scope (isolation gate)."""
        if self.run_id is not None and rec.run_id != self.run_id:
            return False
        if self.agent is not None and rec.agent != self.agent:
            return False
        return not (self.asb_digest is not None and rec.asb_digest != self.asb_digest)

    def describe(self) -> str:
        if self.run_id is not None:
            return f"run {self.run_id}"
        if self.agent is not None:
            return f"agent {self.agent!r}"
        if self.asb_digest is not None:
            return f"bundle {self.asb_digest}"
        return "everything"


# --------------------------------------------------------------------------- #
# The feed
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class AuditFeed:
    """An ordered, filtered chronological timeline for one scope."""

    scope: FeedScope
    entries: tuple[FeedEntry, ...]
    since: datetime | None = None
    until: datetime | None = None

    @property
    def total_cost_usd(self) -> float:
        return sum(e.cost_usd for e in self.entries)

    @property
    def interaction_ids(self) -> tuple[str, ...]:
        """The distinct interactions represented, in first-appearance order."""
        seen: dict[str, None] = {}
        for e in self.entries:
            seen.setdefault(e.interaction_id, None)
        return tuple(seen)

    @property
    def run_ids(self) -> tuple[str, ...]:
        seen: dict[str, None] = {}
        for e in self.entries:
            seen.setdefault(e.run_id, None)
        return tuple(seen)

    def as_dict(self) -> dict[str, Any]:
        return {
            "scope": self.scope.describe(),
            "since": self.since.isoformat() if self.since else None,
            "until": self.until.isoformat() if self.until else None,
            "entry_count": len(self.entries),
            "interaction_count": len(self.interaction_ids),
            "run_count": len(self.run_ids),
            "total_cost_usd": self.total_cost_usd,
            "entries": [e.as_dict() for e in self.entries],
        }

    def render(self) -> str:
        """A human-readable markdown timeline ("at 03:14 the agent …")."""
        return render_feed(self)


# --------------------------------------------------------------------------- #
# Building entries from an interaction record
# --------------------------------------------------------------------------- #


def _preview(text: str, width: int = 80) -> str:
    text = text.replace("\n", " ").strip()
    return text if len(text) <= width else text[: width - 1] + "…"


def _args_preview(args: dict[str, Any], width: int = 60) -> str:
    return _preview(json.dumps(args, default=str, sort_keys=True), width)


def _entries_for_record(
    rec: InteractionRecord,
    seq_ts: dict[int, datetime],
    *,
    bundle: AgentSystemBundle | None,
    registry: dict[str, ToolCapability] | None,
) -> list[FeedEntry]:
    """Fold ONE interaction record into its ordered feed entries.

    Every within-cycle fact (LM/tool/decision) is dated by its own event's real
    timestamp via ``seq_ts`` (the projection's records carry the fact's ``seq``);
    the brackets use the interaction's ``started_at`` / ``finished_at``."""
    entries: list[FeedEntry] = []

    def ts_for(seq: int, fallback: datetime | None) -> datetime:
        found = seq_ts.get(seq)
        if found is not None:
            return found
        # Fallbacks keep an entry orderable even if a seq→ts lookup misses
        # (e.g. a hand-built fixture that skipped a bracket).
        return fallback or rec.started_at or rec.finished_at or _EPOCH

    iid = rec.interaction_id

    # -- start bracket --------------------------------------------------------
    if rec.started_at is not None:
        entries.append(
            FeedEntry(
                timestamp=rec.started_at,
                seq=rec.seq_first,
                run_id=rec.run_id,
                interaction_id=iid,
                kind=FeedEntryKind.INTERACTION_START,
                agent=rec.agent,
                summary=f"began interaction — {_preview(rec.request)!r}",
                detail={
                    "request": rec.request,
                    "agent": rec.agent,
                    "asb_digest": rec.asb_digest,
                    "status": rec.status,
                },
            )
        )

    # -- LM calls -------------------------------------------------------------
    for c in rec.llm_calls:
        cached = " [cached]" if c.cached else ""
        entries.append(
            FeedEntry(
                timestamp=ts_for(c.seq, rec.started_at),
                seq=c.seq,
                run_id=rec.run_id,
                interaction_id=iid,
                kind=FeedEntryKind.LLM_CALL,
                agent=rec.agent,
                summary=(
                    f"thought with {c.model} "
                    f"({c.prompt_tokens}→{c.completion_tokens} tok, "
                    f"${c.cost_usd:.4f}{'' if c.exact else ' est'}){cached}"
                ),
                detail={
                    "model": c.model,
                    "prompt_tokens": c.prompt_tokens,
                    "completion_tokens": c.completion_tokens,
                    "total_tokens": c.total_tokens,
                    "cost_usd": c.cost_usd,
                    "latency_ms": c.latency_ms,
                    "cached": c.cached,
                    "exact": c.exact,
                    "response": c.response,
                    "tool_calls": c.tool_calls,
                },
                cost_usd=c.cost_usd,
            )
        )

    # -- tool calls (the real-world / side-effecting actions) -----------------
    for t in rec.tool_calls:
        rev, known = resolve_reversibility(t.tool, bundle=bundle, registry=registry)
        side_effecting = rev != "reversible"
        verb = "performed" if side_effecting else "used"
        prefix = "" if t.ok else "FAILED: "
        entries.append(
            FeedEntry(
                timestamp=ts_for(t.seq, rec.started_at),
                seq=t.seq,
                run_id=rec.run_id,
                interaction_id=iid,
                kind=FeedEntryKind.TOOL_CALL,
                agent=rec.agent,
                summary=(
                    f"{prefix}{verb} {t.tool}({_args_preview(t.args)}) "
                    f"→ {_preview(t.result, 60)} [{rev}]"
                ),
                detail={
                    "tool": t.tool,
                    "args": t.args,
                    "result": t.result,
                    "ok": t.ok,
                    "latency_ms": t.latency_ms,
                    "reversibility": rev,
                    "reversibility_known": known,
                },
                side_effecting=side_effecting,
                is_error=not t.ok,
                reversibility=rev,
                reversibility_known=known,
            )
        )

    # -- decisions ------------------------------------------------------------
    for d in rec.decisions:
        entries.append(
            FeedEntry(
                timestamp=ts_for(d.seq, rec.started_at),
                seq=d.seq,
                run_id=rec.run_id,
                interaction_id=iid,
                kind=FeedEntryKind.DECISION,
                agent=rec.agent,
                summary=f"decided to {_preview(d.detail)} [{d.kind}]",
                detail={"kind": d.kind, "detail": d.detail},
            )
        )

    # -- error (an interaction that ended in failure) -------------------------
    if rec.status == "errored":
        err_ts = rec.finished_at or ts_for(rec.seq_last, rec.started_at)
        entries.append(
            FeedEntry(
                timestamp=err_ts,
                seq=rec.seq_last,
                run_id=rec.run_id,
                interaction_id=iid,
                kind=FeedEntryKind.ERROR,
                agent=rec.agent,
                summary=f"error: {_preview(rec.response) or 'interaction errored'}",
                detail={"error": rec.response, "status": rec.status},
                is_error=True,
            )
        )

    # -- finish bracket -------------------------------------------------------
    if rec.finished_at is not None:
        entries.append(
            FeedEntry(
                timestamp=rec.finished_at,
                seq=rec.seq_last,
                run_id=rec.run_id,
                interaction_id=iid,
                kind=FeedEntryKind.INTERACTION_FINISH,
                agent=rec.agent,
                summary=(
                    f"finished interaction ({rec.status}) — {_preview(rec.response)!r} "
                    f"[${rec.cost_usd:.4f}, {rec.duration_ms:.0f}ms]"
                ),
                detail=rec.rollup(),
                cost_usd=0.0,  # cost is attributed to the LM-call entries, not double-counted here
            )
        )

    return entries


_EPOCH = datetime.fromtimestamp(0, tz=datetime.now().astimezone().tzinfo)


def _sort_key(e: FeedEntry) -> tuple[datetime, str, int]:
    return (e.timestamp, e.run_id, e.seq)


# --------------------------------------------------------------------------- #
# Run discovery for a scope
# --------------------------------------------------------------------------- #


def _run_exists(store: FactStore, run_id: str) -> bool:
    return bool(store.replay(run_id))


def _all_run_ids(store: FactStore) -> list[str]:
    """Every run id a non-SQL (offline/test) store holds, via its ``logs`` map."""
    logs = getattr(store, "logs", None)
    if isinstance(logs, dict):
        return list(logs.keys())
    raise TypeError(
        "cannot enumerate runs from this store for an agent/bundle scope — "
        "pass an EventStore, a store exposing a `logs` map, or a run-scoped feed"
    )


def _sql_scope_run_ids(store: EventStore, scope: FeedScope) -> list[str]:
    """Runs matching an agent/bundle scope, discovered in one SQL pass.

    A run is in scope if any of its ``RunStarted`` / ``InteractionStarted`` facts
    carries the matching ``agent`` / ``asb_digest`` payload key — so both an
    ad-hoc worker run (agent on ``RunStarted``) and a served-Bundle run (agent /
    digest on ``InteractionStarted``) are found. Ordered by first activity."""
    import psycopg

    key, value = (
        ("agent", scope.agent) if scope.agent is not None else ("asb_digest", scope.asb_digest)
    )
    types = [EventType.RUN_STARTED.value, EventType.INTERACTION_STARTED.value]
    sql = (
        "SELECT run_id FROM events "
        "WHERE type = ANY(%s) AND payload->>%s = %s "
        "GROUP BY run_id ORDER BY MIN(ts)"
    )
    with psycopg.connect(store.dsn) as conn, conn.cursor() as cur:
        cur.execute(sql, (types, key, value))
        return [str(r[0]) for r in cur.fetchall()]


def _scope_run_ids(store: FactStore, scope: FeedScope) -> list[str]:
    """The run ids a scope covers (coarse discovery; the interaction-level
    :meth:`FeedScope.matches_interaction` is the exact isolation gate)."""
    if scope.run_id is not None:
        return [scope.run_id]
    if isinstance(store, EventStore):
        return _sql_scope_run_ids(store, scope)
    # Offline / generic FactStore: scan every run's log for a matching marker.
    out: list[str] = []
    for rid in _all_run_ids(store):
        if _run_matches_scope(store.replay(rid), scope):
            out.append(rid)
    return out


def _run_matches_scope(events: list[Event], scope: FeedScope) -> bool:
    key = "agent" if scope.agent is not None else "asb_digest"
    want = scope.agent if scope.agent is not None else scope.asb_digest
    for ev in events:
        if ev.type in (EventType.RUN_STARTED, EventType.INTERACTION_STARTED) and (
            str(ev.payload.get(key, "")) == want
        ):
            return True
    return False


# --------------------------------------------------------------------------- #
# The query API
# --------------------------------------------------------------------------- #


def _apply_filters(
    entries: list[FeedEntry],
    *,
    since: datetime | None,
    until: datetime | None,
    kinds: set[FeedEntryKind] | None,
    side_effecting_only: bool,
    errors_only: bool,
    limit: int | None,
) -> list[FeedEntry]:
    out: list[FeedEntry] = []
    for e in entries:
        if since is not None and e.timestamp < since:
            continue
        if until is not None and e.timestamp > until:
            continue
        if kinds is not None and e.kind not in kinds:
            continue
        if side_effecting_only and not e.side_effecting:
            continue
        if errors_only and not e.is_error:
            continue
        out.append(e)
    if limit is not None:
        out = out[:limit]
    return out


def _coerce_kinds(kinds: Iterable[FeedEntryKind | str] | None) -> set[FeedEntryKind] | None:
    if kinds is None:
        return None
    resolved: set[FeedEntryKind] = set()
    for k in kinds:
        resolved.add(k if isinstance(k, FeedEntryKind) else FeedEntryKind(k))
    return resolved


def audit_feed(
    agent_or_run: str | FeedScope,
    *,
    store: FactStore | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    kinds: Iterable[FeedEntryKind | str] | None = None,
    side_effecting_only: bool = False,
    errors_only: bool = False,
    bundle: AgentSystemBundle | None = None,
    registry: dict[str, ToolCapability] | None = None,
    action_log_rows: Iterable[ActionLogRow] | None = None,
    limit: int | None = None,
) -> AuditFeed:
    """Chronological audit feed of what a deployed agent did.

    ``agent_or_run`` is a :class:`FeedScope` or a bare string auto-detected by
    :meth:`FeedScope.parse` (``sha256:…`` → Bundle, an existing run id → that run,
    else an agent name). The feed is every interaction in scope folded into an
    ordered stream of typed :class:`FeedEntry` rows — interaction brackets, LM
    calls (with exact/estimated cost), tool calls (with args, result, and
    *reversibility*), decisions, and errors — sorted by real wall-clock time.

    Filters compose (AND):

    * ``since`` / ``until`` — bound each entry's timestamp (aware datetimes);
    * ``kinds`` — keep only these :class:`FeedEntryKind`\\ s;
    * ``side_effecting_only`` — keep only world-changing tool calls (reversibility
      ≠ ``reversible``);
    * ``errors_only`` — keep only failures (failed tool calls + errored interactions);
    * ``limit`` — cap the number of (already time-ordered) entries.

    ``bundle`` (optional) supplies declared reversibility for tools outside the
    builtin registry; ``action_log_rows`` (optional) enriches side-effecting tool
    calls with their ADR-013 ``agent_action_log`` provenance (see
    :func:`correlate_action_log`). Scope isolation is enforced per-interaction
    (:meth:`FeedScope.matches_interaction`), so agent A's feed never leaks B's."""
    scope = agent_or_run if isinstance(agent_or_run, FeedScope) else None
    resolved_store: FactStore = store if store is not None else EventStore()
    if scope is None:
        assert isinstance(agent_or_run, str)  # narrowed: the non-FeedScope branch
        scope = FeedScope.parse(agent_or_run, store=resolved_store)

    entries: list[FeedEntry] = []
    for run_id in _scope_run_ids(resolved_store, scope):
        events = resolved_store.replay(run_id)
        if not events:
            continue
        seq_ts = {ev.seq: ev.timestamp for ev in events}
        for rec in interactions_for_run(events):
            if not scope.matches_interaction(rec):
                continue
            entries.extend(_entries_for_record(rec, seq_ts, bundle=bundle, registry=registry))

    entries.sort(key=_sort_key)
    if action_log_rows is not None:
        entries = correlate_action_log(entries, list(action_log_rows))

    kind_set = _coerce_kinds(kinds)
    filtered = _apply_filters(
        entries,
        since=since,
        until=until,
        kinds=kind_set,
        side_effecting_only=side_effecting_only,
        errors_only=errors_only,
        limit=limit,
    )
    return AuditFeed(scope=scope, entries=tuple(filtered), since=since, until=until)


# --------------------------------------------------------------------------- #
# ADR-013 agent_action_log provenance (optional, best-effort correlation)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class ActionLogRow:
    """One row of the ADR-013 ``agent_action_log`` tamper-evident ledger.

    The ledger has no run/interaction key (it predates the event store), so
    correlation to a feed entry is by ``(actor≈agent, action==tool, created_at
    within a window of the tool call)`` — best-effort provenance, never a join
    the feed's correctness depends on."""

    actor: str
    action: str
    args: dict[str, Any]
    approved_by: str | None
    outcome: str | None
    row_hash: str
    created_at: datetime


def load_action_log(
    dsn: str,
    *,
    since: datetime | None = None,
    until: datetime | None = None,
    actor: str | None = None,
    limit: int = 1000,
) -> list[ActionLogRow]:
    """Read ``agent_action_log`` rows for the provenance enrichment (raw SQL).

    Owns its own connection (read-only ``SELECT``); never touches the write path.
    ``dsn`` points at the db holding the ADR-013 ledger (migration 007)."""
    import psycopg

    clauses: list[str] = []
    params: list[Any] = []
    if actor is not None:
        clauses.append("actor = %s")
        params.append(actor)
    if since is not None:
        clauses.append("created_at >= %s")
        params.append(since)
    if until is not None:
        clauses.append("created_at <= %s")
        params.append(until)
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = (
        "SELECT actor, action, args, approved_by, outcome, row_hash, created_at "
        f"FROM agent_action_log{where} ORDER BY created_at LIMIT %s"
    )
    params.append(limit)
    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(sql, params)  # pyright: ignore[reportArgumentType]  — composed from fixed fragments
        return [
            ActionLogRow(
                actor=str(r[0]),
                action=str(r[1]),
                args=dict(r[2] or {}),
                approved_by=r[3],
                outcome=r[4],
                row_hash=str(r[5]),
                created_at=r[6],
            )
            for r in cur.fetchall()
        ]


def correlate_action_log(
    entries: list[FeedEntry],
    rows: list[ActionLogRow],
    *,
    window_s: float = 5.0,
) -> list[FeedEntry]:
    """Attach ADR-013 ledger provenance to matching tool-call entries.

    Pure + deterministic. For each ``TOOL_CALL`` entry, the nearest-in-time
    ``agent_action_log`` row with the same ``action`` (== ``tool``) whose
    ``created_at`` is within ``window_s`` is attached under
    ``detail["action_log"]`` (``row_hash`` + ``approved_by`` + ``outcome``) — the
    tamper-evident anchor proving the side-effecting action passed the
    authorization ledger. Each row is used at most once. A tool call with no
    matching row is returned unchanged (the ledger may simply not cover it)."""
    used: set[int] = set()
    out: list[FeedEntry] = []
    for e in entries:
        if e.kind is not FeedEntryKind.TOOL_CALL:
            out.append(e)
            continue
        tool = str(e.detail.get("tool", ""))
        best: int | None = None
        best_dt = window_s
        for i, row in enumerate(rows):
            if i in used or row.action != tool:
                continue
            delta = abs((row.created_at - e.timestamp).total_seconds())
            if delta <= best_dt:
                best, best_dt = i, delta
        if best is None:
            out.append(e)
            continue
        used.add(best)
        row = rows[best]
        detail = {
            **e.detail,
            "action_log": {
                "row_hash": row.row_hash,
                "approved_by": row.approved_by,
                "outcome": row.outcome,
                "created_at": row.created_at.isoformat(),
            },
        }
        out.append(replace(e, detail=detail))
    return out


# --------------------------------------------------------------------------- #
# Rendering — the human-readable "while I slept" timeline
# --------------------------------------------------------------------------- #


def _fmt_time(dt: datetime) -> str:
    return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def render_feed(feed: AuditFeed) -> str:
    """Render an :class:`AuditFeed` as a markdown timeline.

    Each row reads "at <time> the agent <did something>", with side-effecting
    actions and errors flagged so a human scanning the "while I slept" log sees
    the load-bearing moments first."""
    lines: list[str] = []
    lines.append(f"# Audit feed — {feed.scope.describe()}")
    window = "all time"
    if feed.since is not None or feed.until is not None:
        lo = _fmt_time(feed.since) if feed.since is not None else "-inf"
        hi = _fmt_time(feed.until) if feed.until is not None else "+inf"
        window = f"{lo} .. {hi}"
    lines.append(
        f"_{len(feed.entries)} entries across {len(feed.interaction_ids)} "
        f"interaction(s) / {len(feed.run_ids)} run(s); window {window}; "
        f"total ${feed.total_cost_usd:.4f}_"
    )
    lines.append("")
    if not feed.entries:
        lines.append("(no activity)")
        return "\n".join(lines)

    for e in feed.entries:
        flags = ""
        if e.is_error:
            flags += " [ERROR]"
        elif e.side_effecting:
            flags += " [SIDE-EFFECT]"
        if e.reversibility is not None and not e.reversibility_known:
            flags += " [reversibility-unknown]"
        lines.append(f"- {_fmt_time(e.timestamp)}  {e.summary}{flags}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# CLI — mounted onto the heddle app via register() (query/audit pattern)
# --------------------------------------------------------------------------- #


def register(app: typer.Typer) -> None:
    """Mount ``heddle feed`` on ``app`` (call from cli.py)."""

    @app.command()
    def feed(
        target: str = typer.Argument(
            ..., help="A run id, an agent name, or a Bundle digest (sha256:…)."
        ),
        since: str = typer.Option(
            "", "--since", help="Only activity at/after this time (ISO-8601 or 30m/2h/1d ago)."
        ),
        until: str = typer.Option(
            "", "--until", help="Only activity at/before this time (ISO-8601 or 30m/2h/1d ago)."
        ),
        kinds: str = typer.Option(
            "",
            "--kinds",
            help="Comma-separated: interaction_start,interaction_finish,llm_call,"
            "tool_call,decision,error.",
        ),
        side_effecting: bool = typer.Option(
            False, "--side-effecting", help="Only world-changing tool calls (send/write/pay)."
        ),
        errors: bool = typer.Option(
            False, "--errors", help="Only failures (failed tool calls + errored interactions)."
        ),
        limit: int = typer.Option(0, "--limit", help="Cap entries (0 = no cap)."),
        json_out: bool = typer.Option(False, "--json", help="Emit JSON instead of the timeline."),
    ) -> None:
        """Chronological audit feed — what a deployed agent did, while you slept.

        A read-only projection of the event log: every interaction's LM calls,
        tool calls (with args + reversibility), decisions, cost, and outcome,
        ordered by time and filterable to just the side-effecting actions or the
        errors.
        """
        from lab.heddle.runs.query import parse_when

        try:
            kind_list = [k.strip() for k in kinds.split(",") if k.strip()] or None
            kind_set = _coerce_kinds(kind_list)
        except ValueError as exc:
            known = ", ".join(k.value for k in FeedEntryKind)
            typer.echo(f"{exc} — known kinds: {known}", err=True)
            raise typer.Exit(code=2) from exc
        try:
            since_dt = parse_when(since) if since else None
            until_dt = parse_when(until) if until else None
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=2) from exc

        result = audit_feed(
            target,
            store=EventStore(),
            since=since_dt,
            until=until_dt,
            kinds=kind_set,
            side_effecting_only=side_effecting,
            errors_only=errors,
            limit=limit or None,
        )
        if json_out:
            typer.echo(json.dumps(result.as_dict(), indent=2, default=str))
            return
        typer.echo(result.render())
