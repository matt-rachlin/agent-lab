"""Agent-debugger body — classify + propose-fix.

Given a `run_id` (or a synthetic error string for testing), pulls the
experiment_runs row, classifies the failure mode against a library of
known signatures, and emits a Diagnosis with a runbook-style proposed
fix.

The classifier is pure regex against the row's ``error`` column +
``status``. No LLM. This makes it cheap to run on every failure (e.g.
in a steward follow-up that lists "what broke last night and the
proposed fixes") and the verdict is identical run-to-run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from lab.bodies._verifier_wiring import VERIFIER_STAGE, assert_verifier_wired, verify_emission
from lab.platform.composition import Verdict, VerifierBackend

_PIPELINE_STAGES = ["debugger", VERIFIER_STAGE]
#: (failure_class, regex_pattern). Order matters: the first match wins,
#: so put the most specific signatures FIRST.
_SIGNATURES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "preflight_overlap",
        re.compile(r"Dataset-overlap gate failed", re.IGNORECASE),
    ),
    (
        "preflight_tier_authority",
        re.compile(r"tier-authority:.*forbidden|tier-\d+ cap already exhausted", re.IGNORECASE),
    ),
    (
        "tasks_not_found_suite",
        re.compile(r"no tasks found in suite=", re.IGNORECASE),
    ),
    (
        "stage_resolution_unknown_stage",
        re.compile(r"unknown stage\b", re.IGNORECASE),
    ),
    (
        "stage_error_researcher",
        re.compile(r"composition_pipeline stage\[\d+\]='researcher'", re.IGNORECASE),
    ),
    (
        "stage_error_verifier",
        re.compile(r"composition_pipeline stage\[\d+\]='verifier'", re.IGNORECASE),
    ),
    (
        "litellm_400",
        re.compile(
            r"Client error '400 Bad Request' for url 'http://localhost:4000/v1/chat",
            re.IGNORECASE,
        ),
    ),
    (
        "litellm_auth_error",
        re.compile(r"Authentication Error", re.IGNORECASE),
    ),
    (
        "litellm_timeout",
        re.compile(r"\b(ReadTimeout|connection.*timed? out)\b", re.IGNORECASE),
    ),
)


_PROPOSED_FIX: dict[str, list[str]] = {
    "preflight_overlap": [
        "Decide intent: is this contamination disclosed (memorization-ceiling) or a bug?",
        "If memorization-ceiling: add to the sweep YAML `contamination_disclosed: true` "
        "and `tier: informational_memorization` per the ADR-009 amendment.",
        "If bug: pick a held-out task suite that does NOT overlap the FT training mix.",
        "Re-dispatch the sweep; preflight will accept the disclosed run.",
    ],
    "preflight_tier_authority": [
        "Read the error: is the actor private (in PRIVATE_ACTORS)? Or is the cap exhausted?",
        "If private: the actor's work cannot route cloud. Either change the actor name to one "
        "OUTSIDE PRIVATE_ACTORS (e.g. drop the `personal-` / `finance-` / `private-` prefix), "
        "or pick a tier-0 model.",
        "If cap exhausted: wait for tomorrow's reset OR raise the per-actor cap via "
        "`INSERT INTO actor_spend_caps (actor, tier, cap_micros_per_day) VALUES (...)` "
        "and re-dispatch.",
    ],
    "tasks_not_found_suite": [
        "Suite isn't registered in Postgres `lab.tasks`. Run "
        "`uv run lab tasks load docs/exp/_data/<suite>.yaml` from the lab code dir.",
        "Confirm with `uv run lab tasks list | grep <suite>` before re-dispatching.",
    ],
    "stage_resolution_unknown_stage": [
        "Check `conf/sweep/<sweep>.yaml` `configs[].extra.stages` for a typo.",
        "Compare against the STAGE_REGISTRY keys in "
        "`packages/lab-sweep/src/lab/sweep/runner/composition_cell.py`.",
        "If the body genuinely doesn't exist, build it first OR pick an existing stage name.",
    ],
    "stage_error_researcher": [
        "Pull the cell's `raw_response.pipeline.stage_outputs[0]` to see the researcher dict "
        "(answer, citations, tool_results).",
        "If researcher's `citations` is empty: the model fetched no usable sources. Likely a "
        "search-quality issue; consider switching researcher_model to a stronger tier.",
        "If researcher's tool_results contains 4xx/5xx fetches: the SSRF guard / network may "
        "be blocking. Check `lab.bodies.scout.tools._is_public_host`.",
        "If the runner itself crashed: check synthesizer's litellm_key wiring — sweep contexts "
        "must pass it explicitly (gotcha from EXP-018 dispatch).",
    ],
    "stage_error_verifier": [
        "The verifier raised. Pull `raw_response.pipeline.stage_outputs[1]` if any was written.",
        "Common cause: researcher returned a non-dict; check the verifier's TypeError guard.",
        "Common cause: verifier's `quote` closure couldn't find researcher's tool_results (the "
        "synthesizer.tool_results field is required since 2026-06-16).",
    ],
    "litellm_400": [
        "Replay the exact request via curl to confirm whether it's the model or the runner.",
        "Common cause: `extra.tools` in the sweep YAML lists tool NAMES (strings); LiteLLM "
        "wants tool OBJECTS with type/function/parameters. Either drop tools (single-turn "
        "scaffold) or build the agent-tool wiring.",
        'Common cause: model not registered in lab.models — run `psql -d lab -c "SELECT * FROM '
        "models WHERE litellm_id='<id>'\"`; insert if missing.",
        "Confirm fix: re-run the sweep with --dry-run; preflight should accept the spec.",
    ],
    "litellm_auth_error": [
        "Check the LiteLLM master key: `cat /data/lab/services/litellm-master-key`.",
        "The sweep runner reads this with `--key-file`. Confirm the file is non-empty + "
        "the litellm container is running.",
        "If the container restarted, the master key persists but in-flight clients may "
        "need to refresh. Restart the runner.",
    ],
    "litellm_timeout": [
        "The model's `timeout:` in litellm-config may be too small for the request. Bump "
        "the per-model timeout and force-recreate the container.",
        "For local backends, check ollama / llama-swap status; a model swap mid-flight can "
        "cause this.",
        "For cloud backends, transient — retry once before iterating on the timeout.",
    ],
    "unknown": [
        "No signature matched. Read the full trace at `experiment_runs.trace_path` if set.",
        "Compare against recent commits touching the file path in the stack trace (`git log`).",
        "If the cell ran but produced an empty response_text, check the model_pool / serving "
        "lane separately.",
    ],
}


@dataclass
class Diagnosis:
    """Output of `debugger.diagnose_run`."""

    run_id: str | None
    failure_class: str
    matched_signature: str | None
    error_excerpt: str
    proposed_fix: list[str] = field(default_factory=list)
    related_paths: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    verifier_verdict: Verdict | None = None


_RELATED_PATHS: dict[str, list[str]] = {
    "preflight_overlap": [
        "packages/lab-sweep/src/lab/sweep/preflight.py",
        "docs/adr/ADR-009-scoreboard-objective.md",
    ],
    "preflight_tier_authority": [
        "packages/lab-platform/src/lab/platform/spend.py",
        "docs/adr/ADR-026-cost-gated-tier-authority-for-cloud-actors.md",
        "packages/lab-core/src/lab/migrations/010_actor_spend.sql",
    ],
    "tasks_not_found_suite": [
        "packages/lab-eval/src/lab/tasks/registry.py",
        "packages/lab-cli/src/lab/cli.py",
    ],
    "stage_resolution_unknown_stage": [
        "packages/lab-sweep/src/lab/sweep/runner/composition_cell.py",
        "conf/sweep/",
    ],
    "stage_error_researcher": [
        "packages/lab-bodies/src/lab/bodies/synthesizer/synthesizer.py",
        "packages/lab-sweep/src/lab/sweep/runner/composition_cell.py",
    ],
    "stage_error_verifier": [
        "packages/lab-bodies/src/lab/bodies/verifier/verifier.py",
        "packages/lab-bodies/src/lab/bodies/verifier/tools.py",
    ],
    "litellm_400": [
        "conf/serving/litellm-config.yaml",
        "/data/lab/services/compose.yml",
    ],
    "litellm_auth_error": ["/data/lab/services/litellm-master-key"],
    "litellm_timeout": [
        "conf/serving/litellm-config.yaml",
    ],
    "unknown": [],
}


def _classify_error(error: str) -> tuple[str, str | None]:
    """Classify `error` against `_SIGNATURES`. Returns (class, signature)."""
    if not error:
        return "unknown", None
    for cls, pat in _SIGNATURES:
        m = pat.search(error)
        if m:
            return cls, m.group(0)
    return "unknown", None


def _diagnose_from_error(
    *,
    run_id: str | None,
    error: str,
    status: str | None = None,
) -> Diagnosis:
    """Pure-logic diagnosis path: caller hands us the error string."""
    excerpt = (error or "")[:400]
    cls, sig = _classify_error(error)
    notes: list[str] = []
    if status and status != "error":
        notes.append(f"row status={status!r}; classifier is best-effort on non-error rows")
    return Diagnosis(
        run_id=run_id,
        failure_class=cls,
        matched_signature=sig,
        error_excerpt=excerpt,
        proposed_fix=list(_PROPOSED_FIX.get(cls, _PROPOSED_FIX["unknown"])),
        related_paths=list(_RELATED_PATHS.get(cls, [])),
        notes=notes,
    )


def _debugger_verifier_backend() -> VerifierBackend:
    """Independently re-run the deterministic signature classifier."""

    def backend(claim: str, context: str) -> Verdict:
        failure_class, _ = _classify_error(context)
        valid = failure_class != "unknown" and failure_class == claim
        return Verdict(valid=valid, reason=f"reclassified error as {failure_class}")

    return backend


def _emit_verified(diagnosis: Diagnosis) -> Diagnosis:
    diagnosis.verifier_verdict = verify_emission(
        backend=_debugger_verifier_backend(),
        claim=diagnosis.failure_class,
        context=diagnosis.error_excerpt,
    )
    return diagnosis


def diagnose_run(
    *,
    run_id: str | None = None,
    error: str | None = None,
    status: str | None = None,
    fetch_row: Any = None,
) -> Diagnosis:
    """Diagnose a failing run.

    Two modes:

    - **Synthetic** (test / inline): pass `error=` directly; no DB hit.
    - **Live**: pass `run_id=` and the body queries the `experiment_runs`
      table via psycopg. Pass `fetch_row=` (a callable returning
      ``{error, status}``) to inject a custom fetcher (tests).

    If both are passed, the synthetic `error` wins.
    """
    assert_verifier_wired(body_name="debugger", stages=_PIPELINE_STAGES)
    if error is not None:
        return _emit_verified(_diagnose_from_error(run_id=run_id, error=error, status=status))
    if run_id is None:
        return _emit_verified(
            Diagnosis(
                run_id=None,
                failure_class="unknown",
                matched_signature=None,
                error_excerpt="(no run_id or error provided)",
                proposed_fix=list(_PROPOSED_FIX["unknown"]),
            )
        )
    if fetch_row is None:
        fetch_row = _default_fetch_row
    row = fetch_row(run_id)
    if row is None:
        return _emit_verified(
            Diagnosis(
                run_id=run_id,
                failure_class="unknown",
                matched_signature=None,
                error_excerpt=f"(no experiment_runs row for run_id={run_id!r})",
                proposed_fix=[
                    'Confirm the run_id is correct. Check `psql -d lab -c "SELECT run_id, status, '
                    "error FROM experiment_runs WHERE run_id = '<id>'\"`.",
                ],
            )
        )
    return _emit_verified(
        _diagnose_from_error(run_id=run_id, error=row.get("error") or "", status=row.get("status"))
    )


# ---------------------------------------------------------------------------
# Agentless-style three-phase wrap (2026-06-17 — B14 from the survey)
# ---------------------------------------------------------------------------
#
# Xia et al. arXiv:2407.01489 FSE 2025 ("Agentless") reset the SWE-Bench
# baseline by SHEDDING the autonomous tool-call loop in favor of three
# explicit phases: localize → repair → validate. >50% on SWE-Bench
# Verified at $0.70/instance; mini-SWE-agent (~100 LOC) hits 65%.
#
# The lab's debugger is already pure-logic (no loop) — adding a named
# three-phase API makes the Agentless discipline legible. The existing
# `diagnose_run` keeps its API; `agentless_diagnose` is a thin
# rearrangement returning the three phases as separate fields plus
# validation status.


@dataclass
class AgentlessDiagnosis:
    """Three-phase output mirroring Xia et al. arXiv:2407.01489.

    Each phase is named so the caller can inspect what happened at
    each stage independently. ``validated`` is True iff the repair
    proposal has at least one concrete action (i.e. is not the
    ``unknown`` fallback) — a minimal validation gate. Stricter
    validators (e.g. "verify the fix matches the related_paths") can
    consume `localize_class` + `proposed_fix` and run an external
    check.
    """

    # Phase 1 — localize: which failure class does the trace point to?
    localize_class: str
    localize_signature: str | None
    localize_excerpt: str
    # Phase 2 — repair: per-class fix steps + the files they touch.
    proposed_fix: list[str] = field(default_factory=list)
    related_paths: list[str] = field(default_factory=list)
    # Phase 3 — validate: did localize + repair produce an actionable
    # diagnosis? An empty proposed_fix or "unknown" class is the
    # canonical "couldn't validate" outcome.
    validated: bool = False
    validation_reason: str = ""
    # Plus the original run identity + notes for audit.
    run_id: str | None = None
    notes: list[str] = field(default_factory=list)
    verifier_verdict: Verdict | None = None


def agentless_diagnose(
    *,
    run_id: str | None = None,
    error: str | None = None,
    status: str | None = None,
    fetch_row: Any = None,
) -> AgentlessDiagnosis:
    """Three-phase wrap around ``diagnose_run``.

    Localize: classify the error against the lab's failure-signature
    table.  Repair: look up the per-class fix steps + related paths.
    Validate: confirm the diagnosis is actionable (non-unknown class
    with a non-empty proposed_fix).

    Returns :class:`AgentlessDiagnosis`. The validation_reason field
    explains WHY the diagnosis is or isn't actionable — useful when
    chaining with health_monitor or surfacing in `lab debugger`.
    """
    d = diagnose_run(run_id=run_id, error=error, status=status, fetch_row=fetch_row)
    proposed = list(d.proposed_fix)
    is_unknown = d.failure_class == "unknown"
    actionable = bool(proposed) and not is_unknown
    if actionable:
        reason = (
            f"localize:{d.failure_class} produced "
            f"{len(proposed)} fix step(s); related_paths={len(d.related_paths)}"
        )
    elif is_unknown:
        reason = (
            "localize returned 'unknown' — no signature matched. Add a "
            "signature to debugger_body.py or escalate to manual triage."
        )
    else:
        reason = "no fix steps registered for this class — update _PROPOSED_FIX."
    return AgentlessDiagnosis(
        localize_class=d.failure_class,
        localize_signature=d.matched_signature,
        localize_excerpt=d.error_excerpt,
        proposed_fix=proposed,
        related_paths=list(d.related_paths),
        validated=actionable,
        validation_reason=reason,
        run_id=d.run_id,
        notes=list(d.notes),
        verifier_verdict=d.verifier_verdict,
    )


def _default_fetch_row(run_id: str) -> dict[str, Any] | None:
    """Default DB fetcher. Imported lazily so test paths don't need psycopg."""
    import psycopg

    from lab.core.settings import get_settings

    try:
        with (
            psycopg.connect(get_settings().pg_dsn) as conn,
            conn.cursor() as cur,
        ):
            cur.execute(
                "SELECT status, error FROM experiment_runs WHERE run_id = %s",
                (run_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            return {"status": row[0], "error": row[1]}
    except Exception:
        return None


__all__ = [
    "AgentlessDiagnosis",
    "Diagnosis",
    "_classify_error",
    "agentless_diagnose",
    "diagnose_run",
]
