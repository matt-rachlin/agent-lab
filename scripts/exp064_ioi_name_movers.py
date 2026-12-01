"""EXP-064 — causal reproduction of the IOI name-mover mechanism in gpt2-small.

Pre-reg: ``docs/exp/EXP-064-ioi-name-mover-causal-repro.md``.

For each IOI prompt (e.g. "When Mary and John went to the store, John gave a
drink to ___" → Mary) we measure the logit difference logit[IO] - logit[S]
at the final position under three conditions:

    clean            — no intervention
    name-mover ablated — zero heads {(9,9), (9,6), (10,0)}
    control ablated    — zero matched random heads {(0,3), (2,7), (4,1)}

H1 (primary): ablating name movers collapses the logit diff — mean(Δ_nm) > 0
    with bootstrap CI_lower > 0.
H2 (specificity, load-bearing): Δ_nm > Δ_ctrl with bootstrap
    CI_lower(Δ_nm - Δ_ctrl) > 0 (paired by prompt). H1 without H2 is just the
    M3 "ablation perturbs" smoke — H2 is what makes it a mechanistic claim.

Deterministic: gpt2 greedy forward on CPU, no sampling. The unit of variance
is the prompt set (ADR-054 §6), not RNG seeds.

Invariants (ADR-004 / lab): ExpRun wraps the per-prompt loop with record_cell;
labjobs Job + bar.update for visibility. No CONTAINER_SPEC — an interp probe
is not an agent (ADR-053 §3 / ADR-054 §5).
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "analysis" / "exp-064"
OUT_PATH = OUT_DIR / "ioi-result.json"
PRE_REG = "docs/exp/EXP-064-ioi-name-mover-causal-repro.md"

# Committed in the pre-reg — (layer, head) pairs.
NAME_MOVER_HEADS: list[tuple[int, int]] = [(9, 9), (9, 6), (10, 0)]
CONTROL_HEADS: list[tuple[int, int]] = [(0, 3), (2, 7), (4, 1)]

DATASET_SEED = 20260704
BOOTSTRAP_SEED = 20260704
DEFAULT_BOOTSTRAP_B = 5000
DEFAULT_N = 96

# Leading spaces: gpt2 tokenizes " Mary" as one token; filtered at runtime.
NAME_POOL: list[str] = [
    " John",
    " Mary",
    " Tom",
    " James",
    " Dan",
    " Paul",
    " Mark",
    " George",
    " Anna",
    " Kate",
    " Sarah",
    " Mike",
    " Sam",
    " Alex",
    " Emma",
    " Peter",
]
PLACES: list[str] = [" store", " park", " school", " office", " hospital", " restaurant"]
OBJECTS: list[str] = [" drink", " ring", " book", " ball", " gift", " note"]


def _single_token_names(model: Any, candidates: list[str]) -> list[str]:
    keep: list[str] = []
    for name in candidates:
        try:
            model.to_single_token(name)
        except Exception:
            continue
        keep.append(name)
    return keep


def _build_dataset(model: Any, n: int) -> list[dict[str, str]]:
    """Deterministic IOI prompt set, balanced across IO-first / IO-second."""
    names = _single_token_names(model, NAME_POOL)
    if len(names) < 2:
        raise SystemExit("need >=2 single-token names for gpt2")

    rng = random.Random(DATASET_SEED)
    rows: list[dict[str, str]] = []
    # Enumerate distinct ordered name pairs x place x object x two "who repeats".
    combos: list[tuple[str, str, str, str, int]] = []
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            for place in PLACES:
                for obj in OBJECTS:
                    for repeats in (0, 1):  # 0 => S is first name, 1 => S is second
                        combos.append((a, b, place, obj, repeats))
    rng.shuffle(combos)

    for a, b, place, obj, repeats in combos:
        if len(rows) >= n:
            break
        n1, n2 = a, b
        s_name = n1 if repeats == 0 else n2
        io_name = n2 if repeats == 0 else n1
        prompt = f"When{n1} and{n2} went to the{place},{s_name} gave a{obj} to"
        rows.append(
            {
                "prompt_id": f"ioi{len(rows):04d}",
                "order": "S_first" if repeats == 0 else "S_second",
                "prompt": prompt,
                "io_name": io_name,
                "s_name": s_name,
            }
        )
    return rows


def _head_interventions(heads: list[tuple[int, int]]) -> list[Any]:
    from lab.interp.hooks import head_ablation

    by_layer: dict[int, list[int]] = {}
    for layer, head in heads:
        by_layer.setdefault(layer, []).append(head)
    return [head_ablation(layer, hs) for layer, hs in sorted(by_layer.items())]


def _logit_diff(model: Any, logits: Any, io_id: int, s_id: int) -> float:
    last = logits[0, -1, :]
    return float((last[io_id] - last[s_id]).item())


def _bootstrap_ci(values: list[float], b: int, rng: random.Random) -> tuple[float, float, float]:
    n = len(values)
    if n == 0:
        return (float("nan"), float("nan"), float("nan"))
    boots = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(b))
    lo = boots[int(0.025 * b)]
    hi = boots[int(0.975 * b) - 1]
    return statistics.mean(values), lo, hi


def _verdict_h1(mean_nm: float, ci_lo_nm: float) -> str:
    if mean_nm > 0.0 and ci_lo_nm > 0.0:
        return "PASS"
    if mean_nm > 0.0:
        return "INCONCLUSIVE"
    return "FAIL"


def _verdict_h2(mean_diff: float, ci_lo_diff: float) -> str:
    if mean_diff > 0.0 and ci_lo_diff > 0.0:
        return "PASS"
    if mean_diff > 0.0:
        return "INCONCLUSIVE"
    return "FAIL"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=OUT_PATH)
    p.add_argument("--n", type=int, default=DEFAULT_N, help="number of IOI prompts")
    p.add_argument("--bootstrap-B", type=int, default=DEFAULT_BOOTSTRAP_B)
    p.add_argument("--device", default="cpu")
    p.add_argument("--smoke", action="store_true", help="n=8 for a quick end-to-end check")
    args = p.parse_args(argv)

    n = 8 if args.smoke else args.n
    args.out.parent.mkdir(parents=True, exist_ok=True)

    from lab.interp.hooks import install_activation_cache

    from lab.platform.exp_persistence import ExpRun
    from lab.platform.labjobs import Job

    nm_interventions = _head_interventions(NAME_MOVER_HEADS)
    ctrl_interventions = _head_interventions(CONTROL_HEADS)

    job = Job(f"EXP-064 IOI name-movers: n={n} gpt2/{args.device}")
    job.__enter__()
    bar = job.bar("prompts", total=n)

    exp_run = ExpRun(
        exp_slug="EXP-064",
        out_dir=args.out.parent,
        run_label=f"ioi n={n} gpt2/{args.device}",
        params={
            "model": "gpt2",
            "device": args.device,
            "n_prompts": n,
            "name_mover_heads": [list(h) for h in NAME_MOVER_HEADS],
            "control_heads": [list(h) for h in CONTROL_HEADS],
            "bootstrap_b": args.bootstrap_B,
            "dataset_seed": DATASET_SEED,
            "bootstrap_seed": BOOTSTRAP_SEED,
            "pre_reg": PRE_REG,
        },
    )

    t0 = time.monotonic()
    clean_diffs: list[float] = []
    delta_nm: list[float] = []
    delta_ctrl: list[float] = []

    with exp_run, install_activation_cache("gpt2", device=args.device) as handle:
        model = handle.model
        rows = _build_dataset(model, n)
        for i, row in enumerate(rows):
            io_id = model.to_single_token(row["io_name"])
            s_id = model.to_single_token(row["s_name"])
            prompt = row["prompt"]

            clean = _logit_diff(model, handle.logits(prompt), io_id, s_id)
            nm = _logit_diff(
                model, handle.run_with_intervention(prompt, nm_interventions), io_id, s_id
            )
            ctrl = _logit_diff(
                model, handle.run_with_intervention(prompt, ctrl_interventions), io_id, s_id
            )
            d_nm = clean - nm
            d_ctrl = clean - ctrl

            clean_diffs.append(clean)
            delta_nm.append(d_nm)
            delta_ctrl.append(d_ctrl)

            exp_run.record_cell(
                {
                    "task_slug": row["prompt_id"],
                    "category": row["order"],
                    "seed": 0,
                    "verified": bool(clean > 0.0),  # model does IOI on this prompt
                    "status": "ok",
                    "elapsed_ms": int(1000 * (time.monotonic() - t0)),
                    "logit_diff_clean": clean,
                    "logit_diff_nm_ablated": nm,
                    "logit_diff_ctrl_ablated": ctrl,
                    "delta_nm": d_nm,
                    "delta_ctrl": d_ctrl,
                }
            )
            bar.update(i + 1, message=f"{row['prompt_id']} clean={clean:.2f} dnm={d_nm:.2f}")

        wall = time.monotonic() - t0
        rng = random.Random(BOOTSTRAP_SEED)
        clean_mean, clean_lo, clean_hi = _bootstrap_ci(clean_diffs, args.bootstrap_B, rng)
        nm_mean, nm_lo, nm_hi = _bootstrap_ci(delta_nm, args.bootstrap_B, rng)
        ctrl_mean, ctrl_lo, ctrl_hi = _bootstrap_ci(delta_ctrl, args.bootstrap_B, rng)
        paired = [a - b for a, b in zip(delta_nm, delta_ctrl, strict=True)]
        diff_mean, diff_lo, diff_hi = _bootstrap_ci(paired, args.bootstrap_B, rng)

        h0_pass = clean_mean > 0.0
        h1 = _verdict_h1(nm_mean, nm_lo)
        h2 = _verdict_h2(diff_mean, diff_lo)
        overall = "PASS" if (h0_pass and h1 == "PASS" and h2 == "PASS") else "FAIL"

        payload: dict[str, Any] = {
            "pre_reg": PRE_REG,
            "model": "gpt2",
            "n_prompts": len(rows),
            "bootstrap_B": args.bootstrap_B,
            "wall_seconds": wall,
            "run_id": exp_run.run_id,
            "trace_path": str(exp_run.trace_path),
            "name_mover_heads": [list(h) for h in NAME_MOVER_HEADS],
            "control_heads": [list(h) for h in CONTROL_HEADS],
            "clean_logit_diff": {"mean": clean_mean, "ci_lo": clean_lo, "ci_hi": clean_hi},
            "delta_nm": {"mean": nm_mean, "ci_lo": nm_lo, "ci_hi": nm_hi},
            "delta_ctrl": {"mean": ctrl_mean, "ci_lo": ctrl_lo, "ci_hi": ctrl_hi},
            "delta_nm_minus_ctrl": {"mean": diff_mean, "ci_lo": diff_lo, "ci_hi": diff_hi},
            "h0_model_does_ioi": h0_pass,
            "h1_name_mover_ablation_verdict": h1,
            "h2_specificity_verdict": h2,
            "overall_verdict": overall,
        }
        exp_run.write_final_to(args.out, payload)
        exp_run.log_metric("clean_logit_diff_mean", clean_mean)
        exp_run.log_metric("delta_nm_mean", nm_mean)
        exp_run.log_metric("delta_nm_ci_lo", nm_lo)
        exp_run.log_metric("delta_nm_minus_ctrl_ci_lo", diff_lo)
        exp_run.set_tag("exp_slug", "EXP-064")
        exp_run.set_tag("h1_verdict", h1)
        exp_run.set_tag("h2_verdict", h2)
        exp_run.set_tag("overall_verdict", overall)

        print(
            f"[exp064] n={len(rows)} clean={clean_mean:.3f} "
            f"dnm={nm_mean:.3f} (CI_lo={nm_lo:.3f}) dctrl={ctrl_mean:.3f} "
            f"dnm-dctrl_CI_lo={diff_lo:.3f} | H0={h0_pass} H1={h1} H2={h2} => {overall}",
            file=sys.stderr,
        )

    job.log(f"H1={h1} H2={h2} overall={overall}")
    job.__exit__(None, None, None)
    print(json.dumps({"overall": overall, "h1": h1, "h2": h2}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
