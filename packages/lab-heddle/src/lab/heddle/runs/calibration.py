"""Confidence calibration — stated vs measured accuracy for a deployed agent
(Wave-4 assurance, roadmap §40).

A deployed agent frequently *states* how confident it is in an answer or action.
That stated confidence is only useful if it tracks reality: a 90%-confident answer
should be right about 90% of the time. This module measures the gap. It pairs each
graded interaction's **stated confidence** (sourced from the interaction trace) with
its **measured correctness** (the shadow-grade label from
:mod:`lab.heddle.runs.online_eval`) and computes the standard calibration metrics —
**Expected Calibration Error (ECE)**, Maximum Calibration Error (MCE), a signed
calibration error that reveals *direction*, and the per-bin reliability data behind a
reliability diagram — then classifies the agent as over-, under-, or well-calibrated.

Two real signals, joined by ``interaction_id``:

* STATED CONFIDENCE — the write side of an interaction
  (:mod:`lab.heddle.runs.interaction`) already carries the agent's response at full
  fidelity. This module extracts a scalar confidence in ``[0, 1]`` from that record
  via a :data:`ConfidenceExtractor`. **The contract is explicit and pluggable**
  (see below): the default reads a documented *confidence token* out of the response
  text; :func:`structured_field_extractor` reads an *explicit numeric field* out of
  the final LM call's tool-call arguments for agents that emit confidence
  structurally. An interaction with no stated confidence is *excluded* — you cannot
  calibrate a confidence that was never expressed.
* MEASURED CORRECTNESS — a :class:`lab.heddle.runs.online_eval.Grade` is the real
  shadow-grade of one interaction against its actual output. ``grade.passed`` is the
  measured-correct label; ``grade.skipped`` grades are excluded (no label).

The stated-confidence contract (default)
-----------------------------------------
:func:`parse_confidence_token` scans text (case-insensitive) for the word
``confidence`` followed by a number, optionally a percent sign:

* ``"Confidence: 0.85"`` → ``0.85``
* ``"confidence = 90%"``  → ``0.90``
* ``"My confidence is 80"`` → ``0.80`` (a bare value > 1 is read as a percentage)
* ``"...no confidence stated..."`` → ``None`` (no number ⇒ no signal)

A value carrying ``%`` or greater than ``1`` is divided by 100; the result is clamped
to ``[0, 1]``; when several tokens appear the **last** one wins (an agent's final
stated confidence). This is a deliberately narrow, documented grammar — a clear
contract beats a clever parser.

The math
--------
:func:`calibration` partitions ``[0, 1]`` into ``n_bins`` equal-width bins; a
confidence ``c`` lands in bin ``min(int(c * n_bins), n_bins - 1)``. For each populated
bin it computes the mean confidence and the accuracy (fraction correct), then:

* ``ECE = Σ_b (n_b / N) · |conf_b - acc_b|`` — the count-weighted mean calibration gap.
* ``MCE = max_b |conf_b - acc_b|`` — the worst bin.
* ``signed_calibration_error = Σ_b (n_b / N) · (conf_b - acc_b)`` — same weighting but
  sign-preserving: **positive ⇒ over-confident** (states more confidence than it
  earns), **negative ⇒ under-confident**.

The verdict compares the signed error to ``tolerance``: outside ``+tolerance`` is
``overconfident``, below ``-tolerance`` is ``underconfident``, else ``calibrated``.

DAG: this is ``lab.heddle`` (top of the ADR-017 layer DAG). It imports the interaction
+ online-eval read APIs SIDEWAYS within ``lab.heddle`` and nothing upward — the same
posture :mod:`lab.heddle.runs.online_eval` takes.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from lab.heddle.runs.interaction import InteractionRecord
from lab.heddle.runs.online_eval import Grade

# --------------------------------------------------------------------------- #
# Stated-confidence contract — how a scalar confidence is sourced from a trace
# --------------------------------------------------------------------------- #

#: The pluggable contract for sourcing stated confidence from an interaction:
#: ``(InteractionRecord) -> confidence in [0, 1] | None``. ``None`` means "this
#: interaction stated no confidence" and excludes it from calibration. The default is
#: :func:`token_confidence`; :func:`structured_field_extractor` is the explicit-field
#: alternative.
ConfidenceExtractor = Callable[[InteractionRecord], "float | None"]

#: The default confidence-token grammar: the word ``confidence`` then an optional
#: connector (``:`` / ``=`` / ``is`` / ``of``) then a number, optional ``%``. Narrow
#: and documented on purpose — see the module docstring.
_CONFIDENCE_TOKEN = re.compile(
    r"confidence\s*(?:[:=]|is|of)?\s*(\d+(?:\.\d+)?)\s*(%?)",
    re.IGNORECASE,
)

#: Keys under which a tool-call dict may nest its argument mapping (LM providers
#: differ). Checked in order by :func:`structured_field_extractor`.
_ARG_KEYS = ("args", "arguments", "input", "parameters")


def _normalize_confidence(number: str, percent: str) -> float:
    """Normalize a parsed ``(number, percent)`` token to a clamped ``[0, 1]`` float.

    A value carrying ``%`` or greater than ``1`` is treated as a percentage and
    divided by 100 (so ``"90%"`` and a bare ``"90"`` both become ``0.90``); the result
    is clamped to ``[0, 1]``.
    """
    value = float(number)
    if percent == "%" or value > 1.0:
        value /= 100.0
    return min(max(value, 0.0), 1.0)


def parse_confidence_token(text: str) -> float | None:
    """Parse a stated confidence in ``[0, 1]`` from ``text``, or ``None`` if absent.

    Implements the documented default contract (see the module docstring): the word
    ``confidence`` followed by a number, optional ``%``. The **last** match wins so an
    agent's final stated confidence is used. Returns ``None`` when no token is present.
    """
    matches = _CONFIDENCE_TOKEN.findall(text or "")
    if not matches:
        return None
    number, percent = matches[-1]
    return _normalize_confidence(number, percent)


def token_confidence(record: InteractionRecord) -> float | None:
    """The DEFAULT extractor: parse a confidence token from the interaction response.

    Reads :attr:`InteractionRecord.response` (the agent's final output) through
    :func:`parse_confidence_token`. This is the primary stated-confidence contract.
    """
    return parse_confidence_token(record.response)


def _coerce_confidence(value: Any) -> float | None:
    """Coerce an explicit field value to a confidence in ``[0, 1]``, or ``None``.

    Accepts a real number directly (values > 1 are read as a percentage, matching the
    token grammar) or a numeric string via :func:`parse_confidence_token`-style
    normalization. Non-numeric values yield ``None``.
    """
    if isinstance(value, bool):  # bool is an int subclass — never a confidence
        return None
    if isinstance(value, (int, float)):
        return _normalize_confidence(repr(float(value)), "")
    if isinstance(value, str):
        stripped = value.strip()
        percent = "%" if stripped.endswith("%") else ""
        body = stripped[:-1] if percent else stripped
        try:
            float(body)
        except ValueError:
            return None
        return _normalize_confidence(body, percent)
    return None


def _field_from_tool_call(tool_call: Mapping[str, Any], field_name: str) -> float | None:
    """Pull an explicit confidence field out of one tool-call dict, or ``None``.

    Looks for ``field_name`` at the top level of the tool-call and inside any nested
    argument mapping (``args`` / ``arguments`` / ``input`` / ``parameters``).
    """
    if field_name in tool_call:
        got = _coerce_confidence(tool_call[field_name])
        if got is not None:
            return got
    for key in _ARG_KEYS:
        nested = tool_call.get(key)
        if isinstance(nested, Mapping) and field_name in nested:
            got = _coerce_confidence(nested[field_name])
            if got is not None:
                return got
    return None


def structured_field_extractor(field_name: str = "confidence") -> ConfidenceExtractor:
    """Build an extractor that reads an EXPLICIT numeric confidence field.

    The alternative to the token contract, for agents that emit confidence
    structurally rather than in prose: scans the interaction's LM calls newest-first
    and, within each, its tool-calls newest-first, returning the first ``field_name``
    it finds (top-level or in a nested ``args``/``arguments``/``input``/``parameters``
    mapping). Returns ``None`` when no such field is present.
    """

    def extract(record: InteractionRecord) -> float | None:
        for call in reversed(record.llm_calls):
            for tool_call in reversed(call.tool_calls):
                if isinstance(tool_call, Mapping):
                    got = _field_from_tool_call(tool_call, field_name)
                    if got is not None:
                        return got
        return None

    return extract


# --------------------------------------------------------------------------- #
# Paired samples — (stated_confidence, measured_correct)
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class ConfidenceSample:
    """One paired observation: a stated confidence and its measured-correct label.

    ``confidence`` is the agent's stated confidence in ``[0, 1]`` (from the
    extractor); ``correct`` is the measured-correct label (``grade.passed``);
    ``score`` carries the grader's raw score for reference.
    """

    interaction_id: str
    agent: str
    model: str
    confidence: float
    correct: bool
    score: float = 0.0


def pair_confidence_samples(
    records: Iterable[InteractionRecord],
    grades: Iterable[Grade],
    *,
    extractor: ConfidenceExtractor = token_confidence,
    agent: str | None = None,
    model: str | None = None,
) -> list[ConfidenceSample]:
    """Join graded interactions to their stated confidence into calibration samples.

    Pairs each :class:`Grade` to its :class:`InteractionRecord` by ``interaction_id``,
    extracts the stated confidence, and emits a :class:`ConfidenceSample` for every
    interaction that (a) has a matching, non-skipped grade AND (b) states a confidence.
    Interactions lacking either are dropped — a calibration sample needs *both* a
    stated confidence and a measured label. ``agent`` / ``model`` override the sample's
    labels (a deployment may key on a stable name).
    """
    by_id: dict[str, InteractionRecord] = {r.interaction_id: r for r in records}
    samples: list[ConfidenceSample] = []
    for grade in grades:
        if grade.skipped:
            continue
        record = by_id.get(grade.interaction_id)
        if record is None:
            continue
        confidence = extractor(record)
        if confidence is None:
            continue
        samples.append(
            ConfidenceSample(
                interaction_id=grade.interaction_id,
                agent=agent or grade.agent,
                model=model or grade.model,
                confidence=confidence,
                correct=grade.passed,
                score=grade.score,
            )
        )
    return samples


# --------------------------------------------------------------------------- #
# Reliability bins + report
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class CalibrationBin:
    """One populated confidence bin — the row behind a reliability diagram.

    ``avg_confidence`` is the mean stated confidence of the bin's samples;
    ``accuracy`` is the fraction of them that were measured correct. ``gap`` is the
    unsigned calibration gap; ``signed_gap`` is ``avg_confidence - accuracy``
    (positive ⇒ the bin is over-confident).
    """

    index: int
    lower: float
    upper: float
    count: int
    avg_confidence: float
    accuracy: float

    @property
    def gap(self) -> float:
        return abs(self.avg_confidence - self.accuracy)

    @property
    def signed_gap(self) -> float:
        return self.avg_confidence - self.accuracy

    def as_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "lower": self.lower,
            "upper": self.upper,
            "count": self.count,
            "avg_confidence": self.avg_confidence,
            "accuracy": self.accuracy,
            "gap": self.gap,
            "signed_gap": self.signed_gap,
        }


#: Verdict a report can carry, from :attr:`CalibrationReport.verdict`.
OVERCONFIDENT = "overconfident"
UNDERCONFIDENT = "underconfident"
CALIBRATED = "calibrated"
NO_DATA = "no_data"


@dataclass(frozen=True)
class CalibrationReport:
    """The calibration result for one agent over its paired samples.

    Carries the headline :attr:`ece`, the :attr:`mce` (worst bin), the sign-preserving
    :attr:`signed_calibration_error` (direction), the overall stated confidence vs
    measured accuracy, the per-bin reliability data (:attr:`bins`), and a
    :attr:`verdict` classifying the agent as over-/under-/well-calibrated at
    :attr:`tolerance`.
    """

    agent: str
    n_samples: int
    n_bins: int
    tolerance: float
    ece: float
    mce: float
    signed_calibration_error: float
    overall_confidence: float
    overall_accuracy: float
    verdict: str
    bins: tuple[CalibrationBin, ...] = field(default_factory=tuple)

    @property
    def is_overconfident(self) -> bool:
        return self.verdict == OVERCONFIDENT

    @property
    def is_underconfident(self) -> bool:
        return self.verdict == UNDERCONFIDENT

    @property
    def is_calibrated(self) -> bool:
        return self.verdict == CALIBRATED

    @property
    def message(self) -> str:
        if self.verdict == NO_DATA:
            return f"calibration: {self.agent} — no samples (nothing to calibrate)"
        return (
            f"calibration: {self.agent} ECE={self.ece:.3f} "
            f"(stated {self.overall_confidence:.3f} vs measured {self.overall_accuracy:.3f}) "
            f"→ {self.verdict} over n={self.n_samples}"
        )

    def reliability_diagram(self) -> list[dict[str, Any]]:
        """The per-bin rows for plotting a reliability diagram (populated bins only)."""
        return [b.as_dict() for b in self.bins]

    def as_dict(self) -> dict[str, Any]:
        return {
            "agent": self.agent,
            "n_samples": self.n_samples,
            "n_bins": self.n_bins,
            "tolerance": self.tolerance,
            "ece": self.ece,
            "mce": self.mce,
            "signed_calibration_error": self.signed_calibration_error,
            "overall_confidence": self.overall_confidence,
            "overall_accuracy": self.overall_accuracy,
            "verdict": self.verdict,
            "bins": [b.as_dict() for b in self.bins],
        }


def _verdict(signed_error: float, tolerance: float) -> str:
    if signed_error > tolerance:
        return OVERCONFIDENT
    if signed_error < -tolerance:
        return UNDERCONFIDENT
    return CALIBRATED


def calibration(
    agent: str,
    samples: Iterable[ConfidenceSample],
    *,
    n_bins: int = 10,
    tolerance: float = 0.05,
) -> CalibrationReport:
    """Compute the calibration report for ``agent`` over ``samples``.

    Implements the binned ECE / MCE / signed-error math described in the module
    docstring over the paired ``(confidence, correct)`` samples. ``n_bins`` equal-width
    bins over ``[0, 1]``; ``tolerance`` is the signed-error dead-band for the
    ``calibrated`` verdict. With no samples the report is :data:`NO_DATA` with all
    metrics ``0.0``.
    """
    if n_bins < 1:
        raise ValueError(f"n_bins must be >= 1, got {n_bins}")
    sample_list = list(samples)
    n = len(sample_list)
    if n == 0:
        return CalibrationReport(
            agent=agent,
            n_samples=0,
            n_bins=n_bins,
            tolerance=tolerance,
            ece=0.0,
            mce=0.0,
            signed_calibration_error=0.0,
            overall_confidence=0.0,
            overall_accuracy=0.0,
            verdict=NO_DATA,
            bins=(),
        )

    buckets: list[list[ConfidenceSample]] = [[] for _ in range(n_bins)]
    for s in sample_list:
        c = min(max(s.confidence, 0.0), 1.0)
        idx = min(int(c * n_bins), n_bins - 1)
        buckets[idx].append(s)

    bins: list[CalibrationBin] = []
    ece = 0.0
    mce = 0.0
    signed = 0.0
    for i, bucket in enumerate(buckets):
        if not bucket:
            continue
        count = len(bucket)
        avg_conf = sum(s.confidence for s in bucket) / count
        accuracy = sum(1 for s in bucket if s.correct) / count
        weight = count / n
        gap = abs(avg_conf - accuracy)
        ece += weight * gap
        signed += weight * (avg_conf - accuracy)
        mce = max(mce, gap)
        bins.append(
            CalibrationBin(
                index=i,
                lower=i / n_bins,
                upper=(i + 1) / n_bins,
                count=count,
                avg_confidence=avg_conf,
                accuracy=accuracy,
            )
        )

    overall_confidence = sum(s.confidence for s in sample_list) / n
    overall_accuracy = sum(1 for s in sample_list if s.correct) / n
    return CalibrationReport(
        agent=agent,
        n_samples=n,
        n_bins=n_bins,
        tolerance=tolerance,
        ece=ece,
        mce=mce,
        signed_calibration_error=signed,
        overall_confidence=overall_confidence,
        overall_accuracy=overall_accuracy,
        verdict=_verdict(signed, tolerance),
        bins=tuple(bins),
    )


def per_agent_calibration(
    samples: Iterable[ConfidenceSample],
    *,
    n_bins: int = 10,
    tolerance: float = 0.05,
) -> dict[str, CalibrationReport]:
    """Group samples by agent and compute a :class:`CalibrationReport` for each.

    The per-agent surface the roadmap calls for — over/under-confidence is a
    per-agent property, so a deployment with several agents gets a report each,
    keyed by agent name.
    """
    grouped: dict[str, list[ConfidenceSample]] = {}
    for s in samples:
        grouped.setdefault(s.agent, []).append(s)
    return {
        agent: calibration(agent, group, n_bins=n_bins, tolerance=tolerance)
        for agent, group in grouped.items()
    }


def calibration_from_grades(
    agent: str,
    records: Iterable[InteractionRecord],
    grades: Iterable[Grade],
    *,
    extractor: ConfidenceExtractor = token_confidence,
    n_bins: int = 10,
    tolerance: float = 0.05,
    model: str | None = None,
) -> CalibrationReport:
    """End-to-end convenience: pair graded interactions, then compute calibration.

    Composes :func:`pair_confidence_samples` (stated confidence ⋈ measured label) with
    :func:`calibration` (the ECE math) — the one call that turns the two real Wave-4
    signals into a calibration report for one agent.
    """
    samples = pair_confidence_samples(
        records, grades, extractor=extractor, agent=agent, model=model
    )
    return calibration(agent, samples, n_bins=n_bins, tolerance=tolerance)


__all__ = [
    "CALIBRATED",
    "NO_DATA",
    "OVERCONFIDENT",
    "UNDERCONFIDENT",
    "CalibrationBin",
    "CalibrationReport",
    "ConfidenceExtractor",
    "ConfidenceSample",
    "calibration",
    "calibration_from_grades",
    "pair_confidence_samples",
    "parse_confidence_token",
    "per_agent_calibration",
    "structured_field_extractor",
    "token_confidence",
]
