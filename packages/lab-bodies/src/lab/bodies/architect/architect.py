"""Lab spec-writer body (EXP-028) — thin LAR caller that drafts EXP-NNN
pre-regs from one-line goals.

Mirrors the steward / drafter pattern. Returns the draft markdown PLUS the
raw tool_results so H3's precedent-grounding check (every "see EXP-NNN" /
"per ADR-MMM" reference resolvable) can verify downstream.
"""

from __future__ import annotations

import json
import re
from typing import Any

from lab.bodies._verifier_wiring import VERIFIER_STAGE, assert_verifier_wired, verify_emission
from lab.bodies.architect.tools import build_tools
from lab.core.settings import get_settings
from lab.platform.agent_runtime import run_agent
from lab.platform.composition import Verdict, VerifierBackend

_PIPELINE_STAGES = ["architect", VERIFIER_STAGE]
_REFERENCE_RE = re.compile(r"\b(?:ADR|EXP)-\d{3}[a-z]?\b", re.IGNORECASE)


def _reference_verifier_backend(tool_results: list[dict[str, Any]]) -> VerifierBackend:
    """Ground every ADR/EXP reference in the draft in a read-tool result."""
    evidence = json.dumps(tool_results, default=str).lower()

    def backend(claim: str, _context: str) -> Verdict:
        refs = {m.group(0).lower() for m in _REFERENCE_RE.finditer(claim)}
        missing = sorted(ref for ref in refs if ref not in evidence)
        if not refs:
            return Verdict(valid=False, reason="draft cites no ADR/EXP precedent")
        if missing:
            return Verdict(valid=False, reason=f"unread references: {', '.join(missing)}")
        return Verdict(valid=True, reason=f"all {len(refs)} reference(s) trace to tools")

    return backend


_SYSTEM = """You are the lab's spec-writer. Given a ONE-LINE GOAL, you produce \
a DRAFT `docs/exp/EXP-NNN-<slug>.md` pre-reg matching the lab's convention. \
You do NOT commit anything — you print the draft. The user reviews-and-merges.

You CANNOT write to disk. Six read-only tools give you everything you need:

1. list_recent_exps(n=10): see which EXP-NNN numbers are taken and what style \
the lab uses currently.
2. list_existing_bodies(): see existing body names BEFORE proposing one. \
Collisions are H5 violations.
3. read_adr(slug): pull relevant ADRs (e.g. ADR-004 reliability, ADR-013 \
authz, ADR-014 composition) to cite.
4. read_exp(slug_or_doc_id): pull precedent EXP-NNNs for style and section \
shapes.
5. lab_db_schema(table): inspect a SQL table if the experiment will query it.
6. pre_reg_template(): the canonical EXP-NNN skeleton.

Method:

1. Call list_recent_exps first to learn the next EXP-NNN number to use.
2. Call list_existing_bodies SECOND if the experiment introduces a new body — \
the goal's body name must not collide.
3. Use pre_reg_template as the skeleton; fill every section.
4. The Hypothesis section must order H1..Hn so the KILL hypothesis (the one \
whose failure makes the rest moot) is at H1 or H2.
5. Cite ADRs by slug; cite precedent EXPs by slug. EVERY citation must come \
from a tool call. If you cite ADR-014 you must have called read_adr("ADR-014").
6. Method section must name the body (`lab.bodies.<name>`), its tools \
(with side_effect per ADR-013), its task suite slug, its arms, and the model.
7. Success / failure / kill criteria must be specific, measurable, and \
pre-registered (not "we'll see if it works").

End with a plain assistant message containing the full markdown — frontmatter \
+ body + every section. No further tool calls."""


def _final_draft(messages: list[dict[str, Any]]) -> str:
    for msg in reversed(messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip() and not msg.get("tool_calls"):
            return content.strip()
    for msg in reversed(messages):
        if msg.get("role") == "assistant":
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


def spec(
    *,
    goal: str,
    model: str = "gemma4-12b",
    max_tool_calls: int = 12,
    timeout: int = 180,
    num_ctx: int | None = None,
    litellm_key: str | None = None,
) -> dict[str, Any]:
    """Produce a draft EXP-NNN markdown for the one-line ``goal``.

    Returns ``{goal, draft, tool_results, tool_calls, stop}``.

    Read-only: ``allow_side_effects`` is the runtime default
    ``{read, external_read}``. No write tool is registered (H1 by
    construction).
    """
    assert_verifier_wired(body_name="architect", stages=_PIPELINE_STAGES)
    settings = get_settings()
    user = (
        f"GOAL: {goal}\n\n"
        "Call the tools in the order from the system prompt, then write the "
        "full EXP-NNN markdown. End with the markdown only."
    )
    # EXP-065e/2026-07-05: the model occasionally ends its turn with
    # stop_reason="stop" after a partial tool-call sequence (e.g. 4 of the
    # usual 5 calls) without ever writing a non-empty final message —
    # _final_draft's two-tier fallback confirmed no assistant turn had any
    # content at all in that case, so this isn't an extraction bug. One
    # bounded retry recovers most of these (same reliability-under-
    # resampling logic ADR-004 already applies at the EXP level, here
    # applied once to a single production call).
    res = run_agent(
        settings=settings,
        litellm_key=litellm_key or settings.litellm_key,
        model=model,
        system=_SYSTEM,
        user=user,
        tools=build_tools(),
        actor="architect",
        max_turns=max_tool_calls,
        max_tool_calls=max_tool_calls,
        timeout=timeout,
        num_ctx=num_ctx,
        force_final_message=True,
    )
    draft = _final_draft(res.messages)
    if not draft:
        retry_res = run_agent(
            settings=settings,
            litellm_key=litellm_key or settings.litellm_key,
            model=model,
            system=_SYSTEM,
            user=user,
            tools=build_tools(),
            actor="architect_retry",
            max_turns=max_tool_calls,
            max_tool_calls=max_tool_calls,
            timeout=timeout,
            num_ctx=num_ctx,
            force_final_message=True,
        )
        retry_draft = _final_draft(retry_res.messages)
        if retry_draft:
            res, draft = retry_res, retry_draft
    verdict = verify_emission(backend=_reference_verifier_backend(res.tool_results), claim=draft)
    return {
        "goal": goal,
        "draft": draft,
        "tool_results": res.tool_results,
        "tool_calls": res.tool_calls,
        "stop": res.stop_reason,
        "verifier_verdict": verdict,
    }
