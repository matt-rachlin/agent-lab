"""Lab finding-drafter body (EXP-025) — thin LAR caller that drafts an
F-NNN markdown for the user to review-and-merge.

Mirrors the scout / synthesizer / verifier / steward thin-caller pattern.
Returns the draft markdown PLUS the raw tool_results so H2's grounding
check (every numeric claim traceable to a tool call) can verify
downstream.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from lab.bodies._verifier_wiring import VERIFIER_STAGE, assert_verifier_wired, verify_emission
from lab.bodies.drafter.tools import build_tools
from lab.bodies.steward.steward import _no_fabrication_backend
from lab.core.settings import get_settings
from lab.platform.agent_runtime import run_agent
from lab.platform.composition import VerifierBackend

_PIPELINE_STAGES = ["drafter", VERIFIER_STAGE]

#: Default context window. gemma4-12b is served at a default num_ctx of 4096,
#: and the final draft-writing turn's context (system prompt + six tool
#: results, incl. the full analyze report) fills nearly all of it — leaving ~1
#: token for the output, so the draft truncates to an EMPTY / 1-2-section stub
#: with finish_reason=length REGARDLESS of prompt or model capability (the
#: documented steward num_ctx=4096 bug; it produced the EXP-025 F-017/F-020
#: empty drafts). 8192 gives the output room. Deployable default; the driver
#: may override via ``num_ctx``.
_DEFAULT_NUM_CTX = 8192

_SYSTEM = """You are the lab's finding-drafter. Given a completed sweep slug, \
you produce a DRAFT F-NNN markdown that the user reviews-and-merges. You do \
NOT commit anything — you print the draft.

You CANNOT write to disk or invoke side-effect tools. Six read-only tools \
give you everything you need:

1. read_pre_reg(slug): pull the EXP-NNN pre-reg markdown (hypotheses, success criteria).
2. analyze_report(slug): the canonical sweep analyze report — pass rates, eval breakdown.
3. experiment_db(slug): experiment status, completed_at, n_runs.
4. mlflow_experiment(slug): scoreboard tier-tag status.
5. recent_evidence(slug): per-evaluator pass rates + recent errors.
6. finding_template(): the canonical F-NNN markdown skeleton + v2 frontmatter. \
It ALSO returns a `today` field carrying the current date.

Method:

1. Call ALL six tools, in that order. Some may return `ok: false` — note that.
2. Use the frontmatter template; fill in the obvious fields.
3. Write the TL;DR off the analyze_report's headline numbers.
4. The 'Pre-registered hypotheses' section quotes the pre-reg's H1..Hn EXACTLY \
and labels each "confirmed" / "refuted" / "partial" based on analyze_report.
5. Trust caveats: read trust_level from the analyze_report's 'Trust posture' \
table; cite ADR-008 if not yet `verified`.
6. Cite source artifacts: experiment_id from MLflow, pueue task id if recoverable, \
the analyze_report invocation.
7. Followups: only list ones that fall out of the result. Don't invent.

DATES: You have NO access to today's date except the `today` field returned by \
finding_template(). Use that EXACT value for every date field — `created`, \
`last_updated`, `last_verified` in the frontmatter and the `Date:` line in the \
body. NEVER invent, guess, or back-date; any other date is an ungrounded \
fabrication.

Every NUMERIC claim must come from a tool call. If a hypothesis says \
"+5pp" and analyze_report has the measured value, write "+18.6pp \
(threshold 5pp)" — NOT "+18.6pp" alone, the threshold matters.

VERDICTS ARE QUOTED, NEVER INFERRED: a hypothesis may be labeled \
"confirmed" ONLY if a tool result contains an explicit pass/confirmed \
verdict for THAT hypothesis (e.g. analyze_report's verdict table, or \
mlflow_experiment's tier1_status). Quote the exact field you relied on \
next to the label, e.g. `confirmed (analyze_report: H2 PASS)`. If the \
tool results carry numbers but no explicit verdict, report the numbers \
against the pre-reg threshold WITHOUT a verdict word. Do NOT conflate a \
per-category rate with a headline metric (e.g. a tool-category pass \
rate is NOT pass@1), and do NOT restate a pre-reg threshold as if it \
were a measured value.

NO FABRICATION WHEN A TOOL FAILS: if a tool returned `ok: false` or is missing, \
the evidence for whatever depends on it is UNAVAILABLE. In that section write \
"(unavailable: <error>)" and do NOT assert any hypothesis verdict \
("confirmed" / "refuted" / "partial") — absence of evidence is never a \
confirmation. In particular, if analyze_report is `ok: false`, you MUST NOT \
label ANY hypothesis "confirmed"; state that the sweep analysis is unavailable \
and leave the verdicts as "(unavailable)".

When done, end with a plain assistant message containing the full F-NNN \
markdown — frontmatter, body, every section. No further tool calls.

Output the RAW markdown ONLY. Do NOT wrap it in a ```markdown code fence or \
any code fence. The VERY FIRST characters of your final message MUST be the \
frontmatter delimiter `---` (byte 0), with nothing before it. The frontmatter \
block MUST be CLOSED: after the YAML keys, emit a line containing only `---` \
(three dashes, nothing else) BEFORE the `# F-NNN` title. Shape: opening `---`, \
then the YAML keys, then a closing `---` line, a blank line, then the title. A \
draft whose frontmatter is never closed is rejected."""


#: Frontmatter fields the body owns deterministically (EXP-024
#: "tool-provided counts" / F-048 templated-line pattern): these are
#: mechanical, not judgment — the model freehanding them is pure
#: surface-form variance (hallucinated dates, dropped `kind:`, unclosed
#: blocks were the H4/H2 sinks in EXP-025 runs 6664af98f400 +
#: dd22f4c05e00 seed 0). The model still authors every content field.
_FORCED_FIELDS: dict[str, str] = {
    "zone": "lab",
    "kind": "finding",
    "status": "draft",
    "owner": "m",
}

#: Model-authored frontmatter fields carried through when present.
_MODEL_FIELDS = ("doc_id", "title", "tags", "depends_on", "trust_level", "importance")

_FM_BLOCK_RE = re.compile(r"\A---\s*\n(.*?)\n(?:---|\.\.\.)\s*\n", re.DOTALL)


def _assemble_frontmatter(draft: str, *, slug: str) -> str:
    """Deterministically rebuild the draft's frontmatter block.

    The model's content (everything after its frontmatter, or the whole
    draft when it emitted none) is preserved verbatim. Mechanical fields
    (zone/kind/status/owner + the three date fields) are body-assembled;
    model-authored fields (doc_id, title, tags, ...) are carried through
    from the model's own frontmatter when parseable, with slug-derived
    fallbacks otherwise.
    """

    draft = draft.strip()
    fence = re.match(r"\A```[a-zA-Z]*\s*\n(.*?)\n```\s*\Z", draft, re.DOTALL)
    if fence:
        draft = fence.group(1).strip()

    today = date.today().isoformat()
    model_fm: dict[str, str] = {}
    body = draft
    m = _FM_BLOCK_RE.match(draft)
    if m:
        body = draft[m.end() :]
        for line in m.group(1).splitlines():
            if ":" not in line or line.startswith(("#", " ", "-", "\t")):
                continue
            key, _, val = line.partition(":")
            model_fm[key.strip()] = val.strip()

    title = model_fm.get("title", "").strip("'\"")
    if not title:
        h1 = re.search(r"^#\s+(.+)$", body, re.MULTILINE)
        title = h1.group(1).strip() if h1 else f"Draft finding for {slug}"
    doc_id = model_fm.get("doc_id", "").strip("'\"").lower()
    if not re.fullmatch(r"f-[0-9n]{3}[a-z0-9-]*", doc_id):
        doc_id = "f-nnn-" + re.sub(r"[^a-z0-9]+", "-", slug.lower()).strip("-")

    lines = [
        "---",
        f"doc_id: {doc_id}",
        f"title: '{title.replace(chr(39), chr(8217))}'",
    ]
    lines += [f"{k}: {v}" for k, v in _FORCED_FIELDS.items()]
    lines += [
        f"created: '{today}'",
        f"last_updated: '{today}'",
        f"last_verified: '{today}'",
    ]
    for key in ("tags", "trust_level", "importance"):
        if model_fm.get(key):
            lines.append(f"{key}: {model_fm[key]}")
    lines.append("---")
    # The body's `Date:` metadata line is mechanical too — the model
    # copies stray dates out of tool payloads (F-020 wrote 2025-05-22
    # on 8/8 v4 cells against a template-provided today, and a bold
    # `**Date:** 2025-05-22` variant escaped the v5 single-substitution).
    # Normalize every Date metadata line, tolerating bold/space variants.
    body = re.sub(
        r"(?im)^(\*{0,2}date\*{0,2}\s*:\*{0,2})\s*\d{4}-\d{2}-\d{2}\s*$",
        rf"\1 {today}",
        body,
    )
    return "\n".join(lines) + "\n\n" + body.strip("\n") + "\n"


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


def _drafter_verifier_backend(tool_results: list[dict[str, Any]]) -> VerifierBackend:
    """Apply numeric grounding to the finding-drafter's six tool results."""
    return _no_fabrication_backend(tool_results)


def draft(
    *,
    slug: str,
    model: str = "gemma4-12b",
    max_tool_calls: int = 10,
    timeout: int = 120,
    num_ctx: int | None = None,
    litellm_key: str | None = None,
) -> dict[str, Any]:
    """Produce a draft F-NNN markdown for completed sweep ``slug``.

    Returns ``{slug, draft, tool_results, tool_calls, stop, tokens_in,
    tokens_out}`` (the token totals let the driver score cost).

    Read-only: ``allow_side_effects`` is the runtime default
    ``{read, external_read}``. No write tool is registered (H1 by
    construction).
    """
    assert_verifier_wired(body_name="drafter", stages=_PIPELINE_STAGES)
    settings = get_settings()
    res = run_agent(
        settings=settings,
        litellm_key=litellm_key or settings.litellm_key,
        model=model,
        system=_SYSTEM,
        user=(
            f"Draft an F-NNN finding for the completed sweep slug: {slug}\n\n"
            "Call all six tools in order, then write the full F-NNN markdown."
        ),
        tools=build_tools(),
        actor="drafter",
        # default allow_side_effects = {read, external_read}
        max_turns=max_tool_calls,
        max_tool_calls=max_tool_calls,
        timeout=timeout,
        # 8192 unless the caller overrides: 4096 leaves no room for the draft
        # after the tool results fill context (see module docstring).
        num_ctx=num_ctx if num_ctx is not None else _DEFAULT_NUM_CTX,
        force_final_message=True,
    )
    raw = _final_draft(res.messages)
    draft_text = _assemble_frontmatter(raw, slug=slug) if raw.strip() else raw
    verdict = verify_emission(backend=_drafter_verifier_backend(res.tool_results), claim=draft_text)
    return {
        "slug": slug,
        "draft": draft_text,
        "tool_results": res.tool_results,
        "tool_calls": res.tool_calls,
        "stop": res.stop_reason,
        "tokens_in": res.tokens_in,
        "tokens_out": res.tokens_out,
        "verifier_verdict": verdict,
    }
