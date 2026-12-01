"""Finding-pipeline body — drafter → critic.

Drafter writes an F-NNN markdown; critic verifies it.

Critic checks (deterministic, no LLM):

  1. **Numeric grounding** — every numeric value in the draft (counts,
     pass rates, percentages, $-amounts) must appear in either the
     drafter's tool_results (the analyze_report + experiment_db +
     recent_evidence outputs) OR the sweep's pre-reg / EXP doc.
     Otherwise flag as `hallucinated_metric`.

  2. **Trust-caveat presence** — F-NNN convention requires a
     `trust_level:` line. Missing → flag `missing_trust_level`.

  3. **Source citation presence** — F-NNN convention requires a
     ``## Source artifacts`` (or ``## Source``) section. Missing → flag
     `missing_source_section`.

  4. **No unresolved placeholders** — the canonical template has
     `<one-line claim>`, `<today>`, etc. tokens; if any survive into the
     draft, flag `template_placeholder_survived`.

The critic does NOT modify the draft. It returns the draft + a list of
issues; the operator decides whether to merge as-is, fix the issues by
hand, or re-run with a different drafter model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from lab.bodies.drafter.drafter import draft as drafter_draft
from lab.platform.composition import PipelineResult, pipeline


@dataclass
class FindingReview:
    """Output of `finding_pipeline.draft_and_review`."""

    slug: str
    draft: str
    issues: list[dict[str, Any]] = field(default_factory=list)
    drafter_output: dict[str, Any] = field(default_factory=dict)
    pipeline_ok: bool = True
    error: str | None = None
    error_stage: str | None = None

    def is_merge_ready(self, *, max_severity: str = "warn") -> bool:
        """True iff no issue exceeds `max_severity` (default: warn).

        Issue severities: ``"info"`` < ``"warn"`` < ``"error"``. The
        operator can tighten the gate by passing ``max_severity="info"``
        (zero issues allowed) or loosen with ``"error"`` (everything but
        criticals OK).
        """
        order = {"info": 0, "warn": 1, "error": 2}
        ceiling = order.get(max_severity, 1)
        return all(order.get(i.get("severity", "warn"), 1) <= ceiling for i in self.issues)


#: A number-shaped token in prose. We MATCH conservatively (no scientific
#: notation, no negatives, no weird grouping) so the critic doesn't false-
#: positive on prose like "in 2026" or "page 7".
_NUMBER_RE = re.compile(
    r"""
    (?<![\w])                 # left boundary: not in a word
    (
        \$?\d{1,4}            # integer with optional $ prefix
        (?:[,\d]{0,8})?       # optional thousands separators
        (?:\.\d{1,6})?        # optional decimal
        (?:pp|%|x)?           # optional unit (intentional ASCII only)
    )
    (?![\w])                  # right boundary: not in a word (period IS OK after)
    """,
    re.VERBOSE,
)

#: Numbers that look like years (1900-2099). We do NOT enforce grounding on
#: these — "2026" is everywhere in prose and never in metrics.
_YEAR_RE = re.compile(r"^(19|20)\d{2}$")

#: Markdown-syntactic numbers we ignore (list markers, code spans).
_LIST_PREFIX_RE = re.compile(r"^\s*\d+\.\s")


def _haystack_from_drafter(out: dict[str, Any]) -> str:
    """Concatenate every string we could find in drafter's tool_results.

    Deliberately does **not** include the drafter's own draft text — the
    critic's whole point is to verify the draft's numbers against the
    sources the drafter consulted, and a draft is not its own source.
    """
    pieces: list[str] = []
    for tr in out.get("tool_results") or []:
        result = tr.get("result") if isinstance(tr, dict) else None
        if isinstance(result, dict):
            for v in result.values():
                if isinstance(v, str):
                    pieces.append(v)
                elif isinstance(v, list | tuple):
                    for item in v:
                        if isinstance(item, str):
                            pieces.append(item)
                        elif isinstance(item, dict):
                            for sv in item.values():
                                if isinstance(sv, str):
                                    pieces.append(sv)
        elif isinstance(result, str):
            pieces.append(result)
    return "\n".join(pieces)


def _ungrounded_metrics(draft: str, haystack: str) -> list[str]:
    """Numbers in the draft that don't appear in the haystack.

    A number is grounded if its exact string token (e.g. ``"18.6"``)
    appears somewhere in the haystack. Year-shaped numbers and list
    markers are skipped.
    """
    grounded: set[str] = set(_NUMBER_RE.findall(haystack))
    out: list[str] = []
    seen: set[str] = set()
    for line in draft.splitlines():
        stripped = _LIST_PREFIX_RE.sub("", line, count=1) if _LIST_PREFIX_RE.match(line) else line
        for m in _NUMBER_RE.findall(stripped):
            if m in seen:
                continue
            if _YEAR_RE.match(m):
                continue
            seen.add(m)
            if m not in grounded:
                out.append(m)
    return out


def _critic_check(drafter_output: dict[str, Any]) -> dict[str, Any]:
    """Pure-logic critic stage: return `{draft, issues}`.

    The critic does NOT modify the draft. Each issue is a dict
    ``{code, severity, detail}`` where ``code`` is a machine-readable
    label and ``detail`` is human-readable.
    """
    draft = drafter_output.get("draft") or ""
    issues: list[dict[str, Any]] = []

    if not draft.strip():
        issues.append(
            {
                "code": "empty_draft",
                "severity": "error",
                "detail": "drafter produced no markdown",
            }
        )
        return {"draft": draft, "issues": issues}

    # Check 1: ungrounded numeric metrics.
    haystack = _haystack_from_drafter(drafter_output)
    ungrounded = _ungrounded_metrics(draft, haystack)
    for value in ungrounded:
        issues.append(
            {
                "code": "hallucinated_metric",
                "severity": "warn",
                "detail": (
                    f"numeric token {value!r} in draft has no match in drafter's "
                    "tool_results — likely fabricated; verify against analyze_report"
                ),
            }
        )

    # Check 2: trust_level line present.
    if "trust_level:" not in draft.lower():
        issues.append(
            {
                "code": "missing_trust_level",
                "severity": "warn",
                "detail": (
                    "F-NNN finding template requires a `trust_level:` line "
                    "(unverified | raw | validity_passed | verified | finding); "
                    "the draft has none"
                ),
            }
        )

    # Check 3: source artifacts section.
    if not re.search(r"^\s*##\s+source", draft, re.MULTILINE | re.IGNORECASE):
        issues.append(
            {
                "code": "missing_source_section",
                "severity": "warn",
                "detail": "F-NNN convention requires a `## Source artifacts` section",
            }
        )

    # Check 4: template placeholders that survived.
    placeholder_re = re.compile(r"<(?:today|one-line claim|claim|slug|SOURCE-EXP-SLUG)>")
    for line_no, line in enumerate(draft.splitlines(), start=1):
        if placeholder_re.search(line):
            issues.append(
                {
                    "code": "template_placeholder_survived",
                    "severity": "error",
                    "detail": (
                        f"line {line_no}: {line.strip()[:80]!r} contains a "
                        "template placeholder; drafter did not fill it in"
                    ),
                }
            )

    return {"draft": draft, "issues": issues}


def _wrap_drafter(
    *,
    slug: str,
    model: str,
    max_tool_calls: int,
    timeout: int,
    litellm_key: str | None,
) -> Any:
    """Stage callable: ignores `initial_input` and returns the drafter dict."""

    def stage(_: Any) -> dict[str, Any]:
        return drafter_draft(
            slug=slug,
            model=model,
            max_tool_calls=max_tool_calls,
            timeout=timeout,
            litellm_key=litellm_key,
        )

    return stage


def _wrap_critic() -> Any:
    """Stage callable: takes drafter's output dict, returns critic dict."""

    def stage(drafter_output: Any) -> dict[str, Any]:
        if not isinstance(drafter_output, dict):
            raise TypeError(
                f"critic expected drafter_output dict; got {type(drafter_output).__name__}"
            )
        return _critic_check(drafter_output)

    return stage


def draft_and_review(
    *,
    slug: str,
    drafter_model: str = "gemma4-12b",
    max_tool_calls: int = 10,
    timeout: int = 120,
    litellm_key: str | None = None,
) -> FindingReview:
    """Draft an F-NNN markdown for `slug` and run it through the critic.

    Returns :class:`FindingReview`. ``review.draft`` is the unmodified
    drafter output; ``review.issues`` is the critic's list of concerns.

    The critic stage is pure-logic (no LLM), so the body's effective tier
    is the drafter's tier. Pass a cloud `drafter_model` (e.g.
    ``"glm-5.1-cloud"``) to route the drafter at tier-1.
    """
    stages = [
        (
            "drafter",
            _wrap_drafter(
                slug=slug,
                model=drafter_model,
                max_tool_calls=max_tool_calls,
                timeout=timeout,
                litellm_key=litellm_key,
            ),
        ),
        ("critic", _wrap_critic()),
    ]
    pr: PipelineResult = pipeline(stages, initial_input=None)
    drafter_output = pr.stage_outputs[0] if pr.stage_outputs else {}
    if not pr.ok:
        return FindingReview(
            slug=slug,
            draft="",
            drafter_output=drafter_output if isinstance(drafter_output, dict) else {},
            pipeline_ok=False,
            error=pr.error,
            error_stage=pr.error_stage_name,
        )
    critic = pr.stage_outputs[1] if len(pr.stage_outputs) > 1 else {}
    return FindingReview(
        slug=slug,
        draft=critic.get("draft", "") if isinstance(critic, dict) else "",
        issues=list(critic.get("issues") or []) if isinstance(critic, dict) else [],
        drafter_output=drafter_output if isinstance(drafter_output, dict) else {},
        pipeline_ok=True,
    )


__all__ = ["FindingReview", "_critic_check", "draft_and_review"]
