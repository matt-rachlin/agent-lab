"""lab.bodies.codebase_qa — local-file research assistant.

Twelfth deployable body. A thin LAR with three read-only filesystem
tools (``fs_grep`` / ``fs_read`` / ``fs_list``) closed over a
caller-provided root directory. The model searches and reads files
inside the root to answer a question.

Use case: "what file defines X?" / "show me where Y is called" /
"summarise how Z works" against the lab's own codebase, without
spinning up an Explore subagent or the gVisor-sandboxed FastMCP
tools. Plain Python callables, path-traversal-guarded by absolute-path
prefix checks against the root.

The three tools are deliberately NOT registered in :data:`TOOL_SERVERS`
— they're per-body closures so each invocation can scope a *different*
root. The body is read-only (no write tool); all sub-tool
``side_effect`` values are ``"read"``.

Tier per ADR-026: actor ``codebase_qa`` is not in PRIVATE_ACTORS.
Default model is tier-0 local. Pass a tier-1 ``model`` to escalate;
the runtime spend-checks each call.
"""

from lab.bodies._archive.codebase_qa.body import (
    CodebaseAnswer,
    answer_codebase_question,
)

__all__ = ["CodebaseAnswer", "answer_codebase_question"]
