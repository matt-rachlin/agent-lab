"""Diff-reviewer body — three lens-focused critic LARs on the same diff.

Each lens (correctness, security, style) emits a JSON list of
findings; we parse, merge, and report which findings appeared under
multiple lenses (the consensus signal — most useful for triage). The
diff itself is passed verbatim in the user message; read-only symbol
navigation tools provide cross-file context.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, cast

from lab.agent.tools.find_definition import find_definition
from lab.agent.tools.find_references import find_references
from lab.bodies._verifier_wiring import VERIFIER_STAGE, assert_verifier_wired, verify_emission
from lab.bodies.diff_reviewer.severity_gate import Severity, gate_severity
from lab.core.settings import get_settings
from lab.platform.agent_runtime import AgentResult, Tool, run_agent
from lab.platform.composition import Verdict, VerifierBackend

#: ADR-014 §5 pipeline: the three lenses emit findings, then a
#: ``verifier_stage`` confirms each located finding cites a real diff line
#: (ADR-042 grounding path). The body runs :func:`assert_verifier_wired` over
#: this list at entry.
_PIPELINE_STAGES = ["diff_reviewer", VERIFIER_STAGE]

#: Unified-diff hunk header: ``@@ -old_start,old_len +new_start,new_len @@``.
#: We only need the new-side start; the length is optional (``,len`` absent
#: means 1).
_HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

_LENS_SYSTEMS: dict[str, str] = {
    "correctness": """You are reviewing a git diff for CORRECTNESS bugs. \
Focus on: off-by-one errors, missed null/None checks, race conditions, \
wrong return values, broken invariants, regressions in existing tests. \
DO NOT comment on style, performance, or security here — those have \
their own reviewers.

Return EXACTLY one JSON object as your entire response:

{"findings": [
  {"severity": "high|medium|low",
   "file": "<path or empty>",
   "line": <int or null>,
   "title": "<one-line headline>",
   "detail": "<one or two sentence explanation>"},
  ...
]}

If the diff has no correctness issues, return {"findings": []}. Don't \
invent issues to look thorough.""",
    "security": """You are reviewing a git diff for SECURITY issues. \
Focus on: input validation, injection (SQL/shell/command/path), auth \
bypass, secret leakage, unsafe deserialization, SSRF, race conditions \
with security impact. DO NOT comment on style or general correctness \
that lacks a security angle.

Return EXACTLY one JSON object as your entire response:

{"findings": [
  {"severity": "high|medium|low",
   "file": "<path or empty>",
   "line": <int or null>,
   "title": "<one-line headline>",
   "detail": "<one or two sentence explanation>"},
  ...
]}

If the diff is security-neutral, return {"findings": []}. Don't invent \
issues to look thorough.""",
    "style": """You are reviewing a git diff for STYLE and READABILITY. \
Focus on: unclear naming, oversized functions, missing or wrong \
type annotations, dead code, redundant comments, broken or absent \
docstrings WHERE THE PROJECT'S CONVENTION REQUIRES THEM. Project \
convention: no decorative comments, no trailing-summary comments, \
prefer terse names.

Return EXACTLY one JSON object as your entire response:

{"findings": [
  {"severity": "high|medium|low",
   "file": "<path or empty>",
   "line": <int or null>,
   "title": "<one-line headline>",
   "detail": "<one or two sentence explanation>"},
  ...
]}

If the diff is stylistically clean, return {"findings": []}.""",
}

_JSON_OBJECT_RE = re.compile(r"\{[\s\S]*\}")

#: Result keys whose empty list means "asked, but nothing resolved".
_EMPTY_RESULT_KEYS = ("definitions", "references")


def _record_tool_calls(
    telemetry: ToolTelemetry,
    lens: str,
    tool_results: list[dict[str, Any]],
) -> None:
    """Fold one lens's ``AgentResult.tool_results`` into ``telemetry``.

    Entries are ``{"name", "args", "result"}``; ``result`` is the tool's own
    return value, or ``{"error": ...}`` when dispatch/authz refused the call.
    A truthy ``error`` covers both.
    """
    per_lens = telemetry.by_lens.setdefault(lens, {})
    for entry in tool_results:
        name = entry.get("name")
        if not isinstance(name, str):
            continue
        telemetry.calls[name] = telemetry.calls.get(name, 0) + 1
        per_lens[name] = per_lens.get(name, 0) + 1
        payload = entry.get("result")
        if not isinstance(payload, dict):
            continue
        if payload.get("error"):
            telemetry.errors[name] = telemetry.errors.get(name, 0) + 1
            continue
        for key in _EMPTY_RESULT_KEYS:
            value = payload.get(key)
            if isinstance(value, list) and not value:
                telemetry.unresolved[name] = telemetry.unresolved.get(name, 0) + 1
                break


def _review_tools() -> list[Tool]:
    common_properties: dict[str, Any] = {
        "symbol": {
            "type": "string",
            "description": (
                "Bare or dotted Python symbol name, e.g. 'ExpRun' or "
                "'lab.platform.exp_persistence.ExpRun'. Resolved against the "
                "project namespace, so a dotted path must be real. Module-level "
                "names only: locals, parameters and attributes are scoped "
                "per-function and will not resolve."
            ),
        },
        "lang": {"type": "string", "enum": ["python"]},
        "root": {
            "type": ["string", "null"],
            "description": "Repository root; omit to use the process working directory.",
        },
        "max_results": {"type": "integer", "minimum": 1},
    }
    return [
        Tool(
            name="find_definition",
            description=(
                "Resolve a Python symbol to where it is defined. Returns each site's "
                "path, line, kind and dotted full_name, so same-named symbols in "
                "different modules can be told apart. Scope- and import-aware, not a "
                "text search: an unresolvable name returns nothing rather than "
                "guessing. Use when a hunk's correctness depends on what a symbol "
                "actually is."
            ),
            parameters={
                "type": "object",
                "properties": common_properties,
                "required": ["symbol"],
            },
            impl=find_definition,
            side_effect="read",
            capability="code_navigation",
        ),
        Tool(
            name="find_references",
            description=(
                "Find every use of a Python symbol, resolved to its definition first "
                "so the hits are the same symbol rather than the same spelling. "
                "Returns path, line, column and the dotted full_name each hit binds "
                "to. Use when judging a hunk needs the symbol's other call sites — "
                "e.g. whether a resource is closed on every path, or an invariant "
                "holds at each caller."
            ),
            parameters={
                "type": "object",
                "properties": common_properties,
                "required": ["symbol"],
            },
            impl=find_references,
            side_effect="read",
            capability="code_navigation",
        ),
    ]


@dataclass
class DiffFinding:
    """One reviewer finding."""

    lens: str
    severity: str
    file: str
    line: int | None
    title: str
    detail: str
    consensus_count: int = 1
    #: Set by the ``verifier_stage`` (ADR-014 §5). True when the finding cites
    #: no location (nothing to verify) OR its cited (file, line) falls inside a
    #: changed region of the reviewed diff. False when it cites a file/line the
    #: diff does not touch — a fabricated location the caller should distrust.
    location_grounded: bool = True


@dataclass
class ToolTelemetry:
    """Per-tool invocation record for one review.

    EXP-027 H4 mediator. H4 asks whether code-navigation tools recover the
    lifecycle/temporal bug classes the reviewer missed; a refutation is
    uninterpretable without knowing whether the tools were *called* at all.
    "Never invoked" and "invoked and didn't help" are opposite findings with
    opposite next steps, and the literature says the first is the likely one:
    Lin et al. (ISSTA 2026, arXiv:2606.26979) abandoned an MCP call-graph tool
    after a 20-task pilot because "the agent typically relied on plain grep
    instead", and grep-first beat graph-based navigation 0.832 vs 0.595 Func@5
    on SWE-bench Lite.

    ``calls`` counts every invocation. ``errors`` counts those whose payload
    carried an ``error`` (the tool's own field, or a dispatch/authz failure).
    ``unresolved`` counts calls that succeeded but returned an empty result set
    — the model asked a well-formed question the resolver could not answer,
    which is a different failure from not asking.
    """

    calls: dict[str, int] = field(default_factory=dict)
    errors: dict[str, int] = field(default_factory=dict)
    unresolved: dict[str, int] = field(default_factory=dict)
    by_lens: dict[str, dict[str, int]] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.calls.values())

    def any_called(self, *names: str) -> bool:
        """True when at least one of ``names`` was invoked at least once."""
        return any(self.calls.get(name, 0) > 0 for name in names)


@dataclass
class DiffReview:
    """Output of :func:`review_diff`."""

    findings: list[DiffFinding] = field(default_factory=list)
    n_high: int = 0
    n_medium: int = 0
    n_low: int = 0
    lens_results: dict[str, int] = field(default_factory=dict)
    lens_parse_failures: list[str] = field(default_factory=list)
    #: EXP-027 H4 mediator — see :class:`ToolTelemetry`. Without this the cell
    #: records only whether findings improved, not whether the tools ran.
    tool_telemetry: ToolTelemetry = field(default_factory=ToolTelemetry)
    #: Verdict of the downstream ``verifier_stage`` (ADR-014 §5). ``valid`` is
    #: True iff at least one finding cites a diff location and NO located
    #: finding cites a line the diff does not touch. A review with only
    #: location-less findings is ``valid=False`` (unverified).
    verifier_verdict: Verdict | None = None


def _final_assistant(res: AgentResult) -> str:
    for msg in reversed(res.messages):
        if msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        if isinstance(content, str) and content.strip() and not msg.get("tool_calls"):
            return content.strip()
    for msg in reversed(res.messages):
        if msg.get("role") == "assistant":
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return content.strip()
    return ""


def _parse_findings(raw: str, lens: str) -> tuple[list[DiffFinding], bool]:
    """Return ``(findings, parse_ok)`` for one lens response."""
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    candidates = [text]
    match = _JSON_OBJECT_RE.search(text)
    if match:
        candidates.append(match.group(0))
    for cand in candidates:
        try:
            obj = json.loads(cand)
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(obj, dict):
            continue
        items = obj.get("findings")
        if not isinstance(items, list):
            continue
        out: list[DiffFinding] = []
        for entry in items:
            if not isinstance(entry, dict):
                continue
            sev = str(entry.get("severity") or "").lower()
            if sev not in {"high", "medium", "low"}:
                sev = "low"
            line_val = entry.get("line")
            line = int(line_val) if isinstance(line_val, int) else None
            out.append(
                DiffFinding(
                    lens=lens,
                    severity=sev,
                    file=str(entry.get("file") or ""),
                    line=line,
                    title=str(entry.get("title") or "").strip()[:200],
                    detail=str(entry.get("detail") or "").strip()[:1000],
                )
            )
        return out, True
    return [], False


def _merge_findings(findings: list[DiffFinding]) -> list[DiffFinding]:
    """Merge findings whose (file, title.lower()) match across lenses; bump
    consensus_count and prefer the highest severity reported."""
    severity_rank = {"high": 3, "medium": 2, "low": 1}
    buckets: dict[tuple[str, str], DiffFinding] = {}
    for f in findings:
        key = (f.file, f.title.strip().lower())
        existing = buckets.get(key)
        if existing is None:
            buckets[key] = DiffFinding(
                lens=f.lens,
                severity=f.severity,
                file=f.file,
                line=f.line,
                title=f.title,
                detail=f.detail,
                consensus_count=1,
            )
            continue
        existing.consensus_count += 1
        if severity_rank.get(f.severity, 0) > severity_rank.get(existing.severity, 0):
            existing.severity = f.severity
        if f.lens not in existing.lens:
            existing.lens = f"{existing.lens}+{f.lens}"
    return sorted(
        buckets.values(),
        key=lambda x: (-severity_rank.get(x.severity, 0), -x.consensus_count, x.file),
    )


# ---------------------------------------------------------------------------
# verifier_stage backend — cited-location grounding (ADR-042 grounding path)
# ---------------------------------------------------------------------------


def _strip_ab_prefix(path: str) -> str:
    """Drop a leading ``a/`` or ``b/`` git-diff path prefix."""

    if path.startswith(("a/", "b/")):
        return path[2:]
    return path


def _diff_new_line_ranges(diff: str) -> dict[str, set[int]]:
    """Map each file in ``diff`` → the set of NEW-side line numbers the diff
    touches (added + surrounding context lines).

    A finding's ``line`` refers to a line number in the post-change file, so
    the new-side numbering is what we validate against. Removed (``-``) lines
    advance only the old-side counter and are not added to the set.
    """

    ranges: dict[str, set[int]] = {}
    current: str | None = None
    new_lineno = 0
    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            path = _strip_ab_prefix(raw[4:].strip())
            current = None if path in ("", "/dev/null") else path
            continue
        if raw.startswith("--- "):
            continue
        hunk = _HUNK_RE.match(raw)
        if hunk:
            new_lineno = int(hunk.group(1))
            continue
        if current is None:
            continue
        if raw.startswith("+"):
            ranges.setdefault(current, set()).add(new_lineno)
            new_lineno += 1
        elif raw.startswith("-"):
            # old-side only — does not advance the new-side counter
            continue
        elif raw.startswith("\\"):
            # "\ No newline at end of file" — not a content line
            continue
        else:
            # context line (leading space, or a bare line inside a hunk)
            ranges.setdefault(current, set()).add(new_lineno)
            new_lineno += 1
    return ranges


def _finding_location_grounded(finding: DiffFinding, ranges: dict[str, set[int]]) -> bool | None:
    """Is ``finding``'s cited location present in the diff?

    Returns ``None`` when the finding cites no location (empty ``file`` or
    ``line is None``) — there is nothing to verify. Otherwise returns whether
    the cited ``line`` falls in a changed region of the matching diff file
    (matched by exact path, path-suffix, or basename).
    """

    if not finding.file or finding.line is None:
        return None
    cited = _strip_ab_prefix(finding.file.strip())
    cited_base = cited.rsplit("/", 1)[-1]
    for diff_path, line_set in ranges.items():
        matches = (
            diff_path == cited
            or diff_path.endswith("/" + cited)
            or cited.endswith("/" + diff_path)
            or diff_path.rsplit("/", 1)[-1] == cited_base
        )
        if matches and finding.line in line_set:
            return True
    return False


def _location_verifier_backend(*, findings: list[DiffFinding], diff: str) -> VerifierBackend:
    """Backend for the ``verifier_stage``: confirm every located finding cites
    a line the reviewed ``diff`` actually changed.

    ``valid`` is True iff there is at least one located finding and none cites
    a location absent from the diff. A review whose findings cite no locations
    is ``valid=False`` (unverified — nothing to ground). Location-less findings
    (empty file / null line) are not fabrications; they simply don't count
    toward verification.
    """

    def backend(_claim: str, _context: str) -> Verdict:
        ranges = _diff_new_line_ranges(diff)
        ungrounded: list[str] = []
        n_located = 0
        for f in findings:
            grounded = _finding_location_grounded(f, ranges)
            if grounded is None:
                continue
            n_located += 1
            if not grounded:
                ungrounded.append(f"{f.file}:{f.line} ({f.title[:40]})")
        if ungrounded:
            return Verdict(
                valid=False,
                reason="findings cite locations absent from the diff: "
                + "; ".join(ungrounded[:10]),
            )
        if n_located == 0:
            return Verdict(
                valid=False,
                reason="no finding cites a verifiable diff location; review is unverified",
            )
        return Verdict(
            valid=True,
            reason=f"all {n_located} located finding(s) cite real diff lines",
        )

    return backend


def review_diff(
    *,
    diff: str,
    model: str = "qwen3-4b-ft-toolcall-q4-latest",
    lens_models: dict[str, str] | None = None,
    max_turns: int = 2,
    timeout: int = 90,
    litellm_key: str | None = None,
) -> DiffReview:
    """Review a git diff under three independent lenses; merge findings.

    ``lens_models`` may override the per-lens model id. The natural
    cloud-mixed wiring is::

        review_diff(
            diff=...,
            lens_models={"security": "glm-5.1-cloud"},
            model="qwen3-4b-ft-toolcall-q4-latest",
        )

    Per-lens spend gating applies via ADR-026; a tier-1 lens fires the
    spend cap check independently of the other lenses.
    """
    settings = get_settings()
    key = litellm_key or settings.litellm_key
    lens_models = lens_models or {}

    # Compose-time gate (ADR-014 §5): fail fast unless a verifier_stage runs
    # after this REQUIRED body.
    assert_verifier_wired(body_name="diff_reviewer", stages=_PIPELINE_STAGES)

    all_findings: list[DiffFinding] = []
    lens_counts: dict[str, int] = {}
    parse_failures: list[str] = []
    telemetry = ToolTelemetry()

    user_msg = f"Diff to review:\n```diff\n{diff}\n```\n\nReturn the JSON findings object."
    tools = _review_tools()

    for lens, system in _LENS_SYSTEMS.items():
        lens_model = lens_models.get(lens, model)
        res = run_agent(
            settings=settings,
            litellm_key=key,
            model=lens_model,
            system=system,
            user=user_msg,
            tools=tools,
            actor=f"diff_reviewer_{lens}",
            max_turns=max_turns,
            max_tool_calls=max_turns,
            timeout=timeout,
        )
        _record_tool_calls(telemetry, lens, res.tool_results)
        raw = _final_assistant(res)
        findings, parse_ok = _parse_findings(raw, lens)
        if not parse_ok:
            parse_failures.append(lens)
        for finding in findings:
            finding.severity = gate_severity(
                finding.file,
                cast(Severity, finding.severity),
            )
        all_findings.extend(findings)
        lens_counts[lens] = len(findings)

    merged = _merge_findings(all_findings)
    counts = {"high": 0, "medium": 0, "low": 0}
    for f in merged:
        counts[f.severity] = counts.get(f.severity, 0) + 1

    # verifier_stage (ADR-042): flag each finding whose cited location the diff
    # does not touch, and roll the fabricated-location check into a Verdict.
    ranges = _diff_new_line_ranges(diff)
    for f in merged:
        grounded = _finding_location_grounded(f, ranges)
        f.location_grounded = True if grounded is None else grounded
    verdict = verify_emission(
        backend=_location_verifier_backend(findings=merged, diff=diff),
        claim=f"{len(merged)} finding(s)",
        context=diff,
    )
    return DiffReview(
        findings=merged,
        n_high=counts["high"],
        n_medium=counts["medium"],
        n_low=counts["low"],
        lens_results=lens_counts,
        lens_parse_failures=parse_failures,
        verifier_verdict=verdict,
        tool_telemetry=telemetry,
    )


__all__ = ["DiffFinding", "DiffReview", "ToolTelemetry", "review_diff"]
