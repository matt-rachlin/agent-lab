"""EXP-064b — frozen-backup path patch of the IOI name movers in gpt2-small.

Pre-reg: ``docs/exp/EXP-064b-ioi-name-mover-path-patch.md``.

EXP-064 found naive zero-ablation of the name movers removes only ~0.18 of a
~3.76 IO-S logit difference: backup name movers compensate (the Hydra
effect). This EXP freezes the downstream attention so backups cannot react,
then ablates -- revealing the name movers' DIRECT causal effect.

Per prompt: cache clean ``blocks.{L}.attn.hook_z`` for L in {9,10,11}; then
run with each of those layers' hook_z overwritten to its clean value (freeze
every head, incl. backups) AND the ablated heads zeroed. Read logits.

    Treatment: ablate name movers {(9,9),(9,6),(10,0)}  -> Delta_nm_dir
    Control:   ablate non-circuit heads {(9,4),(9,8),(10,9)} -> Delta_ctrl_dir

H1 (direct effect): mean(Delta_nm_dir) > 0, bootstrap CI_lo > 0, mean > 1.0.
H2 (specificity): Delta_nm_dir > Delta_ctrl_dir, paired CI_lo > 0.
PASS iff H1 and H2 -> meets the ADR-054 §2 causal-validation bar.

Deterministic (gpt2 greedy CPU, no sampling). Invariants: ExpRun + labjobs;
NO CONTAINER_SPEC (interp is not an agent, ADR-053 §3 / ADR-054 §5). Run with
`.venv-interp/bin/python` (`just interp-setup`).
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "analysis" / "exp-064b"
OUT_PATH = OUT_DIR / "ioi-path-patch-result.json"
PRE_REG = "docs/exp/EXP-064b-ioi-name-mover-path-patch.md"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from exp064_ioi_name_movers import (  # type: ignore[import-not-found]  # noqa: E402
    BOOTSTRAP_SEED,
    DEFAULT_BOOTSTRAP_B,
    NAME_MOVER_HEADS,
    _bootstrap_ci,
    _build_dataset,
    _logit_diff,
)

# Committed in the pre-reg.
FREEZE_LAYERS: tuple[int, ...] = (9, 10, 11)
CONTROL_HEADS_063B: list[tuple[int, int]] = [(9, 4), (9, 8), (10, 9)]
DEFAULT_N = 96


def _freeze_ablate(layer: int, clean_z: Any, ablate_heads: list[int]) -> tuple[str, Any]:
    """Intervention: overwrite this layer's hook_z with its clean value
    (freeze every head so backups cannot compensate), then zero the ablated
    heads. Returns a (hook_point, fn) Intervention tuple."""
    hook_point = f"blocks.{layer}.attn.hook_z"
    heads = list(ablate_heads)

    def _hook(activation: Any, hook: Any) -> Any:
        activation[:] = clean_z
        if heads:
            activation[:, :, heads, :] = 0.0
        return activation

    return (hook_point, _hook)


def _interventions_for(
    clean_cache: dict[str, Any], heads: list[tuple[int, int]]
) -> list[tuple[str, Any]]:
    ivs: list[tuple[str, Any]] = []
    for layer in FREEZE_LAYERS:
        clean_z = clean_cache[f"blocks.{layer}.attn.hook_z"]
        heads_at_layer = [h for (li, h) in heads if li == layer]
        ivs.append(_freeze_ablate(layer, clean_z, heads_at_layer))
    return ivs


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=OUT_PATH)
    p.add_argument("--n", type=int, default=DEFAULT_N)
    p.add_argument("--bootstrap-B", type=int, default=DEFAULT_BOOTSTRAP_B)
    p.add_argument("--device", default="cpu")
    p.add_argument("--smoke", action="store_true", help="n=8 quick check")
    args = p.parse_args(argv)

    n = 8 if args.smoke else args.n
    args.out.parent.mkdir(parents=True, exist_ok=True)

    from lab.interp.hooks import install_activation_cache

    from lab.platform.exp_persistence import ExpRun
    from lab.platform.labjobs import Job

    freeze_hooks = [f"blocks.{layer}.attn.hook_z" for layer in FREEZE_LAYERS]

    job = Job(f"EXP-064b IOI path-patch: n={n} gpt2/{args.device}")
    job.__enter__()
    bar = job.bar("prompts", total=n)

    exp_run = ExpRun(
        exp_slug="EXP-064b",
        out_dir=args.out.parent,
        run_label=f"ioi path-patch n={n} gpt2/{args.device}",
        params={
            "model": "gpt2",
            "device": args.device,
            "n_prompts": n,
            "freeze_layers": list(FREEZE_LAYERS),
            "name_mover_heads": [list(h) for h in NAME_MOVER_HEADS],
            "control_heads": [list(h) for h in CONTROL_HEADS_063B],
            "bootstrap_b": args.bootstrap_B,
            "pre_reg": PRE_REG,
        },
    )

    t0 = time.monotonic()
    clean_diffs: list[float] = []
    delta_nm: list[float] = []
    delta_ctrl: list[float] = []

    with (
        exp_run,
        install_activation_cache("gpt2", hook_points=freeze_hooks, device=args.device) as handle,
    ):
        model = handle.model
        rows = _build_dataset(model, n)
        for i, row in enumerate(rows):
            io_id = model.to_single_token(row["io_name"])
            s_id = model.to_single_token(row["s_name"])
            prompt = row["prompt"]

            clean_cache = handle.forward(prompt)
            clean = _logit_diff(model, handle.logits(prompt), io_id, s_id)
            nm = _logit_diff(
                model,
                handle.run_with_intervention(
                    prompt, _interventions_for(clean_cache, NAME_MOVER_HEADS)
                ),
                io_id,
                s_id,
            )
            ctrl = _logit_diff(
                model,
                handle.run_with_intervention(
                    prompt, _interventions_for(clean_cache, CONTROL_HEADS_063B)
                ),
                io_id,
                s_id,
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
                    "verified": bool(d_nm > d_ctrl),  # direct effect beats control
                    "status": "ok",
                    "elapsed_ms": int(1000 * (time.monotonic() - t0)),
                    "logit_diff_clean": clean,
                    "logit_diff_nm_frozen": nm,
                    "logit_diff_ctrl_frozen": ctrl,
                    "delta_nm_dir": d_nm,
                    "delta_ctrl_dir": d_ctrl,
                }
            )
            bar.update(i + 1, message=f"{row['prompt_id']} dnm_dir={d_nm:.2f}")

        wall = time.monotonic() - t0
        rng = random.Random(BOOTSTRAP_SEED)
        clean_mean, clean_lo, clean_hi = _bootstrap_ci(clean_diffs, args.bootstrap_B, rng)
        nm_mean, nm_lo, nm_hi = _bootstrap_ci(delta_nm, args.bootstrap_B, rng)
        ctrl_mean, ctrl_lo, ctrl_hi = _bootstrap_ci(delta_ctrl, args.bootstrap_B, rng)
        paired = [a - b for a, b in zip(delta_nm, delta_ctrl, strict=True)]
        diff_mean, diff_lo, diff_hi = _bootstrap_ci(paired, args.bootstrap_B, rng)

        h1 = "PASS" if (nm_mean > 1.0 and nm_lo > 0.0) else "FAIL"
        h2 = "PASS" if (diff_mean > 0.0 and diff_lo > 0.0) else "FAIL"
        overall = "PASS" if (h1 == "PASS" and h2 == "PASS") else "FAIL"

        payload: dict[str, Any] = {
            "pre_reg": PRE_REG,
            "model": "gpt2",
            "n_prompts": len(rows),
            "freeze_layers": list(FREEZE_LAYERS),
            "bootstrap_B": args.bootstrap_B,
            "wall_seconds": wall,
            "run_id": exp_run.run_id,
            "trace_path": str(exp_run.trace_path),
            "name_mover_heads": [list(h) for h in NAME_MOVER_HEADS],
            "control_heads": [list(h) for h in CONTROL_HEADS_063B],
            "clean_logit_diff": {"mean": clean_mean, "ci_lo": clean_lo, "ci_hi": clean_hi},
            "delta_nm_dir": {"mean": nm_mean, "ci_lo": nm_lo, "ci_hi": nm_hi},
            "delta_ctrl_dir": {"mean": ctrl_mean, "ci_lo": ctrl_lo, "ci_hi": ctrl_hi},
            "delta_nm_minus_ctrl": {"mean": diff_mean, "ci_lo": diff_lo, "ci_hi": diff_hi},
            "h1_direct_effect_verdict": h1,
            "h2_specificity_verdict": h2,
            "overall_verdict": overall,
        }
        exp_run.write_final_to(args.out, payload)
        exp_run.log_metric("delta_nm_dir_mean", nm_mean)
        exp_run.log_metric("delta_nm_dir_ci_lo", nm_lo)
        exp_run.log_metric("delta_nm_minus_ctrl_ci_lo", diff_lo)
        exp_run.set_tag("exp_slug", "EXP-064b")
        exp_run.set_tag("h1_verdict", h1)
        exp_run.set_tag("h2_verdict", h2)
        exp_run.set_tag("overall_verdict", overall)

        print(
            f"[exp064b] n={len(rows)} clean={clean_mean:.3f} "
            f"dnm_dir={nm_mean:.3f} (CI_lo={nm_lo:.3f}) dctrl_dir={ctrl_mean:.3f} "
            f"diff_CI_lo={diff_lo:.3f} | H1={h1} H2={h2} => {overall}",
            file=sys.stderr,
        )

    job.log(f"H1={h1} H2={h2} overall={overall}")
    job.__exit__(None, None, None)
    print(json.dumps({"overall": overall, "h1": h1, "h2": h2}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
