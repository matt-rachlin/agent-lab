#!/usr/bin/env python3
"""EXP-070 dispatch driver - Holo2-8B quantization ladder on ScreenSpot-v2, clean re-run.

Pre-registration (the contract): ``docs/exp/EXP-070-holo2-quant-ladder-rerun.md``.

Re-runs the EXP-068 ladder (Q8_0 then Q4_K_M) with error handling fixed so the
reproduction is a clean, pre-registered result. EXP-068's three gates failed only
because a 2-4% infra image/request error floor was charged to the model as misses
(see F-045). EXP-070 promotes F-045's post-hoc errors-excluded reanalysis to the
pre-registered PRIMARY metric.

The serving + eval + scoring logic is REUSED verbatim from the proven EXP-068
driver (``scripts/exp068_holo2_quant_ladder.py``) - Lane config (Q8 at ngl 16,
--parallel 1, f16 mmproj on GPU), start_server / wait_for_health / teardown_server,
the harness prompt/parse/score. EXP-068's driver is left untouched so it stays
reproducible. The EXP-070 changes layered on top:

  1. Bounded per-image retry-until-success (default 5 driver-level attempts +
     exponential backoff) around the full request. A sample becomes a MODEL
     result only once its image is served.
  2. Outcome classification: status in {ok, infra_failure}. infra_failure =
     image never served after the retry budget (or unrecoverable request error);
     hit is None; NOT counted as a model miss. A served sample with a wrong (or
     unparseable) prediction is a normal miss (status=ok, hit=False).
  3. Two metrics: accuracy_excl = hits / served (status=ok) is the PRE-REGISTERED
     PRIMARY (bootstrap CIs + H1/H2/H3 computed on this); accuracy_incl = hits /
     all (infra=miss) is SECONDARY/robustness. Both per lane + per breakdown.
  4. Per-cell trace fields: status, retry_count, served, alongside
     sample_id/type/platform/predicted/gold_bbox/hit.
  5. Kill criterion: unrecovered infra-failure rate >= 1% on a lane sets
     kill_criterion_tripped in the summary + prints a loud WARNING (run still
     completes). Target < 1%.
  6. Hypothesis gates (all errors-excluded): H1 = Q8 acc_excl CI CONTAINS card
     0.932; H2 = paired Q8-Q4 acc_excl delta CI CONTAINS 0 (pre-registered NULL);
     H3 = icon-text diff-of-deltas CI CONTAINS 0 (pre-registered NULL).

Decoding is greedy (temperature 0.0) - deterministic; per-reg the uncertainty is
item-level bootstrap (B=5000) over the benchmark items, not seeds.

ADR-039 containerization: N/A - tool-less VLM eval (no run_agent, no
shell_exec/python_eval/fs_write). No CONTAINER_SPEC.

Dispatch (parent does this after review):
  ~/scripts/lab-dispatch scripts/exp070_holo2_quant_ladder_rerun.py --lane q8_0,q4_km
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# HF cache lives on /data (re-downloadable); set before `datasets` touches it.
os.environ.setdefault("HF_HOME", "/data/cache/hf")

# --- Reuse the proven EXP-068 driver (serving + harness surface) ------------
# EXP-068's driver holds the GPU-vision serving config (Q8 at ngl 16, --parallel
# 1, f16 mmproj on GPU) validated by the actual EXP-068 run, plus the harness
# reuse (official prompt, <think>-strip parse, point-in-bbox score). Import it
# by path (it is a script, not a package) and layer EXP-070's error handling on
# top. EXP-068's file is NOT modified.
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import exp068_holo2_quant_ladder as e68  # type: ignore[import-not-found]  # noqa: E402

Lane = e68.Lane
LANES = e68.LANES
MMPROJ_F16 = e68.MMPROJ_F16
SUMMARY_GROUP_ORDER = e68.SUMMARY_GROUP_ORDER

# External published bf16 reference anchor (Holo2-8B model card, ScreenSpot-v2).
CARD_REF = 0.932
# Kill-criterion target (pre-reg): unrecovered infra-failure rate below this.
KILL_INFRA_RATE = 0.01
# Retry backoff (seconds) between driver-level attempts: base * 2**attempt, capped.
BACKOFF_BASE = 1.0
BACKOFF_CAP = 10.0


# --- Outcome type -----------------------------------------------------------


@dataclass
class Cell:
    idx: int
    source: str
    platform: str
    data_type: str
    pred_x: float | None
    pred_y: float | None
    hit: bool | None  # None iff status == infra_failure (not a model miss)
    status: str  # "ok" | "infra_failure"
    served: bool  # image processed + a response obtained
    retry_count: int  # driver-level retries used (0 = first attempt served)
    error: str
    raw_tail: str
    latency_s: float


# --- Bounded retry-until-success --------------------------------------------


def query_with_retry(
    client: Any,
    lane: Any,
    data_url: str,
    instruction: str,
    *,
    max_retries: int,
    max_tokens: int,
    temperature: float,
) -> tuple[str | None, float, int, str]:
    """Re-issue the full request up to ``max_retries`` times with exponential
    backoff. ``query_one`` is called with ``retries=0`` so each driver attempt is
    a single request and the driver owns the retry budget (clean "N attempts"
    semantics matching the pre-reg).

    Returns ``(raw_or_None, latency_s, retry_count, last_error)``. ``raw`` is
    None iff every attempt failed (-> infra_failure). ``retry_count`` is the
    number of retries used (0 = served on the first attempt; ``max_retries`` =
    never served).
    """
    last_err = ""
    for attempt in range(max_retries):
        try:
            raw, latency = e68.query_one(
                client, lane.alias, data_url, instruction, max_tokens, temperature, retries=0
            )
            return raw, latency, attempt, ""
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            if attempt < max_retries - 1:
                time.sleep(min(BACKOFF_BASE * (2**attempt), BACKOFF_CAP))
    return None, 0.0, max_retries, last_err


# --- Aggregation: errors-excluded (primary) + errors-included (secondary) ----


def _groups(cells: list[Cell]) -> dict[str, list[Cell]]:
    g: dict[str, list[Cell]] = defaultdict(list)
    for c in cells:
        g["overall"].append(c)
        g[f"type:{c.data_type}"].append(c)
        g[f"platform:{c.platform}"].append(c)
        g[f"{c.platform}/{c.data_type}"].append(c)
    return g


def summarize(cells: list[Cell]) -> dict[str, Any]:
    """Both metrics per group. accuracy_excl (PRIMARY) over served (status=ok)
    cells; accuracy_incl (SECONDARY) over all cells with infra_failure=miss."""
    served = [c for c in cells if c.status == "ok"]
    infra = [c for c in cells if c.status == "infra_failure"]
    parse_fail = sum(1 for c in served if c.error == "parse_failure")

    g_served = _groups(served)
    g_all = _groups(cells)

    def acc_excl(rs: list[Cell]) -> float:
        return (sum(1 for c in rs if c.hit) / len(rs)) if rs else float("nan")

    def acc_incl(rs: list[Cell]) -> float:
        # c.hit is None for infra -> falsy -> counted as a miss in the denominator.
        return (sum(1 for c in rs if c.hit) / len(rs)) if rs else float("nan")

    n_total = len(cells)
    infra_rate = (len(infra) / n_total) if n_total else 0.0
    retries_used = [c.retry_count for c in cells]
    recovered = sum(1 for c in cells if c.status == "ok" and c.retry_count > 0)

    return {
        "n_total": n_total,
        "n_served": len(served),
        "n_infra_failure": len(infra),
        "infra_failure_rate": round(infra_rate, 4),
        "parse_failures_served": parse_fail,
        "recovered_by_retry": recovered,
        "max_retry_count_used": max(retries_used) if retries_used else 0,
        "kill_criterion_tripped": bool(infra_rate >= KILL_INFRA_RATE),
        "kill_criterion_threshold": KILL_INFRA_RATE,
        "accuracy_excl": {k: round(acc_excl(v), 4) for k, v in sorted(g_served.items())},
        "accuracy_incl": {k: round(acc_incl(v), 4) for k, v in sorted(g_all.items())},
        "counts_served": {k: len(v) for k, v in sorted(g_served.items())},
        "counts_all": {k: len(v) for k, v in sorted(g_all.items())},
    }


def compute_per_rung_ee(cells: list[Cell], *, b: int, seed: int) -> dict[str, Any]:
    """Item-level bootstrap CI on errors-excluded accuracy over served cells."""
    import numpy as np

    served = [c for c in cells if c.status == "ok"]
    rng = np.random.default_rng(seed)
    out: dict[str, Any] = {"B": b, "n_served": len(served), "metric": "accuracy_excl"}
    subsets = {
        "overall": served,
        "type:icon": [c for c in served if c.data_type == "icon"],
        "type:text": [c for c in served if c.data_type == "text"],
    }
    for name, rs in subsets.items():
        est, lo, hi = e68._bootstrap_ci([int(bool(c.hit)) for c in rs], b=b, rng=rng)
        out[name] = {"acc_excl": round(est, 4), "ci95": [round(lo, 4), round(hi, 4)], "n": len(rs)}
    return out


def compute_paired_ee(
    served_by_idx: dict[str, dict[int, Cell]], *, b: int, seed: int
) -> dict[str, Any] | None:
    """Paired bootstrap (errors-excluded) over sample indices served in BOTH
    lanes. H2 = Q8-Q4 delta CI; H3 = icon-text difference-of-deltas CI. Both are
    pre-registered NULLs: CI-contains-0 = PASS, CI-excludes-0 = REFUTED."""
    import numpy as np

    if "q8_0" not in served_by_idx or "q4_km" not in served_by_idx:
        return None
    q8 = served_by_idx["q8_0"]
    q4 = served_by_idx["q4_km"]
    common = sorted(set(q8) & set(q4))
    if not common:
        return None

    q8h = np.asarray([int(bool(q8[i].hit)) for i in common], dtype=np.float64)
    q4h = np.asarray([int(bool(q4[i].hit)) for i in common], dtype=np.float64)
    is_icon = np.asarray([q8[i].data_type == "icon" for i in common])
    is_text = np.asarray([q8[i].data_type == "text" for i in common])

    rng = np.random.default_rng(seed)
    n = len(common)
    deltas = np.empty(b, dtype=np.float64)
    dod = np.empty(b, dtype=np.float64)
    for k in range(b):
        take = rng.integers(0, n, size=n)
        s8, s4 = q8h[take], q4h[take]
        si, st = is_icon[take], is_text[take]
        deltas[k] = s8.mean() - s4.mean()
        icon_d = (s8[si].mean() - s4[si].mean()) if si.any() else 0.0
        text_d = (s8[st].mean() - s4[st].mean()) if st.any() else 0.0
        dod[k] = icon_d - text_d

    d_lo, d_hi = (float(x) for x in np.percentile(deltas, [2.5, 97.5]))
    dod_lo, dod_hi = (float(x) for x in np.percentile(dod, [2.5, 97.5]))
    overall_delta = float(q8h.mean() - q4h.mean())
    icon_delta = float(q8h[is_icon].mean() - q4h[is_icon].mean()) if is_icon.any() else float("nan")
    text_delta = float(q8h[is_text].mean() - q4h[is_text].mean()) if is_text.any() else float("nan")

    return {
        "B": b,
        "n_common_served": n,
        "metric": "accuracy_excl (errors-excluded)",
        "note": (
            "delta = acc_excl(Q8) - acc_excl(Q4); H2/H3 are PRE-REGISTERED NULLS: "
            "CI-contains-0 = PASS (flat ladder / no differential), CI-excludes-0 = REFUTED."
        ),
        "h2_overall_delta": {
            "point": round(overall_delta, 4),
            "ci95": [round(d_lo, 4), round(d_hi, 4)],
            "h2_pass_ci_contains_0": bool(d_lo <= 0.0 <= d_hi),
        },
        "h3_icon_minus_text": {
            "icon_delta": round(icon_delta, 4),
            "text_delta": round(text_delta, 4),
            "diff_point": round(icon_delta - text_delta, 4),
            "ci95": [round(dod_lo, 4), round(dod_hi, 4)],
            "h3_pass_ci_contains_0": bool(dod_lo <= 0.0 <= dod_hi),
        },
    }


# --- Per-lane eval loop -----------------------------------------------------


def run_lane_eval(
    lane: Any,
    *,
    dataset: Any,
    indices: list[int],
    client: Any,
    args: argparse.Namespace,
    bar: Any,
    bar_offset: int,
    server_build: str,
) -> tuple[list[Cell], dict[str, Any]]:
    """Run the full ScreenSpot-v2 eval for one lane, wrapped in its OWN ExpRun
    (one MLflow run + trace file per lane). Retry-until-success + outcome
    classification are applied per sample. Returns (cells, summary)."""
    from lab.platform.exp_persistence import ExpRun

    out_dir = Path(args.out)
    params = {
        "lane": lane.key,
        "gguf": os.path.basename(lane.gguf),
        "mmproj": os.path.basename(MMPROJ_F16),  # f16 control on BOTH lanes
        "alias": lane.alias,
        "ngl": lane.ngl,
        "mmproj_on_gpu": lane.mmproj_on_gpu,
        "n": len(indices),
        "temperature": args.temperature,  # 0.0 greedy - persisted
        "max_tokens": args.max_tokens,
        "seed": args.seed,
        "ctx": args.ctx,
        "max_retries": args.max_retries,  # retry budget (pre-reg error-handling change)
        "backoff": f"exponential base={BACKOFF_BASE}s cap={BACKOFF_CAP}s",
        "dataset": args.dataset,
        "split": args.split,
        "bbox_format": args.bbox_format,
        "bootstrap_B": args.bootstrap_B,
        "concurrency": 1,
        "dry_run": args.dry_run,
        "llama_server_build": server_build,
        "card_ref": CARD_REF,
        "primary_metric": "accuracy_excl (errors-excluded, hits/served)",
        "secondary_metric": "accuracy_incl (errors-as-misses)",
        "kill_infra_rate_target": KILL_INFRA_RATE,
        "pre_reg": "docs/exp/EXP-070-holo2-quant-ladder-rerun.md",
        "supersedes": "docs/exp/EXP-068-holo2-quant-ladder-screenspot.md",
    }

    cells: list[Cell] = []
    exp_run = ExpRun(
        exp_slug="EXP-070",
        out_dir=out_dir,
        run_label=f"{lane.key} {len(indices)} samples (errors-excluded primary)",
        params=params,
    )
    with exp_run:
        exp_run.set_tag("primary_layer", "local")
        exp_run.set_tag("precision_rung", lane.key)
        exp_run.set_tag("primary_metric", "accuracy_excl")
        t0 = time.monotonic()
        for done, i in enumerate(indices, start=1):
            row = dataset[i]
            img = row[args.image_col]
            instruction = row[args.instruction_col]
            source = str(row.get(args.source_col, "unknown"))
            data_type = str(row.get(args.type_col, "unknown"))
            data_url, w, h = e68.image_to_data_url(img)
            bbox = e68.normalize_bbox(row[args.bbox_col], w, h, args.bbox_format)

            raw: str | None
            if args.dry_run:
                # Pipeline sanity: click the bbox center (expect acc_excl=1.0),
                # always served, no retries. Proves ExpRun/Job/scoring wiring.
                cx = (bbox[0] + bbox[2]) / 2 * 1000
                cy = (bbox[1] + bbox[3]) / 2 * 1000
                raw = json.dumps({"x": round(cx), "y": round(cy)})
                latency, retry_count, req_err = 0.0, 0, ""
            else:
                raw, latency, retry_count, req_err = query_with_retry(
                    client,
                    lane,
                    data_url,
                    instruction,
                    max_retries=args.max_retries,
                    max_tokens=args.max_tokens,
                    temperature=args.temperature,
                )

            if raw is None:
                # Never served after the retry budget (or unrecoverable request
                # error) -> infra_failure, NOT a model miss. hit is None.
                cell = Cell(
                    idx=i,
                    source=source,
                    platform=e68.platform_of(source),
                    data_type=data_type,
                    pred_x=None,
                    pred_y=None,
                    hit=None,
                    status="infra_failure",
                    served=False,
                    retry_count=retry_count,
                    error=req_err or "infra_failure",
                    raw_tail="",
                    latency_s=latency,
                )
            else:
                px, py, hit, score_err = e68.score_sample(bbox, raw)
                cell = Cell(
                    idx=i,
                    source=source,
                    platform=e68.platform_of(source),
                    data_type=data_type,
                    pred_x=px,
                    pred_y=py,
                    hit=hit,
                    status="ok",
                    served=True,
                    retry_count=retry_count,
                    error=score_err,
                    raw_tail=raw[-300:].replace("\n", "\\n"),
                    latency_s=latency,
                )
            cells.append(cell)

            exp_run.record_cell(
                {
                    "task_slug": f"ssv2-{i}",
                    "sample_id": i,
                    "category": data_type,
                    "platform": cell.platform,
                    "type": data_type,
                    "predicted": {"x": cell.pred_x, "y": cell.pred_y},
                    "gold_bbox": list(bbox),
                    "hit": cell.hit,  # None for infra_failure
                    "served": cell.served,
                    "status": cell.status,  # ok | infra_failure
                    "retry_count": cell.retry_count,
                    "verified": bool(cell.hit),  # ExpRun running metric (infra -> False)
                    "error": cell.error,
                    "raw_output_tail": cell.raw_tail,
                    "latency_ms": round(latency * 1000, 1),
                    "lane": lane.key,
                }
            )

            served_so_far = [c for c in cells if c.status == "ok"]
            acc_ee = (
                (sum(1 for c in served_so_far if c.hit) / len(served_so_far))
                if served_so_far
                else 0.0
            )
            n_infra = sum(1 for c in cells if c.status == "infra_failure")
            bar.update(
                bar_offset + done,
                message=(f"{lane.key} {done}/{len(indices)} acc_excl={acc_ee:.3f} infra={n_infra}"),
            )

        summary = summarize(cells)
        summary["lane"] = lane.key
        summary["params"] = params
        summary["bootstrap"] = compute_per_rung_ee(cells, b=args.bootstrap_B, seed=args.seed)
        # H1 verdict (this lane, if Q8): errors-excluded overall CI contains card.
        overall_ci = summary["bootstrap"]["overall"]["ci95"]
        summary["h1_ci_contains_card"] = bool(overall_ci[0] <= CARD_REF <= overall_ci[1])
        summary["card_ref"] = CARD_REF
        summary["wall_seconds"] = round(time.monotonic() - t0, 1)
        exp_run.write_final_to(out_dir / f"summary_{lane.key}.json", summary)
        exp_run.log_metric(
            "accuracy_excl_overall", summary["accuracy_excl"].get("overall", float("nan"))
        )
        exp_run.log_metric(
            "accuracy_incl_overall", summary["accuracy_incl"].get("overall", float("nan"))
        )
        exp_run.log_metric("infra_failure_rate", summary["infra_failure_rate"])

    _print_lane_summary(lane, args, summary)
    return cells, summary


def _print_lane_summary(lane: Any, args: argparse.Namespace, summary: dict[str, Any]) -> None:
    print(
        f"\n== EXP-070 {lane.key} on {args.dataset} ({summary['n_total']} samples) ==", flush=True
    )
    print(
        f"  served={summary['n_served']} infra_failure={summary['n_infra_failure']} "
        f"(rate={summary['infra_failure_rate']:.4f}) recovered_by_retry={summary['recovered_by_retry']} "
        f"parse_failures={summary['parse_failures_served']}",
        flush=True,
    )
    print("  PRIMARY accuracy_excl (hits/served):", flush=True)
    for k in SUMMARY_GROUP_ORDER:
        if k in summary["accuracy_excl"]:
            print(
                f"    {k:<18} n={summary['counts_served'].get(k, 0):<5} "
                f"acc_excl={summary['accuracy_excl'][k]:.4f} "
                f"acc_incl={summary['accuracy_incl'].get(k, float('nan')):.4f}",
                flush=True,
            )
    if summary["kill_criterion_tripped"]:
        print(
            f"\n  *** WARNING: KILL CRITERION TRIPPED - {lane.key} unrecovered infra-failure "
            f"rate {summary['infra_failure_rate']:.4f} >= target {KILL_INFRA_RATE} ***\n"
            f"  *** The <1% error floor was NOT met; primary-metric denominator adjustment "
            f"is larger than intended. Results still written - inspect before shipping. ***",
            flush=True,
        )


# --- Orchestration ----------------------------------------------------------


def run(args: argparse.Namespace) -> int:
    from lab.platform.labjobs import Job

    lane_keys = [k.strip() for k in args.lane.split(",") if k.strip()]
    for k in lane_keys:
        if k not in LANES:
            print(f"unknown lane '{k}'; valid: {list(LANES)}", file=sys.stderr)
            return 2

    # Load the dataset ONCE - identical inputs across lanes (pre-reg Held-fixed).
    from datasets import load_dataset

    print(
        f"[data] load_dataset({args.dataset}, split={args.split}) HF_HOME={os.environ.get('HF_HOME')}",
        flush=True,
    )
    dataset = load_dataset(args.dataset, split=args.split)
    n_total = len(dataset)
    n_eval = min(args.limit, n_total) if args.limit else n_total
    indices = list(range(n_eval))
    print(f"[data] rows={n_total} evaluating={n_eval}", flush=True)

    server_build = "dry-run" if args.dry_run else e68._server_build_string()

    total_cells = n_eval * len(lane_keys)
    job = Job(
        f"EXP-070 Holo2 quant re-run: {','.join(lane_keys)} x {n_eval} ScreenSpot-v2 (errors-excl)"
    )
    served_by_idx: dict[str, dict[int, Cell]] = {}
    lane_summaries: dict[str, Any] = {}

    with job:
        bar = job.bar("samples", total=total_cells)
        client = None
        bar_offset = 0
        for lane_key in lane_keys:
            lane = LANES[lane_key]
            proc = None
            try:
                if not args.dry_run:
                    from lab.platform.gpu_probe import current_gpu_use_mb, wait_for_gpu_free

                    print(
                        f"[gpu] lane {lane_key} needs ~{lane.approx_vram_mb} MB; waiting for GPU free "
                        f"(used={current_gpu_use_mb()} MB)",
                        flush=True,
                    )
                    if not wait_for_gpu_free(
                        threshold_mb=args.gpu_free_threshold_mb, timeout_sec=args.gpu_wait_sec
                    ):
                        print(
                            f"[gpu] GPU still busy after {args.gpu_wait_sec}s - aborting lane {lane_key}",
                            file=sys.stderr,
                            flush=True,
                        )
                        return 3

                    proc = e68.start_server(lane, port=args.port, ctx=args.ctx, seed=args.seed)
                    e68.wait_for_health(proc, port=args.port, timeout_s=args.serve_timeout)
                    from openai import OpenAI

                    client = OpenAI(
                        base_url=f"http://127.0.0.1:{args.port}/v1",
                        api_key="sk-no-key",
                        timeout=args.timeout,
                    )

                cells, summary = run_lane_eval(
                    lane,
                    dataset=dataset,
                    indices=indices,
                    client=client,
                    args=args,
                    bar=bar,
                    bar_offset=bar_offset,
                    server_build=server_build,
                )
                served_by_idx[lane_key] = {c.idx: c for c in cells if c.status == "ok"}
                lane_summaries[lane_key] = summary
            finally:
                e68.teardown_server(proc)
            bar_offset += n_eval

    paired = compute_paired_ee(served_by_idx, b=args.bootstrap_B, seed=args.seed)

    q8 = lane_summaries.get("q8_0")
    h1_pass = bool(q8 and q8.get("h1_ci_contains_card"))
    any_kill = any(s.get("kill_criterion_tripped") for s in lane_summaries.values())

    ladder = {
        "exp_slug": "EXP-070",
        "pre_reg": "docs/exp/EXP-070-holo2-quant-ladder-rerun.md",
        "supersedes_gates_of": "EXP-068",
        "primary_metric": "accuracy_excl (errors-excluded, hits/served)",
        "secondary_metric": "accuracy_incl (errors-as-misses)",
        "card_ref": CARD_REF,
        "lanes": lane_keys,
        "n_eval": n_eval,
        "dry_run": args.dry_run,
        "kill_criterion_tripped_any_lane": any_kill,
        "per_lane_infra": {
            k: {
                "n_served": lane_summaries[k]["n_served"],
                "n_infra_failure": lane_summaries[k]["n_infra_failure"],
                "infra_failure_rate": lane_summaries[k]["infra_failure_rate"],
                "kill_criterion_tripped": lane_summaries[k]["kill_criterion_tripped"],
                "recovered_by_retry": lane_summaries[k]["recovered_by_retry"],
            }
            for k in lane_summaries
        },
        "per_lane_accuracy_excl": {k: lane_summaries[k]["accuracy_excl"] for k in lane_summaries},
        "per_lane_accuracy_incl": {k: lane_summaries[k]["accuracy_incl"] for k in lane_summaries},
        "per_lane_bootstrap_ee": {k: lane_summaries[k]["bootstrap"] for k in lane_summaries},
        "paired_bootstrap_ee": paired,
        "hypotheses": {
            "H1_reproduction": {
                "test": "Q8 accuracy_excl 95% CI CONTAINS card 0.932",
                "q8_overall_acc_excl": (q8["accuracy_excl"].get("overall") if q8 else None),
                "q8_overall_ci95": (q8["bootstrap"]["overall"]["ci95"] if q8 else None),
                "pass": h1_pass,
            },
            "H2_quant_null": {
                "test": "paired Q8-Q4 accuracy_excl delta CI CONTAINS 0 (PRE-REGISTERED NULL)",
                "note": "CI-excludes-0 would REFUTE the flat-ladder claim (real precision effect).",
                "pass": (paired["h2_overall_delta"]["h2_pass_ci_contains_0"] if paired else None),
                "detail": (paired["h2_overall_delta"] if paired else None),
            },
            "H3_localization_null": {
                "test": "icon-text diff-of-deltas CI CONTAINS 0 (PRE-REGISTERED NULL)",
                "note": "CI-excludes-0 would REFUTE the no-differential-degradation claim.",
                "pass": (paired["h3_icon_minus_text"]["h3_pass_ci_contains_0"] if paired else None),
                "detail": (paired["h3_icon_minus_text"] if paired else None),
            },
        },
    }
    ladder_path = Path(args.out) / "ladder_summary.json"
    ladder_path.parent.mkdir(parents=True, exist_ok=True)
    ladder_path.write_text(json.dumps(ladder, indent=2, sort_keys=True))
    print(f"\n[ladder] wrote {ladder_path}", flush=True)
    print(f"[H1] Q8 acc_excl CI contains card {CARD_REF}: {h1_pass}", flush=True)
    if paired:
        print(
            f"[H2] NULL (CI contains 0) pass={paired['h2_overall_delta']['h2_pass_ci_contains_0']} "
            f"{paired['h2_overall_delta']['ci95']}",
            flush=True,
        )
        print(
            f"[H3] NULL (CI contains 0) pass={paired['h3_icon_minus_text']['h3_pass_ci_contains_0']} "
            f"{paired['h3_icon_minus_text']['ci95']}",
            flush=True,
        )
    if any_kill:
        print(
            "[KILL] *** kill criterion tripped on >=1 lane - see ladder_summary.json ***",
            flush=True,
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--lane",
        default="q8_0,q4_km",
        help="comma list in run order (default: q8_0,q4_km; Q5 dropped - not on disk)",
    )
    p.add_argument(
        "--limit", type=int, default=0, help="evaluate only first N samples (0=full 1272)"
    )
    p.add_argument(
        "--bootstrap-B", type=int, default=5000, help="bootstrap resamples (pre-reg B=5000)"
    )
    p.add_argument("--out", default="analysis/EXP-070", help="output dir (lab convention)")
    p.add_argument(
        "--max-retries",
        type=int,
        default=5,
        help="driver-level retry-until-success budget per image (pre-reg ~5)",
    )
    p.add_argument("--port", type=int, default=8089)
    # ctx must fit the largest ScreenSpot-v2 prompt (image tokens + text; ~5700
    # seen) with room for generation; 8192 gives headroom. max_tokens is BOUNDED
    # low on purpose: at ngl 16 the LLM generates on the CPU, so an unbounded
    # (16384-ctx) budget let a single runaway thinking trace grind for 20-30 min
    # per cell (EXP-068 was fast only because ctx=4096 accidentally capped it).
    # Grounding answers are short; 1536 caps rare runaways without truncating
    # normal outputs.
    p.add_argument("--ctx", type=int, default=8192)
    p.add_argument("--max-tokens", type=int, default=1536, help="bounded: CPU-gen at ngl 16")
    p.add_argument("--temperature", type=float, default=0.0, help="greedy - deterministic")
    p.add_argument("--seed", type=int, default=0, help="llama-server --seed (moot at temp 0)")
    p.add_argument("--timeout", type=float, default=300.0, help="per-request timeout")
    p.add_argument("--serve-timeout", type=float, default=300.0, help="model-load health timeout")
    p.add_argument("--gpu-free-threshold-mb", type=int, default=2000)
    p.add_argument("--gpu-wait-sec", type=float, default=1800.0)
    p.add_argument("--dataset", default="HongxinLi/ScreenSpot_v2")
    p.add_argument("--split", default="test")
    p.add_argument("--image-col", default="image")
    p.add_argument("--instruction-col", default="instruction")
    p.add_argument("--bbox-col", default="bbox")
    p.add_argument("--type-col", default="data_type")
    p.add_argument("--source-col", default="data_source")
    p.add_argument(
        "--bbox-format", default="auto", choices=["auto", "norm-xyxy", "pixel-xyxy", "pixel-xywh"]
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="no server/GPU: score bbox centers (pipeline sanity, expect acc_excl=1.0)",
    )
    return p


def main() -> int:
    return run(build_parser().parse_args())


if __name__ == "__main__":
    sys.exit(main())
