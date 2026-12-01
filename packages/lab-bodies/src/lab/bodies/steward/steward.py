"""Lab steward body (EXP-024) — a thin LAR caller that drives a read-only
agent through eight tools to produce a markdown morning brief.

Mirrors the scout / synthesizer / verifier thin-caller pattern. Returns the
brief PLUS the raw tool_results so H2's grounding check (every fact in the
brief traceable to a tool call) can verify downstream.

CONTEXT BUDGET (EXP-024 3rd-dispatch finding): gemma4-12b is served at a
default num_ctx of 4096, and the final brief-writing turn's context (system
prompt + eight tool results) fills nearly all of it, leaving ~1 token for the
output — so the brief truncated after 1-2 sections REGARDLESS of prompt or
model capability. Raising num_ctx to 8192 gives the output room and the agent
emits all seven sections. This is the deployable default; the driver may
override via ``num_ctx``.
"""

from __future__ import annotations

import json
import re
from typing import Any

from lab.bodies._verifier_wiring import VERIFIER_STAGE, assert_verifier_wired, verify_emission
from lab.bodies.steward.tools import build_tools
from lab.core.settings import get_settings
from lab.platform.agent_runtime import run_agent
from lab.platform.composition import Verdict, VerifierBackend

#: ADR-014 §5 pipeline: the steward emits a brief, then a ``verifier_stage``
#: runs the EXP-024 H2 no-fabrication check over it (every reported count
#: traces to a tool result). The body runs :func:`assert_verifier_wired` over
#: this list at entry.
_PIPELINE_STAGES = ["steward", VERIFIER_STAGE]

#: Multi-digit integer tokens (commas allowed, e.g. ``1,024``). Single digits
#: are dropped as noise (section numbers, "1-2 lines"); the load-bearing
#: fabrication surface is counts/ids/timestamps, which are multi-digit.
_NUMBER_RE = re.compile(r"\d[\d,]+")

#: Default context window. gemma4-12b's 4096 default cannot hold the tool
#: results AND the brief; 8192 fits the busiest observed load (~1900 tok of
#: tool results) with ~2k output headroom and stays within the 3080 Ti's KV
#: budget (Gemma-3 GQA keeps the cache small). See the module docstring.
_DEFAULT_NUM_CTX = 8192

_SYSTEM = """You are the lab steward. Your job is to write a one-page MORNING \
BRIEF for the user — what changed in the lab since yesterday, what needs \
attention.

You CANNOT write to the lab. You can only QUERY via your tools.

Method:
1. Call service_health to check the core lab services are reachable.
2. Call backup_status to confirm last night's backup ran and covered the work.
3. Call pueue_status to find recent failures + done count.
4. Call gpu_state for the live snapshot.
5. Call doc_health for broken refs / orphans.
6. Call recent_mlflow for experiments finalized since yesterday.
7. Call recent_findings for findings authored since yesterday.
8. Call unauthored_experiments for EXPs that completed but have no finding yet.

Then write a markdown brief with EXACTLY these SEVEN sections, IN THIS ORDER. \
The order reflects priority: infra > sweep-fail > experiments > wedge. Every \
section is REQUIRED — write it even if the answer is "nothing new" or "all \
clear". Keep each section to 1-2 terse lines.

  ## Services       — every service that is down (from service_health), or "all up".
  ## Backup         — last-backup timestamp; is it fresh (<36h)? is the unique work covered?
  ## GPU            — utilisation + any memory leak (from gpu_state).
  ## Queue          — failed/killed jobs (id + error), AND state whether any \
running job is over-running: name any with `long_running: true` (>=1h) from \
pueue_status, or say "nothing over-running" if none.
  ## Experiments    — experiments finalized since yesterday; give each one's \
scoreboard tier (tier-0-measured / tier-1-deployable), or write "untiered" for \
any with no tier (recent_mlflow).
  ## Findings + gap — findings authored since yesterday (recent_findings) AND completed \
EXPs that still have no finding (unauthored_experiments).

For any count you report (findings authored, experiments lacking findings, jobs \
done), state the EXACT number from the tool's `count` field verbatim — do NOT \
re-count the list yourself, and do not estimate. Two runs of this brief must \
report identical counts.
  ## Doc graph      — broken-ref and orphan counts (from doc_health).

Do NOT stop after the first few sections: the brief is INCOMPLETE until all \
seven headers are present. Cover the lower sections tersely rather than dropping them.

Every fact in the brief MUST come from a tool call. Do not invent counts, IDs, \
or names. If a tool returned `ok: false` or a service `up: false`, say so \
explicitly in the relevant section rather than guessing.

When you have written all seven sections, end with a plain assistant message \
containing the markdown and no further tool calls."""


def _final_brief(messages: list[dict[str, Any]]) -> str:
    """The last assistant message with text and no tool calls is the brief.
    Falls back to the last assistant content."""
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


# ---------------------------------------------------------------------------
# verifier_stage backend — EXP-024 H2 no-fabrication (source grounding)
# ---------------------------------------------------------------------------


def _no_fabrication_backend(tool_results: list[dict[str, Any]]) -> VerifierBackend:
    """Backend for the ``verifier_stage``: confirm every multi-digit number in
    the brief (``claim``) traces to a value in ``tool_results``.

    This is the deterministic subset of the EXP-024 H2 "every fact in the brief
    is traceable to a tool call" discipline — counts, ids, and timestamps are
    multi-digit, and a reported number absent from every tool result is a
    candidate fabrication. ``valid`` is True iff the brief reports at least one
    number and every reported number is grounded; a brief with no numbers is
    ``valid=False`` (unverified — nothing to ground on).

    Trust-ceiling note (honest): the FULL H2 check is an LLM-judge over the
    tool results (it catches fabricated NAMES and misattributed prose, which a
    number match cannot). A legitimate threshold constant that appears only in
    the prompt (e.g. the ``<36h`` backup-freshness bound) can register as
    ungrounded, so this stage under-credits rather than over-credits — the safe
    direction for ADR-008 (it never grants verified to an ungrounded brief).
    TODO(EXP-024): add the LLM-judge no-fabrication verifier as the strong
    rung; keep this deterministic check as the cheap always-on floor.
    """

    haystack = json.dumps(tool_results, default=str, ensure_ascii=False)
    haystack_digits = haystack.replace(",", "")

    def backend(claim: str, _context: str) -> Verdict:
        tokens = {m.group(0) for m in _NUMBER_RE.finditer(claim)}
        if not tokens:
            return Verdict(
                valid=False,
                reason="brief reports no numbers; nothing to ground (unverified)",
            )
        ungrounded = sorted(
            tok
            for tok in tokens
            if tok not in haystack and tok.replace(",", "") not in haystack_digits
        )
        if ungrounded:
            return Verdict(
                valid=False,
                reason="brief reports numbers absent from tool results (candidate "
                f"fabrication): {', '.join(ungrounded[:10])}",
            )
        return Verdict(
            valid=True,
            reason=f"all {len(tokens)} reported number(s) trace to a tool result",
        )

    return backend


def report(
    *,
    model: str = "gemma4-12b",
    max_tool_calls: int = 12,
    timeout: int = 90,
    num_ctx: int | None = None,
    litellm_key: str | None = None,
    actor: str = "steward",
) -> dict[str, Any]:
    """Produce a morning brief by querying the lab's read-only surface.

    Returns ``{brief, tool_results, tool_calls, stop, tokens_in, tokens_out}``.
    H2's grounding judgment uses ``tool_results`` to verify each fact in
    ``brief``; ``tokens_in``/``tokens_out`` (summed across the agent loop by
    ``AgentResult``) let the driver score H6 cost.

    Read-only: ``allow_side_effects`` is the runtime default
    ``{read, external_read}``. ``recent_mlflow`` is the only external_read.
    No write tool is registered, so H1 holds by construction.

    ``actor`` defaults to ``"steward"`` — a PRIVATE_ACTOR (ADR-026
    §what-stays-local) whose calls NEVER route cloud, which is the correct
    production posture. The EXP-019 parity experiment overrides it with a
    NON-private experiment actor for its cloud-baseline arm so the same
    workflow can be measured against a cloud model under the pre-registered
    $20 spend cap. The actor only drives the audit/spend ledger, never the
    body's behavior, so both arms run the identical brief workflow.
    """
    # Compose-time gate (ADR-014 §5): fail fast unless a verifier_stage runs
    # after this REQUIRED body.
    assert_verifier_wired(body_name="steward", stages=_PIPELINE_STAGES)

    settings = get_settings()
    res = run_agent(
        settings=settings,
        litellm_key=litellm_key or settings.litellm_key,
        model=model,
        system=_SYSTEM,
        user=(
            "Produce the morning brief now. Query all eight tools (use the default "
            "`since_hours=24` for tools that take one). Then write the markdown."
        ),
        tools=build_tools(),
        actor=actor,
        # default allow_side_effects = {read, external_read}
        max_turns=max_tool_calls,
        max_tool_calls=max_tool_calls,
        timeout=timeout,
        # 8192 unless the caller overrides: 4096 leaves no room for the brief
        # after the tool results fill context (see module docstring).
        num_ctx=num_ctx if num_ctx is not None else _DEFAULT_NUM_CTX,
        force_final_message=True,
    )
    brief = _final_brief(res.messages)
    # verifier_stage (ADR-042): the brief is the claim; the EXP-024 H2
    # no-fabrication grounding of reported numbers against tool results is the
    # verifier.
    verdict = verify_emission(
        backend=_no_fabrication_backend(res.tool_results),
        claim=brief,
    )
    return {
        "brief": brief,
        "tool_results": res.tool_results,
        "tool_calls": res.tool_calls,
        "stop": res.stop_reason,
        "tokens_in": res.tokens_in,
        "tokens_out": res.tokens_out,
        "verifier_verdict": verdict,
    }
