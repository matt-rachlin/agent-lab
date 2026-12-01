# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
"""EXP-019 driver — gemma4-12b (local) vs a cloud baseline drives ``steward``.

Pre-reg: docs/exp/EXP-019-gemma4-12b-drives-steward.md (frozen 2026-06-15).

WHAT THIS MEASURES
------------------
The charter's missing parity-vs-cloud datapoint: can a locally-served
gemma4-12b drive the real ``steward`` morning-brief workflow at least as well
as the cloud agent it would replace? Two arms, the SAME workflow, the SAME
frozen checklist gold, N seeds each:

  * Arm A (local):  ``steward.report(model="gemma4-12b")`` under a GPU lease,
                    tier-0, actor ``steward`` (production-faithful).
  * Arm B (cloud):  ``steward.report(model=<cloud>)``, tier>0, actor
                    ``exp019-cloud-baseline`` (NON-private so the pre-registered
                    cloud arm can route; capped at $20 total cloud spend).

A seed "completes" iff its morning brief COVERS the frozen
``steward-morning-checklist-v0.1`` gold (docs/exp/_data/): a checklist judge
scores each of the 9 items present/absent (semantic-match), and the seed passes
iff coverage >= the gold's ``threshold`` (0.90). This is the pre-reg's
"end-state predicate" for a read-only briefing workflow.

HYPOTHESES (pre-reg §Hypotheses)
--------------------------------
  * H1 (drive)   : at least one local seed completes the full workflow.
  * H2 (parity)  : the lower bound of the local completion-rate bootstrap 95%
                   CI lies at or above ``cloud_rate - 0.10`` (the charter's
                   10pp parity bar). Seeds are the independent unit (one
                   workflow, N repeated live runs), so the i.i.d. ``bootstrap_ci``
                   is correct here — NOT ``cluster_bootstrap_ci``, which is for
                   correlated seed x task cells (there is a single task).
  * H3 (latency) : median local wall-clock <= 3x median cloud wall-clock.
  * H4 (VRAM)    : peak local VRAM <= 12 GB (12288 MB), sampled at ~1 Hz via
                   ``lab.platform.gpu_probe``; no silent CPU spill.

Verdict per pre-reg §Acceptance: CONFIRMED (all four), PARTIAL-parity (H2 miss
<= 5pp with H1/H3/H4 ok), PARTIAL-budget (H3 or H4 bust with H1/H2 ok), or
REFUTED (H1 fails).

CHOICES WHERE THE PRE-REG LEFT AN OPERATOR-RESOLVABLE AMBIGUITY
--------------------------------------------------------------
Per the driver brief, the literal pre-reg reading is taken and documented here;
the experiment is NOT redesigned.

1. TARGET WORKFLOW. The pre-reg froze the *criteria* (agentic, declarable
   end-state predicates, N>=8 cloud baseline, fits 12 GB) and said the concrete
   workflow "will be appended before launch". The ONLY steward workflow that
   exists in the harness is the read-only morning brief (``steward.report()``,
   the EXP-024 body) — it is agentic (multi-turn tool use over 8 tools) and has
   a declarable end-state predicate (the frozen checklist). It is selected here
   as the concrete EXP-019 workflow. Its "completion" predicate is checklist
   coverage rather than a file/DB side-effect, because the workflow is a
   read-only briefing (no side-effects to check) — the pre-reg's
   ``composite all_of`` vocabulary maps to "all N checklist concepts present".

2. CLOUD BASELINE MODEL. The pre-reg names "Claude Sonnet 4.x at time of
   writing" as the cloud arm, but ALSO defines it as "whichever cloud model
   currently drives this workflow in production for steward". BOTH readings hit
   a wall: (a) no Claude/Anthropic route exists in the lab's LiteLLM proxy
   (verified via /v1/models), and (b) ``steward`` is a PRIVATE_ACTOR — in
   production it NEVER routes cloud (ADR-026 §what-stays-local), so there is no
   incumbent cloud model. The pre-reg's premise (steward is cloud-driven) is
   stale. The literal, routable reading is therefore "the strongest available
   cloud agent as the parity reference": ``--cloud-model`` defaults to
   ``deepseek-v4-pro-cloud`` (a frontier cloud model present in the proxy,
   the closest routable analog to the named Sonnet-class baseline). The
   operator overrides ``--cloud-model`` if a Claude route is added before
   launch. This choice is surfaced in the preflight and recorded in ExpRun
   params so the baseline is never paper-quoted.

3. CHECKLIST JUDGE. ``--judge-model`` defaults to ``glm-5.2-cloud`` (the same
   judge EXP-024 validated against the steward's tool payloads). It is a
   DIFFERENT model family from the default cloud arm so the judge never grades
   its own arm's output (no self-grading confound).

4. LIVE-STATE SEEDS. ``steward.report()`` takes no seed and briefs over LIVE
   lab state, so "seeds" are N repeated runs (as EXP-024 runs them). Because
   each brief is scored against the FIXED checklist gold — not against the
   other arm — modest state drift between arms does not bias the parity
   comparison (the 9 checklist asks are structurally stable). Arm A runs fully
   under one GPU lease, then Arm B; the ordering is recorded.

PRIVACY NOTE. The cloud arm deliberately sends lab operational state to a cloud
model — that is inherent to measuring cloud parity and is exactly why
production steward stays local/private. It is authorized by this
pre-registration and bounded by the $20 cloud-spend cap; it does not change the
production posture.

Honors the lab invariants: ExpRun per-cell persistence + checkpoint + MLflow,
labjobs Job + bar.update in the loop, ADR-039 containerization (CONTAINER_SPEC
above; the same spec EXP-024 uses), ADR-026 spend authority on the cloud arm,
GPU lease on the local arm, and a ``--preflight`` mode that validates
everything except actual model calls.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import threading
import time
from pathlib import Path
from typing import Any

import httpx
import yaml

# The steward's tools read LAB_CODE_ROOT (default /data/lab/code). Inside
# text-only-litellm-with-lab.yaml the repo is bind-mounted read-only at
# /lab/code, so point the steward at the in-container path when unset (mirrors
# EXP-024).
if not os.environ.get("LAB_CODE_ROOT") and Path("/lab/code/docs/findings").is_dir():
    os.environ["LAB_CODE_ROOT"] = "/lab/code"

from lab.analyze.stats import bootstrap_ci, pass_at_1
from lab.bodies.steward import report
from lab.core.settings import get_settings
from lab.platform.exp_persistence import ExpRun
from lab.platform.labjobs import Job
from lab.platform.litellm_client import lab_completion

# ---------------------------------------------------------------------------
# Config / defaults
# ---------------------------------------------------------------------------

REPO_ROOT = Path(__file__).resolve().parents[1]
PRE_REG_DOC = REPO_ROOT / "docs/exp/EXP-019-gemma4-12b-drives-steward.md"
GOLD_CHECKLIST = REPO_ROOT / "docs/exp/_data/steward-morning-checklist-v0.1.yaml"
CONTAINER_SPEC = REPO_ROOT / "conf/agents/text-only-litellm-with-lab.yaml"

DEFAULT_LOCAL_MODEL = "gemma4-12b"
DEFAULT_CLOUD_MODEL = "deepseek-v4-pro-cloud"  # see docstring choice #2
DEFAULT_JUDGE_MODEL = "glm-5.2-cloud"  # see docstring choice #3
CLOUD_ARM_ACTOR = "exp019-cloud-baseline"  # NON-private so the cloud arm routes

#: Pre-reg thresholds (frozen 2026-06-15). Do not loosen without an EXP-019b.
PARITY_MARGIN = 0.10  # H2: local lo-CI >= cloud_rate - 10pp
LATENCY_FACTOR = 3.0  # H3: median local wall <= 3x cloud median
VRAM_CAP_MB = 12288  # H4: peak local VRAM <= 12 GB
NEAR_MISS_PP = 0.05  # §Acceptance PARTIAL-parity: H2 miss <= 5pp

#: Fixed bootstrap seed so the H2 CI is reproducible from the trace.
BOOTSTRAP_SEED = 19


# ---------------------------------------------------------------------------
# Gold checklist + completion predicate (pure — unit-tested)
# ---------------------------------------------------------------------------


def load_checklist(path: Path = GOLD_CHECKLIST) -> dict[str, Any]:
    """Load the frozen steward morning-checklist gold. Raises on a malformed
    or empty file so preflight fails loudly rather than scoring against air."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not raw.get("items"):
        raise ValueError(f"checklist gold {path} is missing an 'items' list")
    items = raw["items"]
    if len(items) != int(raw.get("n_items", len(items))):
        raise ValueError(
            f"checklist gold n_items={raw.get('n_items')} disagrees with {len(items)} listed items"
        )
    return raw


def completion_from_coverage(present: int, n_items: int, threshold: float) -> bool:
    """A seed COMPLETES iff coverage (present / n_items) >= the gold threshold.

    This is the pre-reg's end-state predicate for the read-only briefing
    workflow: all N checklist concepts present == "all_of" satisfied. With the
    gold's n=9 / threshold=0.90 this requires >= 8.1 -> all 9 items present.
    Applied IDENTICALLY to both arms.
    """
    if n_items <= 0:
        return False
    return (present / n_items) >= threshold


# ---------------------------------------------------------------------------
# Checklist-completeness judge (H-completion scorer)
# ---------------------------------------------------------------------------

_JUDGE_SYSTEM = (
    "You audit whether a lab MORNING BRIEF (markdown) covers a fixed morning "
    "housekeeping CHECKLIST. You are given the brief and a JSON list of "
    "checklist items, each with an `id` and a `match` rule describing what "
    "counts as covering it. For EACH item decide `present` (bool): true iff the "
    "brief covers that item's CONCEPT per its match rule (semantic match, NOT a "
    "literal substring; an explicit 'all clear' / 'none' for that concept still "
    "counts as present). Return ONLY a JSON object: "
    '{"items": [{"id": <int>, "present": <bool>}, ...], "present": <int>, '
    '"total": <int>}. `present` is the count of covered items, `total` is the '
    "number of checklist items. No prose."
)


def parse_judge_json(content: str, reasoning: str | None = None) -> dict[str, Any] | None:
    """Robustly extract the judge's JSON object.

    Reasoning models (glm-5.2) spend the visible budget on hidden reasoning and
    can truncate the JSON; fall back to ``reasoning_content`` and strip ```json
    fences before extracting (the EXP-024/025 '0 parseable' confound)."""
    text = content or ""
    if "}" not in text and reasoning:
        text = text + "\n" + reasoning
    text = re.sub(r"```(?:json)?", "", text)
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except (json.JSONDecodeError, ValueError):
        return None
    return obj if isinstance(obj, dict) else None


def score_checklist(brief: str, checklist: dict[str, Any], *, model: str) -> dict[str, Any]:
    """One judge call: how many of the checklist's items does ``brief`` cover?

    Returns ``{present, total, coverage, items, error?}``. ``present`` is None on
    a judge-infra failure (recorded, not fatal to the seed)."""
    items_payload = [
        {"id": it.get("id"), "priority": it.get("priority"), "match": it.get("match")}
        for it in checklist["items"]
    ]
    total = len(items_payload)
    payload = f"CHECKLIST (json):\n{json.dumps(items_payload)}\n\nBRIEF:\n{brief[:8000]}"
    resp = lab_completion(
        model=model,
        messages=[
            {"role": "system", "content": _JUDGE_SYSTEM},
            {"role": "user", "content": payload},
        ],
        actor="exp019_checklist_judge",
        purpose="EXP-019 checklist-coverage completion scoring",
        temperature=0.0,
        max_tokens=2000,
    )
    msg = resp.get("choices", [{}])[0].get("message", {}) or {}
    obj = parse_judge_json(msg.get("content") or "", msg.get("reasoning_content"))
    if obj is None:
        return {"present": None, "total": total, "coverage": None, "error": "unparseable_judge"}
    # Prefer the judge's per-item list (authoritative) over its self-reported
    # count, capping at the true total.
    item_list = obj.get("items")
    if isinstance(item_list, list) and item_list:
        present = sum(1 for it in item_list if isinstance(it, dict) and it.get("present"))
    else:
        present = int(obj.get("present") or 0)
    present = max(0, min(present, total))
    return {
        "present": present,
        "total": total,
        "coverage": round(present / total, 4) if total else None,
        "items": item_list if isinstance(item_list, list) else None,
    }


# ---------------------------------------------------------------------------
# Hypothesis gates (pure — unit-tested)
# ---------------------------------------------------------------------------


def h1_drive(local_completions: list[bool]) -> bool:
    """H1: at least one local seed completed the full workflow."""
    return any(local_completions)


def h2_parity(
    local_completions: list[bool],
    cloud_completions: list[bool],
    *,
    margin: float = PARITY_MARGIN,
    seed: int = BOOTSTRAP_SEED,
) -> dict[str, Any]:
    """H2 parity gate. Local completion-rate bootstrap 95% CI lower bound must
    be at or above ``cloud_rate - margin``.

    Seeds are independent Bernoulli draws over a single workflow, so the i.i.d.
    percentile bootstrap is the correct estimator (not the cluster bootstrap).
    """
    local_rate, lo, hi, seed_used = bootstrap_ci(local_completions, seed=seed)
    cloud_rate = pass_at_1(cloud_completions)
    threshold = cloud_rate - margin
    gap_pp = round((local_rate - cloud_rate) * 100, 2)
    return {
        "local_rate": round(local_rate, 4),
        "local_ci95": [round(lo, 4), round(hi, 4)],
        "cloud_rate": round(cloud_rate, 4),
        "parity_threshold": round(threshold, 4),
        "margin_pp": round(margin * 100, 1),
        "gap_pp": gap_pp,  # local - cloud, in percentage points
        "passed": lo >= threshold,
        "bootstrap_seed": seed_used,
    }


def h3_latency(
    local_walls_ms: list[float],
    cloud_walls_ms: list[float],
    *,
    factor: float = LATENCY_FACTOR,
) -> dict[str, Any]:
    """H3: median local wall-clock <= ``factor`` x median cloud wall-clock."""
    if not local_walls_ms or not cloud_walls_ms:
        return {
            "passed": False,
            "reason": "no latency samples",
            "local_median_ms": None,
            "cloud_median_ms": None,
        }
    local_med = statistics.median(local_walls_ms)
    cloud_med = statistics.median(cloud_walls_ms)
    return {
        "local_median_ms": round(local_med, 1),
        "cloud_median_ms": round(cloud_med, 1),
        "budget_ms": round(cloud_med * factor, 1),
        "factor": factor,
        "passed": local_med <= cloud_med * factor,
    }


def h4_vram(vram_peaks_mb: list[int | None], *, cap_mb: int = VRAM_CAP_MB) -> dict[str, Any]:
    """H4: peak local VRAM <= cap. Any unsampled (None) seed makes VRAM
    unverified — reported as passed=False so a silent-spill run can't sneak a
    green H4 through on missing data."""
    sampled = [v for v in vram_peaks_mb if v is not None]
    if not sampled or len(sampled) != len(vram_peaks_mb):
        return {
            "passed": False,
            "reason": "incomplete VRAM sampling (some seeds unmeasured)",
            "peak_mb": max(sampled) if sampled else None,
            "cap_mb": cap_mb,
            "n_sampled": len(sampled),
            "n_seeds": len(vram_peaks_mb),
        }
    peak = max(sampled)
    return {
        "peak_mb": peak,
        "cap_mb": cap_mb,
        "passed": peak <= cap_mb,
        "n_sampled": len(sampled),
        "n_seeds": len(vram_peaks_mb),
    }


def verdict(h1: bool, h2: dict[str, Any], h3: dict[str, Any], h4: dict[str, Any]) -> str:
    """Map the four gates to the pre-reg §Acceptance verdict."""
    if not h1:
        return "REFUTED (H1: local stack could not drive the workflow)"
    if h2["passed"] and h3["passed"] and h4["passed"]:
        return "CONFIRMED (H1 & H2 & H3 & H4 — deployable bar met)"
    # H1 & H3 & H4 hold, H2 fails but by <= NEAR_MISS_PP.
    near = (-h2["gap_pp"]) <= (NEAR_MISS_PP * 100 + h2["margin_pp"])
    if not h2["passed"] and h3["passed"] and h4["passed"] and near:
        return "PARTIAL (parity miss, near — H2 fails by <=5pp; H1/H3/H4 ok)"
    if h2["passed"] and not (h3["passed"] and h4["passed"]):
        return "PARTIAL (budget bust — H1/H2 ok, H3 or H4 fails)"
    return "PARTIAL (mixed — see per-hypothesis gates)"


# ---------------------------------------------------------------------------
# VRAM sampler (local arm only)
# ---------------------------------------------------------------------------


class _VramSampler:
    """Poll ``gpu_probe.current_gpu_use_mb`` at ~1 Hz on a daemon thread while a
    local seed runs; expose the peak. Fail-safe: a probe that returns None (no
    nvidia-smi) yields peak None, which H4 treats as unverified."""

    def __init__(self, interval_sec: float = 1.0) -> None:
        self._interval = interval_sec
        self._stop = threading.Event()
        self._peak: int | None = None
        self._thread = threading.Thread(target=self._run, name="exp019-vram", daemon=True)

    def _run(self) -> None:
        from lab.platform.gpu_probe import current_gpu_use_mb

        while not self._stop.is_set():
            used = current_gpu_use_mb()
            if used is not None:
                self._peak = used if self._peak is None else max(self._peak, used)
            self._stop.wait(self._interval)

    def __enter__(self) -> _VramSampler:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join(timeout=self._interval + 2.0)

    @property
    def peak_mb(self) -> int | None:
        return self._peak


# ---------------------------------------------------------------------------
# Preflight (no model calls, no GPU work)
# ---------------------------------------------------------------------------


def _list_proxy_models(url: str, key: str) -> tuple[list[str] | None, str]:
    try:
        resp = httpx.get(
            f"{url.rstrip('/')}/v1/models",
            headers={"Authorization": f"Bearer {key}"} if key else {},
            timeout=8.0,
        )
        resp.raise_for_status()
        return [m["id"] for m in resp.json().get("data", [])], "ok"
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def dispatch_command(args: argparse.Namespace) -> str:
    """The exact ~/scripts/lab-dispatch command that runs the real experiment."""
    rel = "scripts/exp019_parity_steward.py"
    return (
        f"~/scripts/lab-dispatch --group gpu {rel} "
        f"--seeds {args.seeds} --local-model {args.local_model} "
        f"--cloud-model {args.cloud_model} --judge-model {args.judge_model} "
        f"--max-cloud-usd {args.max_cloud_usd}"
    )


def preflight(args: argparse.Namespace) -> int:
    """Validate config, gold, model routes, container spec, spend authority, and
    GPU-lease state — everything except actual model calls. Returns 0 iff every
    HARD check passes; prints the dispatch command."""
    settings = get_settings()
    key_path = Path("/data/lab/services/litellm-readonly-key")
    checks: list[tuple[str, bool, str]] = []

    # 1. Pre-registration doc.
    doc_ok = PRE_REG_DOC.is_file()
    detail = "present" if doc_ok else "MISSING"
    if doc_ok:
        try:
            from lab.core.experiment import is_pre_registered

            registered = is_pre_registered("EXP-019")
            detail += f"; DB-registered={registered}"
        except Exception as exc:
            detail += f"; DB check skipped ({type(exc).__name__})"
    checks.append(("pre-reg doc (docs/exp/EXP-019-...)", doc_ok, detail))

    # 2. Gold checklist.
    gold_ok = False
    gold_detail = "MISSING"
    checklist: dict[str, Any] | None = None
    if GOLD_CHECKLIST.is_file():
        try:
            checklist = load_checklist()
            gold_ok = True
            gold_detail = (
                f"n_items={len(checklist['items'])} "
                f"threshold={checklist.get('threshold')} frozen={checklist.get('frozen')}"
            )
        except Exception as exc:
            gold_detail = f"parse error: {exc}"
    checks.append(("gold checklist (steward-morning-checklist-v0.1)", gold_ok, gold_detail))

    # 3. Model routes via LiteLLM /v1/models (readonly key).
    ro_key = ""
    if key_path.is_file():
        ro_key = key_path.read_text(encoding="utf-8").strip()
    key_for_list = ro_key or settings.litellm_key
    models, mdetail = _list_proxy_models(settings.litellm_url, key_for_list)
    if models is None:
        checks.append(("litellm /v1/models reachable", False, mdetail))
        for label in ("local", "cloud", "judge"):
            checks.append((f"{label} model route", False, "proxy unreachable"))
    else:
        checks.append(("litellm /v1/models reachable", True, f"{len(models)} routes"))
        for label, name in (
            ("local", args.local_model),
            ("cloud", args.cloud_model),
            ("judge", args.judge_model),
        ):
            ok = name in models
            checks.append(
                (f"{label} model route '{name}'", ok, "present" if ok else "NOT in proxy")
            )

    # 4. Container spec.
    checks.append(
        (
            "container spec (ADR-039)",
            CONTAINER_SPEC.is_file(),
            f"{CONTAINER_SPEC.relative_to(REPO_ROOT)}" if CONTAINER_SPEC.is_file() else "MISSING",
        )
    )

    # 5. Spend authority for the cloud arm (ADR-026). HARD: the cloud actor must
    #    NOT be private, and must have tier>0 cap headroom.
    spend_ok = False
    spend_detail = ""
    try:
        from lab.platform.spend import get_cap_micros, get_spent_micros, is_private_actor

        if is_private_actor(CLOUD_ARM_ACTOR):
            spend_detail = f"actor {CLOUD_ARM_ACTOR!r} is PRIVATE — cannot route cloud"
        else:
            cap = get_cap_micros(actor=CLOUD_ARM_ACTOR, tier=1)
            spent = get_spent_micros(actor=CLOUD_ARM_ACTOR, tier=1)
            headroom = "unlimited" if cap is None else f"${(cap - spent) / 1e6:.2f}"
            spend_ok = cap is None or spent < cap
            spend_detail = (
                f"actor={CLOUD_ARM_ACTOR} tier-1 cap="
                f"{'unlimited' if cap is None else f'${cap / 1e6:.2f}'} "
                f"spent=${spent / 1e6:.4f} headroom={headroom} "
                f"exp-cap=${args.max_cloud_usd:.2f}"
            )
    except Exception as exc:
        spend_detail = f"spend-ledger check skipped ({type(exc).__name__}: {exc})"
        spend_ok = True  # soft: don't block preflight on an unreachable ledger
    checks.append(("cloud-arm spend authority", spend_ok, spend_detail))

    # 6. GPU lease state (informational — never blocks preflight).
    try:
        from lab.core.gpu_lease import status as lease_status

        holder, ttl = lease_status()
        lease_detail = "free" if holder is None else f"HELD by {holder} (ttl {ttl}s)"
    except Exception as exc:
        lease_detail = f"unknown ({type(exc).__name__})"
    checks.append(("gpu lease (informational)", True, lease_detail))

    # ---- Report ----
    print("\nEXP-019 PREFLIGHT")
    print("=" * 72)
    hard_fail = False
    for name, ok, detail in checks:
        mark = "PASS" if ok else "FAIL"
        if not ok:
            hard_fail = True
        print(f"  [{mark}] {name}\n         {detail}")
    print("-" * 72)
    print(
        f"  arms: local={args.local_model} (tier-0, actor=steward) | "
        f"cloud={args.cloud_model} (tier-1, actor={CLOUD_ARM_ACTOR})"
    )
    print(
        f"  judge: {args.judge_model}  seeds: {args.seeds}  "
        f"cloud-spend-cap: ${args.max_cloud_usd:.2f}"
    )
    if checklist is not None:
        thr = checklist.get("threshold")
        n = len(checklist["items"])
        print(f"  completion predicate: coverage >= {thr} of {n} checklist items")
    print(f"  parity gate (H2): local CI-lo >= cloud_rate - {PARITY_MARGIN * 100:.0f}pp")
    print("-" * 72)
    print("  DISPATCH COMMAND:")
    print(f"    {dispatch_command(args)}")
    print("=" * 72)
    if hard_fail:
        print("PREFLIGHT: FAIL — resolve the failing checks before dispatch.\n")
        return 1
    print("PREFLIGHT: OK — dispatch-ready.\n")
    return 0


# ---------------------------------------------------------------------------
# The real run
# ---------------------------------------------------------------------------


def _run_local_arm(
    *, run: ExpRun, bar: Any, checklist: dict[str, Any], args: argparse.Namespace
) -> list[dict[str, Any]]:
    """Arm A: gemma4-12b under a single GPU lease. One VRAM sampler per seed."""
    from lab.core.gpu_lease import gpu_lease

    threshold = float(checklist.get("threshold", 0.90))
    cells: list[dict[str, Any]] = []
    with gpu_lease(f"EXP-019/{args.local_model}", ttl_sec=3600):
        for seed in range(args.seeds):
            t0 = time.monotonic()
            try:
                with _VramSampler() as sampler:
                    res = report(model=args.local_model, actor="steward", num_ctx=args.num_ctx)
                    wall_ms = (time.monotonic() - t0) * 1000.0
                brief = res.get("brief") or ""
                sc = score_checklist(brief, checklist, model=args.judge_model)
                completed = sc.get("coverage") is not None and completion_from_coverage(
                    sc["present"], sc["total"], threshold
                )
                cell = _cell(
                    arm="local",
                    seed=seed,
                    wall_ms=wall_ms,
                    completed=completed,
                    score=sc,
                    res=res,
                    vram_mb=sampler.peak_mb,
                    usd=None,
                )
            except Exception as exc:
                cell = _error_cell("local", seed, t0, exc)
            cells.append(cell)
            run.record_cell(cell)
            bar.update(
                len(cells), message=f"local seed{seed} {'OK' if cell.get('completed') else 'x'}"
            )
    return cells


def _run_cloud_arm(
    *,
    run: ExpRun,
    bar: Any,
    checklist: dict[str, Any],
    args: argparse.Namespace,
    bar_offset: int,
) -> list[dict[str, Any]]:
    """Arm B: cloud baseline, NON-private actor, $-capped. No GPU lease."""
    from lab.observability.cost import compute_cost_usd

    threshold = float(checklist.get("threshold", 0.90))
    cells: list[dict[str, Any]] = []
    cloud_usd = 0.0
    for seed in range(args.seeds):
        if cloud_usd >= args.max_cloud_usd:
            cell = {
                "arm": "cloud",
                "seed": seed,
                "completed": False,
                "skipped": f"cloud spend cap ${args.max_cloud_usd:.2f} reached",
            }
            cells.append(cell)
            run.record_cell(cell)
            bar.update(bar_offset + len(cells), message=f"cloud seed{seed} skip (cap)")
            continue
        t0 = time.monotonic()
        try:
            res = report(model=args.cloud_model, actor=CLOUD_ARM_ACTOR, num_ctx=args.num_ctx)
            wall_ms = (time.monotonic() - t0) * 1000.0
            brief = res.get("brief") or ""
            sc = score_checklist(brief, checklist, model=args.judge_model)
            completed = sc.get("coverage") is not None and completion_from_coverage(
                sc["present"], sc["total"], threshold
            )
            cost = compute_cost_usd(args.cloud_model, res.get("tokens_in"), res.get("tokens_out"))
            usd = float(cost) if cost is not None else None
            if usd is not None:
                cloud_usd += usd
            cell = _cell(
                arm="cloud",
                seed=seed,
                wall_ms=wall_ms,
                completed=completed,
                score=sc,
                res=res,
                vram_mb=None,
                usd=usd,
            )
            cell["cloud_usd_cumulative"] = round(cloud_usd, 6)
        except Exception as exc:
            cell = _error_cell("cloud", seed, t0, exc)
        cells.append(cell)
        run.record_cell(cell)
        bar.update(
            bar_offset + len(cells),
            message=f"cloud seed{seed} {'OK' if cell.get('completed') else 'x'}",
        )
    return cells


def _cell(
    *,
    arm: str,
    seed: int,
    wall_ms: float,
    completed: bool,
    score: dict[str, Any],
    res: dict[str, Any],
    vram_mb: int | None,
    usd: float | None,
) -> dict[str, Any]:
    return {
        "arm": arm,
        "seed": seed,
        "wall_ms": round(wall_ms, 1),
        "completed": completed,
        "checklist": score,
        "vram_peak_mb": vram_mb,
        "tokens_in": res.get("tokens_in"),
        "tokens_out": res.get("tokens_out"),
        "usd_cost": usd,
        "tool_calls": res.get("tool_calls"),
        "stop": res.get("stop"),
        "brief": res.get("brief"),  # retained so completion is re-scorable
    }


def _error_cell(arm: str, seed: int, t0: float, exc: Exception) -> dict[str, Any]:
    return {
        "arm": arm,
        "seed": seed,
        "completed": False,
        "error": f"{type(exc).__name__}: {exc}"[:300],
        "wall_ms": round((time.monotonic() - t0) * 1000.0, 1),
    }


def run_experiment(args: argparse.Namespace) -> int:
    checklist = load_checklist()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    total = args.seeds * 2

    with Job("EXP-019 steward parity: gemma4-12b vs cloud") as job:
        bar = job.bar("cells", total=total)
        with ExpRun(
            exp_slug="EXP-019",
            out_dir=args.out.parent,
            run_label=(
                f"steward-parity N={args.seeds} local={args.local_model} cloud={args.cloud_model}"
            ),
            params={
                "n_seeds": args.seeds,
                "local_model": args.local_model,
                "cloud_model": args.cloud_model,
                "judge_model": args.judge_model,
                "cloud_arm_actor": CLOUD_ARM_ACTOR,
                "max_cloud_usd": args.max_cloud_usd,
                "checklist_gold": str(GOLD_CHECKLIST.relative_to(REPO_ROOT)),
                "checklist_threshold": checklist.get("threshold"),
                "parity_margin": PARITY_MARGIN,
                "latency_factor": LATENCY_FACTOR,
                "vram_cap_mb": VRAM_CAP_MB,
                "pre_reg": str(PRE_REG_DOC.relative_to(REPO_ROOT)),
            },
        ) as run:
            local_cells = _run_local_arm(run=run, bar=bar, checklist=checklist, args=args)
            cloud_cells = _run_cloud_arm(
                run=run, bar=bar, checklist=checklist, args=args, bar_offset=len(local_cells)
            )

            local_done = [bool(c.get("completed")) for c in local_cells]
            cloud_done = [bool(c.get("completed")) for c in cloud_cells]
            local_walls = [c["wall_ms"] for c in local_cells if "wall_ms" in c and "error" not in c]
            cloud_walls = [c["wall_ms"] for c in cloud_cells if "wall_ms" in c and "error" not in c]
            vram_peaks = [c.get("vram_peak_mb") for c in local_cells if "error" not in c]

            h1 = h1_drive(local_done)
            h2 = h2_parity(local_done, cloud_done)
            h3 = h3_latency(local_walls, cloud_walls)
            h4 = h4_vram(vram_peaks)
            summary = {
                "exp": "EXP-019",
                "n_seeds": args.seeds,
                "local_model": args.local_model,
                "cloud_model": args.cloud_model,
                "H1_drive": h1,
                "H2_parity": h2,
                "H3_latency": h3,
                "H4_vram": h4,
                "verdict": verdict(h1, h2, h3, h4),
                "cloud_usd_total": round(sum(c.get("usd_cost") or 0.0 for c in cloud_cells), 6),
                "n_errors": sum(1 for c in local_cells + cloud_cells if "error" in c),
            }
            run.write_final(summary)
            print(f"EXP-019 summary: {json.dumps(summary, indent=2)}", flush=True)
    return 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="EXP-019 steward parity driver (local vs cloud).")
    ap.add_argument("--seeds", type=int, default=8, help="seeds per arm (pre-reg N>=8).")
    ap.add_argument("--local-model", default=DEFAULT_LOCAL_MODEL)
    ap.add_argument(
        "--cloud-model",
        default=DEFAULT_CLOUD_MODEL,
        help="cloud baseline (see docstring choice #2).",
    )
    ap.add_argument(
        "--judge-model",
        default=DEFAULT_JUDGE_MODEL,
        help="checklist-completeness judge (distinct from cloud arm).",
    )
    ap.add_argument(
        "--num-ctx",
        type=int,
        default=8192,
        help="local num_ctx (steward default 8192 fits tools + brief).",
    )
    ap.add_argument(
        "--max-cloud-usd",
        type=float,
        default=20.0,
        help="abort the cloud arm once cumulative cloud spend reaches this (pre-reg $20).",
    )
    ap.add_argument("--out", type=Path, default=Path("analysis/exp-019/results.json"))
    ap.add_argument(
        "--preflight",
        "--dry-run",
        dest="preflight",
        action="store_true",
        help="validate config/gold/routes/container/spend and print dispatch cmd; no model calls.",
    )
    return ap


def main() -> int:
    args = build_parser().parse_args()
    if args.preflight:
        return preflight(args)
    return run_experiment(args)


if __name__ == "__main__":
    raise SystemExit(main())
