#!/usr/bin/env python3
"""EXP-068 dispatch driver - Holo2-8B quantization ladder on ScreenSpot-v2.

Pre-registration (the contract): ``docs/exp/EXP-068-holo2-quant-ladder-screenspot.md``.

A single dispatchable job that runs BOTH quant lanes sequentially so the
harness / dataset / prompt are provably identical across the ladder:

  for lane in [Q8_0, Q4_K_M]:                       # pre-registered rung order
    1. wait_for_gpu_free(...)                        # Q8 needs sole occupancy (~10.5 GB)
    2. start llama-server (lane GGUF + f16 mmproj held CONSTANT) - poll /health
    3. run the full ScreenSpot-v2 eval (1272 samples) wrapped in ExpRun
    4. tear the server down before the next lane (try/finally)

The vision projector (``Holo2-8B.mmproj-f16.gguf``) is held constant across
BOTH lanes - this is the pre-registered ablation control (see pre-reg sec Method).
Do NOT substitute the Q8 mmproj for the Q8 lane.

Scoring / prompt / parse are REUSED verbatim from the offline harness at
``/data/lab/grounding/eval_screenspot.py`` (H Company official localization
prompt, JSON {x,y} 0-1000, resize-independent point-in-bbox, <think>-strip).
Decoding is greedy (temperature 0.0) - deterministic, so per-reg the
uncertainty is item-level bootstrap over the 1272 benchmark items, not seeds.

ADR-039 containerization: N/A - tool-less VLM eval (no run_agent, no
shell_exec/python_eval/fs_write). No CONTAINER_SPEC.

Dispatch (parent does this after review):
  ~/scripts/lab-dispatch scripts/exp068_holo2_quant_ladder.py --lane q8_0,q4_km
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# HF cache lives on /data (re-downloadable); set before `datasets` touches it.
os.environ.setdefault("HF_HOME", "/data/cache/hf")

# --- Reuse the offline grounding harness verbatim (prompt/parse/score) ------
# The harness lives outside the lab package tree; add it to sys.path and import
# the load-bearing helpers rather than reimplementing them. The prompt MUST
# stay byte-identical to the official cookbook and scoring MUST stay
# point-in-bbox - importing guarantees that.
GROUNDING_DIR = "/data/lab/grounding"
if GROUNDING_DIR not in sys.path:
    sys.path.insert(0, GROUNDING_DIR)

import eval_screenspot as harness  # type: ignore[import-not-found]  # noqa: E402

# Pin the exact reused surface so a rename in the harness fails loudly here.
holo2_user_text = harness.holo2_user_text  # official prompt (byte-identical)
parse_click = harness.parse_click  # <think>-strip + JSON/Click fallbacks
platform_of = harness.platform_of  # source -> mobile/desktop/web
normalize_bbox = harness.normalize_bbox  # bbox -> normalized xyxy fractions
image_to_data_url = harness.image_to_data_url  # PIL -> PNG data URL
query_one = harness.query_one  # OpenAI-compatible call w/ retries


# --- Lane definitions -------------------------------------------------------

MODELS_DIR = "/data/lab/grounding/models"
# Vision projector held CONSTANT across lanes (pre-registered control).
MMPROJ_F16 = f"{MODELS_DIR}/Holo2-8B.mmproj-f16.gguf"
LLAMA_SERVER = "/home/user/.local/bin/llama-server"


@dataclass(frozen=True)
class Lane:
    key: str  # cli token
    gguf: str  # LLM weight GGUF
    alias: str  # -a alias / model name sent to the endpoint
    approx_vram_mb: int  # for logging / lease sanity
    ngl: int  # LLM layers on GPU (99 = all)
    mmproj_on_gpu: bool  # False -> --no-mmproj-offload (vision tower on CPU)


# 12 GB VRAM fit. Q4_K_M fits fully on GPU with the f16 vision tower (ngl 99,
# mmproj on GPU) — 0 image failures in the smoke. Q8_0 (LLM ~7.7 GB) + the f16
# mmproj on GPU at ngl 99 does NOT fit: ~189 MiB free, and the per-image CLIP
# compute buffer OOMs on high-res GUI shots. An earlier fix ran the vision tower
# on CPU (--no-mmproj-offload) with ngl 99 — it fit, but CPU vision encoding of
# large images (2637-token desktop screenshots) is ~30-90 s/cell while 24 cores
# sit idle. Faster fix: keep the f16 vision tower on GPU (fast) and offload the
# LLM to the idle CPU (ngl 16 → ~20 of 36 layers on CPU). At ngl 16 the Q8 LLM
# on GPU is ~3.4 GB, leaving ~5.7 GB for the transient CLIP buffer (vs the
# ~1.8 GB that still OOMed at ngl 28) — large images fit. Both device/ngl moves
# are numerically neutral (same logits) → H1/H2/H3 unaffected; the CONTROL that
# must stay fixed is mmproj *precision* (f16 on both lanes), which it does.
LANES: dict[str, Lane] = {
    "q8_0": Lane(
        key="q8_0",
        gguf=f"{MODELS_DIR}/Holo2-8B.Q8_0.gguf",
        alias="holo2-8b-q8",
        approx_vram_mb=10_500,
        ngl=16,  # ~20 of 36 LLM layers on idle CPU; frees ~5.7 GB for GPU CLIP buffer
        mmproj_on_gpu=True,  # f16 vision tower on GPU (fast on large images)
    ),
    "q4_km": Lane(
        key="q4_km",
        gguf=f"{MODELS_DIR}/Holo2-8B.Q4_K_M.gguf",
        alias="holo2-8b-q4km",
        approx_vram_mb=6_000,
        ngl=99,
        mmproj_on_gpu=True,
    ),
}

# Pilot summary field shape to mirror (per-reg sec Statistics): overall,
# icon/text split, per-platform, platform-by-type.
SUMMARY_GROUP_ORDER = [
    "overall",
    "type:icon",
    "type:text",
    "platform:mobile",
    "platform:desktop",
    "platform:web",
]


# --- llama-server lifecycle -------------------------------------------------


def _health_ok(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
            if resp.status != 200:
                return False
            body = json.loads(resp.read().decode("utf-8") or "{}")
            # Newer builds return {"status": "ok"}; treat any 200 as ready.
            return body.get("status", "ok") in ("ok", "no slot available")
    except (urllib.error.URLError, OSError, ValueError):
        return False


def start_server(lane: Lane, *, port: int, ctx: int, seed: int) -> subprocess.Popen[bytes]:
    """Start llama-server for ``lane`` with the f16 mmproj held constant.

    Returns the Popen handle; caller MUST tear it down in a finally block.
    """
    cmd = [
        LLAMA_SERVER,
        "-m",
        lane.gguf,
        "--mmproj",
        MMPROJ_F16,  # held constant across lanes - the control
        "-ngl",
        str(lane.ngl),
        "-c",
        str(ctx),
        "--port",
        str(port),
        "--host",
        "127.0.0.1",
        "--jinja",  # Qwen3-VL chat template incl. <think>
        "--parallel",
        "1",  # single slot => full n_ctx per request. Default (4 slots) splits
        # the 4096 ctx into 1024-cell slots, and large GUI-screenshot prompts
        # (up to ~2637 tokens incl. image) overflow a 1024 slot -> "failed to
        # find a memory slot for batch". The driver sends requests serially, so
        # parallel slots buy nothing and only shrink the per-request budget.
        "--seed",
        str(seed),
        "-a",
        lane.alias,
    ]
    if not lane.mmproj_on_gpu:
        # Run the f16 vision tower on CPU RAM so the Q8 LLM + per-image CLIP
        # buffer fit in 12 GB. Numerically neutral (same f16 weights); precision
        # (the control) is unchanged, only the device.
        cmd.append("--no-mmproj-offload")
    print(f"[serve] {lane.key}: {' '.join(cmd)}", flush=True)
    # start_new_session so we can signal the whole process group on teardown.
    proc = subprocess.Popen(cmd, start_new_session=True)
    return proc


def wait_for_health(proc: subprocess.Popen[bytes], *, port: int, timeout_s: float) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"llama-server exited early with code {proc.returncode}")
        if _health_ok(port):
            print(f"[serve] health ok on :{port}", flush=True)
            return
        time.sleep(2.0)
    raise TimeoutError(f"llama-server did not become healthy on :{port} within {timeout_s}s")


def teardown_server(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None:
        return
    if proc.poll() is not None:
        return
    print("[serve] tearing down llama-server", flush=True)
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        proc.terminate()
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
        proc.wait(timeout=10)


# --- Scoring (point-in-bbox, identical to harness) --------------------------


@dataclass
class CellOutcome:
    idx: int
    source: str
    platform: str
    data_type: str
    pred_x: float | None
    pred_y: float | None
    hit: bool
    error: str
    raw_tail: str
    latency_s: float


def score_sample(
    bbox_xyxy: tuple[float, float, float, float], raw: str
) -> tuple[float | None, float | None, bool, str]:
    """Parse + point-in-bbox score, identical to the harness core.

    Returns (pred_x_0_1000, pred_y_0_1000, hit, error).
    """
    pt = parse_click(raw)
    if pt is None:
        return None, None, False, "parse_failure"
    px = max(0.0, min(1000.0, pt[0]))
    py = max(0.0, min(1000.0, pt[1]))
    fx, fy = px / 1000.0, py / 1000.0
    x1, y1, x2, y2 = bbox_xyxy
    hit = (x1 <= fx <= x2) and (y1 <= fy <= y2)
    return px, py, hit, ""


# --- Aggregation + bootstrap ------------------------------------------------


def summarize(outcomes: list[CellOutcome]) -> dict[str, Any]:
    """Overall + type:icon/text + per-platform + platform/type accuracy,
    mirroring the pilot summary_q4km.json field shape."""
    groups: dict[str, list[CellOutcome]] = defaultdict(list)
    for o in outcomes:
        groups["overall"].append(o)
        groups[f"type:{o.data_type}"].append(o)
        groups[f"platform:{o.platform}"].append(o)
        groups[f"{o.platform}/{o.data_type}"].append(o)

    def acc(rs: list[CellOutcome]) -> float:
        return (sum(r.hit for r in rs) / len(rs)) if rs else float("nan")

    return {
        "n": len(outcomes),
        "parse_failures": sum(o.error == "parse_failure" for o in outcomes),
        "request_failures": sum(o.error.startswith("request_failure") for o in outcomes),
        "accuracy": {k: round(acc(v), 4) for k, v in sorted(groups.items())},
        "counts": {k: len(v) for k, v in sorted(groups.items())},
    }


def _bootstrap_ci(
    hits: list[int], *, b: int, rng: Any, lo: float = 2.5, hi: float = 97.5
) -> tuple[float, float, float]:
    """Percentile bootstrap CI for the mean of a 0/1 array."""
    import numpy as np

    arr = np.asarray(hits, dtype=np.float64)
    n = len(arr)
    if n == 0:
        return (float("nan"), float("nan"), float("nan"))
    idx = rng.integers(0, n, size=(b, n))
    means = arr[idx].mean(axis=1)
    return (float(arr.mean()), float(np.percentile(means, lo)), float(np.percentile(means, hi)))


def compute_per_rung_bootstrap(outcomes: list[CellOutcome], *, b: int, seed: int) -> dict[str, Any]:
    import numpy as np

    rng = np.random.default_rng(seed)
    out: dict[str, Any] = {"B": b}
    subsets = {
        "overall": outcomes,
        "type:icon": [o for o in outcomes if o.data_type == "icon"],
        "type:text": [o for o in outcomes if o.data_type == "text"],
    }
    for name, rs in subsets.items():
        est, ci_lo, ci_hi = _bootstrap_ci([int(o.hit) for o in rs], b=b, rng=rng)
        out[name] = {"acc": round(est, 4), "ci95": [round(ci_lo, 4), round(ci_hi, 4)], "n": len(rs)}
    return out


def compute_paired_bootstrap(
    hits_by_idx: dict[str, dict[int, CellOutcome]], *, b: int, seed: int
) -> dict[str, Any] | None:
    """Paired bootstrap for H2 (Q8-Q4 overall delta) and H3
    (icon-delta minus text-delta), resampling the shared sample-index set.

    Returns None unless BOTH lanes ran on the same index set.
    """
    import numpy as np

    if "q8_0" not in hits_by_idx or "q4_km" not in hits_by_idx:
        return None
    q8 = hits_by_idx["q8_0"]
    q4 = hits_by_idx["q4_km"]
    common = sorted(set(q8) & set(q4))
    if not common:
        return None

    idx_arr = np.asarray(common)
    q8_hit = np.asarray([int(q8[i].hit) for i in common], dtype=np.float64)
    q4_hit = np.asarray([int(q4[i].hit) for i in common], dtype=np.float64)
    is_icon = np.asarray([q8[i].data_type == "icon" for i in common])
    is_text = np.asarray([q8[i].data_type == "text" for i in common])

    rng = np.random.default_rng(seed)
    n = len(common)
    deltas = np.empty(b, dtype=np.float64)
    diff_of_deltas = np.empty(b, dtype=np.float64)
    for k in range(b):
        take = rng.integers(0, n, size=n)
        s_q8 = q8_hit[take]
        s_q4 = q4_hit[take]
        s_icon = is_icon[take]
        s_text = is_text[take]
        deltas[k] = s_q8.mean() - s_q4.mean()
        icon_delta = (s_q8[s_icon].mean() - s_q4[s_icon].mean()) if s_icon.any() else 0.0
        text_delta = (s_q8[s_text].mean() - s_q4[s_text].mean()) if s_text.any() else 0.0
        diff_of_deltas[k] = icon_delta - text_delta

    overall_delta = float(q8_hit.mean() - q4_hit.mean())
    icon_delta_pt = float(q8_hit[is_icon].mean() - q4_hit[is_icon].mean())
    text_delta_pt = float(q8_hit[is_text].mean() - q4_hit[is_text].mean())

    return {
        "B": b,
        "n_common": int(n),
        "note": "delta = acc(Q8) - acc(Q4); positive = Q4 worse (H2 direction)",
        "h2_overall_delta": {
            "point": round(overall_delta, 4),
            "ci95": [
                round(float(np.percentile(deltas, 2.5)), 4),
                round(float(np.percentile(deltas, 97.5)), 4),
            ],
            "gate_upper_le_0.02": bool(float(np.percentile(deltas, 97.5)) <= 0.02),
        },
        "h3_icon_minus_text_delta": {
            "icon_delta_point": round(icon_delta_pt, 4),
            "text_delta_point": round(text_delta_pt, 4),
            "diff_point": round(icon_delta_pt - text_delta_pt, 4),
            "ci95": [
                round(float(np.percentile(diff_of_deltas, 2.5)), 4),
                round(float(np.percentile(diff_of_deltas, 97.5)), 4),
            ],
            "gate_lower_gt_0": bool(float(np.percentile(diff_of_deltas, 2.5)) > 0.0),
        },
        "_idx_span": [int(idx_arr.min()), int(idx_arr.max())],
    }


# --- Per-lane eval loop -----------------------------------------------------


def run_lane_eval(
    lane: Lane,
    *,
    dataset: Any,
    indices: list[int],
    client: Any,
    args: argparse.Namespace,
    bar: Any,
    bar_offset: int,
    server_build: str,
) -> tuple[list[CellOutcome], dict[str, Any]]:
    """Run the full ScreenSpot-v2 eval for one lane, wrapped in its OWN ExpRun
    (one MLflow run + trace file per lane). Returns (outcomes, summary)."""
    from lab.platform.exp_persistence import ExpRun

    out_dir = Path(args.out)
    params = {
        "lane": lane.key,
        "gguf": os.path.basename(lane.gguf),
        "mmproj": os.path.basename(MMPROJ_F16),  # control - f16 for BOTH lanes
        "alias": lane.alias,
        "n": len(indices),
        "temperature": args.temperature,  # 0.0 greedy - persisted (pilot gap fix)
        "max_tokens": args.max_tokens,
        "seed": args.seed,
        "ctx": args.ctx,
        "ngl": lane.ngl,
        "mmproj_on_gpu": lane.mmproj_on_gpu,  # Q8 runs f16 vision tower on CPU (VRAM fit)
        "dataset": args.dataset,
        "split": args.split,
        "bbox_format": args.bbox_format,
        "bootstrap_B": args.bootstrap_B,
        "concurrency": 1,
        "dry_run": args.dry_run,
        "llama_server_build": server_build,
        "pre_reg": "docs/exp/EXP-068-holo2-quant-ladder-screenspot.md",
    }

    outcomes: list[CellOutcome] = []
    exp_run = ExpRun(
        exp_slug="EXP-068",
        out_dir=out_dir,
        run_label=f"{lane.key} {len(indices)} samples",
        params=params,
    )
    with exp_run:
        exp_run.set_tag("primary_layer", "local")
        exp_run.set_tag("precision_rung", lane.key)
        t0 = time.monotonic()
        for done, i in enumerate(indices, start=1):
            row = dataset[i]
            img = row[args.image_col]
            instruction = row[args.instruction_col]
            source = str(row.get(args.source_col, "unknown"))
            data_type = str(row.get(args.type_col, "unknown"))
            data_url, w, h = image_to_data_url(img)
            bbox = normalize_bbox(row[args.bbox_col], w, h, args.bbox_format)

            raw = ""
            latency = 0.0
            error = ""
            if args.dry_run:
                # Pipeline sanity: pretend the model clicked the bbox center
                # (expect acc=1.0). Proves ExpRun/Job/scoring wiring end-to-end
                # without a served model.
                cx = (bbox[0] + bbox[2]) / 2 * 1000
                cy = (bbox[1] + bbox[3]) / 2 * 1000
                raw = json.dumps({"x": round(cx), "y": round(cy)})
            else:
                try:
                    raw, latency = query_one(
                        client,
                        lane.alias,
                        data_url,
                        instruction,
                        args.max_tokens,
                        args.temperature,
                    )
                except Exception as exc:
                    error = f"request_failure: {exc}"

            if error:
                px = py = None
                hit = False
            else:
                px, py, hit, error = score_sample(bbox, raw)

            outcome = CellOutcome(
                idx=i,
                source=source,
                platform=platform_of(source),
                data_type=data_type,
                pred_x=px,
                pred_y=py,
                hit=hit,
                error=error,
                raw_tail=raw[-300:].replace("\n", "\\n"),
                latency_s=latency,
            )
            outcomes.append(outcome)

            exp_run.record_cell(
                {
                    "task_slug": f"ssv2-{i}",
                    "sample_id": i,
                    "category": data_type,
                    "platform": outcome.platform,
                    "type": data_type,
                    "predicted": {"x": px, "y": py},
                    "gold_bbox": list(bbox),
                    "hit": hit,
                    "verified": hit,  # ExpRun logs verified_rate == accuracy to MLflow
                    "status": error or "ok",
                    "error": error,
                    "raw_output_tail": outcome.raw_tail,
                    "latency_ms": round(latency * 1000, 1),
                    "lane": lane.key,
                }
            )

            running_acc = sum(o.hit for o in outcomes) / len(outcomes)
            bar.update(
                bar_offset + done,
                message=f"{lane.key} {done}/{len(indices)} acc={running_acc:.3f}",
            )

        summary = summarize(outcomes)
        summary["lane"] = lane.key
        summary["params"] = params
        summary["bootstrap"] = compute_per_rung_bootstrap(
            outcomes, b=args.bootstrap_B, seed=args.seed
        )
        summary["wall_seconds"] = round(time.monotonic() - t0, 1)
        exp_run.write_final_to(out_dir / f"summary_{lane.key}.json", summary)
        exp_run.log_metric("accuracy_overall", summary["accuracy"].get("overall", float("nan")))

    print(f"\n== EXP-068 {lane.key} on {args.dataset} ({len(outcomes)} samples) ==", flush=True)
    for k in SUMMARY_GROUP_ORDER:
        if k in summary["accuracy"]:
            print(
                f"  {k:<20} n={summary['counts'].get(k, 0):<5} acc={summary['accuracy'][k]:.4f}",
                flush=True,
            )
    print(
        f"  parse_failures={summary['parse_failures']} "
        f"request_failures={summary['request_failures']}",
        flush=True,
    )
    return outcomes, summary


# --- Orchestration ----------------------------------------------------------


def _server_build_string() -> str:
    try:
        out = subprocess.run(
            [LLAMA_SERVER, "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        return (
            (out.stderr or out.stdout).strip().splitlines()[0]
            if (out.stderr or out.stdout)
            else "unknown"
        )
    except Exception:
        return "unknown"


def run(args: argparse.Namespace) -> int:
    from lab.platform.labjobs import Job

    lane_keys = [k.strip() for k in args.lane.split(",") if k.strip()]
    for k in lane_keys:
        if k not in LANES:
            print(f"unknown lane '{k}'; valid: {list(LANES)}", file=sys.stderr)
            return 2

    # Load the dataset ONCE - identical inputs across lanes (pre-reg sec Held-fixed).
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

    server_build = "dry-run" if args.dry_run else _server_build_string()

    total_cells = n_eval * len(lane_keys)
    job = Job(f"EXP-068 Holo2 quant ladder: {','.join(lane_keys)} x {n_eval} ScreenSpot-v2")
    hits_by_idx: dict[str, dict[int, CellOutcome]] = {}
    lane_summaries: dict[str, Any] = {}

    with job:
        bar = job.bar("samples", total=total_cells)
        client = None
        if not args.dry_run:
            from openai import OpenAI

        bar_offset = 0
        for lane_key in lane_keys:
            lane = LANES[lane_key]
            proc: subprocess.Popen[bytes] | None = None
            try:
                if not args.dry_run:
                    # GPU lease - Q8 (~10.5 GB) must be the sole occupant.
                    from lab.platform.gpu_probe import current_gpu_use_mb, wait_for_gpu_free

                    print(
                        f"[gpu] lane {lane_key} needs ~{lane.approx_vram_mb} MB; "
                        f"waiting for GPU free (used={current_gpu_use_mb()} MB)",
                        flush=True,
                    )
                    if not wait_for_gpu_free(
                        threshold_mb=args.gpu_free_threshold_mb,
                        timeout_sec=args.gpu_wait_sec,
                    ):
                        print(
                            f"[gpu] GPU still busy after {args.gpu_wait_sec}s - aborting lane {lane_key}",
                            file=sys.stderr,
                            flush=True,
                        )
                        return 3

                    proc = start_server(lane, port=args.port, ctx=args.ctx, seed=args.seed)
                    wait_for_health(proc, port=args.port, timeout_s=args.serve_timeout)
                    from openai import OpenAI

                    client = OpenAI(
                        base_url=f"http://127.0.0.1:{args.port}/v1",
                        api_key="sk-no-key",
                        timeout=args.timeout,
                    )

                outcomes, summary = run_lane_eval(
                    lane,
                    dataset=dataset,
                    indices=indices,
                    client=client,
                    args=args,
                    bar=bar,
                    bar_offset=bar_offset,
                    server_build=server_build,
                )
                hits_by_idx[lane_key] = {o.idx: o for o in outcomes}
                lane_summaries[lane_key] = summary
            finally:
                teardown_server(proc)
            bar_offset += n_eval

    # Paired bootstrap across lanes (H2 + H3) - only if both lanes ran.
    paired = compute_paired_bootstrap(hits_by_idx, b=args.bootstrap_B, seed=args.seed)
    ladder = {
        "exp_slug": "EXP-068",
        "pre_reg": "docs/exp/EXP-068-holo2-quant-ladder-screenspot.md",
        "lanes": lane_keys,
        "n_eval": n_eval,
        "per_lane": {k: lane_summaries[k]["accuracy"] for k in lane_summaries},
        "per_lane_bootstrap": {k: lane_summaries[k]["bootstrap"] for k in lane_summaries},
        "paired_bootstrap": paired,
        "dry_run": args.dry_run,
    }
    ladder_path = Path(args.out) / "ladder_summary.json"
    ladder_path.parent.mkdir(parents=True, exist_ok=True)
    ladder_path.write_text(json.dumps(ladder, indent=2, sort_keys=True))
    print(f"\n[ladder] wrote {ladder_path}", flush=True)
    if paired:
        print(f"[H2] Q8-Q4 overall delta {paired['h2_overall_delta']}", flush=True)
        print(f"[H3] icon-minus-text delta {paired['h3_icon_minus_text_delta']}", flush=True)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--lane",
        default="q8_0,q4_km",
        help="comma list in run order (default: pre-reg rung order q8_0,q4_km)",
    )
    p.add_argument(
        "--limit", type=int, default=0, help="evaluate only first N samples (0=full 1272)"
    )
    p.add_argument(
        "--bootstrap-B",
        type=int,
        default=5000,
        help="bootstrap resamples (pre-reg target 5000, floor 1000)",
    )
    p.add_argument("--out", default="analysis/EXP-068", help="output dir (lab convention)")
    p.add_argument("--port", type=int, default=8089)
    # 4096 fits the Q8_0 lane on the 12 GB 3080 Ti (Q8 model ~8 GB + f16 mmproj
    # + KV cache); 16384 OOM-aborts llama-server at load for Q8. ScreenSpot
    # prompts are <=~2215 tokens (image-dependent) and Holo2's grounding output
    # is short, so 4096 neither truncates nor changes accuracy. Held constant
    # across BOTH lanes so only weight precision varies (pre-reg ablation control).
    p.add_argument("--ctx", type=int, default=4096)
    p.add_argument("--max-tokens", type=int, default=4096, help="Holo2 is a thinking model")
    p.add_argument("--temperature", type=float, default=0.0, help="greedy - deterministic")
    p.add_argument("--seed", type=int, default=0, help="llama-server --seed (moot at temp 0)")
    p.add_argument("--timeout", type=float, default=300.0, help="per-request timeout")
    p.add_argument("--serve-timeout", type=float, default=300.0, help="model-load health timeout")
    p.add_argument(
        "--gpu-free-threshold-mb",
        type=int,
        default=2000,
        help="GPU considered free below this many MB used",
    )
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
        help="no server/GPU: score bbox centers (pipeline sanity, expect acc=1.0)",
    )
    return p


def main() -> int:
    return run(build_parser().parse_args())


if __name__ == "__main__":
    sys.exit(main())
