"""lab.bodies.coder — read-only coding agent that PROPOSES patches.

Thirteenth body. A bounded LAR with five read-only tools (``fs_grep`` /
``fs_read`` / ``git_diff`` / ``repo_map_query`` / ``propose_patch``) closed
over a caller-provided repo root. The model navigates the repo and returns
a unified diff; it does NOT apply that diff. Patch-application is the
caller's responsibility (the SWE-bench-mini harness will land later).

Tier per ADR-026: actor ``coder`` is not in PRIVATE_ACTORS. Default model
is tier-0 local; pass a tier-1 ``model`` to escalate. All sub-tools have
``side_effect="read"`` — proposing a diff is read-only.
"""

from lab.bodies.coder.body import (
    CoderResult,
    TestRunner,
    code,
)

__all__ = ["CoderResult", "TestRunner", "code"]
