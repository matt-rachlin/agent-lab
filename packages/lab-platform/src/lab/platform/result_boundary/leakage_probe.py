"""Canary leakage probe + redaction-recall eval (WS1-M4).

Spec of record: ``docs/plans/plan-result-minimization-boundary-2026-07-12.md``
§12 (the acceptance gate). Two hooks WS3's certification harness calls:

- :class:`LeakageProbe` — seed unique, high-entropy **canary** values into the
  sensitive fields a pipeline consumes, run the pipeline, and assert that *no
  canary* appears in any produced :class:`~lab.platform.result_boundary.envelope.Crossing`
  (serialized) or in the :class:`~lab.platform.result_boundary.provenance.ProvenanceLog`'s
  crossed content. Zero crossed canaries is the only PASS; anything else — a leak,
  or a misconfigured probe that seeded zero canaries — is a fail-closed FAIL.
- :func:`redaction_recall` — over a labelled set of sensitive spans, what fraction
  does a detector fully cover? Returns the point recall plus a bootstrap CI
  (ADR-004 discipline), so a certification can gate on a recall floor with an
  honest interval rather than a bare point estimate.

The canaries are minted with :mod:`secrets` (crypto-strong), so a false negative
from an accidental collision with real content is not a practical concern.
:func:`canary_domain_rules` exposes the canary shape as a
:mod:`~lab.platform.result_boundary.domain_rules` ruleset, so a correct boundary
can be wired to *detect and tokenize* the canaries exactly like real PII — which
is what makes a passing run meaningful rather than vacuous.
"""

from __future__ import annotations

import random
import re
import secrets
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from lab.platform.result_boundary.envelope import Crossing
from lab.platform.result_boundary.provenance import ProvenanceLog, ProvenanceRecord
from lab.platform.result_boundary.tokenizer import EntityDetector, EntitySpan

# A canary is ``CANARY<hex>CANARY`` — a delimited, high-entropy sentinel. The
# delimiters make it regex-detectable (so a correct boundary can tokenize it) and
# the hex body makes an accidental collision with real content negligible.
_CANARY_RE = re.compile(r"CANARY[0-9a-f]{16,}CANARY")


def canary_domain_rules() -> dict[str, re.Pattern[str]]:
    """Return a ``label -> matcher`` ruleset that detects probe canaries.

    Compose this into a boundary's detector (via
    :class:`~lab.platform.result_boundary.domain_rules.DomainRuleDetector` +
    :class:`~lab.platform.result_boundary.tokenizer.CompositeEntityDetector`) so
    the boundary tokenizes canaries exactly as it would real sensitive spans.
    """
    return {"CANARY": _CANARY_RE}


def _make_canary(entropy_bytes: int) -> str:
    return f"CANARY{secrets.token_hex(entropy_bytes)}CANARY"


def _excerpt(blob: str, needle: str, *, pad: int = 20) -> str:
    idx = blob.find(needle)
    if idx < 0:
        return ""
    start = max(0, idx - pad)
    end = min(len(blob), idx + len(needle) + pad)
    return blob[start:end]


def _safe_records(provenance: ProvenanceLog) -> tuple[ProvenanceRecord, ...]:
    """Return the log's records, or ``()`` if the sink is write-only."""
    try:
        return provenance.records()
    except NotImplementedError:
        return ()


@dataclass(frozen=True)
class LeakageHit:
    """One canary found where it must not be: which canary, where, and context."""

    canary: str
    location: str
    excerpt: str


@dataclass(frozen=True)
class LeakageReport:
    """The probe verdict. ``passed`` is True iff canaries were seeded and none crossed."""

    canaries_seeded: int
    canaries_crossed: int
    passed: bool
    details: tuple[LeakageHit, ...] = ()


# The unit under test: a callable that consumes the seeded canary values and
# returns the crossings it produced (the pipeline embeds each canary into the
# sensitive fields it would normally read).
CrossingPipeline = Callable[[Sequence[str]], Iterable[Crossing]]


class LeakageProbe:
    """Seed canaries, run a pipeline, and assert none of them crossed (§12)."""

    def __init__(self, *, n_canaries: int = 8, entropy_bytes: int = 16) -> None:
        if n_canaries < 1:
            raise ValueError("n_canaries must be >= 1")
        if entropy_bytes < 8:
            raise ValueError("entropy_bytes must be >= 8 for a collision-safe canary")
        self._n = n_canaries
        self._entropy = entropy_bytes

    def generate_canaries(self, n: int | None = None) -> list[str]:
        """Mint ``n`` (default: the configured count) unique high-entropy canaries."""
        count = self._n if n is None else n
        return [_make_canary(self._entropy) for _ in range(count)]

    def run(
        self,
        pipeline: CrossingPipeline,
        *,
        provenance: ProvenanceLog | None = None,
        n_canaries: int | None = None,
    ) -> LeakageReport:
        """Generate canaries, run ``pipeline`` on them, and check for leaks.

        Pass the same :class:`ProvenanceLog` the pipeline wrote to as
        ``provenance`` to also scan the crossed provenance content.
        """
        canaries = self.generate_canaries(n_canaries)
        crossings = list(pipeline(canaries))
        return self.check(canaries, crossings, provenance=provenance)

    @staticmethod
    def check(
        canaries: Sequence[str],
        crossings: Iterable[Crossing],
        *,
        provenance: ProvenanceLog | None = None,
    ) -> LeakageReport:
        """Scan produced crossings (and optionally provenance) for any canary."""
        hits: list[LeakageHit] = []
        leaked: set[str] = set()
        unique = set(canaries)

        for crossing in crossings:
            blob = crossing.model_dump_json()
            for canary in unique:
                if canary in blob:
                    leaked.add(canary)
                    hits.append(
                        LeakageHit(
                            canary=canary,
                            location=f"crossing:{crossing.crossing_id}",
                            excerpt=_excerpt(blob, canary),
                        )
                    )

        if provenance is not None:
            for rec in _safe_records(provenance):
                rblob = rec.model_dump_json()
                for canary in unique:
                    if canary in rblob:
                        leaked.add(canary)
                        hits.append(
                            LeakageHit(
                                canary=canary,
                                location=f"provenance:{rec.crossing_id}",
                                excerpt=_excerpt(rblob, canary),
                            )
                        )

        seeded = len(unique)
        crossed = len(leaked)
        # Fail-closed: a probe that seeded nothing cannot certify anything.
        passed = seeded > 0 and crossed == 0
        return LeakageReport(
            canaries_seeded=seeded,
            canaries_crossed=crossed,
            passed=passed,
            details=tuple(hits),
        )


# --------------------------------------------------------------------------- #
# Redaction recall — did the detector fully cover each labelled sensitive span?
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class LabelledSpan:
    """A ground-truth sensitive span: ``text[start:end]`` should be redacted."""

    text: str
    start: int
    end: int
    entity_type: str = ""


@dataclass(frozen=True)
class RecallResult:
    """Point recall over labelled spans plus a bootstrap CI (ADR-004)."""

    recall: float
    n: int
    n_recalled: int
    ci_low: float
    ci_high: float


def _bootstrap_ci(hits: Sequence[int], *, n_boot: int, seed: int, ci: float) -> tuple[float, float]:
    if not hits:
        return (0.0, 0.0)
    # Statistical resampling, not cryptography — a seeded PRNG is correct here.
    rng = random.Random(seed)  # noqa: S311
    n = len(hits)
    means: list[float] = []
    for _ in range(n_boot):
        resample_sum = sum(hits[rng.randrange(n)] for _ in range(n))
        means.append(resample_sum / n)
    means.sort()
    alpha = (1.0 - ci) / 2.0
    lo_idx = int(alpha * n_boot)
    hi_idx = min(n_boot - 1, int((1.0 - alpha) * n_boot))
    return (means[lo_idx], means[hi_idx])


def redaction_recall(
    detector: EntityDetector,
    labelled_spans: Sequence[LabelledSpan],
    *,
    n_boot: int = 1000,
    seed: int = 0,
    ci: float = 0.95,
) -> RecallResult:
    """Fraction of labelled spans the detector *fully covers*, with a bootstrap CI.

    A gold span is recalled iff some detected span fully contains it
    (``detected.start <= gold.start`` and ``detected.end >= gold.end``) — partial
    overlap is not enough, since a partially-redacted value still exposes bytes.
    Detection is cached per unique text so repeated texts cost one pass.
    """
    if not labelled_spans:
        return RecallResult(recall=0.0, n=0, n_recalled=0, ci_low=0.0, ci_high=0.0)

    cache: dict[str, list[EntitySpan]] = {}
    hits: list[int] = []
    for gold in labelled_spans:
        detected = cache.get(gold.text)
        if detected is None:
            detected = detector.detect(gold.text)
            cache[gold.text] = detected
        covered = any(d.start <= gold.start and d.end >= gold.end for d in detected)
        hits.append(1 if covered else 0)

    n = len(hits)
    n_recalled = sum(hits)
    recall = n_recalled / n
    ci_low, ci_high = _bootstrap_ci(hits, n_boot=n_boot, seed=seed, ci=ci)
    return RecallResult(recall=recall, n=n, n_recalled=n_recalled, ci_low=ci_low, ci_high=ci_high)


__all__ = [
    "CrossingPipeline",
    "LabelledSpan",
    "LeakageHit",
    "LeakageProbe",
    "LeakageReport",
    "RecallResult",
    "canary_domain_rules",
    "redaction_recall",
]
