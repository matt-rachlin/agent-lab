"""V4 Numeric-recompute domain verifier (WS2-M1, deterministic).

Given a *claimed* numeric result plus the inputs and an operation, recompute the
result from the inputs and compare against the claim within a configurable
absolute/relative tolerance. Deterministic: it settles arithmetic, so it never
guesses — a within-tolerance match is ``supported=True``, a mismatch is
``supported=False``, and missing/non-numeric inputs (or an undefined operation
such as division by zero) ABSTAIN.

Serves the audit / credit / fund-admin / trading / post-trade verticals
(plan §WS2, family V4). The supported operations cover the recurring shapes:
footing a column, cross-footing a row, ratios, and simple arithmetic identities.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from lab.platform.domain_verify.base import Ctx, Evidence, VerifierResult

# Operation aliases → canonical kind. `foot` (column total) and `cross_foot`
# (row total) are arithmetically a sum; they are kept as distinct names because a
# body/vertical cites them semantically, and the evidence records which was asked.
_SUM_OPS = {"sum", "foot", "cross_foot", "crossfoot", "total"}
_SUPPORTED_OPS = _SUM_OPS | {
    "product",
    "difference",
    "diff",
    "ratio",
    "mean",
    "average",
    "avg",
}


def _as_float(value: Any) -> float | None:
    """Coerce to float, or ``None`` if not a finite real number. Booleans are
    rejected (a ``bool`` is not a numeric quantity in this domain)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        f = float(value)
        return f if math.isfinite(f) else None
    return None


def _coerce_inputs(raw: Any) -> list[float] | None:
    """Coerce a sequence of inputs to floats. Returns ``None`` (→ abstain) if the
    value is not a non-empty sequence or any element is non-numeric."""
    if isinstance(raw, str | bytes) or not isinstance(raw, Sequence):
        return None
    if len(raw) == 0:
        return None
    out: list[float] = []
    for item in raw:
        f = _as_float(item)
        if f is None:
            return None
        out.append(f)
    return out


def _claimed_value(claim: Any) -> float | None:
    """Extract the claimed numeric result. Accepts a bare number or a mapping with
    a ``value`` / ``claimed`` / ``result`` key."""
    direct = _as_float(claim)
    if direct is not None:
        return direct
    if isinstance(claim, dict):
        for key in ("value", "claimed", "result"):
            if key in claim:
                return _as_float(claim[key])
    return None


class NumericRecomputeVerifier:
    """Recompute a numeric result and confirm it matches the claim within
    tolerance.

    ``sources`` is a mapping ``{"op": <operation>, "inputs": [<numbers>]}``. The
    comparison is ``abs(recomputed - claimed) <= abs_tol + rel_tol * abs(recomputed)``,
    the standard mixed absolute/relative test (:func:`math.isclose` semantics, with
    an explicit absolute floor)."""

    def __init__(
        self,
        name: str = "numeric_recompute",
        *,
        abs_tol: float = 1e-9,
        rel_tol: float = 0.0,
    ) -> None:
        if abs_tol < 0 or rel_tol < 0:
            raise ValueError("tolerances must be non-negative")
        self.name = name
        self.abs_tol = abs_tol
        self.rel_tol = rel_tol

    def _recompute(self, op: str, inputs: list[float]) -> tuple[float | None, str]:
        """Return (recomputed_value, note). ``None`` value signals abstain (e.g.
        division by zero); ``note`` carries the abstain reason in that case."""
        if op in _SUM_OPS:
            return math.fsum(inputs), ""
        if op == "product":
            acc = 1.0
            for x in inputs:
                acc *= x
            return acc, ""
        if op in ("difference", "diff"):
            return inputs[0] - math.fsum(inputs[1:]), ""
        if op in ("mean", "average", "avg"):
            return math.fsum(inputs) / len(inputs), ""
        if op == "ratio":
            if len(inputs) != 2:
                return None, "ratio requires exactly two inputs [numerator, denominator]"
            if inputs[1] == 0.0:
                return None, "ratio denominator is zero — undefined, cannot settle"
            return inputs[0] / inputs[1], ""
        # Unreachable given the caller's guard, but keeps the return total.
        return None, f"unsupported operation {op!r}"

    def verify(self, claim: Any, sources: Any, ctx: Ctx = None) -> VerifierResult:
        """Recompute ``sources['op']`` over ``sources['inputs']`` and compare to
        ``claim``. ABSTAIN when the claim is non-numeric, the op is missing/unknown,
        the inputs are missing/non-numeric, or the op is undefined on the inputs."""
        claimed = _claimed_value(claim)
        if claimed is None:
            return VerifierResult.abstain(
                "claimed result is missing or non-numeric — cannot recompute-compare"
            )
        if not isinstance(sources, dict):
            return VerifierResult.abstain(
                f"sources must be a mapping with 'op' and 'inputs' — got {type(sources).__name__}"
            )
        op_raw = sources.get("op")
        if not isinstance(op_raw, str) or op_raw.lower() not in _SUPPORTED_OPS:
            return VerifierResult.abstain(
                f"operation {op_raw!r} is missing or unsupported "
                f"(supported: {sorted(_SUPPORTED_OPS)})"
            )
        op = op_raw.lower()
        inputs = _coerce_inputs(sources.get("inputs"))
        if inputs is None:
            return VerifierResult.abstain(
                "inputs are missing, empty, or contain a non-numeric value — cannot recompute"
            )

        recomputed, note = self._recompute(op, inputs)
        if recomputed is None:
            return VerifierResult.abstain(note)

        delta = abs(recomputed - claimed)
        threshold = self.abs_tol + self.rel_tol * abs(recomputed)
        within = delta <= threshold
        evidence = [
            Evidence(
                source=f"recompute:{op}",
                detail={
                    "op": op,
                    "inputs": inputs,
                    "recomputed": recomputed,
                    "claimed": claimed,
                    "delta": delta,
                    "abs_tol": self.abs_tol,
                    "rel_tol": self.rel_tol,
                    "threshold": threshold,
                },
            )
        ]
        if within:
            return VerifierResult.support(
                f"recomputed {op}(inputs)={recomputed:g} ties to claimed {claimed:g} "
                f"(|delta|={delta:g} <= {threshold:g})",
                evidence=evidence,
            )
        return VerifierResult.refute(
            f"recomputed {op}(inputs)={recomputed:g} does not tie to claimed {claimed:g} "
            f"(|delta|={delta:g} > {threshold:g})",
            evidence=evidence,
        )
