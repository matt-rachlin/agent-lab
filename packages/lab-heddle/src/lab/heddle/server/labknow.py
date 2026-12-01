"""Read helpers over the lab's knowledge + trust state (Phase 4 endpoints).

Findings / trust ledger (ADR-008) / action-log audit (ADR-013) / scoreboard /
attention rollup. Read-only + defensive. Trust promotions + finding mints stay
human-gated control actions elsewhere; this module only surfaces the record.
"""

from __future__ import annotations

import os
from typing import Any

import psycopg


def _dsn() -> str:
    return os.environ.get("LAB_PG_DSN", "postgresql:///lab")


def _conn() -> psycopg.Connection:
    return psycopg.connect(_dsn(), connect_timeout=5)


def _trust_by_slug() -> dict[str, str]:
    """slug → the real per-finding trust_level, read from doc frontmatter.

    The ``findings.min_trust_seen`` column is a uniform legacy placeholder
    (``"legacy"`` for every row, off the ADR-008 ladder) — grouping on it
    collapses the whole trust distribution to one off-ladder bucket. The
    authoritative trust is the doc-frontmatter ``trust_level`` (ADR-008), which
    ``lab.core.finding.list_findings`` already parses per file; reuse it so the
    GUI matches ``lab finding list`` exactly. Degrades to empty on any failure.
    """
    try:
        from lab.core.finding import list_findings as _core_list

        return {str(r["slug"]): str(r.get("trust_level") or "unverified") for r in _core_list()}
    except Exception:
        return {}


# --------------------------------------------------------------------------- #
# Findings + research navigator (spec §5 E1)
# --------------------------------------------------------------------------- #
def list_findings(*, limit: int = 200) -> list[dict[str, Any]]:
    sql = """
        SELECT slug, claim, confidence, source_exp, status, created_at,
               superseded_by, min_trust_seen, mlflow_run_id
        FROM findings ORDER BY created_at DESC NULLS LAST LIMIT %s
    """
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(sql, (limit,))
            rows = cur.fetchall()
    except Exception:
        return []
    trust = _trust_by_slug()
    return [
        {
            "slug": r[0],
            "claim": r[1],
            "confidence": r[2],
            "source_exp": r[3],
            "status": r[4],
            "created_at": r[5].isoformat() if r[5] else None,
            "superseded_by": r[6],
            # Surface the real doc-frontmatter trust_level (the legacy DB column
            # is a uniform placeholder); fall back to it only if the doc read
            # failed for this slug.
            "min_trust_seen": trust.get(str(r[0])) or r[7] or "unverified",
            "mlflow_run_id": r[8],
        }
        for r in rows
    ]


# --------------------------------------------------------------------------- #
# Trust ledger (ADR-008; spec §5 E2)
# --------------------------------------------------------------------------- #
_LADDER = [
    "raw",
    "validity_passed",
    "reliability_confirmed",
    "verification_attempted",
    "verified",
    "finding",
]


def trust_ledger(
    *, limit: int = 300, run_id: str | None = None, actor: str | None = None
) -> dict[str, Any]:
    # NB: leave `clauses` un-annotated so its elements stay LiteralString — an
    # explicit `list[str]` widens them and pyright then rejects the composed
    # f-string at cur.execute (QueryNoTemplate wants LiteralString). Matches the
    # sibling action_log pattern in this module.
    clauses = []
    params: list[Any] = []
    if run_id:
        clauses.append("run_id = %s")
        params.append(run_id)
    if actor:
        clauses.append("actor = %s")
        params.append(actor)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = f"""
        SELECT id, run_id, from_level, to_level, actor, is_human, reason,
               (signature IS NOT NULL) AS signed, created_at
        FROM trust_transitions {where}
        ORDER BY id DESC LIMIT %s
    """
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(sql, (*params, limit))
            rows = cur.fetchall()
            # Whole-table rollups so the view can summarize 30k+ automated
            # gate/verifier transitions as a handful of per-actor counts instead
            # of dumping a wall of near-identical rows (only the newest `limit`
            # are ever fetched, so client-side counting would be wrong).
            cur.execute("SELECT count(*), count(*) FILTER (WHERE is_human) FROM trust_transitions")
            totals = cur.fetchone() or (0, 0)
            cur.execute(
                "SELECT actor, count(*), max(created_at) FROM trust_transitions "
                "GROUP BY actor ORDER BY count(*) DESC LIMIT 40"
            )
            by_actor = [
                {"actor": a, "count": int(c), "last": ts.isoformat() if ts else None}
                for a, c, ts in cur.fetchall()
            ]
    except Exception:
        return {"transitions": [], "ladder": _LADDER, "by_actor": [], "total": 0, "human_total": 0}
    return {
        "ladder": _LADDER,
        "total": int(totals[0]),
        "human_total": int(totals[1]),
        "by_actor": by_actor,
        "transitions": [
            {
                "id": r[0],
                "run_id": r[1],
                "from_level": r[2],
                "to_level": r[3],
                "actor": r[4],
                "is_human": r[5],
                "reason": r[6],
                "signed": r[7],
                "created_at": r[8].isoformat() if r[8] else None,
            }
            for r in rows
        ],
    }


# --------------------------------------------------------------------------- #
# Action-log audit explorer (ADR-013; spec §5 E4)
# --------------------------------------------------------------------------- #
def action_log(
    *, limit: int = 200, actor: str | None = None, outcome: str | None = None
) -> list[dict[str, Any]]:
    clauses = []
    params: list[Any] = []
    if actor:
        clauses.append("actor = %s")
        params.append(actor)
    if outcome:
        clauses.append("outcome = %s")
        params.append(outcome)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(limit)
    sql = f"""
        SELECT id, actor, action, approved_by, outcome, created_at
        FROM agent_action_log {where} ORDER BY id DESC LIMIT %s
    """
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
    except Exception:
        return []
    return [
        {
            "id": r[0],
            "actor": r[1],
            "action": r[2],
            "approved_by": r[3],
            "outcome": r[4],
            "created_at": r[5].isoformat() if r[5] else None,
        }
        for r in rows
    ]


# --------------------------------------------------------------------------- #
# Scoreboard (ADR-009; spec §5 E3) — verified findings by status/trust
# --------------------------------------------------------------------------- #
def scoreboard() -> dict[str, Any]:
    try:
        with _conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT status, count(*) FROM findings GROUP BY status")
            by_status: dict[str, int] = dict(cur.fetchall())
    except Exception:
        return {"by_status": {}, "by_trust": {}, "ladder": _LADDER}
    # Distribute over the REAL trust_level (doc frontmatter), not the uniform
    # ``min_trust_seen`` placeholder — otherwise every finding collapses into one
    # off-ladder "legacy" bucket and the ladder renders all-zero.
    from collections import Counter

    by_trust = dict(Counter(_trust_by_slug().values()))
    return {"by_status": by_status, "by_trust": by_trust, "ladder": _LADDER}


# --------------------------------------------------------------------------- #
# Attention rollup (spec §5 G2) — everything needing the human, in one list
# --------------------------------------------------------------------------- #
def _approval_summary(a: dict[str, Any]) -> str:
    """A human-first one-liner for a pending broker approval (not raw tool jargon)."""
    actor = a.get("actor", "an agent")
    tool = a.get("tool", "")
    side_effect = a.get("side_effect", "")
    if tool == "authz_ratchet_promote" or a.get("capability") == "authz.ratchet.promote":
        streak = (a.get("args") or {}).get("clean_streak")
        streak_txt = f"{streak} clean actions" if isinstance(streak, int) else "a clean streak"
        return (
            f"{actor} requests an autonomy promotion ({streak_txt}) — "
            f"approve to let it run future {side_effect or 'gated'} actions with less gating"
        )
    return f"{actor} is blocked, waiting to run {tool} ({side_effect})"


def attention(indexer_snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    # pending approvals (both lanes are on the entity index as attention flags +
    # the broker table); count the lab-broker pending here.
    try:
        from lab.platform.approvals import list_pending

        for a in list_pending(limit=50):
            items.append(
                {
                    "kind": "approval",
                    "urgency": "high",
                    "summary": _approval_summary(a),
                    # An approval's run_ref is the blocked body's NAME (e.g.
                    # "authz-ratchet-…"), not a substrate run id — deriving a
                    # "run/<ref>" link navigates to a dead hash that dumps the
                    # user on the Fleet board. Route to the Approvals view.
                    "link": "approvals",
                }
            )
    except Exception:  # noqa: S110 — approvals optional; attention degrades
        pass
    # fleet-derived: awaiting-confirmation runs + orphan containers + errored.
    for e in indexer_snapshot.get("entities", []):
        for flag in e.get("attention", []):
            # "approval" flags are already surfaced above from the broker table
            # (with richer detail); skip them here so they aren't double-listed.
            if flag == "approval":
                continue
            urgency = "high" if flag in ("awaiting-confirmation", "orphan-container") else "med"
            link = None
            if e["entity"].startswith("run:"):
                link = "run/" + e["entity"][4:]
            elif e["entity"].startswith("container:"):
                link = "containers"
            items.append(
                {
                    "kind": flag,
                    "urgency": urgency,
                    "summary": f"{e.get('label', e['entity'])}: {flag}",
                    "link": link,
                }
            )
    # kill switch engaged?
    try:
        from lab.heddle.server import labdata

        ks = labdata.kill_switch_state()
        if ks.get("killed"):
            items.insert(
                0,
                {
                    "kind": "kill-switch",
                    "urgency": "critical",
                    "summary": "GLOBAL KILL SWITCH ENGAGED",
                    "link": "queues",
                },
            )
    except Exception:  # noqa: S110 — kill-switch read optional
        pass
    order = {"critical": 0, "high": 1, "med": 2, "low": 3}
    items.sort(key=lambda i: order.get(i["urgency"], 9))
    return items
