"""Read-only queries for the ADR-008 trust-ladder explorer page.

Backs ``pages/10_Trust_Ladder.py`` — the visual counterpart of the
``lab audit trust`` CLI command (packages/lab-cli/src/lab/cli/audit.py). It
reads the two ADR-008 tables directly:

* ``experiment_runs.trust_level`` — each run's current rung on the ladder.
* ``trust_transitions`` — the append-only, hash-chained promotion log
  (id, run_id, from_level, to_level, actor, is_human, evidence, reason,
  signature, created_at).

The ADR-008 ladder is ``raw -> validity_passed -> reliability_confirmed ->
verification_attempted -> verified -> finding``. The *legality* of a
transition is decided by ``lab.platform.trust._edge_allowed`` (the same policy
enforced on new writes), and the admissibility of ``verified``/``finding``
promotions is decided by the signature machinery (``_authorized_verify_keys`` /
``_verify_signature`` / ``_signing_payload``). We import those from the real
module so this page can never drift from the enforced policy.

Fail-safe by construction: every DB call returns an empty result on error, and
the trust module is imported lazily so the page still renders (degraded) if the
``lab.*`` packages are not importable — this app is intentionally decoupled from
the sibling workspace (see ``lib/db.py``).
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from datetime import datetime
from types import ModuleType
from typing import Any

import psycopg

from . import db

#: Canonical ADR-008 ladder order (raw -> ... -> finding). Mirrors
#: ``lab.platform.trust.TRUST_LEVELS``; kept here only so the distribution
#: funnel can render in ladder order even when the platform package cannot be
#: imported. The *policy* is never duplicated — only this display ordering.
LADDER: tuple[str, ...] = (
    "raw",
    "validity_passed",
    "reliability_confirmed",
    "verification_attempted",
    "verified",
    "finding",
)

#: Rungs that require a signature or an audited human decision (ADR-008 Stage
#: 0b). ``finding`` is signature/human-gated at write time; ``verified`` is the
#: rung findings are promoted from, so both are the integrity-critical set the
#: signature panel scores.
PROMOTION_LEVELS: tuple[str, ...] = ("verified", "finding")


def _trust() -> ModuleType | None:
    """Import ``lab.platform.trust`` lazily; ``None`` if unavailable.

    The dashboard is decoupled from ``lab.*`` on purpose; when the package is
    importable (the normal ``uv run`` launch path) we use the *real* edge policy
    and signature verifier so this view cannot disagree with what the writer
    enforces.
    """
    try:
        return importlib.import_module("lab.platform.trust")
    except Exception:
        return None


def trust_engine_available() -> bool:
    """True iff the ADR-008 policy engine (``lab.platform.trust``) is importable."""
    return _trust() is not None


def _query(sql: str, params: tuple[Any, ...] | None = None) -> list[tuple[Any, ...]]:
    """Run a read-only query, returning rows. Empty list on any failure."""
    try:
        with (
            psycopg.connect(db.pg_dsn(), application_name="eval-dashboard-trust") as conn,
            conn.cursor() as cur,
        ):
            cur.execute(sql, params)
            if cur.description is None:
                return []
            return cur.fetchall()
    except Exception:
        return []


# ---------------------------------------------------------------------------
# (a) trust-level distribution across experiment_runs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LevelBar:
    """One rung of the distribution funnel."""

    level: str
    count: int
    in_ladder: bool


def level_distribution() -> dict[str, int]:
    """Return ``{trust_level: run_count}`` across ``experiment_runs``."""
    rows = _query("SELECT trust_level, COUNT(*) FROM experiment_runs GROUP BY trust_level")
    out: dict[str, int] = {}
    for level, n in rows:
        key = str(level) if level is not None else "(none)"
        out[key] = int(n)
    return out


def ordered_distribution() -> list[LevelBar]:
    """Distribution in ladder order (zero-filled), with any off-ladder levels
    appended after (so an unexpected/legacy level is visible, not hidden)."""
    dist = level_distribution()
    bars: list[LevelBar] = [LevelBar(lvl, dist.get(lvl, 0), True) for lvl in LADDER]
    for lvl, n in dist.items():
        if lvl not in LADDER:
            bars.append(LevelBar(lvl, n, False))
    return bars


# ---------------------------------------------------------------------------
# (b) retrospective illegal-edge scan over all trust_transitions
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class IllegalEdge:
    """A recorded transition that the ADR-008 edge policy would reject."""

    id: int
    run_id: str
    from_level: str | None
    to_level: str
    actor: str
    is_human: bool
    created_at: datetime | None


@dataclass(frozen=True)
class IllegalEdgeScan:
    """Result of scanning every transition against ``_edge_allowed``."""

    available: bool
    scanned: int
    total_illegal: int
    edges: list[IllegalEdge]
    error: str | None = None


def scan_illegal_edges(limit: int = 200) -> IllegalEdgeScan:
    """Scan the whole ``trust_transitions`` log with the live ADR-008 edge
    policy. Edge enforcement gates *new* writes only, so this retrospective pass
    is what surfaces any illegal jump (e.g. ``raw -> verified``) or non-human
    downgrade that predates enforcement, or that a DB-level insert bypassed.

    ``is_human=True`` rows are always legal (an explicit, audited human override
    is recorded in the row itself), exactly as at write time.
    """
    mod = _trust()
    if mod is None:
        return IllegalEdgeScan(
            available=False,
            scanned=0,
            total_illegal=0,
            edges=[],
            error="lab.platform.trust is not importable; cannot apply the ADR-008 edge policy.",
        )
    rows = _query(
        "SELECT id, run_id, from_level, to_level, actor, is_human, created_at "
        "FROM trust_transitions ORDER BY id ASC"
    )
    edges: list[IllegalEdge] = []
    for rid, run_id, fl, tl, actor, is_human, created_at in rows:
        try:
            ok = bool(mod._edge_allowed(fl, tl, is_human=bool(is_human)))
        except Exception:
            ok = True  # never flag on a policy-engine error; only flag a real verdict
        if not ok:
            edges.append(
                IllegalEdge(
                    id=int(rid),
                    run_id=str(run_id),
                    from_level=fl,
                    to_level=str(tl),
                    actor=str(actor),
                    is_human=bool(is_human),
                    created_at=created_at,
                )
            )
    return IllegalEdgeScan(
        available=True,
        scanned=len(rows),
        total_illegal=len(edges),
        edges=edges[:limit],
    )


# ---------------------------------------------------------------------------
# (c) signature status of verified/finding promotions
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SignatureStatus:
    """Signature coverage of the integrity-critical promotions.

    ADR-008 signature/human-gates the ``finding`` rung specifically (a promotion
    to ``finding`` requires ``is_human=True`` or a valid authorized signature);
    ``verified`` is not signature-gated at write time. So the coverage counts
    span both rungs (matching ``lab audit trust``), while the *hard violation*
    count (:attr:`findings_unattested`) is scoped to ``finding`` promotions that
    carry neither a signature nor a recorded human decision.
    """

    total_promotions: int
    signed: int
    keyring_configured: bool
    keyring_size: int
    #: How many carry a signature that VERIFIES against an authorized key. None
    #: when no keyring is configured (signatures are recorded but unverifiable)
    #: or the policy engine is unavailable.
    valid: int | None
    engine_available: bool
    #: Promotions to ``finding`` (the signature/human-gated rung).
    findings_total: int
    #: ``finding`` promotions with NO signature AND ``is_human`` false — the ADR-008
    #: hard violation (a finding recorded with no attestation at all).
    findings_unattested: int

    @property
    def unsigned(self) -> int:
        """Promotions (verified+finding) with no signature at all."""
        return max(self.total_promotions - self.signed, 0)


def signature_status() -> SignatureStatus:
    """Signature coverage of ``verified``/``finding`` promotions.

    Mirrors ``lab audit trust``: count how many promotions carry a signature,
    whether a keyring is configured via ``_authorized_verify_keys`` (env
    ``LAB_TRUST_SIGNING_KEYS``), and — when a keyring exists — how many
    signatures actually VERIFY via ``_verify_signature`` over the canonical
    ``_signing_payload``. Keyless operation records signatures unverified.
    Additionally counts ``finding`` promotions that are wholly unattested (no
    signature and not human) — the ADR-008 hard violation.
    """
    rows = _query(
        "SELECT run_id, to_level, actor, is_human, evidence, reason, signature "
        "FROM trust_transitions WHERE to_level IN ('verified','finding')"
    )
    total = len(rows)
    signed = sum(1 for r in rows if r[6])
    findings_total = sum(1 for r in rows if r[1] == "finding")
    findings_unattested = sum(1 for r in rows if r[1] == "finding" and not r[6] and not bool(r[3]))
    mod = _trust()
    if mod is None:
        return SignatureStatus(
            total, signed, False, 0, None, False, findings_total, findings_unattested
        )
    try:
        keyring = mod._authorized_verify_keys()
    except Exception:
        keyring = []
    if not keyring:
        return SignatureStatus(
            total, signed, False, 0, None, True, findings_total, findings_unattested
        )
    valid = 0
    for run_id, to_level, actor, is_human, evidence, reason, sig in rows:
        try:
            payload = mod._signing_payload(
                run_id, to_level, actor, bool(is_human), evidence, reason
            )
            if mod._verify_signature(payload, sig):
                valid += 1
        except Exception:
            continue
    return SignatureStatus(
        total, signed, True, len(keyring), valid, True, findings_total, findings_unattested
    )


# ---------------------------------------------------------------------------
# (d) per-run promotion timeline
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RunOption:
    """A run that has at least one recorded transition (for the selector)."""

    run_id: str
    n_transitions: int
    current_level: str | None


def runs_with_transitions(limit: int = 500) -> list[RunOption]:
    """Runs that have transition history, most-recently-active first."""
    rows = _query(
        "SELECT t.run_id, COUNT(*) AS n, MAX(r.trust_level) AS lvl "
        "FROM trust_transitions t "
        "LEFT JOIN experiment_runs r ON r.run_id = t.run_id "
        "GROUP BY t.run_id "
        "ORDER BY MAX(t.id) DESC "
        "LIMIT %s",
        (limit,),
    )
    return [
        RunOption(str(rid), int(n), (str(lvl) if lvl is not None else None)) for rid, n, lvl in rows
    ]


@dataclass(frozen=True)
class TransitionRow:
    """One ordered step in a run's promotion timeline."""

    id: int
    from_level: str | None
    to_level: str
    actor: str
    is_human: bool
    reason: str | None
    signed: bool
    created_at: datetime | None
    #: ADR-008 legality of this edge (None if the policy engine is unavailable).
    legal: bool | None


def run_timeline(run_id: str) -> list[TransitionRow]:
    """Ordered transitions for ``run_id`` (ascending id = chronological)."""
    mod = _trust()
    rows = _query(
        "SELECT id, from_level, to_level, actor, is_human, reason, signature, created_at "
        "FROM trust_transitions WHERE run_id = %s ORDER BY id ASC",
        (run_id,),
    )
    out: list[TransitionRow] = []
    for rid, fl, tl, actor, is_human, reason, sig, created_at in rows:
        legal: bool | None
        if mod is None:
            legal = None
        else:
            try:
                legal = bool(mod._edge_allowed(fl, tl, is_human=bool(is_human)))
            except Exception:
                legal = None
        out.append(
            TransitionRow(
                id=int(rid),
                from_level=fl,
                to_level=str(tl),
                actor=str(actor),
                is_human=bool(is_human),
                reason=reason,
                signed=bool(sig),
                created_at=created_at,
                legal=legal,
            )
        )
    return out
