"""Action authorization — ADR-013 enforcement layer.

The Lab Agent Runtime (LAR, ADR-012) already had a minimal gate: a per-run
allow-set over side-effect classes. ADR-013 upgrades that single boolean into a
**tiered** decision per (actor, capability, side-effect class):

    auto -> allow          | runtime executes without asking
    human-approve          | runtime pauses, asks a human, executes on approval
    dry-run                | execute against a shadow; never touch the real target
    deny                   | refuse

This module owns the *policy* (which class maps to which tier) and the *decision*
machinery; the LAR owns *enforcement* (calling `decide`, then executing / asking /
shadowing / refusing, and auditing the decision via `record_action`).

Default gate by class (ADR-013 §2):
    read           -> allow
    external_read  -> allow   (egress allowlist is enforced elsewhere / #13)
    write_local    -> require_approval, unless auto-granted for (actor, class)
    irreversible   -> require_approval, NEVER auto in v0

Fail-closed: the default approver denies. require_approval with no wired human
approver therefore resolves to "do not execute" — never a silent allow.

LIVE vs TEST-ONLY
-----------------
LIVE here:
  * the tier policy (`DefaultPolicy.decide`) and its ADR-013 defaults,
  * the auto-grant set model (`AuthzPolicy.grants`),
  * the approval-hook contract (`ApprovalCallback`, fail-closed default),
  * the earned-autonomy ratchet rule and incident reset, operating over a durable
    `PostgresRatchetStore` with append-only transition evidence,
  * signed human promotion through `BrokerApprover`.

TEST-ONLY:
`InMemoryRatchetStore` remains available for unit tests and dry-runs only; its
promotion helper intentionally has no durable or cryptographic guarantees.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

import psycopg
from psycopg.types.json import Json

# ADR-013 side-effect classes (kept loose as str to match the LAR's `SideEffect`
# Literal without a hard import cycle; the runtime validates the concrete values).
SideEffect = Literal["read", "external_read", "write_local", "irreversible"]

#: The four authorization tiers (ADR-013 §2). "allow" is the resolved form of the
#: spec's `auto` gate; the others map 1:1 to the named gates.
Decision = Literal["allow", "require_approval", "dry_run", "deny"]

#: Classes that auto-execute by default (ADR-013 default gate).
_AUTO_BY_DEFAULT: frozenset[str] = frozenset({"read", "external_read"})

#: Reversible-but-mutating; require_approval until earned via the ratchet.
_EARNABLE: frozenset[str] = frozenset({"write_local"})

#: Never auto in v0 — always require_approval regardless of grants/ratchet.
_NEVER_AUTO: frozenset[str] = frozenset({"irreversible"})


# --------------------------------------------------------------------------- #
# Approval hook
# --------------------------------------------------------------------------- #

#: A human-approval hook. Receives a request dict (actor / tool / class / args /
#: capability) and returns True to approve, False to deny. Fail-closed: the
#: default approver (`deny_approver`) always returns False, so an unwired
#: require_approval never silently executes.
ApprovalCallback = Callable[[dict[str, Any]], bool]


def deny_approver(_request: dict[str, Any]) -> bool:
    """Default approver: deny everything (fail-closed)."""
    return False


# --------------------------------------------------------------------------- #
# Earned-autonomy ratchet (ADR-013 §3)
# --------------------------------------------------------------------------- #


@dataclass
class RatchetState:
    """Per-(actor, class, workflow) clean-streak counter.

    `clean_streak` is the number of consecutive approved actions with zero
    overrides/incidents. `ratcheted` records that the streak crossed the
    threshold AND a signed promotion flipped the gate. The in-memory test store
    does not supply production-grade persistence or signature enforcement.
    """

    clean_streak: int = 0
    ratcheted: bool = False


@runtime_checkable
class RatchetStore(Protocol):
    """Stable state-store seam used by the ratchet rule."""

    def get(self, actor: str, side_effect: str, workflow: str) -> RatchetState: ...

    def put(self, actor: str, side_effect: str, workflow: str, state: RatchetState) -> None: ...


@runtime_checkable
class PromotionStore(Protocol):
    """Optional signed-promotion extension implemented by ratchet stores."""

    def promote(
        self,
        actor: str,
        side_effect: str,
        workflow: str,
        state: RatchetState,
        *,
        promotion_ref: str,
        payload: dict[str, Any],
    ) -> RatchetState: ...


@dataclass
class InMemoryRatchetStore:
    """Per-process test/dry-run store; never use for production grants."""

    _states: dict[tuple[str, str, str], RatchetState] = field(default_factory=dict)

    def get(self, actor: str, side_effect: str, workflow: str) -> RatchetState:
        return self._states.get((actor, side_effect, workflow), RatchetState())

    def put(self, actor: str, side_effect: str, workflow: str, state: RatchetState) -> None:
        self._states[(actor, side_effect, workflow)] = state

    def promote(
        self,
        actor: str,
        side_effect: str,
        workflow: str,
        state: RatchetState,
        *,
        promotion_ref: str,
        payload: dict[str, Any],
    ) -> RatchetState:
        del promotion_ref, payload
        promoted = RatchetState(clean_streak=state.clean_streak, ratcheted=True)
        self.put(actor, side_effect, workflow, promoted)
        return promoted


def _ratchet_dsn() -> str:
    return os.environ.get("LAB_PG_DSN", "postgresql:///lab")


def _canonical_promotion(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()


@dataclass
class PostgresRatchetStore:
    """Durable ratchet state plus append-only transition evidence.

    State is loaded eagerly so constructing a new store is the process-restart
    boundary. Writes validate the transition against a row lock; a stale writer
    fails instead of overwriting a newer streak or incident reset.
    """

    dsn: str = field(default_factory=_ratchet_dsn)
    _states: dict[tuple[str, str, str], RatchetState] = field(init=False, default_factory=dict)

    def __post_init__(self) -> None:
        with psycopg.connect(self.dsn, connect_timeout=5) as conn:
            rows = conn.execute(
                "SELECT actor, side_effect, workflow, clean_streak, ratcheted "
                "FROM authz_ratchet_state"
            ).fetchall()
        self._states = {
            (str(row[0]), str(row[1]), str(row[2])): RatchetState(int(row[3]), bool(row[4]))
            for row in rows
        }

    def get(self, actor: str, side_effect: str, workflow: str) -> RatchetState:
        key = (actor, side_effect, workflow)
        # Refresh on every authorization read so an incident written by another
        # process revokes a cached grant immediately.
        with psycopg.connect(self.dsn, connect_timeout=5) as conn:
            row = conn.execute(
                "SELECT clean_streak, ratcheted FROM authz_ratchet_state "
                "WHERE actor = %s AND side_effect = %s AND workflow = %s",
                key,
            ).fetchone()
        state = RatchetState() if row is None else RatchetState(int(row[0]), bool(row[1]))
        self._states[key] = state
        return RatchetState(state.clean_streak, state.ratcheted)

    @staticmethod
    def _current(cur: psycopg.Cursor[Any], key: tuple[str, str, str]) -> RatchetState:
        cur.execute(
            "SELECT clean_streak, ratcheted FROM authz_ratchet_state "
            "WHERE actor = %s AND side_effect = %s AND workflow = %s FOR UPDATE",
            key,
        )
        row = cur.fetchone()
        return RatchetState() if row is None else RatchetState(int(row[0]), bool(row[1]))

    def put(self, actor: str, side_effect: str, workflow: str, state: RatchetState) -> None:
        key = (actor, side_effect, workflow)
        with psycopg.connect(self.dsn, connect_timeout=5) as conn, conn.cursor() as cur:
            prior = self._current(cur, key)
            incident = state == RatchetState()
            clean = (
                state.clean_streak == prior.clean_streak + 1 and state.ratcheted == prior.ratcheted
            )
            if not (incident or clean):
                raise ValueError(f"invalid or stale ratchet transition: {prior!r} -> {state!r}")
            if side_effect in _NEVER_AUTO and state.ratcheted:
                raise ValueError("irreversible authorization can never ratchet")
            cur.execute(
                """
                INSERT INTO authz_ratchet_state
                    (actor, side_effect, workflow, clean_streak, ratcheted)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (actor, side_effect, workflow) DO UPDATE SET
                    clean_streak = EXCLUDED.clean_streak,
                    ratcheted = EXCLUDED.ratcheted,
                    promotion_ref = CASE
                        WHEN EXCLUDED.ratcheted
                        THEN authz_ratchet_state.promotion_ref
                        ELSE NULL
                    END,
                    updated_at = now()
                """,
                (*key, state.clean_streak, state.ratcheted),
            )
            cur.execute(
                """
                INSERT INTO authz_ratchet_events
                    (actor, side_effect, workflow, event_type,
                     prior_clean_streak, clean_streak, prior_ratcheted, ratcheted)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    *key,
                    "incident" if incident else "clean",
                    prior.clean_streak,
                    state.clean_streak,
                    prior.ratcheted,
                    state.ratcheted,
                ),
            )
        self._states[key] = state

    def promote(
        self,
        actor: str,
        side_effect: str,
        workflow: str,
        state: RatchetState,
        *,
        promotion_ref: str,
        payload: dict[str, Any],
    ) -> RatchetState:
        """Persist a promotion only when Broker evidence is approved and signed."""
        if side_effect not in _EARNABLE:
            raise ValueError(f"side effect {side_effect!r} is not eligible for promotion")
        key = (actor, side_effect, workflow)
        with psycopg.connect(self.dsn, connect_timeout=5) as conn, conn.cursor() as cur:
            prior = self._current(cur, key)
            if prior != state or prior.ratcheted:
                raise ValueError("promotion state is stale or already ratcheted")
            cur.execute(
                """
                SELECT resolved_by, note, args
                FROM approval_requests
                WHERE run_ref = %s AND actor = %s
                  AND tool = 'authz_ratchet_promote'
                  AND side_effect = %s AND status = 'approved'
                ORDER BY id DESC LIMIT 1
                """,
                (promotion_ref, actor, side_effect),
            )
            approval = cur.fetchone()
            if approval is None or approval[0] is None or approval[1] is None:
                raise ValueError("ratchet promotion lacks approved Broker evidence")
            approved_by = str(approval[0])
            signature = str(approval[1])
            approved_payload = approval[2]
            if approved_payload != payload:
                raise ValueError("approved promotion payload does not match ratchet state")
            from lab.platform.trust import _verify_signature

            if not _verify_signature(_canonical_promotion(payload), signature):
                raise ValueError("ratchet promotion signature is missing, invalid, or unauthorized")
            promoted = RatchetState(clean_streak=state.clean_streak, ratcheted=True)
            cur.execute(
                """
                INSERT INTO authz_ratchet_events
                    (actor, side_effect, workflow, event_type,
                     prior_clean_streak, clean_streak, prior_ratcheted, ratcheted,
                     promotion_ref, approved_by, signature, promotion_payload)
                VALUES (%s, %s, %s, 'promotion', %s, %s, %s, true, %s, %s, %s, %s)
                """,
                (
                    *key,
                    prior.clean_streak,
                    promoted.clean_streak,
                    prior.ratcheted,
                    promotion_ref,
                    approved_by,
                    signature,
                    Json(payload),
                ),
            )
            cur.execute(
                """
                UPDATE authz_ratchet_state
                SET ratcheted = true, promotion_ref = %s, updated_at = now()
                WHERE actor = %s AND side_effect = %s AND workflow = %s
                """,
                (promotion_ref, *key),
            )
        self._states[key] = promoted
        return promoted


@dataclass
class Ratchet:
    """The earned-autonomy *rule*, over a `RatchetStore`.

    N consecutive clean approved actions of a class on a workflow -> the gate may
    ratchet require_approval -> allow. ANY incident (override / kill / safety veto)
    resets the streak and revokes the ratchet (ADR-013 §3). `irreversible` never
    ratchets in v0.
    """

    threshold: int = 5
    store: RatchetStore = field(default_factory=PostgresRatchetStore)
    approver: ApprovalCallback | None = None

    def record_clean(self, actor: str, side_effect: str, workflow: str) -> RatchetState:
        """Record one clean action; request signed promotion at the threshold."""
        if side_effect in _NEVER_AUTO:
            # irreversible never ratchets; keep a streak for audit but never flip.
            st = self.store.get(actor, side_effect, workflow)
            st = RatchetState(clean_streak=st.clean_streak + 1, ratcheted=False)
            self.store.put(actor, side_effect, workflow, st)
            return st
        prior = self.store.get(actor, side_effect, workflow)
        st = RatchetState(clean_streak=prior.clean_streak + 1, ratcheted=prior.ratcheted)
        self.store.put(actor, side_effect, workflow, st)
        if side_effect not in _EARNABLE or st.ratcheted or st.clean_streak < self.threshold:
            return st

        promotion_ref = f"authz-ratchet-{uuid.uuid4()}"
        payload = {
            "action": "authz_ratchet_promote",
            "actor": actor,
            "side_effect": side_effect,
            "workflow": workflow,
            "clean_streak": st.clean_streak,
            "promotion_ref": promotion_ref,
        }
        approver = self.approver
        if approver is None and isinstance(self.store, PostgresRatchetStore):
            from lab.platform.approvals import BrokerApprover

            approver = BrokerApprover(run_ref=promotion_ref, dsn=self.store.dsn)
        if approver is None or not approver(
            {
                "actor": actor,
                "tool": "authz_ratchet_promote",
                "side_effect": side_effect,
                "capability": "authz.ratchet.promote",
                "args": payload,
                "context": {"promotion_payload": _canonical_promotion(payload).decode()},
            }
        ):
            return st
        if not isinstance(self.store, PromotionStore):
            return st  # fail closed: a plain state store cannot mint promotion
        return self.store.promote(
            actor,
            side_effect,
            workflow,
            st,
            promotion_ref=promotion_ref,
            payload=payload,
        )

    def record_incident(self, actor: str, side_effect: str, workflow: str) -> RatchetState:
        """Any incident resets the streak and revokes the ratchet."""
        st = RatchetState(clean_streak=0, ratcheted=False)
        self.store.put(actor, side_effect, workflow, st)
        return st

    def is_ratcheted(self, actor: str, side_effect: str, workflow: str) -> bool:
        """True if this (actor, class, workflow) has earned auto. Never True for
        `irreversible` (v0)."""
        if side_effect in _NEVER_AUTO:
            return False
        return self.store.get(actor, side_effect, workflow).ratcheted


# --------------------------------------------------------------------------- #
# Policy + Authorizer
# --------------------------------------------------------------------------- #


@runtime_checkable
class Authorizer(Protocol):
    """Resolves a side-effect class to an ADR-013 tier for a given actor/tool."""

    def decide(self, actor: str, tool_name: str, side_effect: str, capability: str) -> Decision: ...


@dataclass
class AuthzPolicy:
    """Default ADR-013 policy.

    `grants` is the per-(actor, side-effect class) auto-grant set: an explicit,
    deny-by-default override letting an earnable class (`write_local`) resolve to
    `allow` without going through the ratchet — e.g. an operator-signed grant.
    `irreversible` is never granted auto in v0 even if present in `grants`.

    `ratchet`, when set, lets an *earned* streak flip `write_local` ->
    `require_approval` to `allow` automatically (ADR-013 §3). The (actor, class,
    workflow) key uses `workflow` (default ""); pass the deployed workflow id to
    scope ratchets per-workflow as the ADR requires.

    `force_dry_run` resolves any otherwise-allowed/approved write to `dry_run`
    (shadow execution) — the safe default for un-trusted rollout.
    """

    grants: set[tuple[str, str]] = field(default_factory=set)
    ratchet: Ratchet | None = None
    workflow: str = ""
    force_dry_run: bool = False

    def _auto_granted(self, actor: str, side_effect: str) -> bool:
        if side_effect in _NEVER_AUTO:  # irreversible: never auto in v0
            return False
        if (actor, side_effect) in self.grants:
            return True
        return self.ratchet is not None and self.ratchet.is_ratcheted(
            actor, side_effect, self.workflow
        )

    def decide(self, actor: str, tool_name: str, side_effect: str, capability: str) -> Decision:
        # Unknown class -> deny (fail-closed).
        if side_effect not in (_AUTO_BY_DEFAULT | _EARNABLE | _NEVER_AUTO):
            return "deny"
        # read / external_read: auto.
        if side_effect in _AUTO_BY_DEFAULT:
            return "allow"
        # From here it's a mutating class. Optional global dry-run shadow.
        if self.force_dry_run:
            return "dry_run"
        # write_local: allow if granted/earned, else require_approval.
        # irreversible: always require_approval (never auto in v0).
        if self._auto_granted(actor, side_effect):
            return "allow"
        return "require_approval"


def default_authorizer(*, workflow: str | None = None) -> AuthzPolicy:
    """ADR-013 defaults over the durable production ratchet, fail-closed.

    Construction intentionally reaches Postgres: inability to load authority
    state is an authorization failure, never a reason to return an unracheted
    policy that could diverge from persisted revocations or grants.
    """
    deployed_workflow = (
        workflow if workflow is not None else os.environ.get("LAB_AGENT_WORKFLOW", "")
    )
    return AuthzPolicy(ratchet=Ratchet(store=PostgresRatchetStore()), workflow=deployed_workflow)
