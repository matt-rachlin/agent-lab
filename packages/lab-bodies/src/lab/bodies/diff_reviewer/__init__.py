"""lab.bodies.diff_reviewer — multi-lens git-diff code review.

Thirteenth deployable body. Three toolless critic LARs run on the same
diff under different system prompts (correctness, security, style),
producing structured per-lens findings. Findings are merged into a
single :class:`DiffReview` with severity + lens labels — the operator
sees what each lens flagged and can triage.

The three lenses are independent (no shared context), so a finding
that two or three lenses report independently is a higher-confidence
signal than a finding from one lens alone. The `consensus_count`
field on each finding reflects this.

Tier per ADR-026: each lens takes its own model id. Natural deployment
is tier-0 local for the style lens (cheap, high-volume) and a tier-1
cloud model for the security lens (where false negatives are costly).
Actor name is ``diff_reviewer``; not in PRIVATE_ACTORS.
"""

from lab.bodies.diff_reviewer.body import (
    DiffFinding,
    DiffReview,
    review_diff,
)

__all__ = ["DiffFinding", "DiffReview", "review_diff"]
