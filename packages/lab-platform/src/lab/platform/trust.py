"""ADR-008 result-trust lifecycle: hash-chained transitions + validity gate.

`record_transition` appends an append-only, hash-chained row to
`trust_transitions` and advances `experiment_runs.trust_level`. The chain is
global and assumes serialized writes (the sweep GPU group); DB-level append-only
grants and Ed25519 signature enforcement on verified/finding promotions land in
Stage 0b action-control (#10). See docs/adr/ADR-008-result-trust-lifecycle.md.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import psycopg
from psycopg.types.json import Json

from lab.core.pg_pool import pg_connection
from lab.platform._audit_epoch import AUDIT_SERIALIZATION_EPOCH, classify_fork_groups

#: Stable per-chain Postgres advisory-lock key (see control._ACTION_CHAIN_LOCK_KEY
#: for the rationale). Distinct from the action-log key so the two chains don't
#: serialize against each other.
_TRUST_CHAIN_LOCK_KEY = 570_070_060

#: Hash-formula v2 epoch (audit Codex CORRECTNESS trust.py:39). Before this, the
#: row hash covered everything EXCEPT ``signature`` and ``created_at`` — so those
#: security-relevant fields could be mutated without a hash mismatch. From this
#: moment new rows fold both into the hash. Verification picks the formula by the
#: row's ``created_at`` (annotate-not-rewrite, like AUDIT_SERIALIZATION_EPOCH), so
#: the ~27k historical rows keep verifying under v1.
HASH_V2_EPOCH = datetime(2026, 7, 11, 16, 0, 0, tzinfo=timezone(timedelta(hours=-4)))

TRUST_LEVELS = (
    "raw",
    "validity_passed",
    "reliability_confirmed",
    "verification_attempted",
    "verified",
    "finding",
)

#: The authority-gated upper rungs (TS-07). A non-human promotion to either MUST
#: carry a signature that verifies against ``LAB_TRUST_SIGNING_KEYS`` when a
#: keyring is configured; in keyless (interim) mode a signature is recorded
#: unverified but is still required (is_human is the only keyless bypass). Before
#: TS-07 only ``finding`` was gated, so a DB-authorized process could mint an
#: UNSIGNED ``verified`` edge — the exact authority-boundary hole this closes.
_UPPER_RUNGS = frozenset({"verified", "finding"})

#: The highest trust rung a run may reach WITHOUT pre-registration (ADR-008 §"non-
#: pre-registered results cap at validity_passed") or when it used a cloud-tier
#: actor (ADR-050 §"cloud trust ceiling" — cloud models are opaque + version-drift,
#: so any composition using one caps at validity_passed). External audit CDX-01
#: found `record_transition` enforced NEITHER ceiling, so an un-pre-registered or
#: cloud-actor run could be promoted straight to `verified`/`finding`. The index of
#: a level in TRUST_LEVELS is its rank; a promotion whose target rank exceeds this
#: ceiling is refused for non-human writers (an audited is_human override still
#: wins, e.g. to record a deliberate exception).
_CEILING_LEVEL = "validity_passed"
_CEILING_RANK = TRUST_LEVELS.index(_CEILING_LEVEL)

#: Allowed non-human transition edges (audit Codex CORRECTNESS trust.py:129).
#: Derived from the observed live chain + the ADR-008 ladder. A `None` key is a
#: run with no prior trust_level. Idempotent same-level re-records are allowed.
#: An edge NOT listed here is rejected UNLESS ``is_human=True`` (an explicit,
#: audited human override — e.g. a retraction/downgrade). This is a runtime gate
#: on NEW transitions only; it never touches historical rows.
_ALLOWED_EDGES: dict[str | None, frozenset[str]] = {
    None: frozenset({"raw", "validity_passed"}),
    "raw": frozenset({"raw", "validity_passed"}),
    "validity_passed": frozenset(
        {"validity_passed", "reliability_confirmed", "verification_attempted"}
    ),
    "reliability_confirmed": frozenset(
        {"reliability_confirmed", "verification_attempted", "verified"}
    ),
    "verification_attempted": frozenset(
        {"verification_attempted", "reliability_confirmed", "verified"}
    ),
    "verified": frozenset({"verified", "finding"}),
    "finding": frozenset({"finding"}),
}


def _edge_allowed(from_level: str | None, to_level: str, *, is_human: bool) -> bool:
    """True iff from_level -> to_level is a permitted non-human promotion, or a
    human override. Blocks the illegal jumps (raw -> verified) + auto-downgrades."""
    if is_human:
        return True  # explicit human decision (retraction/downgrade) — audited via the row
    return to_level in _ALLOWED_EDGES.get(from_level, frozenset())


def _signing_payload(
    run_id: str,
    to_level: str,
    actor: str,
    is_human: bool,
    evidence: dict[str, Any] | None,
    reason: str | None,
) -> bytes:
    """Canonical bytes a promotion authority signs (caller-known intent fields;
    from_level/prev_hash are DB-derived and excluded)."""
    return json.dumps(
        {
            "run_id": run_id,
            "to": to_level,
            "actor": actor,
            "is_human": is_human,
            "evidence": evidence,
            "reason": reason,
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode()


def _authorized_verify_keys() -> list[Any]:
    """Load authorized Ed25519 public keys from ``LAB_TRUST_SIGNING_KEYS`` (a file
    of hex-encoded 32-byte keys, one per line, ``#`` comments). Empty list when no
    keyring is configured (keyless operation — signatures recorded but unverified)."""
    import os
    from pathlib import Path

    path = os.environ.get("LAB_TRUST_SIGNING_KEYS")
    if not path or not Path(path).exists():
        return []
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    keys: list[Any] = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        token = line.split()[-1]  # allow "name <hex>"
        try:
            keys.append(Ed25519PublicKey.from_public_bytes(bytes.fromhex(token)))
        except (ValueError, TypeError):
            continue
    return keys


def _verify_signature(payload: bytes, signature_hex: str | None) -> bool:
    """True iff ``signature_hex`` is a valid Ed25519 signature over ``payload`` by
    any authorized key. False if no signature, no keyring, or invalid."""
    if not signature_hex:
        return False
    keys = _authorized_verify_keys()
    if not keys:
        return False
    from cryptography.exceptions import InvalidSignature

    try:
        sig = bytes.fromhex(signature_hex)
    except ValueError:
        return False
    for key in keys:
        try:
            key.verify(sig, payload)
            return True
        except InvalidSignature:
            continue
    return False


def _row_hash(
    prev_hash: str | None,
    run_id: str,
    from_level: str | None,
    to_level: str,
    actor: str,
    is_human: bool,
    evidence: dict[str, Any] | None,
    reason: str | None,
    *,
    signature: str | None = None,
    created_at: datetime | None = None,
) -> str:
    """Tamper-evidence: bind this transition to the prior row's hash.

    v2 (rows at/after HASH_V2_EPOCH) additionally binds ``signature`` and
    ``created_at`` so neither can be mutated without a hash mismatch. v1 rows
    omit them (and are hashed exactly as before) for backward-compatible
    verification of the historical chain.
    """
    v2 = created_at is not None and created_at >= HASH_V2_EPOCH
    fields: dict[str, Any] = {
        "prev": prev_hash,
        "run_id": run_id,
        "from": from_level,
        "to": to_level,
        "actor": actor,
        "is_human": is_human,
        "evidence": evidence,
        "reason": reason,
    }
    if v2:
        fields["signature"] = signature
        fields["created_at"] = created_at.isoformat() if created_at else None
    payload = json.dumps(fields, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


def record_transition(
    run_id: str,
    to_level: str,
    *,
    actor: str,
    is_human: bool = False,
    evidence: dict[str, Any] | None = None,
    reason: str | None = None,
    signature: str | None = None,
    conn: psycopg.Connection | None = None,
) -> str:
    """Append a hash-chained transition and advance the run's trust_level."""
    if to_level not in TRUST_LEVELS:
        raise ValueError(f"unknown trust level {to_level!r}")
    if to_level in _UPPER_RUNGS:
        # TS-07: both `verified` and `finding` are authority-gated. Fail closed on
        # an unsigned / unverifiable upper-rung transition (was finding-only).
        keyring = _authorized_verify_keys()
        sig_ok = _verify_signature(
            _signing_payload(run_id, to_level, actor, is_human, evidence, reason), signature
        )
        if keyring:
            # A keyring is configured → signatures are enforced. Accept only an
            # is_human decision or a cryptographically valid signature; a provided
            # signature that does NOT verify is a hard reject (Codex trust.py:80).
            if signature is not None and not sig_ok:
                raise ValueError(
                    f"promotion to {to_level!r} carries a signature that does not verify "
                    "against any authorized key (LAB_TRUST_SIGNING_KEYS)"
                )
            if not is_human and not sig_ok:
                raise ValueError(
                    f"promotion to {to_level!r} requires is_human=True or a valid "
                    "authorized signature (LAB_TRUST_SIGNING_KEYS)"
                )
        elif not is_human:
            # Keyless operation (documented interim): a non-human upper-rung
            # promotion requires a signature (recorded UNVERIFIED — no keyring to
            # check against). A missing signature is refused; a present one is
            # accepted-but-unverified so drivers keep signing before the keyring
            # is provisioned. is_human is the only keyless bypass.
            if signature is None:
                raise ValueError(
                    f"promotion to {to_level!r} requires human approval (is_human=True) or a "
                    "signature (ADR-008; signature is recorded unverified until "
                    "LAB_TRUST_SIGNING_KEYS is set)"
                )
    own = conn is None
    if own:
        with pg_connection() as pooled:
            rh = _record_transition_on_conn(
                pooled,
                run_id,
                to_level,
                actor=actor,
                is_human=is_human,
                evidence=evidence,
                reason=reason,
                signature=signature,
            )
            pooled.commit()
            return rh
    assert conn is not None
    return _record_transition_on_conn(
        conn,
        run_id,
        to_level,
        actor=actor,
        is_human=is_human,
        evidence=evidence,
        reason=reason,
        signature=signature,
    )


def _ceiling_violation(conn: psycopg.Connection, run_id: str) -> str | None:
    """Return a human-readable reason the run is capped at ``validity_passed``,
    or ``None`` if it may be promoted higher (external audit CDX-01).

    Two independent ceilings, either of which caps the run:
      * NOT pre-registered — its ``experiments`` row has no ``plan_git_sha``
        (ADR-008). A run with no linked experiment is treated as not-pre-registered.
      * used a CLOUD-tier actor — ``models.name`` classifies tier >= 1 via
        ``model_tier.classify_tier`` (ADR-050 cloud trust ceiling).

    On any lookup error we FAIL CLOSED (return a violation) — a ceiling that
    silently degrades to "allow" on a bad query would defeat the control.
    """
    from lab.platform.model_tier import classify_tier

    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT e.plan_git_sha, m.name "
                "FROM experiment_runs r "
                "LEFT JOIN experiments e ON e.experiment_id = r.experiment_id "
                "LEFT JOIN models m ON m.model_id = r.model_id "
                "WHERE r.run_id = %s",
                (run_id,),
            )
            row = cur.fetchone()
    except Exception as exc:  # fail closed
        return f"could not verify trust ceilings ({type(exc).__name__}); refusing promotion"
    if row is None:
        return "run row not found while checking trust ceilings"
    plan_git_sha, model_name = row
    reasons: list[str] = []
    if not plan_git_sha:
        reasons.append("run is not pre-registered (no experiments.plan_git_sha)")
    if model_name:
        try:
            if int(classify_tier(str(model_name))) >= 1:
                reasons.append(f"run used a cloud-tier actor ({model_name!r})")
        except Exception:  # unknown model name → fail closed on the cloud check
            reasons.append(f"could not classify actor tier for {model_name!r}; treating as cloud")
    return "; ".join(reasons) if reasons else None


def _record_transition_on_conn(
    conn: psycopg.Connection,
    run_id: str,
    to_level: str,
    *,
    actor: str,
    is_human: bool,
    evidence: dict[str, Any] | None,
    reason: str | None,
    signature: str | None,
) -> str:
    """Do the RMW on ``conn`` (caller owns commit). Serialized by an advisory
    lock so concurrent transitions can't read the same chain tip and fork it."""
    with conn.cursor() as cur:
        cur.execute("SELECT pg_advisory_xact_lock(%s)", (_TRUST_CHAIN_LOCK_KEY,))
        cur.execute("SELECT trust_level FROM experiment_runs WHERE run_id = %s", (run_id,))
        row = cur.fetchone()
        if row is None:
            raise ValueError(f"run {run_id!r} not found")
        from_level = row[0]
        # Trust ceilings (external audit CDX-01): a run may not be promoted above
        # `validity_passed` by a non-human writer if it was NOT pre-registered
        # (ADR-008) or if it used a cloud-tier actor (ADR-050). Checked inside the
        # advisory lock so it is consistent with the same-txn edge enforcement.
        if (
            not is_human
            and to_level in TRUST_LEVELS
            and TRUST_LEVELS.index(to_level) > _CEILING_RANK
        ):
            reason_capped = _ceiling_violation(conn, run_id)
            if reason_capped is not None:
                raise ValueError(
                    f"trust promotion {from_level!r} -> {to_level!r} refused: {reason_capped} "
                    f"(run capped at {_CEILING_LEVEL!r}). Pass is_human=True only for an explicit, "
                    "audited human exception."
                )
        # Edge enforcement (Codex trust.py:129): reject illegal jumps / downgrades
        # for non-human writers. A human override (is_human=True) is always allowed
        # and is itself recorded in the audited row.
        if not _edge_allowed(from_level, to_level, is_human=is_human):
            raise ValueError(
                f"illegal trust transition {from_level!r} -> {to_level!r} for a non-human writer "
                f"(actor={actor!r}); allowed: {sorted(_ALLOWED_EDGES.get(from_level, frozenset()))}. "
                "Pass is_human=True only for an explicit, audited human decision."
            )
        cur.execute("SELECT row_hash FROM trust_transitions ORDER BY id DESC LIMIT 1")
        last = cur.fetchone()
        prev_hash = last[0] if last else None
        # Generate created_at in Python so it is bound into the v2 hash (and stored
        # verbatim) — otherwise the DB default now() would be un-hashable at write
        # time and mutable afterward.
        created_at = datetime.now(tz=timezone(timedelta(hours=-4)))
        rh = _row_hash(
            prev_hash,
            run_id,
            from_level,
            to_level,
            actor,
            is_human,
            evidence,
            reason,
            signature=signature,
            created_at=created_at,
        )
        cur.execute(
            "INSERT INTO trust_transitions (run_id, from_level, to_level, actor, "
            "is_human, evidence, reason, prev_hash, row_hash, signature, created_at) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
            (
                run_id,
                from_level,
                to_level,
                actor,
                is_human,
                Json(evidence) if evidence is not None else None,
                reason,
                prev_hash,
                rh,
                signature,
                created_at,
            ),
        )
        cur.execute(
            "UPDATE experiment_runs SET trust_level = %s WHERE run_id = %s", (to_level, run_id)
        )
    return rh


@dataclass(frozen=True)
class ChainVerification:
    """Result of walking the ``trust_transitions`` hash chain.

    Attributes mirror :class:`lab.platform.control.ChainVerification`.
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
        """True iff a genuine (at/after epoch) break or fork was found."""
        if self.break_id is not None and self.break_is_historical is False:
            return True
        return self.post_epoch_fork_count > 0


def verify_chain() -> ChainVerification:
    """Walk ``trust_transitions`` in ``id`` order and return the first break.

    Recomputes each row's hash from its stored fields + the previous row's
    hash; also flags forks (a ``prev_hash`` shared by >1 row). Each break/fork
    is classified against :data:`AUDIT_SERIALIZATION_EPOCH` as historical
    (pre-serialization) or a genuine post-epoch failure. Read-only.
    """
    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT id, run_id, from_level, to_level, actor, is_human, evidence, reason, "
            "prev_hash, row_hash, created_at, signature FROM trust_transitions ORDER BY id ASC"
        )
        rows = cur.fetchall()
        historical_forks, post_epoch_forks = classify_fork_groups(cur, "trust_transitions")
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
        (
            rid,
            run_id,
            from_level,
            to_level,
            actor,
            is_human,
            evidence,
            reason,
            prev_hash,
            row_hash,
            created_at,
            signature,
        ) = row
        # Genesis invariant (Codex trust.py:230): the first row must not chain to
        # an external hash. Only enforced for a post-epoch genesis — a pre-epoch
        # genesis with a stray prev_hash is known-historical damage.
        if i == 0 and prev_hash is not None:
            return _break(
                i, rid, created_at, f"genesis row id={rid} has non-null prev_hash {prev_hash!r}"
            )
        if i > 0 and prev_hash != expected_prev:
            return _break(
                i,
                rid,
                created_at,
                f"prev_hash mismatch at id={rid}: linked {prev_hash!r}, expected {expected_prev!r}",
            )
        recomputed = _row_hash(
            prev_hash,
            run_id,
            from_level,
            to_level,
            actor,
            bool(is_human),
            evidence,
            reason,
            signature=signature,
            created_at=created_at,
        )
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


@dataclass
class ValidityReport:
    """Did the eval measure the model (not the harness)? cf. F-017."""

    passed: bool
    violations: list[str]
    emitted: bool | None = None
    correct: bool | None = None


def decode_integrity(raw_response: dict[str, Any] | None) -> list[str]:
    """Advanced validity check: decode/template artefacts — truncation or an empty
    completion. A response was captured but mangled (cf. F-017 reasoning-token
    truncation). Code-doable; complements emission/correctness."""
    choices = (raw_response or {}).get("choices") or []
    if not choices:
        return ["decode: no choices in response"]
    ch = choices[0] or {}
    out: list[str] = []
    if ch.get("finish_reason") == "length":
        out.append("decode: response truncated (finish_reason=length)")
    msg = ch.get("message") or {}
    if not (msg.get("content") or msg.get("tool_calls")):
        out.append("decode: empty completion")
    return out


def baseline_sanity(value: float, lo: float | None, hi: float | None) -> list[str]:
    """Advanced validity check: flag an aggregate implausibly outside a known-good
    range, in EITHER direction (matching a published number is not proof). No range
    configured -> no-op. Ranges are populated from data later (a baselines registry)."""
    out: list[str] = []
    if lo is not None and value < lo:
        out.append(f"baseline: {value:.3f} below expected floor {lo:.3f}")
    if hi is not None and value > hi:
        out.append(f"baseline: {value:.3f} above expected ceiling {hi:.3f}")
    return out


def contamination_signal(
    acc_original: float, acc_perturbed: float, *, max_drop: float = 0.15
) -> list[str]:
    """Advanced validity check: perturbation-based contamination probe. A large
    drop from original tasks to semantically-equivalent perturbed variants
    suggests memorisation, not capability. Reuses the verifier variant arm; needs
    no external canary corpus."""
    drop = acc_original - acc_perturbed
    if drop > max_drop:
        return [
            f"contamination: accuracy drops {drop:.2f} on perturbed variants "
            f"({acc_original:.2f} -> {acc_perturbed:.2f}); possible memorisation"
        ]
    return []


def judge_integrity(judge_gold_agreement: float | None, *, min_agreement: float = 0.8) -> list[str]:
    """Advanced validity check: an LLM-judge score is admissible only if the judge
    agrees with gold labels above a calibration floor (cf. F-015). No calibration
    record -> the judge is uncalibrated and its score does not count."""
    if judge_gold_agreement is None:
        return ["judge: no calibration record; judged score not admissible (F-015)"]
    if judge_gold_agreement < min_agreement:
        return [f"judge: gold agreement {judge_gold_agreement:.2f} below floor {min_agreement:.2f}"]
    return []


def bfcl_validity(
    *,
    request_tools: list[dict[str, Any]] | None,
    tool_choice: Any,
    bfcl_error_type: str | None,
    passed: Any,
) -> ValidityReport:
    """Validity gate for a BFCL cell. Generalises the F-017 lesson: a result is
    only admissible if the request was faithful (tools actually sent, tool_choice
    recorded) and emission is separated from correctness."""
    violations: list[str] = []
    if not request_tools:
        violations.append("precondition: BFCL task expects tools but none were sent to the model")
    if tool_choice is None:
        violations.append("request-fidelity: tool_choice not recorded")
    emitted = bfcl_error_type != "model_output:no_tool_call"
    correct = bool(passed)
    return ValidityReport(
        passed=not violations, violations=violations, emitted=emitted, correct=correct
    )


def single_turn_validity(
    *,
    request_sampling: dict[str, Any] | None,
    response_text: str | None,
    raw_response: dict[str, Any] | None,
) -> ValidityReport:
    """Validity for a single-turn (non-tool) cell: the request was recorded and
    the model actually produced output (telemetry integrity)."""
    violations: list[str] = []
    if not request_sampling:
        violations.append("request-fidelity: sampling params not recorded")
    has_output = bool(response_text) or bool((raw_response or {}).get("choices"))
    if not has_output:
        violations.append("telemetry: done run produced no model output")
    elif (raw_response or {}).get("choices"):
        violations.extend(decode_integrity(raw_response))
    return ValidityReport(
        passed=not violations, violations=violations, emitted=has_output, correct=None
    )
