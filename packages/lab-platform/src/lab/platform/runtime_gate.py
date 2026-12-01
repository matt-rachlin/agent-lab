"""Runtime verification gate for deployed agent bodies (audit X-1 / P1).

The 2026-07-11 audit found the deployed steward's only production gate was
``[[ -s brief-latest.md ]]`` (non-empty), so today's brief shipped with leaked
chat-scaffold text (``thought\\n<channel|>…``) and an unflagged tool error as
"OK — delivered". The quality gates (grounding / idempotency) existed only as
experiment-time code (``scripts/exp024_steward_deployable.py``), never on the
daily path.

This module is the thin runtime wrapper: cheap deterministic **tier-0** checks
that need no LLM (scaffold-leak, tool-error-surfaced, non-empty), plus an
optional **tier-1** grounding judge (local model only — the steward is a
PRIVATE_ACTOR, so per operator decision D2 the runtime judge never routes cloud).

Severity model:
- ``BLOCK``  → quarantine: do not deliver; alert. (scaffold-leak, empty)
- ``WARN``   → deliver with a prepended warning banner. (tool errors, low
  grounding) — the operator sees the brief AND the caveat, nothing silent.

Used by ``scripts/steward_gate.py`` between the container run and delivery.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

# Chat-template scaffold that must NEVER appear in a delivered brief. These are
# harmony / chatml / gemma channel markers that leak when a model emits control
# tokens as text. Today's steward brief leaked `thought\n<channel|>`.
_SCAFFOLD_PATTERNS = (
    r"<\|?channel\|?>",
    r"<\|(?:start|end|message|assistant|user|system)\|>",
    r"<\|im_(?:start|end)\|>",
    r"^\s*thought\s*$",
    r"assistantfinal",
    r"<start_of_turn>",
    r"<end_of_turn>",
    r"\bcommentary\b\s*<",
)
_SCAFFOLD_RE = re.compile("|".join(_SCAFFOLD_PATTERNS), re.IGNORECASE | re.MULTILINE)

# Unflagged tool-failure signatures the model copied into the brief as if they
# were data. WARN (not BLOCK): some are benign-known (e.g. recent_findings
# "directory not found"), but they must never ship silently.
_TOOL_ERROR_RE = re.compile(
    r"\(tool error\)|tool[_ ]failure|\bdirectory not found\b|\btraceback\b|"
    r"\bNoneType\b|failed to (?:read|fetch|query)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class GateFinding:
    check: str
    severity: str  # "BLOCK" | "WARN"
    detail: str


@dataclass
class GateResult:
    passed: bool  # False iff any BLOCK finding
    findings: list[GateFinding] = field(default_factory=list)
    tier1_ran: bool = False

    @property
    def blocks(self) -> list[GateFinding]:
        return [f for f in self.findings if f.severity == "BLOCK"]

    @property
    def warns(self) -> list[GateFinding]:
        return [f for f in self.findings if f.severity == "WARN"]

    def banner(self) -> str:
        """A markdown warning banner to prepend when delivering WARN-only briefs."""
        if not self.warns:
            return ""
        lines = "\n".join(f"> - {w.check}: {w.detail}" for w in self.warns)
        return f"> ⚠️ **runtime gate: {len(self.warns)} caveat(s)**\n{lines}\n\n"


def _tier0(brief: str) -> list[GateFinding]:
    findings: list[GateFinding] = []
    if not brief.strip():
        findings.append(GateFinding("nonempty", "BLOCK", "brief is empty"))
        return findings
    for m in _SCAFFOLD_RE.finditer(brief):
        findings.append(
            GateFinding("scaffold_leak", "BLOCK", f"leaked chat-scaffold token {m.group(0)!r}")
        )
        break  # one is enough to quarantine
    tool_errs = _TOOL_ERROR_RE.findall(brief)
    if tool_errs:
        uniq = sorted({e.lower() for e in tool_errs})
        findings.append(
            GateFinding(
                "tool_error_surfaced",
                "WARN",
                f"{len(tool_errs)} unflagged tool-error signature(s): {', '.join(uniq[:4])}",
            )
        )
    return findings


def _tier1_grounding(
    brief: str,
    tool_results: Sequence[dict[str, Any]] | None,
    *,
    judge: Any | None,
    min_grounded_frac: float,
) -> list[GateFinding]:
    """Optional local-judge grounding. ``judge`` is a callable
    ``(brief, tool_results) -> {"grounded": int, "total": int, ...}`` (injected so
    this module stays import-light and testable). Returns [] when it can't run."""
    if judge is None or not tool_results:
        return []
    try:
        verdict = judge(brief, list(tool_results))
    except Exception as exc:  # a judge failure must not block delivery
        return [GateFinding("grounding", "WARN", f"grounding judge errored: {type(exc).__name__}")]
    total = int(verdict.get("total", 0) or 0)
    grounded = int(verdict.get("grounded", 0) or 0)
    if total == 0:
        return []
    frac = grounded / total
    if frac < min_grounded_frac:
        examples = verdict.get("ungrounded_examples") or []
        ex = "; ".join(str(e) for e in examples[:3])
        return [
            GateFinding(
                "grounding",
                "WARN",
                f"only {grounded}/{total} facts grounded ({frac:.0%} < {min_grounded_frac:.0%}): {ex}",
            )
        ]
    return []


def evaluate(
    brief: str,
    *,
    tool_results: Sequence[dict[str, Any]] | None = None,
    judge: Any | None = None,
    min_grounded_frac: float = 0.80,
) -> GateResult:
    """Run tier-0 (always) + tier-1 (if a judge + tool_results are given)."""
    findings = _tier0(brief)
    tier1_ran = False
    # Only bother with the (costlier) grounding judge if tier-0 didn't already
    # block — a scaffold-corrupted brief isn't worth judging.
    if not any(f.severity == "BLOCK" for f in findings) and judge is not None and tool_results:
        findings.extend(
            _tier1_grounding(brief, tool_results, judge=judge, min_grounded_frac=min_grounded_frac)
        )
        tier1_ran = True
    passed = not any(f.severity == "BLOCK" for f in findings)
    return GateResult(passed=passed, findings=findings, tier1_ran=tier1_ran)
