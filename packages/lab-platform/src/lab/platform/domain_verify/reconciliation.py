"""V2 Reconciliation domain verifier (WS2-M1, deterministic core).

Given a value or set ``A`` (the claim) and a source record ``B`` (the sources),
verify that ``A`` **ties to** ``B``:

* **numeric** — ``A`` is a number: it must equal the value ``B`` carries under the
  referenced key, within a configurable absolute/relative tolerance.
* **record match-by-key** — ``A`` is a record (mapping) and ``B`` is a record:
  reconcile ``A[key]`` against ``B[key]`` (numeric within tolerance, else equality).
* **set / membership** — ``A`` is a collection of ids/values: it must reconcile
  against ``B``'s collection (default: every member of ``A`` is present in ``B``;
  ``exact`` in ``ctx`` requires set equality).

The referenced key comes from ``ctx['key']`` (or the verifier's default). The
whole point of the family is the third state: **ABSTAIN when ``B`` lacks the
referenced key** (or is not a record when a key was required) — the source cannot
settle the tie, so it routes to review rather than being scored as a mismatch.

Serves the audit / fund-admin / credit / post-trade / insurance verticals
(plan §WS2, family V2).
"""

from __future__ import annotations

import math
from collections.abc import Collection
from typing import Any

from lab.platform.domain_verify.base import Ctx, Evidence, VerifierResult


def _as_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        f = float(value)
        return f if math.isfinite(f) else None
    return None


def _is_record(value: Any) -> bool:
    return isinstance(value, dict)


def _is_collection(value: Any) -> bool:
    # A record or a scalar string is not a "set to reconcile"; lists/tuples/sets are.
    return isinstance(value, Collection) and not isinstance(value, str | bytes | dict)


class ReconciliationVerifier:
    """Reconcile a value/record/set ``A`` against a source record ``B``.

    Tolerances apply to the numeric path. ``mode`` selects the reconciliation
    shape; ``"auto"`` (default) infers it from the type of the claim. ``default_key``
    is used when ``ctx`` does not supply ``'key'``."""

    def __init__(
        self,
        name: str = "reconciliation",
        *,
        abs_tol: float = 1e-9,
        rel_tol: float = 0.0,
        default_key: str | None = None,
        mode: str = "auto",
    ) -> None:
        if abs_tol < 0 or rel_tol < 0:
            raise ValueError("tolerances must be non-negative")
        if mode not in ("auto", "numeric", "record", "set"):
            raise ValueError(f"unknown mode {mode!r}")
        self.name = name
        self.abs_tol = abs_tol
        self.rel_tol = rel_tol
        self.default_key = default_key
        self.mode = mode

    def _key(self, ctx: Ctx) -> str | None:
        if ctx and "key" in ctx:
            k = ctx["key"]
            return str(k) if k is not None else None
        return self.default_key

    def _numeric_within(self, a: float, b: float) -> tuple[bool, float, float]:
        delta = abs(a - b)
        threshold = self.abs_tol + self.rel_tol * abs(b)
        return delta <= threshold, delta, threshold

    def _resolve_source_value(self, sources: Any, key: str | None) -> tuple[Any, bool]:
        """Return (value, present). If a key is given, look it up in the record B;
        ``present=False`` means B lacks the key (→ abstain). If no key is given,
        the whole of B is the source value."""
        if key is None:
            return sources, True
        if not _is_record(sources):
            return None, False
        if key not in sources:
            return None, False
        return sources[key], True

    def verify(self, claim: Any, sources: Any, ctx: Ctx = None) -> VerifierResult:
        """Reconcile ``claim`` (A) against ``sources`` (B). Dispatches by mode/type;
        ABSTAIN whenever B lacks the referenced key or the referenced value is not
        of a reconcilable type."""
        key = self._key(ctx)
        mode = self.mode
        if mode == "auto":
            if _is_collection(claim):
                mode = "set"
            elif _is_record(claim):
                mode = "record"
            else:
                mode = "numeric"

        if mode == "set":
            return self._verify_set(claim, sources, key, ctx)
        if mode == "record":
            return self._verify_record(claim, sources, key)
        return self._verify_numeric(claim, sources, key)

    def _verify_numeric(self, claim: Any, sources: Any, key: str | None) -> VerifierResult:
        a = _as_float(claim)
        if a is None:
            return VerifierResult.abstain(
                "claim is not a number — numeric reconciliation cannot settle it"
            )
        source_value, present = self._resolve_source_value(sources, key)
        if not present:
            return VerifierResult.abstain(
                f"source record lacks referenced key {key!r} — cannot reconcile (needs review)"
            )
        b = _as_float(source_value)
        if b is None:
            return VerifierResult.abstain(
                f"source value at {key!r} is non-numeric — cannot reconcile numerically"
            )
        within, delta, threshold = self._numeric_within(a, b)
        evidence = [
            Evidence(
                source=f"reconcile:{key}" if key else "reconcile:source",
                detail={
                    "key": key,
                    "claim": a,
                    "source": b,
                    "delta": delta,
                    "abs_tol": self.abs_tol,
                    "rel_tol": self.rel_tol,
                    "threshold": threshold,
                },
            )
        ]
        if within:
            return VerifierResult.support(
                f"claim {a:g} ties to source {b:g} (|delta|={delta:g} <= {threshold:g})",
                evidence=evidence,
            )
        return VerifierResult.refute(
            f"claim {a:g} does not tie to source {b:g} (|delta|={delta:g} > {threshold:g})",
            evidence=evidence,
        )

    def _verify_record(self, claim: Any, sources: Any, key: str | None) -> VerifierResult:
        """Match-by-key record reconciliation: reconcile A[key] against B[key]."""
        if key is None:
            return VerifierResult.abstain(
                "record reconciliation needs a key (ctx['key'] or default_key) — none supplied"
            )
        if not _is_record(claim) or key not in claim:
            return VerifierResult.abstain(
                f"claim record lacks referenced key {key!r} — cannot reconcile"
            )
        if not _is_record(sources) or key not in sources:
            return VerifierResult.abstain(
                f"source record lacks referenced key {key!r} — cannot reconcile (needs review)"
            )
        a_val = claim[key]
        b_val = sources[key]
        a_num = _as_float(a_val)
        b_num = _as_float(b_val)
        if a_num is not None and b_num is not None:
            within, delta, threshold = self._numeric_within(a_num, b_num)
            evidence = [
                Evidence(
                    source=f"reconcile:{key}",
                    detail={
                        "key": key,
                        "claim": a_num,
                        "source": b_num,
                        "delta": delta,
                        "threshold": threshold,
                    },
                )
            ]
            if within:
                return VerifierResult.support(
                    f"records tie on {key!r}: {a_num:g} ~= {b_num:g} (|delta|={delta:g})",
                    evidence=evidence,
                )
            return VerifierResult.refute(
                f"records differ on {key!r}: {a_num:g} vs {b_num:g} (|delta|={delta:g} > {threshold:g})",
                evidence=evidence,
            )
        # Non-numeric key: exact equality match.
        evidence = [
            Evidence(
                source=f"reconcile:{key}", detail={"key": key, "claim": a_val, "source": b_val}
            )
        ]
        if a_val == b_val:
            return VerifierResult.support(
                f"records tie on {key!r}: {a_val!r} == {b_val!r}", evidence=evidence
            )
        return VerifierResult.refute(
            f"records differ on {key!r}: {a_val!r} != {b_val!r}", evidence=evidence
        )

    def _verify_set(self, claim: Any, sources: Any, key: str | None, ctx: Ctx) -> VerifierResult:
        """Set / membership reconciliation. Default: A ⊆ B. ``ctx['exact']`` requires
        set equality."""
        source_value, present = self._resolve_source_value(sources, key)
        if not present:
            return VerifierResult.abstain(
                f"source record lacks referenced key {key!r} — cannot reconcile set (needs review)"
            )
        if not _is_collection(source_value):
            return VerifierResult.abstain(
                f"source value{f' at {key!r}' if key else ''} is not a collection — "
                "cannot reconcile as a set"
            )
        a_set = set(claim)
        b_set = set(source_value)
        exact = bool(ctx and ctx.get("exact"))
        missing = a_set - b_set
        evidence = [
            Evidence(
                source=f"reconcile:{key}" if key else "reconcile:source",
                detail={
                    "key": key,
                    "claim_members": sorted(map(repr, a_set)),
                    "source_members": sorted(map(repr, b_set)),
                    "missing_from_source": sorted(map(repr, missing)),
                    "exact": exact,
                },
            )
        ]
        if exact:
            if a_set == b_set:
                return VerifierResult.support(
                    f"set exactly reconciles ({len(a_set)} members)", evidence=evidence
                )
            extra = b_set - a_set
            return VerifierResult.refute(
                f"set does not exactly reconcile: missing={sorted(map(repr, missing))} "
                f"extra={sorted(map(repr, extra))}",
                evidence=evidence,
            )
        if not missing:
            return VerifierResult.support(
                f"all {len(a_set)} claimed members present in source", evidence=evidence
            )
        return VerifierResult.refute(
            f"claimed members not found in source: {sorted(map(repr, missing))}",
            evidence=evidence,
        )
