"""Fresh-eval bridge — certify a Bundle by running a REAL BFCL eval of its model.

This is the PROPER :class:`~lab.heddle.bundle.certify.SuiteRunner` the scrape runner's
docstring promised (``certify.py`` §"The PROPER runner (follow-on)…"): instead of scraping
pre-existing verified scoreboard rows for the base model — which the scrape path refuses to
do because it would blend configs of one base model (TS-10) — this runner runs a FRESH BFCL
eval of the Bundle's exact model and produces a run with a KNOWN ``config_hash`` that binds
the evidence to the thing being certified.

Where the capability number comes from
--------------------------------------
The scoreboard's capability axis (``entry.capability["bfcl-v3-ast"]``, tier-1 floor 0.75) is
the **AST-match pass-rate** the sweep runner computes per cell in
``lab.sweep.runner.bfcl_cell._execute_bfcl_cell`` and persists to ``eval_results``. That cell
does exactly three things per task: build the messages, issue ONE tool-calling LiteLLM
request, and grade the tool-calls off-band with :func:`lab.eval.external.bfcl.grade_bfcl_response`
(the vendored BFCL AST checker). :func:`compute_bfcl_pass_rate` below replicates precisely
that per-cell path — same request shape, same grader — over a handful of tasks and one seed,
WITHOUT the sweep/ExpRun/container/DB-persistence machinery. That is the lightest way to get a
real ``bfcl-v3-ast`` number for a cloud model (Part A option (a)): no GPU, no sweep dispatch,
no Postgres writes.

Honest trust ceiling (ADR-008)
------------------------------
A fresh, non-pre-registered, CLOUD run caps at ``validity_passed`` — the run was measured
and its config is known, but it did NOT go through pre-registration (ADR-004 N>=8 seeds +
pass^k), the ADR-042 promotion battery, or a signed human authorization. So this runner
ALWAYS reports ``run_trust="validity_passed"`` and ``battery_verdict="inconclusive"`` (no
promotion battery was run). Those two facts make :func:`run_report_card`'s ``verified``
promotion attempt refuse PURELY (``refusal_reasons`` rejects a non-``holds`` verdict before
any DB write) — the machinery correctly gating a real-but-unverified agent, surfaced in the
certificate's ``axis_detail`` rather than raised. The resulting certificate is ``valid``
trust → ``capable-but-not-deployable`` (tier may pass; deploy stays refused).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass

import httpx
from lab.heddle.bundle.certify import SuiteRunReport
from lab.heddle.bundle.manifest import AgentSystemBundle
from lab.heddle.bundle.report_card import RunTrustRung, TierStatus

from lab.analyze import scoreboard
from lab.core.llm import call_litellm_chat
from lab.core.settings import get_settings

# lab.eval is BELOW lab.heddle in the ADR-017 layer DAG (.importlinter: lab.heddle …
# lab.sweep … lab.eval), so importing the vendored BFCL grader + task loader DIRECTLY is a
# legal DOWNWARD edge — the same posture certify.py takes importing lab.analyze.scoreboard.
from lab.eval.external.bfcl import (
    DEFAULT_CATEGORIES,
    SUITE_NAME,
    grade_bfcl_response,
    load_bfcl_tasks,
)
from lab.platform.litellm_client import call_via_harness
from lab.platform.model_harness import ToolCall, get_harness, list_harnesses

#: A fresh, non-pre-registered, cloud run's honest run-trust rung (see module docstring).
FRESH_RUN_TRUST: RunTrustRung = "validity_passed"

#: No ADR-042 promotion battery is run here, so the battery verdict is honestly inconclusive.
#: This is load-bearing: it makes the verified-promotion attempt refuse purely (no DB).
FRESH_BATTERY_VERDICT = "inconclusive"

DEFAULT_TASKS = 8
DEFAULT_SEEDS = 1

#: Transport / decode faults that are lab-INFRA errors, not the model getting it wrong —
#: excluded from the pass-rate denominator (mirrors bfcl_battery._CALL_ERRORS EXACTLY).
#: ``httpx.HTTPError`` is FIRST and load-bearing: httpx.HTTPStatusError / TimeoutException /
#: ConnectError / ReadTimeout are its subclasses but are NOT OSError, so a proxy 429/500/407
#: or a mid-eval timeout would otherwise propagate out of compute_bfcl_pass_rate →
#: FreshEvalSuiteRunner.run → run_report_card (unguarded) and crash the whole certification
#: instead of being counted as an infra error and excluded from the denominator.
_CALL_ERRORS = (httpx.HTTPError, OSError, KeyError, ValueError, TypeError, RuntimeError)


@dataclass(frozen=True)
class _Task:
    """The minimal per-task fields the cell scorer needs (mirrors bfcl_battery._Task)."""

    input: str
    system: str
    tools: list[dict[str, object]]
    raw_functions: list[dict[str, object]]
    ground_truth: list[dict[str, object]]
    category: str


@dataclass(frozen=True)
class BfclPassRate:
    """Result of a fresh BFCL run: the real AST-match pass-rate + its denominators.

    ``pass_rate`` is ``n_passed / n_graded`` (infra-errored calls excluded), or ``None`` when
    nothing could be graded (every call infra-errored, or no tasks loaded) — the ``None`` case
    is what maps to an ``incomplete`` tier status.
    """

    pass_rate: float | None
    n_passed: int
    n_graded: int
    n_infra_errors: int
    n_tasks: int
    seeds: int


def _load_round_robin(n_tasks: int, categories: tuple[str, ...]) -> list[_Task]:
    """Load exactly ``n_tasks`` BFCL AST tasks, balanced round-robin across ``categories``.

    Mirrors ``bfcl_battery._load``: ceil per category then round-robin down to exactly
    ``n_tasks`` so the categories stay balanced and we never silently under-deliver.
    """
    cats = list(categories)
    per = max(1, -(-n_tasks // len(cats)))
    by_cat: dict[str, list[_Task]] = {c: [] for c in cats}
    for t in load_bfcl_tasks(cats, limit_per_category=per):
        r = t.rubric
        task = _Task(
            input=t.input,
            system=t.system or "",
            tools=list(t.tools or []),
            raw_functions=list(getattr(r, "raw_functions", []) or []),
            ground_truth=list(getattr(r, "ground_truth", []) or []),
            category=str(getattr(r, "bfcl_category", "simple")),
        )
        by_cat.setdefault(task.category, []).append(task)
    out: list[_Task] = []
    while len(out) < n_tasks:
        progressed = False
        for c in cats:
            bucket = by_cat.get(c)
            if bucket:
                out.append(bucket.pop(0))
                progressed = True
                if len(out) >= n_tasks:
                    break
        if not progressed:
            break
    return out


def _extract_tool_calls(resp: dict[str, object]) -> list[dict[str, object]]:
    """Pull ``choices[0].message.tool_calls`` out of a LiteLLM response (mirrors the cell)."""
    choices = resp.get("choices") or [{}]
    first = choices[0] if isinstance(choices, list) and choices else {}
    message = first.get("message") if isinstance(first, dict) else None
    calls = message.get("tool_calls") if isinstance(message, dict) else None
    return calls if isinstance(calls, list) else []


def _harness_calls_to_openai_shape(tool_calls: tuple[ToolCall, ...]) -> list[dict[str, object]]:
    """Convert a harness ``ParsedResponse.tool_calls`` back to the raw OpenAI dict shape that
    :func:`grade_bfcl_response` expects (mirrors ``bfcl_battery._harness_calls_to_openai_shape``)."""
    return [
        {
            "id": tc.id,
            "type": "function",
            "function": {"name": tc.name, "arguments": tc.arguments},
        }
        for tc in tool_calls
    ]


def compute_bfcl_pass_rate(
    *,
    model: str,
    n_tasks: int,
    seeds: int,
    tool_choice: str,
    categories: tuple[str, ...] = DEFAULT_CATEGORIES,
    max_tokens: int = 2048,
    timeout: int = 120,
) -> BfclPassRate:
    """Run ``n_tasks`` BFCL AST cells x ``seeds`` seeds vs ``model`` and return the pass-rate.

    This is the exact per-cell path of
    :func:`lab.sweep.runner.bfcl_cell._execute_bfcl_cell` minus the sweep/DB machinery: one
    tool-calling request per (task, seed), graded off-band with the vendored BFCL AST checker.
    The score is the fraction of graded cells the AST checker marks ``valid``. Infra-errored
    calls (transport/decode faults) are EXCLUDED from the denominator.

    Models with a registered ``lab.platform.model_harness`` entry (devstral-24b-local,
    glm-5.2-cloud, gpt-oss-120b-cloud, …) are routed through :func:`call_via_harness` so their
    native decoding-surface knobs are applied — without it a harnessed reasoning model answers
    in prose under ``auto`` and scores 0 for a decode artefact (the F-037 confound), diverging
    from the real battery / scoreboard. Unharnessed models (e.g. kimi-k2.6-cloud) take the
    plain :func:`call_litellm_chat` path unchanged. Mirrors ``bfcl_battery._call``.
    """
    settings = get_settings()
    key = settings.litellm_key
    harnessed = set(list_harnesses())
    tasks = _load_round_robin(n_tasks, tuple(categories))

    n_passed = 0
    n_graded = 0
    n_infra = 0
    for seed in range(1, seeds + 1):
        for t in tasks:
            messages = [
                {"role": "system", "content": t.system},
                {"role": "user", "content": t.input},
            ]
            try:
                if model in harnessed:
                    parsed, _ = call_via_harness(
                        harness=get_harness(model),
                        actor="fresh_eval",
                        purpose="ASB certify (fresh BFCL)",
                        messages=messages,
                        tools=t.tools or None,
                        tool_choice=tool_choice,
                        max_tokens=max_tokens,
                        temperature=0.0,
                        seed=seed,
                        timeout_sec=timeout,
                        api_key=key,
                        url=settings.litellm_url,
                    )
                    calls = _harness_calls_to_openai_shape(parsed.tool_calls)
                else:
                    resp, _ = call_litellm_chat(
                        settings=settings,
                        litellm_key=key,
                        model=model,
                        messages=messages,
                        temperature=0.0,
                        top_p=1.0,
                        max_tokens=max_tokens,
                        tools=t.tools or None,
                        tool_choice=tool_choice,
                        extra={"seed": seed},
                        timeout=timeout,
                        actor="fresh_eval",
                        purpose="ASB certify (fresh BFCL)",
                    )
                    calls = _extract_tool_calls(resp)
            except _CALL_ERRORS:
                n_infra += 1
                continue
            grade = grade_bfcl_response(
                raw_functions=t.raw_functions,
                ground_truth=t.ground_truth,
                tool_calls=calls,
                category=t.category,
            )
            n_graded += 1
            if grade.get("valid"):
                n_passed += 1

    pass_rate = (n_passed / n_graded) if n_graded else None
    return BfclPassRate(
        pass_rate=pass_rate,
        n_passed=n_passed,
        n_graded=n_graded,
        n_infra_errors=n_infra,
        n_tasks=len(tasks),
        seeds=seeds,
    )


def _resolve_tool_choice(model: str) -> str:
    """Per-model ``tool_choice`` from the model's backend (the F-017 fix, as in the battery).

    ``'required'`` wherever the backend supports it; ``'auto'`` only for Ollama-served models
    (including ``ollama-cloud``) which reject ``'required'``. Reads the ``models`` table.
    """
    import psycopg

    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute("SELECT backend FROM models WHERE litellm_id = %s LIMIT 1", (model,))
        row = cur.fetchone()
    backend = (row[0] if row else "") or ""
    return "auto" if "ollama" in backend.lower() else "required"


def _run_config_hash(
    *,
    model: str,
    suite: str,
    tier: str,
    n_tasks: int,
    seeds: int,
    tool_choice: str,
    categories: tuple[str, ...],
) -> str:
    """A deterministic config hash over the eval's identity (model + suite + params).

    This is the run's OWN config identity — the key ``run_report_card`` mints the scoreboard
    row from (``mint_row_id(model, config_hash, tier)``) — so the certificate resolves back to
    the exact cell that produced the verdict, not the base model.
    """
    payload = {
        "model": model,
        "suite": suite,
        "tier": tier,
        "n_tasks": n_tasks,
        "seeds": seeds,
        "tool_choice": tool_choice,
        "categories": list(categories),
        "grader": SUITE_NAME,
    }
    canon = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return "cfg:" + hashlib.sha256(canon.encode("utf-8")).hexdigest()[:32]


class FreshEvalSuiteRunner:
    """A :class:`~lab.heddle.bundle.certify.SuiteRunner` that runs a REAL BFCL eval.

    Constructed with the target tier (whose ``capability_floor`` gates pass/fail) plus the
    eval knobs (``n_tasks`` / ``seeds`` / optional ``tool_choice`` override). ``run`` pulls the
    Bundle's model from ``bundle.model.default`` (the thing being certified), runs
    :func:`compute_bfcl_pass_rate` against it, derives the tier status from the observed
    pass-rate, and returns a :class:`SuiteRunReport` at the honest ``validity_passed`` ceiling.

    Signature note: the ``certify.SuiteRunner`` Protocol is ``run(bundle, *, suite)``, so the
    body/model/config the task description references are taken from the Bundle + the
    constructor (not as separate ``run`` kwargs) — that keeps this a drop-in for
    :func:`run_report_card`.
    """

    def __init__(
        self,
        tier: str,
        *,
        n_tasks: int = DEFAULT_TASKS,
        seeds: int = DEFAULT_SEEDS,
        tool_choice: str | None = None,
        categories: tuple[str, ...] = DEFAULT_CATEGORIES,
    ) -> None:
        self._tier = tier
        self._n_tasks = n_tasks
        self._seeds = seeds
        self._tool_choice = tool_choice
        self._categories = tuple(categories)

    def run(self, bundle: AgentSystemBundle, *, suite: str) -> SuiteRunReport:
        model = bundle.model.default
        tier_cfg = next((t for t in scoreboard.TIERS if t.name == self._tier), None)
        if tier_cfg is None:
            raise ValueError(
                f"unknown tier {self._tier!r}; known: {[t.name for t in scoreboard.TIERS]}"
            )

        tool_choice = self._tool_choice or _resolve_tool_choice(model)
        result = compute_bfcl_pass_rate(
            model=model,
            n_tasks=self._n_tasks,
            seeds=self._seeds,
            tool_choice=tool_choice,
            categories=self._categories,
        )

        floor = tier_cfg.capability_floor
        tier_status: TierStatus
        if result.pass_rate is None:
            tier_status = "incomplete"
        elif result.pass_rate >= floor:
            tier_status = "pass"
        else:
            tier_status = "fail"

        config_hash = _run_config_hash(
            model=model,
            suite=suite,
            tier=tier_cfg.name,
            n_tasks=self._n_tasks,
            seeds=self._seeds,
            tool_choice=tool_choice,
            categories=self._categories,
        )
        run_id = f"fresh-{uuid.uuid4().hex[:16]}"

        rate_str = "n/a" if result.pass_rate is None else f"{result.pass_rate:.3f}"
        axis_detail: list[str] = [
            f"{SUITE_NAME} pass-rate {rate_str} "
            f"({result.n_passed}/{result.n_graded} graded, {self._seeds} seed(s), "
            f"tool_choice={tool_choice!r}) vs {tier_cfg.name} floor {floor} → {tier_status}",
            "run_trust ceiling validity_passed: fresh, non-pre-registered, cloud run "
            "(no ADR-004 pre-registration / ADR-042 promotion battery / signed authorization)",
            f"battery {FRESH_BATTERY_VERDICT}: no ADR-042 promotion battery run",
        ]
        if result.n_infra_errors:
            axis_detail.append(
                f"excluded {result.n_infra_errors} infra-errored call(s) from the pass-rate"
            )

        return SuiteRunReport(
            model=model,
            tier=tier_cfg.name,
            tier_status=tier_status,
            run_trust=FRESH_RUN_TRUST,
            run_id=run_id,
            run_config_hash=config_hash,
            battery_verdict=FRESH_BATTERY_VERDICT,
            axis_detail=tuple(axis_detail),
        )


__all__ = [
    "DEFAULT_SEEDS",
    "DEFAULT_TASKS",
    "FRESH_BATTERY_VERDICT",
    "FRESH_RUN_TRUST",
    "BfclPassRate",
    "FreshEvalSuiteRunner",
    "compute_bfcl_pass_rate",
]
