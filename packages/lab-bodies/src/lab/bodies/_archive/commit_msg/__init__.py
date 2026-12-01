"""lab.bodies.commit_msg — staged diff → conventional commit message.

Fifteenth deployable body. Reads ``git diff --cached`` against a
specified repo, hands it to a toolless LAR with a strict
conventional-commits system prompt, and returns the proposed subject +
body. The caller pastes the result into ``git commit -m``.

Useful daily-driver: pairs naturally with ``lab.bodies.diff_reviewer``
(review the staged change, then generate a commit message for what
remains). Tier-0 by default. Tier-1 cloud model pays off most for
edge-case diffs where the categorization (``fix:`` vs ``refactor:`` vs
``feat:``) actually matters.

Actor name is ``commit_msg``; not in PRIVATE_ACTORS.
"""

from lab.bodies._archive.commit_msg.body import (
    CommitMessage,
    generate_commit_message,
)

__all__ = ["CommitMessage", "generate_commit_message"]
