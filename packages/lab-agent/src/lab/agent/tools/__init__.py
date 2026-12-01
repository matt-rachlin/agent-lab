"""Hand-built FastMCP tool servers for the lab agent harness.

Each tool is a standalone module exposing a single `FastMCP` server with
exactly one tool. Modules are spawned as subprocesses (either on the host for
unit tests, or inside the sandbox via `podman exec`) and communicate over MCP
stdio.

`TOOL_SERVERS` maps the canonical tool name to the dotted module path the
solver should launch with `python -m <module>`. Keep this dict authoritative —
the Inspect bridge and CLI both reflect it.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from typing import Any

TOOL_SERVERS: dict[str, str] = {
    "fs_read": "lab.agent.tools.fs_read",
    "fs_write": "lab.agent.tools.fs_write",
    "fs_grep": "lab.agent.tools.fs_grep",
    "shell_exec": "lab.agent.tools.shell_exec",
    "http_fetch": "lab.agent.tools.http_fetch",
    "python_eval": "lab.agent.tools.python_eval",
    "kb_query": "lab.agent.tools.kb_query",
    # F-025 P10.1 followup: unblocks EXP-018b baseline arm + EXP-029b
    # by giving the react scaffold the NS-3 research tool family.
    "web_search": "lab.agent.tools.web_search",
    "arxiv_search": "lab.agent.tools.arxiv_search",
    "github_search": "lab.agent.tools.github_search",
    "fetch_url": "lab.agent.tools.fetch_url",
    "quote": "lab.agent.tools.quote",
    "link_check": "lab.agent.tools.link_check",
    # Master-plan §6 — symbolic-reasoning trio. All three are pure
    # computation (no filesystem/network IO), so they sit at
    # side_effect="read" on the ADR-013 ladder; per the authority-union
    # runbook a composition that includes them keeps the lowest authority
    # band unless paired with a higher-effect node.
    "z3_solve": "lab.agent.tools.z3_solve",
    "sympy_eval": "lab.agent.tools.sympy_eval",
    "prolog_query": "lab.agent.tools.prolog_query",
    # Phase 0 #7 of the 2026-06-18 agent-build plan — Lean 4 + Mathlib
    # proof-verification primitive. side_effect="external_read" per
    # ADR-013 (subprocess to an external interpreter, no FS/network
    # mutation). Soft-degrades to status="unavailable" when the lean
    # binary or Mathlib are absent. Unblocks ADR-029 acceptance, the
    # PRM-001 experiment, and the future theorem_prover body.
    "lean_check": "lab.agent.tools.lean_check",
    # 2026-06-19 ADR-038 — property-based code-correctness verification.
    # side_effect="external_read" per ADR-013 (subprocess + tmpdir).
    # Probabilistic verdicts; deployable claims must declare n_examples.
    "hypothesis_check": "lab.agent.tools.hypothesis_check",
    # Phase 2 of the 2026-06-18 agent-build plan — classical-planning
    # bridge via Fast Downward. side_effect="external_read" per ADR-013
    # (subprocess to an external planner binary, no FS/network mutation
    # outside the per-call tmpdir). Soft-degrades to status="unavailable"
    # when the downward binary is absent. Wrapped by the pddl_planner
    # body (Phase 2 symbolic-bdi). Unblocks EXP-045 BDI-Modulo and
    # other classical-planning EXPs.
    "pddl_solve": "lab.agent.tools.pddl_solve",
    # Wave 2A — agent_as_tool wrapper around the stats_consultant body
    # (math-reasoning runbook Pattern B). Lazy-imports lab.bodies so
    # static lab-agent deps stay clean; side_effect="read" because the
    # inner python_consult is a no-fs sandbox.
    "stats_consult": "lab.agent.tools.stats_consult",
    # EXP-027 H4 — in-process Python AST navigation for lifecycle/temporal review.
    # Both are filesystem reads only: no subprocess, LSP server, or network.
    "find_definition": "lab.agent.tools.find_definition",
    "find_references": "lab.agent.tools.find_references",
}

#: Tools that need read access to the host KB root (`~/db/kb/`). The harness
#: must mount the KB root into the sandbox and set `LAB_KB_ROOT` accordingly
#: when any of these tools appear in a task's tool list. Keep this set small —
#: a tool earns membership by needing the lab's offline RAG corpora.
TOOLS_NEEDING_KB_MOUNT: frozenset[str] = frozenset({"kb_query"})


def task_needs_kb_mount(tool_specs: Iterable[Any] | None) -> bool:
    """Return True iff `tool_specs` references a tool that needs the KB mount.

    Accepts the same shape as `Task.tools` — a list of dicts with a ``name``
    key — and tolerates plain strings or `None`.
    """

    if not tool_specs:
        return False
    for spec in tool_specs:
        name = spec.get("name") if isinstance(spec, dict) else spec
        if isinstance(name, str) and name in TOOLS_NEEDING_KB_MOUNT:
            return True
    return False


#: Tools that may trigger the Phase 7 cross-encoder reranker. When any of
#: these appear in a task's tool list AND the reranker is enabled
#: (``LAB_RAG_RERANKER`` unset or != ``"none"``), the harness mounts the
#: shared HF cache so reranker weights persist across cells.
TOOLS_NEEDING_HF_CACHE: frozenset[str] = frozenset({"kb_query"})


def task_needs_hf_cache_mount(
    tool_specs: Iterable[Any] | None,
    *,
    reranker_env: str | None = None,
) -> bool:
    """Return True iff `tool_specs` may trigger the reranker AND it is enabled.

    ``reranker_env`` overrides the live ``LAB_RAG_RERANKER`` value (used by
    tests). The mount is needed iff:

    * the task uses a tool from :data:`TOOLS_NEEDING_HF_CACHE`, AND
    * the reranker is not disabled (``LAB_RAG_RERANKER`` unset, empty, or
      anything other than the case-insensitive sentinel ``"none"``).

    Returning False keeps the sandbox surface minimal — no hf-cache mount
    when the reranker is provably off.
    """

    if not tool_specs:
        return False
    value = reranker_env if reranker_env is not None else os.environ.get("LAB_RAG_RERANKER", "")
    if value.strip().lower() == "none":
        return False
    for spec in tool_specs:
        name = spec.get("name") if isinstance(spec, dict) else spec
        if isinstance(name, str) and name in TOOLS_NEEDING_HF_CACHE:
            return True
    return False


__all__ = [
    "TOOLS_NEEDING_HF_CACHE",
    "TOOLS_NEEDING_KB_MOUNT",
    "TOOL_SERVERS",
    "task_needs_hf_cache_mount",
    "task_needs_kb_mount",
]
