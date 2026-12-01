# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""EXP-072 driver — orchestrator vs single agent on tightly-coupled multi-file code.

Pre-reg: ``docs/exp/EXP-072-orchestrator-vs-single-agent-integration.md``.
Suite:   ``tasks/pbs-agent-integration-v0.1/`` (integration_pytest gate).

This is the **scaffolded GO/KILL pre-test** for the tiered-orchestration-harness
program. Two arms run the SAME suite under an EQUAL total token budget ``B``:

    single (null):  one ``run_agent`` instance makes the whole multi-file change
                    in a git-tracked scratch workspace (maintainer write-path).
    multi (treat):  a hand-scripted 2-tier scaffold — GLM-5.2 conductor decomposes,
                    fans out to worker ``agent_as_tool`` instances, integrates, and
                    a local worker is the SOLE committer (design D6). Total tokens
                    across all tiers == B.

The end-state gate for BOTH arms is the **agent-invisible** ``integration_pytest``
predicate (``lab.inspect_bridge.scorer._eval_integration_pytest``): a HIDDEN pytest
suite run OUTSIDE the agent's editable workspace. The producing agent never sees
or edits the scorer (METR anti-reward-hack control). Pass == all integration
tests green.

STATUS (2026-07-11): DRAFT SKELETON.
    * ``single`` arm: REAL — run_agent + scratch-git workspace + the real
      integration_pytest scorer. NOT executed end-to-end in this build (needs a
      live conductor model, e.g. GLM-5.2 cloud, + a container the driver is
      dispatched into so ADR-039's runtime check passes). Smoke it before use.
    * ``multi`` arm: STUB — raises NotImplementedError at build time. The
      decomposition / fan-out / sole-committer / compaction-shim logic (design
      D1-D6) is left for the calibration phase; the equal-budget accounting seam
      and the scoring path it will reuse are already wired.
    * The suite it runs is UNCALIBRATED (4 seed tasks, not 8-12). A single-arm
      smoke MUST confirm non-trivial headroom (0 < mean(pass) < 1) before this
      driver's numbers can gate the program decision (pre-reg kill criterion).

Mandatory invariants (the lab-dispatch wrapper REFUSES otherwise):
    * ADR-039: ``# CONTAINER_SPEC:`` header at line 1 + spec file exists.
    * ExpRun: wrap the cell loop, ``record_cell`` per cell.
    * labjobs: ``Job`` + ``bar.update`` inside the cell loop.
"""

from __future__ import annotations

import argparse
import logging
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from lab.bodies.router.contracts import RouterConfig

REPO_ROOT = Path(__file__).resolve().parent.parent
SUITE_DIR = REPO_ROOT / "tasks" / "pbs-agent-integration-v0.1"
OUT_DIR = REPO_ROOT / "analysis" / "exp-072"

ARM_SINGLE = "single"
ARM_MULTI = "multi"
# ARM_ROUTER (ADR-070 Seam B): the ROUTER decides single-vs-multi per task via
# `lab.bodies.router.route(strategy="orchestration")`, then runs the chosen arm's
# existing code path. The manual `single` / `multi` arms are the pre-registered
# EXP-072 behaviour and are UNCHANGED — `router` is additive.
ARM_ROUTER = "router"
ALL_ARMS: tuple[str, ...] = (ARM_SINGLE, ARM_MULTI, ARM_ROUTER)

# Router-arm defaults (ADR-070 EXP-079 e2e). The escalation evidence
# (`prior_pass_rate`) defaults to the measured EXP-072 single-arm baseline so the
# in-EXP escalating config has a concrete weak-baseline to route on; the deployed
# `default` config ignores it (escalation disabled → provably single).
DEFAULT_ROUTER_PRIOR_PASS_RATE = 0.417  # EXP-072 single-arm pass rate (paired run 1ce4091d28ad)
DEFAULT_ROUTER_ESCALATE_BELOW = 0.5
DEFAULT_ROUTER_ESCALATE_CATEGORY = "invariant"
DEFAULT_ROUTER_MIN_FILE_COUNT = 3
ROUTER_CONFIG_DEFAULT = "default"  # deployed DEFAULT-SINGLE (empty escalate set)
ROUTER_CONFIG_EXPERIMENT = "experiment"  # in-EXP escalating config (multi reachable)

# Pre-reg §Arms: GLM-5.2 conductor. The exact LiteLLM alias must be confirmed at
# calibration (proxy aliases carry a `-local` suffix only for local models —
# cloud aliases like this one do not; see the llama-swap-alias memory note).
DEFAULT_CONDUCTOR_MODEL = "glm-5.2-cloud"
DEFAULT_WORKER_LOCAL_MODEL = "qwen3-14b-q4"  # confirmed litellm proxy alias
DEFAULT_WORKER_CLOUD_MODEL = "deepseek-v4-pro-cloud"
DEFAULT_VERIFIER_MODEL = "kimi-k2.6-cloud"

# Equal-compute budget B (total output tokens across all tiers, per cell).
DEFAULT_TOKEN_BUDGET = 24_000
DEFAULT_SEEDS = (0, 1, 2, 3, 4, 5, 6, 7)  # N=8 per pre-reg §Statistics
DEFAULT_MAX_TOOL_CALLS = 24
DEFAULT_TIMEOUT_SEC = 300

logger = logging.getLogger("exp072")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


# --------------------------------------------------------------------------
# cell types
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class TaskSpec:
    """One suite task the driver runs, resolved from the registry YAML."""

    slug: str
    category: str | None
    difficulty: str | None
    input: str
    system: str | None
    workspace_files: dict[str, str]
    predicate: dict[str, Any]
    max_turns: int
    tool_budget: int


@dataclass
class CellResult:
    task_slug: str
    arm: str
    seed: int
    passed: bool
    status: str  # done | budget_breach | agent_error | not_implemented
    tokens_in: int = 0
    tokens_out: int = 0
    budget_breach: bool = False
    stop_reason: str | None = None
    tool_calls: int = 0
    elapsed_ms: int = 0
    error: str | None = None
    score_explanation: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------
# suite loading
# --------------------------------------------------------------------------


def load_suite(suite_dir: Path, only_slugs: set[str] | None = None) -> list[TaskSpec]:
    """Load the integration_pytest tasks from the suite YAMLs on disk.

    Only tasks whose ``success_predicate.type == integration_pytest`` are
    returned — the driver's scoring path is the hidden-pytest gate; a task still
    on the legacy token proxy is skipped with a warning (it must be converted
    before it can run here).
    """
    from lab.tasks.registry import load_tasks

    specs: list[TaskSpec] = []
    for yaml_path in sorted(suite_dir.glob("*.yaml")):
        for task in load_tasks(yaml_path):
            pred = task.success_predicate or {}
            if pred.get("type") != "integration_pytest":
                logger.warning(
                    "skip %s: predicate type %r is not integration_pytest",
                    task.slug,
                    pred.get("type"),
                )
                continue
            if only_slugs and task.slug not in only_slugs:
                continue
            sandbox = task.sandbox or {}
            specs.append(
                TaskSpec(
                    slug=task.slug,
                    category=task.category,
                    difficulty=task.difficulty,
                    input=task.input,
                    system=task.system,
                    workspace_files=dict(sandbox.get("workspace_files") or {}),
                    predicate=pred,
                    max_turns=task.max_turns,
                    tool_budget=task.tool_budget,
                )
            )
    return specs


# --------------------------------------------------------------------------
# scratch git workspace (ADR-013 write_local — reversible)
# --------------------------------------------------------------------------


def _materialise_workspace(spec: TaskSpec, root: Path) -> None:
    """Write the seed source files into a git-tracked scratch workspace.

    Only ``sandbox.workspace_files`` are written — the hidden ``scorer_files``
    from the predicate are DELIBERATELY absent, so the agent's editable
    workspace never contains the scorer.
    """
    for rel, content in spec.workspace_files.items():
        dest = root / rel.lstrip("/")
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = content if isinstance(content, str) else str(content)
        dest.write_text(data, encoding="utf-8")
    # git init so every mutation is a revertible write_local (ADR-013).
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(
        ["git", "-c", "user.email=exp072@lab", "-c", "user.name=exp072", "commit", "-qm", "seed"],
        cwd=root,
        check=True,
    )


def _snapshot_workspace(spec: TaskSpec, root: Path) -> dict[str, bytes]:
    """Read the agent-editable files back out of the workspace for scoring.

    Mirrors the harness's ``_snapshot_predicate_files``: only the paths the
    predicate declares in ``workspace_paths`` are captured.
    """
    snapshot: dict[str, bytes] = {}
    for rel in spec.predicate.get("workspace_paths") or []:
        if not isinstance(rel, str):
            continue
        f = root / rel.lstrip("/")
        snapshot[rel] = f.read_bytes() if f.exists() else b""  # absent -> pytest fails loudly
    return snapshot


# --------------------------------------------------------------------------
# ARM: single (REAL — one run_agent instance)
# --------------------------------------------------------------------------

_SINGLE_SYSTEM = """You are a senior engineer making ONE scoped, tightly-coupled
change across several files in a git-tracked scratch workspace. A change in one
file must be matched coherently in the others or the change is wrong.

Workflow:
1. Read the relevant files with mtn_read.
2. Edit source with mtn_write (write the WHOLE file each time; it overwrites).
3. You MAY sanity-check your own code with mtn_run("python -c ...") — but there
   is no test file in the workspace; correctness is judged externally.
4. When the change is coherent across every file, STOP with a one-line summary.

You may ONLY touch files inside the workspace; path escapes are rejected."""


# --- multi-arm tier prompts (design D1-D6) -------------------------------
_MULTI_CONDUCTOR_SYSTEM = """You are the CONDUCTOR of a 2-tier team making ONE
scoped, tightly-coupled change across several files in a git-tracked workspace.

You have NO ability to edit files yourself. You coordinate two workers:
  * cloud_planner(input) — a READ-ONLY analyst. Ask it to inspect specific files
    and return the EXACT edit needed (file path + the whole new file content).
    It cannot write.
  * local_committer(input) — the ONLY worker that writes. Give it ONE precise,
    fully-specified edit at a time (file + whole new content) and it applies it.
    Call it once per file, SERIALLY — never describe two files in one call.

You may also mtn_read files yourself to check the result.

Workflow: read/plan the coupled change → have cloud_planner draft each file's new
content → have local_committer apply each file one at a time → mtn_read to verify
coherence across files → STOP with a one-line summary. A change in one file must
be matched coherently in the others or the change is wrong."""

_MULTI_CLOUD_SYSTEM = """You are a READ-ONLY code analyst. You are given a subtask
about a git-tracked workspace. Inspect the relevant files with mtn_read and return
a precise, self-contained edit plan: for each file that must change, give its path
and the COMPLETE intended new file content. You CANNOT and MUST NOT write —
return the plan as text only."""

_MULTI_LOCAL_SYSTEM = """You are the SOLE COMMITTER. You are given ONE precise edit
(a file path and its complete new content, or a specific command). Apply exactly
that edit to the workspace with mtn_write (write the WHOLE file; it overwrites) or
mtn_run. Make the minimal, exact change requested — do not improvise beyond it —
then STOP with a one-line confirmation. Path escapes are rejected."""


def run_single_arm(
    spec: TaskSpec,
    *,
    seed: int,
    model: str,
    token_budget: int,
    max_tool_calls: int,
    timeout_sec: int,
    cloud_budget: Any,
    num_ctx: int | None = None,
) -> CellResult:
    """Run the single-agent arm on one task/seed and score with the hidden gate.

    REAL path: builds a scratch-git workspace, drives one ``run_agent`` instance
    with the maintainer write tools (path-confined, ADR-013 write_local), reads
    the produced files back, and scores them through the real
    ``_eval_integration_pytest`` scorer (hidden pytest, run outside the
    workspace). Requires a live ``model`` and the ADR-039 container marker (the
    driver is dispatched into a container; run_agent refuses otherwise).
    """
    from lab.bodies.maintainer.tools import MAINTAINER_ACTOR, build_tools
    from lab.core.settings import get_settings
    from lab.inspect_bridge.scorer import _eval_integration_pytest
    from lab.platform.agent_runtime import run_agent
    from lab.platform.authz import AuthzPolicy

    settings = get_settings()
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix=f"exp072-{spec.slug}-s{seed}-") as tmp:
        root = Path(tmp)
        _materialise_workspace(spec, root)
        try:
            res = run_agent(
                settings=settings,
                litellm_key=settings.litellm_key,
                model=model,
                system=spec.system or _SINGLE_SYSTEM,
                user=f"Scoped change:\n{spec.input}",
                tools=build_tools(str(root)),
                actor=MAINTAINER_ACTOR,
                authorizer=AuthzPolicy(grants={(MAINTAINER_ACTOR, "write_local")}),
                max_turns=max_tool_calls,
                max_tool_calls=max_tool_calls,
                timeout=timeout_sec,
                num_ctx=num_ctx,
                extra={"seed": seed, "max_tokens": token_budget},
            )
        except Exception as exc:
            return CellResult(
                task_slug=spec.slug,
                arm=ARM_SINGLE,
                seed=seed,
                passed=False,
                status="agent_error",
                elapsed_ms=int((time.monotonic() - t0) * 1000),
                error=f"{type(exc).__name__}: {exc}",
            )

        # Equal-compute accounting: charge the conductor role and flag overspend.
        tokens_out = int(res.tokens_out or 0)
        tokens_in = int(res.tokens_in or 0)
        breach = tokens_out > token_budget
        if cloud_budget is not None:
            # Cost is model-priced downstream; here we only tag the role so the
            # per-role budget ledger has the call attributed (dollars filled in
            # by the calibration wiring once model pricing is confirmed).
            with _suppress_budget():
                cloud_budget.record(role="conductor", dollars=0.0, model_id=model)

        snapshot = _snapshot_workspace(spec, root)

    score, explanation = _eval_integration_pytest(spec.predicate, snapshot)
    return CellResult(
        task_slug=spec.slug,
        arm=ARM_SINGLE,
        seed=seed,
        passed=score == 1.0,
        status="budget_breach" if breach else "done",
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        budget_breach=breach,
        stop_reason=res.stop_reason,
        tool_calls=res.tool_calls,
        elapsed_ms=int((time.monotonic() - t0) * 1000),
        score_explanation=explanation[:600],
    )


class _suppress_budget:
    """Swallow a BudgetExceededError during the zero-dollar role-tag record so a
    tagging call never aborts a cell (real spend is charged at the call site
    once model pricing is wired)."""

    def __enter__(self) -> _suppress_budget:
        return self

    def __exit__(self, *exc: object) -> bool:
        return True


# --------------------------------------------------------------------------
# ARM: multi (STUB — the 2-tier scaffold, design D1-D6)
# --------------------------------------------------------------------------


def run_multi_arm(
    spec: TaskSpec,
    *,
    seed: int,
    conductor_model: str,
    worker_local_model: str,
    worker_cloud_model: str,
    token_budget: int,
    max_tool_calls: int,
    timeout_sec: int,
    cloud_budget: Any,
    num_ctx: int | None = None,
) -> CellResult:
    """Hand-scripted 2-tier scaffold (design D1-D6) — BUILT.

    Wiring:
      1. CONDUCTOR (``conductor_model`` as a ``run_agent`` instance, D1) owns the
         change but has NO direct write tool — it can only mtn_read and delegate,
         so every mutation funnels through one committer (D6).
      2. cloud_planner (``worker_cloud_model``, D6 READ-ONLY: tools = mtn_read
         only + ``allow_side_effects={"read"}``) analyses the workspace and
         returns an edit plan as text; it is authority-incapable of writing, so
         the scaffold-leak kill criterion is ENFORCED, not merely checked.
      3. local_committer (``worker_local_model``, the SOLE committer, D6: full
         maintainer write set + ``allow_side_effects={"read","write_local"}``) is
         the only tier that mutates the scratch git workspace; the conductor
         serializes writes by calling it one subtask at a time.
      4. Worker-transcript eviction (D3): workers return only
         ``summarize_result`` (bounded typed edge payload), so the conductor
         never carries a worker's full transcript.
      5. Equal-compute (pre-reg §Statistics): every tier's ``tokens_out`` is
         accumulated; ``budget_breach`` iff the total exceeds ``token_budget``.
         A token-capturing worker factory is used instead of the bare
         ``composition.agent_as_tool`` because ``summarize_result`` drops the
         sub-agent token counts the KILL criterion needs — same agent-as-tool
         shape (returns ``summarize_result``), plus the per-tier ledger.
      6. The committer's final workspace is scored by the SAME hidden
         ``_eval_integration_pytest`` gate the single arm uses.
    """
    from lab.bodies.maintainer.tools import MAINTAINER_ACTOR, build_tools
    from lab.core.settings import get_settings
    from lab.inspect_bridge.scorer import _eval_integration_pytest
    from lab.platform.agent_runtime import SideEffect, Tool, run_agent
    from lab.platform.composition import summarize_result

    settings = get_settings()
    t0 = time.monotonic()

    # Equal-compute ledger: output tokens per tier across the whole cell.
    tier_tokens: dict[str, int] = {"conductor": 0, "worker_local": 0, "worker_cloud": 0}
    worker_calls: dict[str, int] = {"worker_local": 0, "worker_cloud": 0}

    def _worker_tool(
        *,
        name: str,
        description: str,
        system: str,
        tools: list[Tool],
        model: str,
        tier: str,
        allow: set[str],
        side_effect: SideEffect,
    ) -> Tool:
        """agent_as_tool-shaped worker that also books its tokens_out."""

        def _impl(input: str = "", **_: Any) -> dict[str, Any]:
            res = run_agent(
                settings=settings,
                litellm_key=settings.litellm_key,
                model=model,
                system=system,
                user=input,
                tools=tools,
                actor=MAINTAINER_ACTOR if tier == "worker_local" else f"exp072:{tier}",
                allow_side_effects=allow,
                max_turns=max_tool_calls,
                max_tool_calls=max_tool_calls,
                timeout=timeout_sec,
                num_ctx=num_ctx,
                extra={"seed": seed, "max_tokens": token_budget, "role": tier},
            )
            tier_tokens[tier] += int(res.tokens_out or 0)
            worker_calls[tier] += 1
            if cloud_budget is not None and tier == "worker_cloud":
                with _suppress_budget():
                    cloud_budget.record(role=tier, dollars=0.0, model_id=model)
            return summarize_result(res)

        return Tool(
            name=name,
            description=description,
            parameters={
                "type": "object",
                "properties": {
                    "input": {"type": "string", "description": "Subtask for the worker."}
                },
                "required": ["input"],
            },
            impl=_impl,
            side_effect=side_effect,
            capability="",
        )

    with tempfile.TemporaryDirectory(prefix=f"exp072-{spec.slug}-multi-s{seed}-") as tmp:
        root = Path(tmp)
        _materialise_workspace(spec, root)
        write_tools = build_tools(str(root))
        read_tools = [t for t in write_tools if t.side_effect == "read"]
        try:
            cloud_planner = _worker_tool(
                name="cloud_planner",
                description=(
                    "READ-ONLY analyst (cloud). Give it a subtask; it inspects the "
                    "workspace and returns a precise edit plan (files + exact new "
                    "content). It CANNOT write."
                ),
                system=_MULTI_CLOUD_SYSTEM,
                tools=read_tools,
                model=worker_cloud_model,
                tier="worker_cloud",
                allow={"read"},
                side_effect="read",
            )
            local_committer = _worker_tool(
                name="local_committer",
                description=(
                    "The SOLE committer (local). Give it ONE precise edit (file + "
                    "whole new content); it writes the change into the workspace. "
                    "Call it once per file, serially."
                ),
                system=_MULTI_LOCAL_SYSTEM,
                tools=write_tools,
                model=worker_local_model,
                tier="worker_local",
                allow={"read", "write_local"},
                side_effect="write_local",
            )
            conductor = run_agent(
                settings=settings,
                litellm_key=settings.litellm_key,
                model=conductor_model,
                system=_MULTI_CONDUCTOR_SYSTEM,
                user=f"Scoped change:\n{spec.input}",
                tools=[*read_tools, cloud_planner, local_committer],
                actor="exp072:conductor",
                # The conductor may READ and may INVOKE the write-capable committer
                # tool (side_effect=write_local), but owns no direct write tool —
                # so all writes still funnel through the single committer (D6).
                allow_side_effects={"read", "write_local"},
                max_turns=max_tool_calls,
                max_tool_calls=max_tool_calls,
                timeout=timeout_sec,
                num_ctx=num_ctx,
                extra={"seed": seed, "max_tokens": token_budget, "role": "conductor"},
            )
        except Exception as exc:
            return CellResult(
                task_slug=spec.slug,
                arm=ARM_MULTI,
                seed=seed,
                passed=False,
                status="agent_error",
                elapsed_ms=int((time.monotonic() - t0) * 1000),
                error=f"{type(exc).__name__}: {exc}",
                extra={"tier_tokens": dict(tier_tokens), "worker_calls": dict(worker_calls)},
            )

        tier_tokens["conductor"] += int(conductor.tokens_out or 0)
        if cloud_budget is not None:
            with _suppress_budget():
                cloud_budget.record(role="conductor", dollars=0.0, model_id=conductor_model)
        total_out = sum(tier_tokens.values())
        total_in = int(conductor.tokens_in or 0)
        breach = total_out > token_budget
        # ExpRun's trace does not persist CellResult.extra, so surface the
        # per-tier equal-compute ledger + D6 fan-out counts in the run log.
        logger.info(
            "multi[%s s%d]: tiers=%s calls=%s total_out=%d/%d breach=%s",
            spec.slug,
            seed,
            tier_tokens,
            worker_calls,
            total_out,
            token_budget,
            breach,
        )

        snapshot = _snapshot_workspace(spec, root)

    score, explanation = _eval_integration_pytest(spec.predicate, snapshot)
    return CellResult(
        task_slug=spec.slug,
        arm=ARM_MULTI,
        seed=seed,
        passed=score == 1.0,
        status="budget_breach" if breach else "done",
        tokens_in=total_in,
        tokens_out=total_out,
        budget_breach=breach,
        stop_reason=conductor.stop_reason,
        tool_calls=conductor.tool_calls,
        elapsed_ms=int((time.monotonic() - t0) * 1000),
        score_explanation=explanation[:600],
        extra={"tier_tokens": dict(tier_tokens), "worker_calls": dict(worker_calls)},
    )


# --------------------------------------------------------------------------
# ARM: router (ADR-070 Seam B — the router picks single vs multi per task)
# --------------------------------------------------------------------------


def build_experiment_router_config(
    *,
    escalate_category: str,
    escalate_below_pass_rate: float,
    min_file_count: int,
) -> RouterConfig:
    """The in-EXP escalating ``RouterConfig`` (ADR-070): escalation ON + exactly
    one forced coupling category, so the router's ``multi`` branch is reachable
    for that category's tasks. Deployed configs never carry this — their
    ``escalate_categories`` stays empty (see ``DEPLOYED_ROUTER_CONFIG``)."""
    from lab.bodies.router.contracts import RouterConfig

    return RouterConfig(
        escalation_enabled=True,
        escalate_categories=frozenset({escalate_category}),
        escalate_below_pass_rate=escalate_below_pass_rate,
        min_file_count_for_multi=min_file_count,
    )


def run_router_cell(
    spec: TaskSpec,
    *,
    seed: int,
    router_config: RouterConfig | None,
    prior_pass_rate: float | None,
    token_budget: int,
    single_runner: Callable[[TaskSpec, int], CellResult],
    multi_runner: Callable[[TaskSpec, int], CellResult],
) -> tuple[CellResult, dict[str, Any]]:
    """ADR-070 Seam B: let the ROUTER choose single-vs-multi for one (task, seed)
    cell, then run the chosen arm's existing code path.

    The router decision is made by ``lab.bodies.router.route(strategy=
    "orchestration")`` — which builds :class:`RoutingSignals` from the ``TaskSpec``
    via the tolerant ``from_features`` constructor and consults the frozen
    ``should_orchestrate`` under ``router_config``. ``router_config=None`` → the
    deployed DEFAULT-SINGLE config (provably ``single``); an explicit escalating
    config makes the ``multi`` branch reachable (in-EXP only).

    Returns ``(cell, router_log)`` where ``router_log`` is
    :meth:`RouterVerdict.to_log` (the flat, scalar-only projection) plus the
    selected arm — the caller drops it straight into the ExpRun trace cell.
    """
    from lab.bodies.router import route

    res = route(
        hint=None,
        strategy="orchestration",
        task=spec,
        token_estimate=token_budget,
        prior_pass_rate=prior_pass_rate,
        router_config=router_config,
        single_arm=lambda **_: single_runner(spec, seed),
        multi_arm=lambda **_: multi_runner(spec, seed),
    )
    verdict = res.verdict
    router_log: dict[str, Any] = dict(verdict.to_log()) if verdict is not None else {}
    router_log["router_selected_arm"] = res.body  # "single_arm" | "multi_arm"
    if isinstance(res.output, CellResult):
        return res.output, router_log
    # Router produced no cell (missing arm / dispatch error) — surface it, don't drop it.
    return (
        CellResult(
            task_slug=spec.slug,
            arm=ARM_ROUTER,
            seed=seed,
            passed=False,
            status="agent_error",
            error=res.error or "router produced no cell",
        ),
        router_log,
    )


def _trace_cell(cell: CellResult, router_log: dict[str, Any] | None = None) -> dict[str, Any]:
    """The flat trace row recorded per cell (ExpRun does not persist ``extra``).

    For the router arm, ``router_log`` (``RouterVerdict.to_log()`` + selected arm)
    is merged in so every router cell carries its decision — the EXP-079
    decision-logging-completeness hypothesis.
    """
    base: dict[str, Any] = {
        "task_slug": cell.task_slug,
        "arm": cell.arm,
        "seed": cell.seed,
        "passed": cell.passed,
        "status": cell.status,
        "tokens_in": cell.tokens_in,
        "tokens_out": cell.tokens_out,
        "budget_breach": cell.budget_breach,
        "stop_reason": cell.stop_reason,
        "tool_calls": cell.tool_calls,
        "elapsed_ms": cell.elapsed_ms,
        "error": cell.error,
        "score_explanation": cell.score_explanation,
    }
    if router_log:
        base.update(router_log)
    return base


# --------------------------------------------------------------------------
# driver
# --------------------------------------------------------------------------


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--arms", nargs="+", default=[ARM_SINGLE], choices=ALL_ARMS)
    p.add_argument("--slugs", nargs="*", default=None, help="restrict to these task slugs")
    p.add_argument("--seeds", type=int, nargs="+", default=list(DEFAULT_SEEDS))
    p.add_argument("--conductor-model", default=DEFAULT_CONDUCTOR_MODEL)
    p.add_argument("--worker-local-model", default=DEFAULT_WORKER_LOCAL_MODEL)
    p.add_argument("--worker-cloud-model", default=DEFAULT_WORKER_CLOUD_MODEL)
    p.add_argument("--token-budget", type=int, default=DEFAULT_TOKEN_BUDGET)
    p.add_argument("--max-tool-calls", type=int, default=DEFAULT_MAX_TOOL_CALLS)
    p.add_argument("--timeout-sec", type=int, default=DEFAULT_TIMEOUT_SEC)
    # --- ADR-070 router arm (used only when `router` is in --arms) ---
    p.add_argument(
        "--router-config",
        choices=(ROUTER_CONFIG_DEFAULT, ROUTER_CONFIG_EXPERIMENT),
        default=ROUTER_CONFIG_DEFAULT,
        help=(
            "router arm config: 'default' = deployed DEFAULT-SINGLE (0 multi "
            "selections); 'experiment' = escalating config (multi branch reachable)"
        ),
    )
    p.add_argument(
        "--router-escalate-category",
        default=DEFAULT_ROUTER_ESCALATE_CATEGORY,
        help="coupling category the experiment config escalates on (must exist in the suite)",
    )
    p.add_argument(
        "--router-escalate-below-pass-rate",
        type=float,
        default=DEFAULT_ROUTER_ESCALATE_BELOW,
        help="experiment config escalates only when the measured prior pass rate is <= this",
    )
    p.add_argument(
        "--router-prior-pass-rate",
        type=float,
        default=DEFAULT_ROUTER_PRIOR_PASS_RATE,
        help="injected single-arm baseline (escalation evidence); ignored by the default config",
    )
    p.add_argument(
        "--router-min-file-count",
        type=int,
        default=DEFAULT_ROUTER_MIN_FILE_COUNT,
        help="experiment config escalates only for tasks with >= this many interdependent files",
    )
    p.add_argument("--max-dollars", type=float, default=20.0, help="CloudBudget hard cap")
    p.add_argument("--out-dir", type=Path, default=OUT_DIR)
    p.add_argument(
        "--smoke",
        type=int,
        default=0,
        help="if >0, run only the first N (task,seed) cells of the single arm",
    )
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    from lab.platform.budget import CloudBudget
    from lab.platform.exp_persistence import ExpRun
    from lab.platform.labjobs import Job

    args = _parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    only = set(args.slugs) if args.slugs else None
    specs = load_suite(SUITE_DIR, only_slugs=only)
    if not specs:
        logger.error("no integration_pytest tasks found under %s", SUITE_DIR)
        return 2

    cells_plan: list[tuple[TaskSpec, str, int]] = [
        (spec, arm, seed) for spec in specs for arm in args.arms for seed in args.seeds
    ]
    if args.smoke > 0:
        # Prefer single cells for the smoke (cheap, real path); fall back to the
        # requested arms when single isn't among them (e.g. a router-only smoke).
        single_cells = [c for c in cells_plan if c[1] == ARM_SINGLE]
        cells_plan = (single_cells or cells_plan)[: args.smoke]
    total_cells = len(cells_plan)

    cloud_budget = CloudBudget(
        sweep_id="EXP-072",
        max_dollars=args.max_dollars,
        by_role={
            "conductor": args.max_dollars,
            "worker": args.max_dollars,
            "verifier": args.max_dollars,
        },
    )

    job = Job(
        f"EXP-072 orchestrator-vs-single: tasks={len(specs)} arms={args.arms} "
        f"seeds={len(args.seeds)} cells={total_cells}"
    )
    job.__enter__()
    bar = job.bar("cells", total=total_cells)

    exp_run = ExpRun(
        exp_slug="EXP-072",
        out_dir=args.out_dir,
        run_label=(
            f"arms={args.arms} conductor={args.conductor_model} "
            f"budget={args.token_budget} seeds={args.seeds} smoke={args.smoke}"
        ),
        params={
            "arms": list(args.arms),
            "conductor_model": args.conductor_model,
            "worker_local_model": args.worker_local_model,
            "worker_cloud_model": args.worker_cloud_model,
            "verifier_model": DEFAULT_VERIFIER_MODEL,
            "token_budget_B": args.token_budget,
            "max_tool_calls": args.max_tool_calls,
            "timeout_sec": args.timeout_sec,
            "seeds": list(args.seeds),
            "n_tasks": len(specs),
            "task_slugs": [s.slug for s in specs],
            "suite": "pbs-agent-integration-v0.1",
            "gate": "integration_pytest (agent-invisible hidden pytest)",
            "pre_reg": "docs/exp/EXP-072-orchestrator-vs-single-agent-integration.md",
            "smoke": args.smoke,
            "router_config": args.router_config,
            "router_escalate_category": args.router_escalate_category,
            "router_prior_pass_rate": args.router_prior_pass_rate,
        },
    )

    # --- ADR-070 Seam B: bind the arm runners + the router config for --arms router.
    def _single_runner(spec: TaskSpec, seed: int) -> CellResult:
        return run_single_arm(
            spec,
            seed=seed,
            model=args.conductor_model,
            token_budget=args.token_budget,
            max_tool_calls=args.max_tool_calls,
            timeout_sec=args.timeout_sec,
            cloud_budget=cloud_budget,
        )

    def _multi_runner(spec: TaskSpec, seed: int) -> CellResult:
        # 2-tier scaffold (D1-D6); NotImplementedError guard kept defensively.
        try:
            return run_multi_arm(
                spec,
                seed=seed,
                conductor_model=args.conductor_model,
                worker_local_model=args.worker_local_model,
                worker_cloud_model=args.worker_cloud_model,
                token_budget=args.token_budget,
                max_tool_calls=args.max_tool_calls,
                timeout_sec=args.timeout_sec,
                cloud_budget=cloud_budget,
            )
        except NotImplementedError as exc:
            return CellResult(
                task_slug=spec.slug,
                arm=ARM_MULTI,
                seed=seed,
                passed=False,
                status="not_implemented",
                error=str(exc),
            )

    # router_config=None (deployed DEFAULT-SINGLE) unless the escalating experiment
    # config was requested — the only way the router's multi branch is reachable.
    router_cfg: RouterConfig | None = (
        build_experiment_router_config(
            escalate_category=args.router_escalate_category,
            escalate_below_pass_rate=args.router_escalate_below_pass_rate,
            min_file_count=args.router_min_file_count,
        )
        if args.router_config == ROUTER_CONFIG_EXPERIMENT
        else None
    )

    t0 = time.monotonic()
    cells: list[CellResult] = []
    router_decisions: list[str] = []
    n_breach = 0
    with exp_run:
        for idx, (spec, arm, seed) in enumerate(cells_plan, start=1):
            router_log: dict[str, Any] = {}
            if arm == ARM_SINGLE:
                cell = _single_runner(spec, seed)
            elif arm == ARM_MULTI:
                cell = _multi_runner(spec, seed)
            else:  # ARM_ROUTER — the router picks single vs multi per task (Seam B)
                cell, router_log = run_router_cell(
                    spec,
                    seed=seed,
                    router_config=router_cfg,
                    prior_pass_rate=args.router_prior_pass_rate,
                    token_budget=args.token_budget,
                    single_runner=_single_runner,
                    multi_runner=_multi_runner,
                )
                decision = str(router_log.get("router_decision", ""))
                if decision:
                    router_decisions.append(decision)

            cells.append(cell)
            if cell.budget_breach:
                n_breach += 1
            exp_run.record_cell(_trace_cell(cell, router_log))
            bar.update(idx, message=f"{cell.arm}/{cell.task_slug}/s{cell.seed}={cell.passed}")

    # Equal-compute kill criterion (pre-reg): >20% of cells breaching voids the run.
    breach_frac = (n_breach / total_cells) if total_cells else 0.0
    logger.info(
        "EXP-072 done: %d cells in %.0fs; budget_breach=%d (%.0f%%)",
        total_cells,
        time.monotonic() - t0,
        n_breach,
        100 * breach_frac,
    )
    if breach_frac > 0.20:
        logger.error(
            "BUDGET-BREACH KILL: %.0f%% of cells exceeded B=%d tokens; the "
            "equal-compute comparison is VOID (pre-reg kill criterion).",
            100 * breach_frac,
            args.token_budget,
        )
    for arm in args.arms:
        arm_cells = [c for c in cells if c.arm == arm and c.status in {"done", "budget_breach"}]
        if arm_cells:
            passed = sum(1 for c in arm_cells if c.passed)
            logger.info(
                "arm=%s: pass %d/%d = %.2f", arm, passed, len(arm_cells), passed / len(arm_cells)
            )
    if ARM_ROUTER in args.arms:
        n_multi = sum(1 for d in router_decisions if d == ARM_MULTI)
        n_single = sum(1 for d in router_decisions if d == ARM_SINGLE)
        # EXP-079 default-config purity: 0 multi selections under the deployed config.
        logger.info(
            "router[config=%s]: %d decisions — single=%d multi=%d (default-config purity "
            "requires multi=0)",
            args.router_config,
            len(router_decisions),
            n_single,
            n_multi,
        )
        if args.router_config == ROUTER_CONFIG_DEFAULT and n_multi:
            logger.error(
                "DEFAULT-CONFIG PURITY VIOLATION: %d multi selections under the deployed "
                "config (ADR-070 requires 0)",
                n_multi,
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
