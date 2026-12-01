"""diff_reviewer severity-gate — frozen policy interface (EXP-027 H3 fix, feeds 2b.3).

EXP-027 H3 FAILED: the reviewer fired a ``severity=high`` "sandbox isolation"
blocker on a docs-only diff (``docs/findings/F-046-*.md``) on every seed — a
deterministic false positive from reviewing the PROSE of a finding about sandbox
escapes as if it were code. The diagnosed fix: gate finding severity by file type
so ``docs/**`` and ``*.md`` hunks cannot raise a high/blocker.

This module freezes the interface; the capping logic lands in build item 2b.3.
Wire point (2b.3): apply :func:`gate_severity` to each parsed ``DiffFinding``'s
``(file, severity)`` inside ``review_diff`` BEFORE ``_merge_findings`` so a
capped docs finding cannot survive into the blocker (``n_high``) count.

See the spec ``~/docs/specs/2026-07-14-diff-reviewer-severity-gate-api.md``.
"""

from __future__ import annotations

import fnmatch
from typing import Final, Literal, NamedTuple

#: The three severities the body emits (see ``_LENS_SYSTEMS`` prompts).
Severity = Literal["high", "medium", "low"]

#: Ordinal rank; higher = more severe. Matches the map inlined in
#: ``lab.bodies.diff_reviewer.body._merge_findings``.
SEVERITY_RANK: Final[dict[Severity, int]] = {"low": 1, "medium": 2, "high": 3}


class SeverityCap(NamedTuple):
    """One policy rule: files matching ``pattern`` cap at ``max_severity``.

    ``pattern`` is matched against the finding's posix file path with
    ``fnmatch.fnmatchcase`` (``*`` spans path separators, so ``*.md`` matches
    ``packages/x/README.md`` and ``docs/**`` matches any depth under ``docs/``).
    """

    pattern: str
    max_severity: Severity


#: An ordered tuple of caps. :func:`gate_severity` applies the MOST RESTRICTIVE
#: matching cap (lowest rank), so ordering is presentation-only, not semantic.
SeverityPolicy = tuple[SeverityCap, ...]

#: Frozen default: documentation / markdown hunks cannot raise above "low"
#: (which by construction cannot be a blocker — blocker == >=1 high finding).
#: Source files (everything not matched) are UNCAPPED.
DEFAULT_SEVERITY_POLICY: Final[SeverityPolicy] = (
    SeverityCap("docs/**", "low"),
    SeverityCap("*.md", "low"),
)


def gate_severity(
    path: str,
    proposed_severity: Severity,
    policy: SeverityPolicy = DEFAULT_SEVERITY_POLICY,
) -> Severity:
    """Return the effective (possibly capped) severity for a finding on ``path``.

    Frozen semantics:

      * match every cap in ``policy`` whose ``pattern`` matches ``path``
        (posix, ``fnmatch.fnmatchcase``);
      * effective cap = the matching cap with the LOWEST :data:`SEVERITY_RANK`
        (most restrictive); no match => uncapped;
      * return the severity whose rank is ``min(rank(proposed), rank(cap))``;
      * with no matching cap, return ``proposed_severity`` unchanged.
    """
    effective_cap: Severity | None = None
    for cap in policy:
        if fnmatch.fnmatchcase(path, cap.pattern) and (
            effective_cap is None or SEVERITY_RANK[cap.max_severity] < SEVERITY_RANK[effective_cap]
        ):
            effective_cap = cap.max_severity
    if effective_cap is None:
        return proposed_severity
    if SEVERITY_RANK[proposed_severity] <= SEVERITY_RANK[effective_cap]:
        return proposed_severity
    return effective_cap


__all__ = [
    "DEFAULT_SEVERITY_POLICY",
    "SEVERITY_RANK",
    "Severity",
    "SeverityCap",
    "SeverityPolicy",
    "gate_severity",
]
