"""Read helpers over the agent-research instruments (Phase 6).

Run diff (over the substrate log), failure clustering, trajectory-corpus mining
(over the action log), and behavioral comparison across actors. Read-only.
Forking is the one control action (a new run, gated in rest.py) — the diff/
replay reads here make the intervention loop legible. Every function degrades
to an empty shape rather than raising into a request.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from typing import Any

import psycopg


def _dsn() -> str:
    return os.environ.get("LAB_PG_DSN", "postgresql:///lab")


#: Upper bound on a free-text search term. Keeps a hostile query from forcing a
#: multi-megabyte pattern or a pathological full-table wildcard scan.
_MAX_QUERY = 256


def _like(text: str) -> str:
    """Bounded ``%…%`` ILIKE pattern with LIKE metacharacters escaped.

    A literal ``%`` / ``_`` in the query matches itself rather than acting as a
    wildcard (backslash is Postgres's default LIKE escape character).
    """
    t = text[:_MAX_QUERY]
    escaped = t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


# --------------------------------------------------------------------------- #
# Failure clustering (spec §5 B6) — cluster action-log denials + blocks
# --------------------------------------------------------------------------- #
def failure_clusters(*, limit: int = 2000) -> dict[str, Any]:
    """Cluster recent failure-shaped action-log rows by signature."""
    try:
        with psycopg.connect(_dsn(), connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute(
                # NB: the literal ``%`` in ``blocked:%`` MUST be doubled to
                # ``%%`` — psycopg3 scans the whole statement for placeholders
                # and rejects a bare ``%`` when any ``%s`` is present (it raises
                # before a row is read, which the ``except`` below would swallow
                # into a permanent false-empty). ``behavior()`` doubles it too.
                """
                SELECT actor, action, outcome
                FROM agent_action_log
                WHERE outcome IN
                        ('denied', 'error', 'killed', 'budget_exceeded',
                         'real_person_no_consent', 'blocked', 'failed')
                   OR action LIKE 'blocked:%%'
                ORDER BY id DESC LIMIT %s
                """,
                (limit,),
            )
            rows = cur.fetchall()
    except Exception:
        return {"clusters": [], "total": 0}
    sig: Counter[str] = Counter()
    examples: dict[str, dict[str, Any]] = {}
    for actor, action, outcome in rows:
        # signature = the outcome + the action prefix (tool name / block reason).
        prefix = str(action).split(":", 1)[0] if action else "?"
        key = f"{outcome or 'block'} · {prefix}"
        sig[key] += 1
        examples.setdefault(key, {"actor": actor, "action": action, "outcome": outcome})
    clusters = [
        {"signature": k, "count": c, "example": examples[k]} for k, c in sig.most_common(40)
    ]
    return {"clusters": clusters, "total": sum(sig.values())}


# --------------------------------------------------------------------------- #
# Corpus miner (spec §5 F4) — full-text-ish search over the action log
# --------------------------------------------------------------------------- #
def corpus_search(query: str, *, limit: int = 100) -> dict[str, Any]:
    q = (query or "").strip()[:_MAX_QUERY]
    if not q:
        return {"query": q, "hits": [], "total": 0}
    like = _like(q)
    try:
        with psycopg.connect(_dsn(), connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, actor, action, outcome, created_at
                FROM agent_action_log
                WHERE action ILIKE %s OR actor ILIKE %s OR outcome ILIKE %s
                ORDER BY id DESC LIMIT %s
                """,
                (like, like, like, limit),
            )
            rows = cur.fetchall()
            cur.execute(
                "SELECT count(*) FROM agent_action_log "
                "WHERE action ILIKE %s OR actor ILIKE %s OR outcome ILIKE %s",
                (like, like, like),
            )
            total_row = cur.fetchone()
    except Exception:
        return {"query": q, "hits": [], "total": 0}
    return {
        "query": q,
        "total": int(total_row[0]) if total_row else 0,
        "hits": [
            {
                "id": r[0],
                "actor": r[1],
                "action": r[2],
                "outcome": r[3],
                "created_at": r[4].isoformat() if r[4] else None,
            }
            for r in rows
        ],
    }


# --------------------------------------------------------------------------- #
# Behavioral comparator (spec §5 F2) — per-actor action distributions
# --------------------------------------------------------------------------- #
def behavior(actors: list[str] | None = None) -> dict[str, Any]:
    """Per-actor behavioral profile: action-kind mix, denial/dry-run rates."""
    where = ""
    params: list[Any] = []
    if actors:
        # Exact-match, parameterized (no injection) — but bound the list and each
        # name so a hostile caller can't inflate the query with a huge payload.
        bounded = [a[:_MAX_QUERY] for a in actors[:200]]
        where = "WHERE actor = ANY(%s)"
        params.append(bounded)
    sql = f"""
        SELECT actor,
               count(*) AS total,
               count(*) FILTER (WHERE outcome = 'denied') AS denied,
               count(*) FILTER (WHERE outcome = 'dry_run') AS dry_run,
               count(*) FILTER (WHERE action LIKE 'tool:%%') AS tool_calls,
               count(*) FILTER (WHERE action LIKE 'blocked:%%') AS blocked
        FROM agent_action_log {where}
        GROUP BY actor ORDER BY total DESC LIMIT 40
    """
    try:
        with psycopg.connect(_dsn(), connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            rows = cur.fetchall()
    except Exception:
        return {"actors": []}
    return {
        "actors": [
            {
                "actor": r[0],
                "total": r[1],
                "denied": r[2],
                "dry_run": r[3],
                "tool_calls": r[4],
                "blocked": r[5],
                "denial_rate": (r[2] / r[1]) if r[1] else 0.0,
            }
            for r in rows
        ]
    }


# --------------------------------------------------------------------------- #
# Actor picker for the comparator / corpus filters
# --------------------------------------------------------------------------- #
def top_actors(*, limit: int = 40) -> list[str]:
    try:
        with psycopg.connect(_dsn(), connect_timeout=5) as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT actor, count(*) FROM agent_action_log GROUP BY actor ORDER BY count(*) DESC LIMIT %s",
                (limit,),
            )
            return [str(r[0]) for r in cur.fetchall() if r[0]]
    except Exception:
        return []


_RUN_ID_RE = re.compile(r"^[A-Za-z0-9:_.\-]+$")


def valid_run_ref(run_id: str) -> bool:
    return bool(run_id) and len(run_id) <= 128 and bool(_RUN_ID_RE.match(run_id))
