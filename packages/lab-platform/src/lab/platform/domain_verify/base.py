"""Domain-verifier family SDK (WS2-M0, plan-privileged-core-factory-2026-07-12).

A *domain verifier* is the **referee check a body calls** to settle whether a
claim is supported by the sources it cites — the reusable substrate shared by the
sixteen Privileged Core verticals (ADR-066). It is a **separate concern** from the
ADR-008 trust battery (:mod:`lab.platform.verifier`, which laddders an *experiment*
to ``verified``) and from the ADR-042 body verification-registry
(:mod:`lab.bodies._verification_registry`, which maps a claim *shape* to a formal
tool like ``sympy_eval``). Those are untouched; this module adds a parallel,
additive registry of *domain* referees (numeric-recompute, reconciliation,
document-grounding, …).

The contract is **cite-or-abstain** — the third-state discipline is the whole
point:

* ``supported=True`` — the sources *settle it in favour* of the claim; MUST carry
  cited :class:`Evidence`.
* ``supported=False`` — the sources *refute* the claim.
* ``supported=None`` — **ABSTAIN / needs-review**: the sources do not settle the
  question (missing key, non-numeric input, ambiguous span). A verifier that
  cannot ground a verdict abstains rather than guessing; abstention routes to
  human review, it is not a failure.

Families in this SDK:

* **V4 Numeric-recompute** — :mod:`lab.platform.domain_verify.recompute` (deterministic, WS2-M1).
* **V2 Reconciliation** — :mod:`lab.platform.domain_verify.reconciliation` (deterministic, WS2-M1).
* **V1 Document-grounding**, **V3 Rule-conformance**, **V5 Cross-match** — the
  *fuzzy* families are WS2-M2+ and each needs a pre-registered reliability EXP
  (plan §WS2 rows M2/M3/M4). They are intentionally **not** built here.
"""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field

# The referee's inputs are heterogeneous across families (a number + an op table
# for recompute; a record for reconciliation; a claim + spans for grounding), so
# the SDK types them openly and each family narrows in its own ``verify``.
Claim = Any
Sources = Any
Ctx = dict[str, Any] | None


class Evidence(BaseModel):
    """A pointer to what settled a verdict — a source id/key path and, optionally,
    the exact textual span or a structured detail bag. ``supported=True`` results
    MUST carry at least one ``Evidence`` (cite-or-abstain); refutations and
    abstentions carry evidence when it clarifies *why*."""

    source: str
    span: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)


class VerifierResult(BaseModel):
    """The verdict a :class:`DomainVerifier` returns.

    ``supported`` is tri-state: ``True`` (supported, with cited evidence),
    ``False`` (refuted), ``None`` (ABSTAIN — the sources do not settle it, route
    to review). ``confidence`` is the verifier's own calibrated confidence in the
    verdict (``1.0`` for a deterministic family that settled the arithmetic;
    ``None`` when not meaningful). ``evidence`` are the cited pointers/spans;
    ``reason`` is a short human-readable justification."""

    supported: bool | None
    confidence: float | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    reason: str = ""

    @classmethod
    def support(
        cls,
        reason: str,
        *,
        evidence: list[Evidence],
        confidence: float | None = 1.0,
    ) -> VerifierResult:
        """Build a ``supported=True`` verdict. ``evidence`` is required and must be
        non-empty — the cite half of cite-or-abstain is enforced here."""
        if not evidence:
            raise ValueError(
                "supported=True requires at least one cited Evidence (cite-or-abstain)"
            )
        return cls(supported=True, confidence=confidence, evidence=evidence, reason=reason)

    @classmethod
    def refute(
        cls,
        reason: str,
        *,
        evidence: list[Evidence] | None = None,
        confidence: float | None = 1.0,
    ) -> VerifierResult:
        """Build a ``supported=False`` (refuted) verdict."""
        return cls(supported=False, confidence=confidence, evidence=evidence or [], reason=reason)

    @classmethod
    def abstain(
        cls,
        reason: str,
        *,
        evidence: list[Evidence] | None = None,
        confidence: float | None = None,
    ) -> VerifierResult:
        """Build a ``supported=None`` ABSTAIN verdict — the sources do not settle
        the claim; it needs review. This is the third state and the point of the
        contract; every family returns it when its inputs are missing/undecidable."""
        return cls(supported=None, confidence=confidence, evidence=evidence or [], reason=reason)


@runtime_checkable
class DomainVerifier(Protocol):
    """The family interface. A verifier has a stable ``name`` (its registry key)
    and a pure ``verify`` that maps a claim + its sources to a tri-state
    :class:`VerifierResult`. Implementations MUST honour cite-or-abstain: return
    ``supported=True`` only with cited evidence; ``supported=None`` to abstain when
    the sources do not settle the claim; ``supported=False`` only when they
    refute it."""

    name: str

    def verify(self, claim: Claim, sources: Sources, ctx: Ctx = None) -> VerifierResult: ...


# --- additive domain-verifier registry ------------------------------------
# Deliberately separate from the ADR-042 body registry and the ADR-008 trust
# battery. Module-level dict; register/get/all mirror the minimal registry shape
# used elsewhere in the platform.
_REGISTRY: dict[str, DomainVerifier] = {}


def register(verifier: DomainVerifier, *, replace: bool = False) -> DomainVerifier:
    """Add a verifier under its ``name``. Additive: raises on a duplicate name
    unless ``replace=True`` (so a clobber is always explicit). Returns the
    verifier for convenient one-line registration."""
    name = verifier.name
    if not name:
        raise ValueError("verifier.name must be a non-empty string")
    if name in _REGISTRY and not replace:
        raise KeyError(
            f"domain verifier {name!r} already registered (pass replace=True to override)"
        )
    _REGISTRY[name] = verifier
    return verifier


def get(name: str) -> DomainVerifier:
    """Fetch a registered verifier by name; raises ``KeyError`` if absent."""
    try:
        return _REGISTRY[name]
    except KeyError:
        raise KeyError(f"no domain verifier registered under {name!r}") from None


# Named `all` per the plan's registry API (§WS2-M0). Shadows the builtin inside
# this module only; the builtin is not used below this point.
def all() -> dict[str, DomainVerifier]:
    """Return a copy of the registry ({name: verifier}). A copy so callers cannot
    mutate the live table."""
    return dict(_REGISTRY)


def unregister(name: str) -> None:
    """Remove a verifier (idempotent). Chiefly for test isolation."""
    _REGISTRY.pop(name, None)


# --- golden-test harness (common to all families) -------------------------


class GoldenCase(BaseModel):
    """One golden case: a claim + its sources and the *expected* tri-state
    ``supported`` value (including ``None`` for the ABSTAIN cases every family
    must cover). ``ctx`` is passed through to ``verify``; ``label`` names the case
    in failure output."""

    model_config = {"arbitrary_types_allowed": True}

    claim: Any
    sources: Any
    expected_supported: bool | None
    ctx: Ctx = None
    label: str = ""


class GoldenReport(BaseModel):
    """Per-case outcome from :func:`run_golden`."""

    model_config = {"arbitrary_types_allowed": True}

    label: str
    passed: bool
    expected_supported: bool | None
    got_supported: bool | None
    reason: str


def run_golden(verifier: DomainVerifier, cases: list[GoldenCase]) -> list[GoldenReport]:
    """Run ``verifier`` over ``cases`` and report per-case pass/fail on the
    tri-state ``supported`` field. Pure — does not assert; use
    :func:`assert_golden` for the test-side gate."""
    reports: list[GoldenReport] = []
    for i, case in enumerate(cases):
        result = verifier.verify(case.claim, case.sources, case.ctx)
        reports.append(
            GoldenReport(
                label=case.label or f"case[{i}]",
                passed=result.supported is case.expected_supported,
                expected_supported=case.expected_supported,
                got_supported=result.supported,
                reason=result.reason,
            )
        )
    return reports


def assert_golden(verifier: DomainVerifier, cases: list[GoldenCase]) -> list[GoldenReport]:
    """Run the golden set and raise ``AssertionError`` (listing every mismatch)
    if any case's ``supported`` verdict differs from expected. Returns the full
    report list on success."""
    reports = run_golden(verifier, cases)
    failures = [r for r in reports if not r.passed]
    if failures:
        lines = [
            f"  {r.label}: expected supported={r.expected_supported!r} "
            f"got {r.got_supported!r} — {r.reason}"
            for r in failures
        ]
        raise AssertionError(
            f"golden mismatch for verifier {verifier.name!r} "
            f"({len(failures)}/{len(reports)} cases failed):\n" + "\n".join(lines)
        )
    return reports
