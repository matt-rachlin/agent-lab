"""``ResultBoundary.cross`` — the one entry point every result passes through.

Spec of record §10 + §8 (failure modes) + §2 (the invariant). ``cross(result, ctx)``:

1. **validates** the raw field map against the pipeline's :class:`CrossingSchema`
   (F1) — a non-allowlisted or free-prose field cannot cross;
2. **tokenizes** string values via the run-scoped :class:`Tokenizer`/:class:`Vault`
   (F2/F3) so raw sensitive spans are replaced by opaque token ids;
3. enforces **structured returns** — the envelope's value union has no bare
   ``str``, so prose simply cannot be represented;
4. **logs** exactly what crossed to the append-only :class:`ProvenanceLog` (F4);
5. **fails closed** (N1) on any uncertainty — schema violation → hold; vault miss
   → error; unknown load-bearing field → hold; empty result → unavailable.

Every returned :class:`Crossing` is passed through :func:`wiring_check` before it
leaves this function: if a vault value somehow appears in the serialized envelope,
:class:`BoundaryLeakError` is raised and **nothing crosses**. The build-time
wiring lint (a result reaching the orchestrator not via ``cross()``) is WS1-M5;
this is the runtime belt-and-suspenders the spec §8 requires.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum

from ulid import ULID

from lab.platform.result_boundary.envelope import (
    BoundedStr,
    Crossing,
    CrossingSchema,
    CrossingStatus,
    CrossVal,
    EnumVal,
    EvidenceRef,
    FieldType,
    FieldViolation,
    Token,
    ViolationReason,
)
from lab.platform.result_boundary.provenance import (
    Decision,
    ProvenanceLog,
    ProvenanceRecord,
    utc_now_iso,
)
from lab.platform.result_boundary.tokenizer import Tokenizer
from lab.platform.result_boundary.vault import Vault


class BoundaryLeakError(RuntimeError):
    """A vault value was detected in a serialized crossing — fail closed, do not cross."""


@dataclass
class CrossContext:
    """Per-crossing context: the run-scoped machinery + who is emitting.

    ``schema`` authorizes the crossing (F1); ``vault``/``tokenizer`` are
    run-scoped (N3, the token↔value map lives here on the local tier);
    ``provenance`` is the append-only log (§6). The ``tokenizer`` must wrap the
    same ``vault`` — :meth:`CrossContext.for_run` builds a consistent bundle.
    """

    run_id: str
    agent: str
    schema: CrossingSchema
    vault: Vault
    tokenizer: Tokenizer
    provenance: ProvenanceLog

    @classmethod
    def for_run(
        cls,
        *,
        run_id: str,
        agent: str,
        schema: CrossingSchema,
        provenance: ProvenanceLog | None = None,
        vault: Vault | None = None,
        tokenizer: Tokenizer | None = None,
    ) -> CrossContext:
        """Build a consistent context, defaulting to in-memory local machinery."""
        v = vault if vault is not None else Vault(run_id)
        tk = tokenizer if tokenizer is not None else Tokenizer(v)
        return cls(
            run_id=run_id,
            agent=agent,
            schema=schema,
            vault=v,
            tokenizer=tk,
            provenance=provenance if provenance is not None else ProvenanceLog(),
        )


@dataclass(frozen=True)
class WiringCheckResult:
    """The result of :func:`wiring_check` — the runtime no-raw-value invariant."""

    ok: bool
    leaked_values: tuple[str, ...] = ()


def wiring_check(crossing: Crossing, vault: Vault) -> WiringCheckResult:
    """Assert the invariant: no vault value appears in the serialized crossing (§2).

    Scans the serialized envelope for every value the run's vault holds. Any hit
    is a breach. This is the unit-testable form of the WS1-M5 build lint; the
    boundary calls it on every crossing as a fail-closed self-check.
    """
    blob = crossing.model_dump_json()
    leaked = tuple(v for v in vault.values() if v and v in blob)
    return WiringCheckResult(ok=not leaked, leaked_values=leaked)


@dataclass
class _Processed:
    """Intermediate result of minimizing a field map (internal)."""

    fields: dict[str, CrossVal] = field(default_factory=dict)
    tokens: list[str] = field(default_factory=list)
    redaction: Counter[str] = field(default_factory=Counter)
    extra_violations: list[FieldViolation] = field(default_factory=list)


class ResultBoundary:
    """The mediator every local-tier result crosses through (§2/§10)."""

    def __init__(self, *, hold_on_unknown_field: bool = True) -> None:
        # Fail-closed default: an unknown (non-allowlisted) field holds the
        # crossing for human review, since we cannot know it is not load-bearing
        # (§8 "if load-bearing → hold"). A pipeline may opt into drop-and-continue.
        self._hold_on_unknown_field = hold_on_unknown_field

    def cross(
        self,
        result: Mapping[str, object],
        ctx: CrossContext,
        *,
        evidence: Sequence[EvidenceRef] = (),
    ) -> Crossing:
        """Minimize ``result`` into a :class:`Crossing`, or hold/error (fail-closed)."""
        crossing_id = str(ULID())

        # §8: an empty result is 'unavailable' — nothing to cross, still logged.
        if not result:
            return self._finalize(
                crossing_id=crossing_id,
                ctx=ctx,
                status="unavailable",
                fields={},
                tokens=[],
                evidence=evidence,
                redaction={},
                decision="held",
                reason="empty result",
            )

        validation = ctx.schema.validate_fields(result)
        processed = self._minimize(result, ctx, validation.violations)

        all_violations = list(validation.violations) + processed.extra_violations
        status, decision, reason = self._decide(all_violations)

        return self._finalize(
            crossing_id=crossing_id,
            ctx=ctx,
            status=status,
            fields=processed.fields,
            tokens=_dedupe(processed.tokens),
            evidence=evidence,
            redaction=dict(processed.redaction),
            decision=decision,
            reason=reason,
        )

    # ------------------------------------------------------------------ #
    # internals
    # ------------------------------------------------------------------ #

    def _minimize(
        self,
        result: Mapping[str, object],
        ctx: CrossContext,
        structural: tuple[FieldViolation, ...],
    ) -> _Processed:
        """Convert clean allowlisted fields into typed CrossVals + tokens."""
        violated = {v.field for v in structural}
        out = _Processed()
        for name, spec in ctx.schema.fields.items():
            if name not in result or name in violated:
                continue  # missing or structurally-invalid fields never cross
            value = result[name]
            if spec.type is FieldType.BOOL:
                out.fields[name] = bool(value)
            elif spec.type is FieldType.INT and isinstance(value, int):
                out.fields[name] = value  # schema guaranteed a non-bool int
            elif spec.type is FieldType.FLOAT and isinstance(value, (int, float)):
                out.fields[name] = float(value)
            elif spec.type is FieldType.ENUM:
                member = value.value if isinstance(value, Enum) else value
                out.fields[name] = EnumVal(member=str(member))
            elif spec.type is FieldType.TOKEN:
                token = value if isinstance(value, Token) else Token(id=str(value))
                if not ctx.vault.contains(token):
                    out.extra_violations.append(
                        FieldViolation(name, ViolationReason.VAULT_MISS, token.id)
                    )
                    continue
                out.fields[name] = token
                out.tokens.append(token.id)
            elif spec.type is FieldType.BOUNDED_STR:
                self._minimize_bounded_str(name, str(value), ctx, out)
        return out

    @staticmethod
    def _minimize_bounded_str(name: str, raw: str, ctx: CrossContext, out: _Processed) -> None:
        tokenized = ctx.tokenizer.tokenize(raw)
        cap = ctx.schema.effective_max_len(name)
        if len(tokenized.redacted) > cap:
            out.extra_violations.append(
                FieldViolation(
                    name,
                    ViolationReason.TOO_LONG,
                    f"{len(tokenized.redacted)} > {cap} after redaction",
                )
            )
            return
        out.fields[name] = BoundedStr(text=tokenized.redacted)
        out.tokens.extend(t.id for t in tokenized.tokens)
        for etype, count in tokenized.summary.items():
            out.redaction[etype] += count

    def _decide(self, violations: list[FieldViolation]) -> tuple[CrossingStatus, Decision, str]:
        """Map the violation set to (status, decision, reason) — all fail-closed."""
        if any(v.reason is ViolationReason.VAULT_MISS for v in violations):
            return "error", "held", _reason(violations)

        holding = False
        for v in violations:
            if v.reason is ViolationReason.NOT_ALLOWLISTED:
                if self._hold_on_unknown_field:
                    holding = True
                # else: drop the unknown field silently, do not hold
            else:
                holding = True

        if holding:
            return "needs_review", "held", _reason(violations)
        return "verified", "crossed", ""

    @staticmethod
    def _finalize(
        *,
        crossing_id: str,
        ctx: CrossContext,
        status: CrossingStatus,
        fields: dict[str, CrossVal],
        tokens: list[str],
        evidence: Sequence[EvidenceRef],
        redaction: dict[str, int],
        decision: Decision,
        reason: str,
    ) -> Crossing:
        crossing = Crossing(
            crossing_id=crossing_id,
            run_id=ctx.run_id,
            agent=ctx.agent,
            schema_id=ctx.schema.schema_id,
            fields=fields,
            status=status,
            tokens=tokens,
            evidence=list(evidence),
            minimized=True,
        )

        # Fail-closed self-check: a vault value must never be serializable here.
        check = wiring_check(crossing, ctx.vault)
        if not check.ok:
            raise BoundaryLeakError(
                f"crossing {crossing_id} would leak {len(check.leaked_values)} vault "
                f"value(s); refusing to cross"
            )

        content_hash = hashlib.sha256(crossing.model_dump_json().encode("utf-8")).hexdigest()
        ctx.provenance.record(
            ProvenanceRecord(
                crossing_id=crossing_id,
                run_id=ctx.run_id,
                ts=utc_now_iso(),
                agent=ctx.agent,
                schema_id=ctx.schema.schema_id,
                field_names=sorted(fields.keys()),
                token_ids=list(tokens),
                content_hash=content_hash,
                redaction_summary=redaction,
                decision=decision,
                reason=reason,
            )
        )
        return crossing


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for it in items:
        if it not in seen:
            seen.add(it)
            out.append(it)
    return out


def _reason(violations: list[FieldViolation]) -> str:
    return "; ".join(f"{v.field}:{v.reason.value}" for v in violations)


__all__ = [
    "BoundaryLeakError",
    "CrossContext",
    "ResultBoundary",
    "WiringCheckResult",
    "wiring_check",
]
