"""Agent action-control: kill switch, budgets, append-only action audit (D5).

The control plane lives in `agent_control` (singleton) + `agent_action_log`
(append-only, hash-chained). The kill switch and budgets are checked by the
agent before any action; the audit records every action it takes.
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from psycopg.types.json import Json

from lab.core.pg_pool import pg_connection
from lab.platform._audit_epoch import AUDIT_SERIALIZATION_EPOCH, classify_fork_groups

#: Stable per-chain Postgres advisory-lock key. ``record_action`` does a
#: SELECT-last-hash-then-INSERT read-modify-write; without serialization two
#: concurrent agents read the same tip and fork the tamper-evidence chain
#: (both new rows share one ``prev_hash``). ``pg_advisory_xact_lock`` taken
#: inside the write transaction serializes the whole RMW and auto-releases on
#: commit/rollback — no schema change, no retry loop. The key is arbitrary but
#: must stay unique across the codebase's advisory locks.
_ACTION_CHAIN_LOCK_KEY = 570_070_071


#: Optional process-global observer of audited actions (ADR-063 amendment
#: 2026-07-11 / `loom-mission-bridge-design`). ``record_action`` is the single
#: choke-point every agent action already flows through, so an external
#: observability plane (the Loom event backbone) subscribes HERE rather than by
#: threading an ``emit`` callback through ``run_agent``. Contract:
#:
#: - fires strictly AFTER the audit row commits (durable-before-visible — a
#:   sink can never observe an action the audit lost);
#: - receives a plain dict (the DAG rule: lab never imports the observer's
#:   types — the bridge projects on its side);
#: - unset (``None``, the default) is a total no-op — zero behavior change;
#: - a raising sink NEVER breaks the audit path (observability must not take
#:   down the body); the first failure is noted once on stderr, then silent.
@dataclass
class _SinkState:
    """Mutable holder for the process-global sink (avoids ``global`` rebinding)."""

    sink: Callable[[Mapping[str, Any]], None] | None = None
    error_noted: bool = False


_SINK_STATE = _SinkState()


def set_action_sink(sink: Callable[[Mapping[str, Any]], None] | None) -> None:
    """Install (or clear, with ``None``) the process-global action sink."""
    _SINK_STATE.sink = sink
    _SINK_STATE.error_noted = False


def _fire_action_sink(payload: Mapping[str, Any]) -> None:
    """Deliver ``payload`` to the sink; swallow (and note once) any failure."""
    sink = _SINK_STATE.sink
    if sink is None:
        return
    try:
        sink(payload)
    except Exception as exc:
        if not _SINK_STATE.error_noted:
            _SINK_STATE.error_noted = True
            print(
                f"lab.platform.control: action sink failed ({exc!r}); "
                "audit unaffected, further sink errors suppressed",
                file=sys.stderr,
            )


def is_killed() -> tuple[bool, str | None]:
    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT killed, killed_reason FROM agent_control WHERE id")
        row = cur.fetchone()
    return (bool(row[0]), row[1]) if row else (False, None)


def kill(reason: str) -> None:
    with pg_connection() as conn, conn.cursor() as cur:
        # ADR-013: a global kill is an incident for every earned-autonomy key.
        # Lock the affected rows, append evidence carrying each prior state,
        # and revoke in the SAME transaction as the kill bit.  There is no
        # interval in which a committed kill coexists with committed authority.
        cur.execute(
            "SELECT actor, side_effect, workflow, clean_streak, ratcheted "
            "FROM authz_ratchet_state WHERE clean_streak <> 0 OR ratcheted FOR UPDATE"
        )
        ratchets = cur.fetchall()
        for actor, side_effect, workflow, clean_streak, ratcheted in ratchets:
            cur.execute(
                "INSERT INTO authz_ratchet_events "
                "(actor, side_effect, workflow, event_type, prior_clean_streak, "
                "clean_streak, prior_ratcheted, ratcheted) "
                "VALUES (%s, %s, %s, 'incident', %s, 0, %s, false)",
                (actor, side_effect, workflow, clean_streak, ratcheted),
            )
        cur.execute(
            "UPDATE authz_ratchet_state SET clean_streak=0, ratcheted=false, "
            "promotion_ref=NULL, updated_at=now() WHERE clean_streak <> 0 OR ratcheted"
        )
        cur.execute(
            "UPDATE agent_control SET killed=true, killed_reason=%s, killed_at=now(), "
            "updated_at=now() WHERE id",
            (reason,),
        )
        conn.commit()


def clear_kill() -> None:
    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE agent_control SET killed=false, killed_reason=NULL, killed_at=NULL, "
            "updated_at=now() WHERE id"
        )
        conn.commit()


def budget_status() -> dict[str, Any]:
    """Today's spend vs configured daily caps (null cap => unlimited)."""
    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT daily_usd_budget, daily_token_budget, daily_gpu_sec_budget "
            "FROM agent_control WHERE id"
        )
        cap = cur.fetchone() or (None, None, None)
        cur.execute(
            "SELECT COALESCE(SUM(cost_usd),0), "
            "COALESCE(SUM(tokens_in),0)+COALESCE(SUM(tokens_out),0), "
            "COALESCE(SUM(cost_gpu_sec),0) "
            "FROM experiment_runs WHERE started_at::date = CURRENT_DATE"
        )
        spent = cur.fetchone() or (0, 0, 0)
    return {
        "usd": {"cap": cap[0], "spent": float(spent[0])},
        "tokens": {"cap": cap[1], "spent": int(spent[1])},
        "gpu_sec": {"cap": cap[2], "spent": float(spent[2])},
    }


def budget_exceeded() -> bool:
    st = budget_status()
    for k in ("usd", "tokens", "gpu_sec"):
        cap = st[k]["cap"]
        if cap is not None and st[k]["spent"] >= float(cap):
            return True
    return False


def _action_row_hash(
    prev_hash: str | None,
    actor: str,
    action: str,
    args: dict[str, Any] | None,
    approved_by: str | None,
    outcome: str | None,
) -> str:
    """Tamper-evidence: bind this action row to the prior row's hash."""
    payload = json.dumps(
        {
            "prev": prev_hash,
            "actor": actor,
            "action": action,
            "args": args,
            "approved_by": approved_by,
            "outcome": outcome,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def record_action(
    actor: str,
    action: str,
    *,
    args: dict[str, Any] | None = None,
    approved_by: str | None = None,
    outcome: str | None = None,
) -> str:
    """Append a hash-chained row to the agent action audit; returns row_hash.

    The SELECT-tip / INSERT read-modify-write is serialized by a transaction
    advisory lock so two concurrent agents can't read the same chain tip and
    fork it. The lock is released when the transaction commits below.

    ENG-7 (2026-07): the previously-accepted ``signature`` parameter was
    removed. It was silently dropped — never written to a column (there is no
    ``signature`` column on ``agent_action_log``) and never folded into
    ``_action_row_hash`` — so it was a false affordance implying an Ed25519
    signature was persisted when none was. No call site passed it. Tamper-
    evidence here rests on the ``REVOKE UPDATE, DELETE ... FROM lab_agent``
    grant in migration 007 (+ the append-only trigger in 018), NOT on the
    unkeyed SHA-256 chain. If a signed-promotion path (ADR-013 §3) is built,
    re-introduce ``signature`` together with a real column AND a place in the
    row hash so it is verifiable.
    """
    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (_ACTION_CHAIN_LOCK_KEY,))
        cur.execute("SELECT row_hash FROM agent_action_log ORDER BY id DESC LIMIT 1")
        last = cur.fetchone()
        prev_hash = last[0] if last else None
        row_hash = _action_row_hash(prev_hash, actor, action, args, approved_by, outcome)
        cur.execute(
            "INSERT INTO agent_action_log (actor, action, args, approved_by, outcome, "
            "prev_hash, row_hash) VALUES (%s,%s,%s,%s,%s,%s,%s)",
            (
                actor,
                action,
                Json(args) if args is not None else None,
                approved_by,
                outcome,
                prev_hash,
                row_hash,
            ),
        )
        conn.commit()
    # Sink fires strictly after commit (see _ACTION_SINK contract above).
    _fire_action_sink(
        {
            "actor": actor,
            "action": action,
            "args": args or {},
            "approved_by": approved_by,
            "outcome": outcome,
            "row_hash": row_hash,
            "prev_hash": prev_hash,
        }
    )
    return row_hash


@dataclass(frozen=True)
class ChainVerification:
    """Result of walking a hash-chained audit table.

    Attributes:
        ok: True iff no break and no fork was found (fully intact chain).
        rows_checked: number of rows walked.
        break_id: ``id`` of the first row whose stored hash / linkage doesn't
            recompute, or ``None`` if the linear chain is intact.
        detail: human-readable description of the first break (empty if ok).
        fork_count: total number of ``prev_hash`` fork groups (historical +
            post-epoch), preserved for backward compatibility.
        historical_fork_count: fork groups whose forking rows all predate
            :data:`AUDIT_SERIALIZATION_EPOCH` — known pre-serialization damage.
        post_epoch_fork_count: fork groups with a forking row at/after the
            epoch — a genuine integrity failure (the lock should prevent it).
        break_is_historical: for a linear break, whether the breaking row was
            written before the epoch; ``None`` when there is no break.
    """

    ok: bool
    rows_checked: int
    break_id: int | None
    detail: str
    fork_count: int
    historical_fork_count: int = 0
    post_epoch_fork_count: int = 0
    break_is_historical: bool | None = None

    @property
    def post_epoch_failure(self) -> bool:
        """True iff a genuine (at/after epoch) break or fork was found.

        This is the CLI's exit gate: pre-serialization forks/breaks are
        expected historical damage and must not fail verification.
        """
        if self.break_id is not None and self.break_is_historical is False:
            return True
        return self.post_epoch_fork_count > 0


def verify_chain() -> ChainVerification:
    """Walk ``agent_action_log`` in ``id`` order and return the first break.

    Recomputes each row's hash from its stored fields + the previous row's
    hash and compares to the persisted ``row_hash``; also flags forks (a
    ``prev_hash`` shared by more than one row). Each break/fork is classified
    against :data:`AUDIT_SERIALIZATION_EPOCH` as historical (pre-serialization)
    or a genuine post-epoch integrity failure. Read-only.
    """
    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, actor, action, args, approved_by, outcome, prev_hash, row_hash, "
            "created_at FROM agent_action_log ORDER BY id ASC"
        )
        rows = cur.fetchall()
        historical_forks, post_epoch_forks = classify_fork_groups(cur, "agent_action_log")
    fork_count = historical_forks + post_epoch_forks

    def _break(i: int, rid: Any, created_at: datetime | None, detail: str) -> ChainVerification:
        historical = created_at is not None and created_at < AUDIT_SERIALIZATION_EPOCH
        return ChainVerification(
            ok=False,
            rows_checked=i + 1,
            break_id=int(rid),
            detail=detail,
            fork_count=fork_count,
            historical_fork_count=historical_forks,
            post_epoch_fork_count=post_epoch_forks,
            break_is_historical=historical,
        )

    expected_prev: str | None = None
    for i, row in enumerate(rows):
        rid, actor, action, args, approved_by, outcome, prev_hash, row_hash, created_at = row
        if i > 0 and prev_hash != expected_prev:
            return _break(
                i,
                rid,
                created_at,
                f"prev_hash mismatch at id={rid}: linked {prev_hash!r}, expected {expected_prev!r}",
            )
        recomputed = _action_row_hash(prev_hash, actor, action, args, approved_by, outcome)
        if recomputed != row_hash:
            return _break(
                i,
                rid,
                created_at,
                f"row_hash mismatch at id={rid}: stored {row_hash!r}, recomputed {recomputed!r}",
            )
        expected_prev = row_hash

    return ChainVerification(
        ok=fork_count == 0,
        rows_checked=len(rows),
        break_id=None,
        detail="" if fork_count == 0 else f"{fork_count} prev_hash fork group(s) detected",
        fork_count=fork_count,
        historical_fork_count=historical_forks,
        post_epoch_fork_count=post_epoch_forks,
        break_is_historical=None,
    )
