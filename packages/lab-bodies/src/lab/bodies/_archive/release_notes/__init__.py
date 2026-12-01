"""lab.bodies.release_notes — CHANGELOG + commits → polished release notes.

Sixteenth deployable body. Reads two deterministic signals from the
repo and asks a toolless LAR to produce categorised release notes
(``Added`` / ``Changed`` / ``Fixed`` / ``Removed`` / ``Deprecated`` /
``Internal``):

1. The ``[Unreleased]`` block of ``CHANGELOG.md`` (the human-curated
   intent).
2. The commit subjects since the most recent git tag (the ground truth
   of what actually shipped).

The LAR cross-references the two and produces notes that reflect what
landed — surfacing commits the CHANGELOG forgot, or noting CHANGELOG
entries that have no commit backing them.

Pairs naturally with :mod:`lab.bodies.commit_msg` (one writes the
per-commit messages; this one collects them at release time).

Tier per ADR-026: actor ``release_notes`` is not in PRIVATE_ACTORS.
Tier-0 by default; a tier-1 critic-style model pays off for the
"keep the commit-vs-CHANGELOG diff honest" check.
"""

from lab.bodies._archive.release_notes.body import (
    ReleaseNotes,
    generate_release_notes,
)

__all__ = ["ReleaseNotes", "generate_release_notes"]
