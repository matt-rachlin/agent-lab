#!/usr/bin/env python3
"""EX-E — Execution Fabric GPU/paid tier-serving certification driver.

Certifies the Execution Fabric (``lab.platform.{serving_catalog,route_policy,
frontier_audit,spend,model_tier,litellm_client}``) end-to-end on the REAL dispatch
path: a **no-skip engine/tier matrix** where every ``(engine, tier)`` cell present
in the live serving catalog is exercised — either by a real completion call that
reaches the right engine, or recorded with an explicit gate reason. Nothing is
silently skipped (the honest-cert property the sibling layer certificates hold).

Gate discipline (why this is safe to schedule):

* **tier-0 direct-ollama** cells run UNCONDITIONALLY (incl. ``--stub``) — the
  plumbing-proving leg; ollama hot-swaps a small model.
* **VRAM-heavy local engines** (llama-swap, SGLang) run only under
  ``LAB_EXEC_FABRIC_GPU=1`` — they load a big local server onto the 12 GB GPU.
* **tier-1 cloud** cells run only under explicit paid authorization
  (``LAB_EXEC_FABRIC_PAID=1`` + a resolvable ADR-026 spend cap for the actor).
* **tier-2 frontier** is structurally inert: the driver asserts the ADR-035
  admission guard REFUSES it (a negative probe), never dispatches it.

Enforcement negative probes run in every mode (real code path, no model):

* SGLang (uncertified, ADR-015) is REFUSED under certified/quality-sensitive
  policy (EXEC-04 ``uncertified_traffic``).
* a private/local-only workload is REFUSED a tier-1 cloud route (EXEC-06).
* an unknown alias is REFUSED (fail-closed catalog).
* tier-2 frontier admission is REFUSED (EXEC-05, frontier inert).
* the fallback map crosses no tier / privacy boundary (EXEC-02).

Cross-tier equivalence (EXEC-08): the same deterministic prompt across the cells
that actually ran must produce equivalent structured answers (17 + 25 = 42)
within tolerance. In ``--stub`` only the tier-0 leg runs, so equivalence is
recorded honestly as single-tier (not a vacuous PASS).

Durable certificate artifact: ``analysis/layers-to-shipped-2026-07-16/
cert-exec-fabric.{json,md}`` plus the ExpRun trace/checkpoint.

Run the FULL matrix (dispatched, GPU-free time) — registers a labjobs card and
serializes on the GPU pueue group. Authorize the gated tiers with the explicit
``--gpu`` / ``--paid`` CLI flags (the pueued child does NOT inherit inline env,
so ``LAB_EXEC_FABRIC_*=1 lab-dispatch ...`` would silently not reach it);
``LAB_LITELLM_KEY`` / ``LAB_LITELLM_URL`` are sourced from ``$REPO_ROOT/.env``
by lab-dispatch at child spawn:

    ~/scripts/lab-dispatch -g gpu --descr "EX-E execution-fabric cert" \\
      scripts/certify_execution_fabric.py --gpu --paid --mem-cap-mb 4096

Structural / plumbing mode (offline enforcement probes + the real tier-0 leg;
never touches VRAM-heavy or paid routes):

    python scripts/certify_execution_fabric.py --stub

This driver makes plain completion calls only — it wires NO tool surface to a
model, so it needs no container spec (ADR-039 applies to tool-bearing runs).
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from lab.platform.exec_fabric_cert import (
    EQUIV_PROMPT,
    EQUIV_REFERENCE,
    MatrixCell,
    build_matrix,
    cell_disposition,
    equivalence_report,
    extract_integer,
)
from lab.platform.frontier_audit import FrontierDispatchBlocked, assert_frontier_admission
from lab.platform.route_policy import (
    RoutePolicy,
    RoutePolicyViolation,
    WorkloadContext,
    resolve_route,
)
from lab.platform.serving_catalog import ServingCatalogError, get_serving_catalog

ARTIFACT_DIR = Path("analysis/layers-to-shipped-2026-07-16")
JSON_ARTIFACT = ARTIFACT_DIR / "cert-exec-fabric.json"
MD_ARTIFACT = ARTIFACT_DIR / "cert-exec-fabric.md"
RUN_DIR = ARTIFACT_DIR / "exec-fabric-cert-runs"

ACTOR = "exec-fabric-cert"
#: A synthetic tier-2 model_id used only to prove the frontier admission guard
#: refuses tier-2 routing (no live tier-2 route exists — frontier is inert).
FRONTIER_PROBE_MODEL = "claude-opus-cert-probe-frontier"


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


@dataclass
class CellResult:
    """One matrix cell's certification outcome."""

    engine: str
    tier: int
    layer: str
    gate_class: str
    representative: str
    members: list[str]
    disposition: str
    status: str = "pending"  # ran | gated | error | refused
    reached_engine: bool = False
    route_receipt: dict[str, Any] = field(default_factory=dict)
    answer: int | None = None
    response_model: str = ""
    elapsed_ms: int | None = None
    detail: str = ""


@dataclass
class Probe:
    name: str
    kind: str  # negative | gated
    passed: bool
    detail: str = ""


@dataclass
class Certificate:
    generated_at: str
    mode: str
    gpu_authorized: bool
    paid_authorized: bool
    catalog_source: str
    matrix_status: str = "UNKNOWN"
    enforcement_status: str = "UNKNOWN"
    equivalence_status: str = "UNKNOWN"
    overall_status: str = "UNKNOWN"
    cells: list[dict[str, Any]] = field(default_factory=list)
    probes: list[dict[str, Any]] = field(default_factory=list)
    equivalence: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------
# Enforcement negative probes — real code path, no model (run in every mode).
# --------------------------------------------------------------------------


def probe_sglang_uncertified_refused() -> Probe:
    """EXEC-04: an uncertified (SGLang / ADR-015) route is refused under
    certified/quality-sensitive policy."""
    cat = get_serving_catalog()
    sglang = cat.by_engine("sglang")
    if not sglang:
        return Probe("sglang_uncertified_refused", "negative", True, "no sglang route in catalog")
    model = sglang[0]
    ctx = WorkloadContext(actor=ACTOR, certified=True)
    try:
        resolve_route(
            requested_model=model, context=ctx, policy=RoutePolicy(require_certified=True)
        )
    except RoutePolicyViolation as exc:
        ok = exc.code == "uncertified_traffic"
        return Probe("sglang_uncertified_refused", "negative", ok, f"{model}: {exc.code}")
    return Probe("sglang_uncertified_refused", "negative", False, f"{model}: NOT refused")


def probe_local_only_refuses_cloud() -> Probe:
    """EXEC-06: a local-only workload cannot route a tier-1 cloud model."""
    cat = get_serving_catalog()
    cloud = cat.by_tier(1)
    if not cloud:
        return Probe("local_only_refuses_cloud", "negative", True, "no tier-1 route in catalog")
    model = cloud[0]
    ctx = WorkloadContext(actor=ACTOR, local_only=True)
    try:
        resolve_route(requested_model=model, context=ctx, policy=RoutePolicy.local())
    except RoutePolicyViolation as exc:
        ok = exc.code == "local_only_violation"
        return Probe("local_only_refuses_cloud", "negative", ok, f"{model}: {exc.code}")
    return Probe("local_only_refuses_cloud", "negative", False, f"{model}: NOT refused")


def probe_unknown_alias_refused() -> Probe:
    """Fail-closed: an alias absent from the live catalog is refused."""
    ctx = WorkloadContext(actor=ACTOR)
    try:
        resolve_route(requested_model="totally-not-a-real-alias-xyz", context=ctx)
    except ServingCatalogError:
        return Probe("unknown_alias_refused", "negative", True, "ServingCatalogError")
    except RoutePolicyViolation as exc:
        return Probe("unknown_alias_refused", "negative", exc.code == "unknown_alias", exc.code)
    return Probe("unknown_alias_refused", "negative", False, "NOT refused")


def probe_frontier_admission_refused() -> Probe:
    """EXEC-05: tier-2 frontier routing is refused (frontier is inert)."""
    try:
        assert_frontier_admission(actor=ACTOR, model_id=FRONTIER_PROBE_MODEL, tier=2)
    except FrontierDispatchBlocked:
        return Probe("frontier_admission_refused", "negative", True, "tier-2 refused (inert)")
    return Probe("frontier_admission_refused", "negative", False, "tier-2 NOT refused!")


def probe_fallbacks_cross_no_boundary() -> Probe:
    """EXEC-02: the fallback map crosses no tier / privacy boundary."""
    violations = get_serving_catalog().fallback_violations()
    return Probe(
        "fallbacks_cross_no_boundary",
        "negative",
        not violations,
        "clean" if not violations else "; ".join(violations),
    )


ENFORCEMENT_PROBES = [
    probe_sglang_uncertified_refused,
    probe_local_only_refuses_cloud,
    probe_unknown_alias_refused,
    probe_frontier_admission_refused,
    probe_fallbacks_cross_no_boundary,
]


# --------------------------------------------------------------------------
# Real completion for one cell (the matrix leg).
# --------------------------------------------------------------------------


def _run_cell_completion(cell: MatrixCell, *, timeout_sec: int) -> CellResult:
    """Resolve the route (fail-closed policy) then make a REAL completion call.

    Records the route receipt (proof the call reached the catalog-declared
    engine/tier), the response model echo, latency, and the extracted structured
    answer for the EXEC-08 equivalence reduction.
    """
    from lab.platform.litellm_client import lab_completion
    from lab.platform.route_policy import build_receipt

    res = CellResult(
        engine=cell.engine,
        tier=cell.tier,
        layer=cell.layer,
        gate_class=cell.gate_class,
        representative=cell.representative,
        members=list(cell.members),
        disposition="run",
    )
    model = cell.representative
    # Certified only for the certified local engines; SGLang stays uncertified so
    # its cell must be routed as a non-certified measurement (else policy refuses).
    ctx = WorkloadContext(actor=ACTOR, max_tier=cell.tier, certified=cell.certified)
    policy = RoutePolicy(max_tier=cell.tier, require_certified=cell.certified)
    try:
        cat = get_serving_catalog()
        decision = resolve_route(requested_model=model, context=ctx, policy=policy, catalog=cat)
        res.route_receipt = build_receipt(
            decision, context=ctx, policy=policy, catalog_source=str(cat.source_path)
        ).as_dict()
    except (RoutePolicyViolation, ServingCatalogError) as exc:
        res.status = "refused"
        res.detail = f"route refused before dispatch: {exc}"
        return res

    try:
        t0 = time.monotonic()
        data = lab_completion(
            model=model,
            messages=[{"role": "user", "content": EQUIV_PROMPT}],
            actor=ACTOR,
            purpose="exec-fabric-cert equivalence",
            temperature=0.0,
            # Reasoning models (gpt-oss, deepseek-v3.1) spend tokens on a
            # reasoning channel before the final answer channel; a tight budget
            # truncates before `content` is emitted (empty content -> no answer).
            # Give enough headroom that the final channel lands, and still fall
            # back to reasoning_content below for models that never fill content.
            max_tokens=2048,
            seed=7,
            timeout_sec=timeout_sec,
            workload=ctx,
            policy=policy,
        )
        res.elapsed_ms = int((time.monotonic() - t0) * 1000)
    except Exception as exc:  # record any dispatch failure as a cell error
        res.status = "error"
        res.detail = f"{type(exc).__name__}: {exc}"
        return res

    choices = data.get("choices") or []
    message = choices[0].get("message", {}) if choices else {}
    content = message.get("content")
    res.response_model = str(data.get("model") or "")
    # Prefer the answer channel; fall back to the reasoning channel for reasoning
    # models that leave `content` empty (answer stated only inside reasoning).
    res.answer = extract_integer(content)
    if res.answer is None:
        res.answer = extract_integer(message.get("reasoning_content"))
    # "Reached the right engine": the call succeeded through the route whose
    # receipt records this cell's engine/tier. A non-2xx would have raised above.
    res.reached_engine = bool(choices)
    res.status = "ran"
    res.detail = f"answer={res.answer} model_echo={res.response_model}"
    return res


# --------------------------------------------------------------------------
# Driver.
# --------------------------------------------------------------------------


def run(
    *,
    stub: bool,
    timeout_sec: int,
    offline: bool = False,
    gpu: bool = False,
    paid: bool = False,
) -> Certificate:
    from lab.platform.exp_persistence import ExpRun

    # CLI flags OR the env flags: the dispatched child inherits neither the
    # caller's inline env nor pueue's, so an explicit --gpu / --paid on the
    # command line is the robust authorization; LAB_EXEC_FABRIC_* still works
    # for a hand run.
    gpu_ok = gpu or _flag("LAB_EXEC_FABRIC_GPU")
    paid_ok = paid or _flag("LAB_EXEC_FABRIC_PAID")
    cat = get_serving_catalog()
    cells = build_matrix(cat)

    cert = Certificate(
        generated_at=datetime.now(UTC).isoformat(),
        mode=("offline" if offline else "stub") if stub else "real",
        gpu_authorized=gpu_ok and not stub,
        paid_authorized=paid_ok and not stub,
        catalog_source=str(cat.source_path),
    )

    cell_results: list[CellResult] = []
    probe_results: list[Probe] = []

    total = len(cells) + len(ENFORCEMENT_PROBES)
    with ExpRun(
        exp_slug="EX-E-execution-fabric-cert",
        out_dir=RUN_DIR,
        run_label=cert.mode,
        params={"stub": stub, "offline": offline, "gpu_ok": gpu_ok, "paid_ok": paid_ok},
        total_cells=total,
        # Gated cells carry no error and reset the streak; a transport streak
        # here means the proxy is down — bail early rather than burn the matrix.
        fast_bail_transport=4,
    ) as run_ctx:
        # --- Matrix cells (no-skip) ---
        for cell in cells:
            disp = cell_disposition(cell, stub=stub, gpu_ok=gpu_ok, paid_ok=paid_ok)
            if disp == "run" and offline:
                res = _resolve_only_cell(cell)
            elif disp == "run":
                res = _run_cell_completion(cell, timeout_sec=timeout_sec)
                res.disposition = "run"
            else:
                res = CellResult(
                    engine=cell.engine,
                    tier=cell.tier,
                    layer=cell.layer,
                    gate_class=cell.gate_class,
                    representative=cell.representative,
                    members=list(cell.members),
                    disposition=disp,
                    status="gated",
                    detail=_gate_reason(disp),
                )
            cell_results.append(res)
            run_ctx.record_cell(
                {
                    "task_slug": f"{cell.engine}/tier{cell.tier}",
                    "status": res.status,
                    "verified": res.status == "ran" and res.reached_engine,
                    "elapsed_ms": res.elapsed_ms,
                    "error": res.detail if res.status == "error" else None,
                    "cell": asdict(res),
                }
            )

        # --- Enforcement negative probes (real code path) ---
        for fn in ENFORCEMENT_PROBES:
            probe = fn()
            probe_results.append(probe)
            run_ctx.record_cell(
                {
                    "task_slug": f"probe/{probe.name}",
                    "status": "ran" if probe.passed else "error",
                    "verified": probe.passed,
                    "error": None if probe.passed else probe.detail,
                    "probe": asdict(probe),
                }
            )

        _finalize(cert, cells, cell_results, probe_results)
        run_ctx.write_final(asdict(cert))
        run_ctx.set_tag("exec_fabric_cert_overall", cert.overall_status)

    return cert


def _resolve_only_cell(cell: MatrixCell) -> CellResult:
    """Offline plumbing: resolve the route (fail-closed policy, real code path)
    but DEFER the live HTTP dispatch.

    Used by ``--stub --offline`` so the driver's orchestration + route plumbing
    is exercised on the LIVE catalog without loading a model onto a contended
    GPU. The deferred leg is scheduled for GPU-free time.
    """
    from lab.platform.route_policy import build_receipt

    res = CellResult(
        engine=cell.engine,
        tier=cell.tier,
        layer=cell.layer,
        gate_class=cell.gate_class,
        representative=cell.representative,
        members=list(cell.members),
        disposition="run",
        status="deferred",
        detail="live dispatch deferred (--offline; GPU contended) — scheduled for GPU-free time",
    )
    ctx = WorkloadContext(actor=ACTOR, max_tier=cell.tier, certified=cell.certified)
    policy = RoutePolicy(max_tier=cell.tier, require_certified=cell.certified)
    try:
        cat = get_serving_catalog()
        decision = resolve_route(
            requested_model=cell.representative, context=ctx, policy=policy, catalog=cat
        )
        res.route_receipt = build_receipt(
            decision, context=ctx, policy=policy, catalog_source=str(cat.source_path)
        ).as_dict()
        res.reached_engine = False  # no live call — route resolved only
    except (RoutePolicyViolation, ServingCatalogError) as exc:
        res.status = "refused"
        res.detail = f"route refused before dispatch: {exc}"
    return res


def _gate_reason(disp: str) -> str:
    return {
        "gated_gpu": "VRAM-heavy local engine held behind LAB_EXEC_FABRIC_GPU=1 (GPU-free time)",
        "gated_paid": "tier-1 cloud held behind LAB_EXEC_FABRIC_PAID=1 (explicit paid auth)",
        "frontier_inert": "tier-2 frontier structurally inert; admission guard refuses it (EXEC-05)",
    }.get(disp, disp)


def _finalize(
    cert: Certificate,
    cells: list[MatrixCell],
    cell_results: list[CellResult],
    probe_results: list[Probe],
) -> None:
    cert.cells = [asdict(r) for r in cell_results]
    cert.probes = [asdict(p) for p in probe_results]

    # Matrix completeness: every catalog (engine,tier) cell is present with an
    # explicit disposition; no cell errored; every DISPATCHED cell reached its
    # engine. A cell that was deferred (--offline) or gated is not a failure —
    # but if nothing actually dispatched, the matrix is PARTIAL, not PASS.
    covered = {(r.engine, r.tier) for r in cell_results}
    expected = {(c.engine, c.tier) for c in cells}
    dispatched = [r for r in cell_results if r.status == "ran"]
    errored = [r for r in cell_results if r.status == "error"]
    complete = covered == expected
    all_reached = all(r.reached_engine for r in dispatched)
    if not complete or errored or not all_reached:
        cert.matrix_status = "FAIL"
    elif dispatched:
        cert.matrix_status = "PASS"
    else:
        # only gated/deferred cells — plumbing verified, no live dispatch yet.
        cert.matrix_status = "PARTIAL"

    cert.enforcement_status = "PASS" if all(p.passed for p in probe_results) else "FAIL"

    # Cross-tier equivalence over the cells that actually ran (EXEC-08).
    extracted = {f"{r.engine}/tier{r.tier}": r.answer for r in dispatched}
    report = equivalence_report(extracted, reference=EQUIV_REFERENCE, tolerance=0)
    cert.equivalence = report.as_dict()
    if report.n_tiers < 2:
        cert.equivalence_status = "PARTIAL"  # single-tier (stub) — not cross-tier
    else:
        cert.equivalence_status = "PASS" if report.equivalent else "FAIL"

    # Overall: enforcement must PASS and nothing may have errored. A PARTIAL
    # matrix (offline/gated) or PARTIAL equivalence (single-tier) yields an
    # honest PARTIAL, not PASS; a real >=2-tier equivalence FAIL is a FAIL.
    statuses = {cert.matrix_status, cert.equivalence_status}
    if cert.enforcement_status != "PASS" or "FAIL" in statuses:
        cert.overall_status = "FAIL"
    elif "PARTIAL" in statuses:
        cert.overall_status = "PARTIAL"
    else:
        cert.overall_status = "PASS"


def write_artifacts(cert: Certificate) -> None:
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    JSON_ARTIFACT.write_text(json.dumps(asdict(cert), indent=2) + "\n")
    lines = [
        "# Execution Fabric certification (EX-E)",
        "",
        f"- Generated: `{cert.generated_at}`",
        f"- Mode: `{cert.mode}` (gpu_authorized={cert.gpu_authorized}, "
        f"paid_authorized={cert.paid_authorized})",
        f"- Catalog: `{cert.catalog_source}`",
        f"- **Overall: {cert.overall_status}**",
        f"- Matrix (no-skip engine/tier): {cert.matrix_status}",
        f"- Enforcement (negative probes): {cert.enforcement_status}",
        f"- Cross-tier equivalence (EXEC-08): {cert.equivalence_status}",
        "",
        "## Engine/tier matrix",
        "",
        "| engine | tier | layer | gate | disposition | status | reached | answer | rep |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for c in cert.cells:
        lines.append(
            f"| {c['engine']} | {c['tier']} | {c['layer']} | {c['gate_class']} | "
            f"{c['disposition']} | {c['status']} | {'yes' if c['reached_engine'] else '-'} | "
            f"{c['answer']} | `{c['representative']}` |"
        )
    lines += ["", "## Enforcement probes", "", "| probe | passed | detail |", "|---|---|---|"]
    for p in cert.probes:
        lines.append(f"| {p['name']} | {'PASS' if p['passed'] else 'FAIL'} | {p['detail']} |")
    eq = cert.equivalence
    lines += [
        "",
        "## Cross-tier equivalence (EXEC-08)",
        "",
        f"- Reference: `{eq.get('reference')}` tolerance `{eq.get('tolerance')}`",
        f"- Tiers with an answer: `{eq.get('n_tiers')}`",
        f"- Per-cell answers: `{eq.get('per_cell')}`",
        f"- Verdict: {cert.equivalence_status} — {eq.get('note')}",
        "",
    ]
    MD_ARTIFACT.write_text("\n".join(lines))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--stub",
        action="store_true",
        help="Structural mode: enforcement probes + the real tier-0 leg only; "
        "never touches VRAM-heavy or paid routes.",
    )
    ap.add_argument(
        "--offline",
        action="store_true",
        help="With --stub: resolve every route on the LIVE catalog but DEFER all "
        "live HTTP dispatch (safe under GPU contention — no model is loaded).",
    )
    ap.add_argument(
        "--gpu",
        action="store_true",
        help="Authorize the VRAM-heavy local engines (llama-swap, SGLang). "
        "Equivalent to LAB_EXEC_FABRIC_GPU=1; use this on the dispatched command "
        "line since the pueued child does not inherit inline env.",
    )
    ap.add_argument(
        "--paid",
        action="store_true",
        help="Authorize tier-1 cloud (paid) routes. Equivalent to "
        "LAB_EXEC_FABRIC_PAID=1; the ADR-026 spend gate still applies per call.",
    )
    ap.add_argument(
        "--timeout-sec",
        type=int,
        default=420,
        # A cold GPU engine that must be swapped in (llama-swap evicts the prior
        # model, then SGLang spawns its container, loads weights, and captures the
        # CUDA graph) can take 3-4 min before its first token. 180s truncated that
        # as a ReadTimeout; 420s covers the worst-case swap-in. It is a ceiling —
        # warm/fast engines still return immediately.
        help="Per-completion timeout (generous to cover a cold GPU-engine swap-in).",
    )
    ap.add_argument(
        "--mem-cap-mb",
        type=int,
        default=0,
        help="Cap the driver process address space (RLIMIT_AS) in MiB (0=off). "
        "Model memory lives in the ollama/llama-swap servers, not this process, "
        "so a few GiB is ample; pass e.g. 4096 in the scheduled GPU dispatch.",
    )
    args = ap.parse_args()

    if args.mem_cap_mb > 0:
        cap = args.mem_cap_mb * 1024 * 1024
        _soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        new_hard = cap if hard == resource.RLIM_INFINITY else min(cap, hard)
        resource.setrlimit(resource.RLIMIT_AS, (cap, new_hard))

    stub = args.stub or args.offline
    cert = run(
        stub=stub,
        timeout_sec=args.timeout_sec,
        offline=args.offline,
        gpu=args.gpu,
        paid=args.paid,
    )
    write_artifacts(cert)
    print(
        f"overall={cert.overall_status} matrix={cert.matrix_status} "
        f"enforcement={cert.enforcement_status} equivalence={cert.equivalence_status}"
    )
    print(f"artifacts: {JSON_ARTIFACT} {MD_ARTIFACT}")
    # Non-zero only when enforcement or matrix genuinely fails. A stub run whose
    # equivalence is PARTIAL (single-tier) is an expected, honest outcome.
    return 0 if cert.overall_status in ("PASS", "PARTIAL") else 1


if __name__ == "__main__":
    raise SystemExit(main())
