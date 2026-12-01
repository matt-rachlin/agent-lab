"""EXP-069 — true (edge-level) path patch of the IOI name movers in gpt2-small.

Pre-reg: ``docs/exp/EXP-069-ioi-name-mover-true-path-patch.md``.

EXP-064b measured the name movers' DIRECT effect via a *frozen-backup*
approximation: freeze every head in layers 9,10,11 to its clean ``hook_z`` so
backups cannot compensate, then zero the name movers (Δ_nm_frozen = +5.61, CI
[5.29, 5.93]). That freeze is a blunt instrument — it removes *every* kind of
downstream adaptation, not just backup self-repair.

EXP-069 implements **true edge-level path patching** (Wang et al. 2022 /
Goldowsky-Dill et al. 2023) for the single edge {name movers}.hook_z → logits
(the direct path), and asks how good the freeze approximation is.

Three runs, per the canonical procedure, applied to the direct edge only:

    1. Clean run   — cache clean ``hook_z`` for the sender heads.
    2. Corrupted   — the ablated (zeroed) source value for the sender heads;
                     here that value is 0, so the corrupted direct
                     contribution is the zero vector.
    3. Patched run — run the network NATURALLY on the clean prompt, but at the
                     final residual (``blocks.{last}.hook_resid_post``) replace
                     ONLY the sender heads' direct contribution
                     ``sum_h z_clean[h] @ W_O[L,h]`` with the corrupted value
                     (0) — i.e. subtract it. All OTHER paths (name mover →
                     downstream heads/MLPs → logits, plus every non-name-mover
                     path) keep their clean values, and backups react to the
                     *clean* name-mover output, so no self-repair is either
                     frozen out or double-counted.

    Δ_nm_dir_tpp   = logit_diff_clean - logit_diff_patched(name movers)
    Δ_ctrl_dir_tpp = logit_diff_clean - logit_diff_patched(control heads)
    Δ_nm_frozen    = EXP-064b's frozen-backup condition, recomputed in-run on
                     the identical prompts (its per-prompt trace was lost with
                     a removed worktree; only the +5.61 aggregate survived).

The in-run Δ_nm_frozen mean doubles as a DETERMINISTIC reproduction check of
EXP-064b: identical prompts + metric + intervention ⇒ the mean must land
within CI of +5.61 or the whole comparison is suspect (flagged loudly).

H1 (direct effect exists, large): mean(Δ_nm_dir_tpp) > 1.0 AND CI_lo > 0.
H2 (approximation quality, headline): signed gap Δ_nm_frozen - Δ_nm_dir_tpp,
    reported regardless of sign; directional prediction freeze ≥ tpp scored
    CONFIRMED/NULL/CONTRADICTED on paired CI_lo(gap) > 0.
H3 (specificity): control null AND CI_lo(Δ_nm_dir_tpp - Δ_ctrl_dir_tpp) > 0.
    Null clause is selectable (--h3-null): 'brackets-zero' (original H3,
    CI_lo<=0<=CI_hi) or 'equivalence' (Amendment 2026-07-08, the LN-floor TOST
    used for the F-044 off-circuit re-run — whole CI within +/- margin, because
    ln_final rescaling gives every head an irreducible nonzero floor so
    brackets-0 is mis-specified under true path patching).
PASS iff H1 ∧ H3 (H2 is a reported comparison, not a gate).

Control set is selectable (--control-arm): 'prereg-same-layer' = the original
committed {(9,4),(9,8),(10,9)} (DEFAULT, unchanged), 'off-circuit' = the
Amendment-2026-07-08 pre-registered {(0,3),(2,7),(4,1)}.

Deterministic (gpt2 greedy CPU forward, no sampling); statistical power is the
B=5000 paired bootstrap over the 96-prompt set (ADR-054 §6). Invariants:
ExpRun + labjobs; NO CONTAINER_SPEC (interp is not an agent, ADR-053 §3 /
ADR-054 §5). Run with `.venv-interp/bin/python` (`just interp-setup`),
device="cpu" — CPU-native, no GPU contention with EXP-068.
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
OUT_DIR = REPO_ROOT / "analysis" / "EXP-069"
OUT_PATH = OUT_DIR / "true-path-patch-result.json"
PRE_REG = "docs/exp/EXP-069-ioi-name-mover-true-path-patch.md"

sys.path.insert(0, str(Path(__file__).resolve().parent))
# Prompt set + metric + bootstrap helper — VERBATIM from EXP-064 so Δ vectors
# are paired prompt-for-prompt against EXP-064b (identical prompts + metric).
from exp064_ioi_name_movers import (  # type: ignore[import-not-found]  # noqa: E402
    NAME_MOVER_HEADS,
    _bootstrap_ci,
    _build_dataset,
    _logit_diff,
)

# Frozen-backup ablation routine — VERBATIM from EXP-064b so the recomputed
# Δ_nm_frozen is the exact same computation (the reproduction check).
from exp064b_ioi_path_patch import (  # type: ignore[import-not-found]  # noqa: E402
    CONTROL_HEADS_063B,
    FREEZE_LAYERS,
    _interventions_for,
)

# EXP-069 pre-reg §Statistics: random.Random(20260707), B=5000.
BOOTSTRAP_SEED = 20260707
DEFAULT_BOOTSTRAP_B = 5000
DEFAULT_N = 96
METHOD = "true-path-patch"

# Amendment 2026-07-08 (F-044 promotion, raw -> validity_passed): the
# pre-registered OFF-CIRCUIT control triple. EXP-064's original early-layer
# controls (layers 0/2/4), well upstream and OFF the name-mover / backup /
# negative-mover cluster in layers 9-11. Replaces the same-layer
# {(9,4),(9,8),(10,9)} that FAILED H3 on control selection (F-044). See the
# EXP-069 "Amendment 2026-07-08" pre-reg section.
OFF_CIRCUIT_CONTROL_HEADS: list[tuple[int, int]] = [(0, 3), (2, 7), (4, 1)]

# Amended H3 null criterion — LayerNorm-floor equivalence margin (logits).
# Under true path patching, subtracting ANY head's direct contribution perturbs
# ln_final's rescaling (LayerNorm divides by the residual RMS), so every head —
# including a genuinely off-circuit one — has an irreducible small nonzero
# direct effect (the "LayerNorm-rescaling null floor"). "CI brackets 0" is thus
# mis-specified; the correct null is practical equivalence to the floor: the
# whole 95% bootstrap CI within [-margin, +margin]. Default 0.10 logits (~2.6%
# of the +3.76 clean IO-S diff; <2% of the +5.06 treatment).
DEFAULT_NULL_EQUIV_MARGIN = 0.10

# EXP-064b's surviving aggregate frozen-backup result (analysis/exp-064b/
# ioi-path-patch-result.json) — the reproduction-check target.
REPRO_TARGET_MEAN = 5.608165293931961
REPRO_TARGET_CI_LO = 5.290309647719066
REPRO_TARGET_CI_HI = 5.927831590175629


def _direct_contribution(
    model: Any, clean_cache: dict[str, Any], heads: list[tuple[int, int]]
) -> Any:
    """The sender heads' DIRECT contribution to the final residual stream.

    For each ``(layer, head)`` the residual-stream write is
    ``z[:, :, head, :] @ W_O[layer, head]`` (shape ``[batch, seq, d_model]``);
    residual connections are additive, so this term persists unchanged to the
    final ``resid_post`` and reaches the unembedding directly. Summed over the
    sender heads, this is exactly the direct-path contribution to be replaced
    with the corrupted (zero) value. ``W_O`` is TransformerLens' stacked
    ``[n_layers, n_heads, d_head, d_model]`` weight; no ``torch`` import needed
    (keeps the mypy gate lean, per EXP-064b).
    """
    w_o = model.W_O  # [n_layers, n_heads, d_head, d_model]
    contribs = [
        clean_cache[f"blocks.{layer}.attn.hook_z"][:, :, head, :] @ w_o[layer, head]
        for (layer, head) in heads
    ]
    total = contribs[0]
    for c in contribs[1:]:
        total = total + c
    return total


def _direct_path_patch(last_layer: int, direct_contribution: Any) -> tuple[str, Any]:
    """Intervention: subtract the sender heads' direct contribution at the
    final residual stream, replacing the direct edge with its corrupted (zero)
    value while every other path runs naturally at its clean value.

    Returns a ``(hook_point, fn)`` Intervention tuple for
    ``run_with_intervention``.
    """
    hook_point = f"blocks.{last_layer}.hook_resid_post"
    d = direct_contribution

    def _hook(activation: Any, hook: Any) -> Any:
        return activation - d

    return (hook_point, _hook)


def _parse_heads(spec: str) -> list[tuple[int, int]]:
    """Parse a ``"L.H,L.H,..."`` control-head spec into ``(layer, head)`` tuples.

    Example: ``"0.3,2.7,4.1"`` -> ``[(0, 3), (2, 7), (4, 1)]``. Used only by the
    POST-HOC ``--control-heads`` diagnostic; the default keeps the committed
    pre-registered controls unchanged.
    """
    heads: list[tuple[int, int]] = []
    for tok in spec.split(","):
        tok = tok.strip()
        if not tok:
            continue
        layer_s, head_s = tok.split(".")
        heads.append((int(layer_s), int(head_s)))
    if not heads:
        raise SystemExit(f"--control-heads parsed to empty from {spec!r}")
    return heads


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=OUT_DIR, help="output dir (analysis/EXP-069)")
    p.add_argument("--n-prompts", type=int, default=DEFAULT_N)
    p.add_argument("--bootstrap-B", type=int, default=DEFAULT_BOOTSTRAP_B)
    p.add_argument("--device", default="cpu")
    p.add_argument("--limit", type=int, default=None, help="cap #prompts (smoke knob)")
    p.add_argument(
        "--control-arm",
        choices=["prereg-same-layer", "off-circuit"],
        default="prereg-same-layer",
        help=(
            "Pre-registered control set. 'prereg-same-layer' = the original "
            "committed {(9,4),(9,8),(10,9)} (DEFAULT, unchanged). 'off-circuit' "
            "= the Amendment-2026-07-08 pre-registered {(0,3),(2,7),(4,1)} for "
            "the F-044 H3 re-run."
        ),
    )
    p.add_argument(
        "--h3-null",
        choices=["brackets-zero", "equivalence"],
        default="brackets-zero",
        help=(
            "H3 null clause. 'brackets-zero' = original H3 (CI_lo<=0<=CI_hi; "
            "DEFAULT, unchanged). 'equivalence' = Amendment-2026-07-08 LN-floor "
            "TOST (whole CI within +/- --null-equiv-margin) used for the "
            "off-circuit re-run."
        ),
    )
    p.add_argument(
        "--null-equiv-margin",
        type=float,
        default=DEFAULT_NULL_EQUIV_MARGIN,
        help="Equivalence margin delta (logits) for --h3-null equivalence.",
    )
    p.add_argument(
        "--control-heads",
        type=str,
        default=None,
        help=(
            "POST-HOC diagnostic override only. Arbitrary control-head set as "
            "'L.H,L.H,L.H' (e.g. '0.3,2.7,4.1'). Takes precedence over "
            "--control-arm. Leave unset to use the pre-registered arm."
        ),
    )
    args = p.parse_args(argv)

    n = args.n_prompts
    if args.limit is not None:
        n = min(n, args.limit)

    if args.control_heads:
        control_heads = _parse_heads(args.control_heads)
        control_arm = "custom-posthoc"
    elif args.control_arm == "off-circuit":
        control_heads = list(OFF_CIRCUIT_CONTROL_HEADS)
        control_arm = "off-circuit"
    else:
        control_heads = list(CONTROL_HEADS_063B)
        control_arm = "prereg-same-layer"
    # Both named arms are pre-registered (same-layer in the original commit;
    # off-circuit in the Amendment 2026-07-08). A --control-heads override is
    # post-hoc.
    is_prereg_controls = control_arm in ("prereg-same-layer", "off-circuit")

    out_dir = args.out
    out_dir.mkdir(parents=True, exist_ok=True)
    result_path = out_dir / "true-path-patch-result.json"

    from lab.interp.hooks import install_activation_cache

    from lab.platform.exp_persistence import ExpRun
    from lab.platform.labjobs import Job

    # Cache hook_z for the frozen-backup layers (9,10,11) UNION the layers the
    # control heads live in — the direct-contribution computation reads
    # ``blocks.{L}.attn.hook_z`` for every name-mover and control head, so a
    # post-hoc control set outside 9-11 (e.g. early-layer {0,2,4}) needs its
    # layers cached too.
    cache_layers = sorted(
        set(FREEZE_LAYERS)
        | {layer for layer, _ in NAME_MOVER_HEADS}
        | {layer for layer, _ in control_heads}
    )
    cache_hooks = [f"blocks.{layer}.attn.hook_z" for layer in cache_layers]

    job = Job(f"EXP-069 IOI true-path-patch: n={n} gpt2/{args.device}")
    job.__enter__()
    bar = job.bar("prompts", total=n)

    exp_run = ExpRun(
        exp_slug="EXP-069",
        out_dir=out_dir,
        run_label=f"ioi true-path-patch n={n} gpt2/{args.device}",
        params={
            "model": "gpt2",
            "device": args.device,
            "n_prompts": n,
            "name_mover_heads": [list(h) for h in NAME_MOVER_HEADS],
            "control_heads": [list(h) for h in control_heads],
            "control_heads_are_prereg": is_prereg_controls,
            "control_arm": control_arm,
            "h3_null_criterion": args.h3_null,
            "null_equiv_margin": args.null_equiv_margin,
            "freeze_layers": list(FREEZE_LAYERS),
            "bootstrap_B": args.bootstrap_B,
            "bootstrap_seed": BOOTSTRAP_SEED,
            "method": METHOD,
            "pre_reg": PRE_REG,
            "repro_check_target_mean": REPRO_TARGET_MEAN,
            "repro_check_target_ci": [REPRO_TARGET_CI_LO, REPRO_TARGET_CI_HI],
        },
    )

    t0 = time.monotonic()
    clean_diffs: list[float] = []
    delta_nm_frozen: list[float] = []
    delta_nm_dir_tpp: list[float] = []
    delta_ctrl_dir_tpp: list[float] = []

    with (
        exp_run,
        install_activation_cache("gpt2", hook_points=cache_hooks, device=args.device) as handle,
    ):
        model = handle.model
        last_layer = int(model.cfg.n_layers) - 1
        rows = _build_dataset(model, n)
        for i, row in enumerate(rows):
            io_id = model.to_single_token(row["io_name"])
            s_id = model.to_single_token(row["s_name"])
            prompt = row["prompt"]

            # 1. Clean run — logit diff + cached sender activations.
            clean_cache = handle.forward(prompt)
            clean = _logit_diff(model, handle.logits(prompt), io_id, s_id)

            # 2. Frozen-backup (EXP-064b condition, recomputed in-run).
            nm_frozen = _logit_diff(
                model,
                handle.run_with_intervention(
                    prompt, _interventions_for(clean_cache, NAME_MOVER_HEADS)
                ),
                io_id,
                s_id,
            )
            d_nm_frozen = clean - nm_frozen

            # 3. True path patch — name movers direct edge.
            d_nm = _direct_contribution(model, clean_cache, NAME_MOVER_HEADS)
            nm_tpp = _logit_diff(
                model,
                handle.run_with_intervention(prompt, [_direct_path_patch(last_layer, d_nm)]),
                io_id,
                s_id,
            )
            d_nm_tpp = clean - nm_tpp

            # 4. True path patch — matched control heads (specificity).
            d_ctrl = _direct_contribution(model, clean_cache, control_heads)
            ctrl_tpp = _logit_diff(
                model,
                handle.run_with_intervention(prompt, [_direct_path_patch(last_layer, d_ctrl)]),
                io_id,
                s_id,
            )
            d_ctrl_tpp = clean - ctrl_tpp

            clean_diffs.append(clean)
            delta_nm_frozen.append(d_nm_frozen)
            delta_nm_dir_tpp.append(d_nm_tpp)
            delta_ctrl_dir_tpp.append(d_ctrl_tpp)

            exp_run.record_cell(
                {
                    "task_slug": row["prompt_id"],
                    "category": row["order"],
                    "seed": 0,
                    # per-prompt: is the direct effect head-specific here?
                    "verified": bool(d_nm_tpp > d_ctrl_tpp),
                    "status": "ok",
                    "elapsed_ms": int(1000 * (time.monotonic() - t0)),
                    "prompt": prompt,
                    "logit_diff_clean": clean,
                    "logit_diff_nm_frozen": nm_frozen,
                    "logit_diff_nm_tpp": nm_tpp,
                    "logit_diff_ctrl_tpp": ctrl_tpp,
                    "delta_nm_frozen": d_nm_frozen,
                    "delta_nm_dir_tpp": d_nm_tpp,
                    "delta_ctrl_dir_tpp": d_ctrl_tpp,
                }
            )
            bar.update(
                i + 1,
                message=(
                    f"{row['prompt_id']} frozen={d_nm_frozen:.2f} "
                    f"tpp={d_nm_tpp:.2f} ctrl={d_ctrl_tpp:.2f}"
                ),
            )

        wall = time.monotonic() - t0
        rng = random.Random(BOOTSTRAP_SEED)
        clean_mean, clean_lo, clean_hi = _bootstrap_ci(clean_diffs, args.bootstrap_B, rng)
        frozen_mean, frozen_lo, frozen_hi = _bootstrap_ci(delta_nm_frozen, args.bootstrap_B, rng)
        tpp_mean, tpp_lo, tpp_hi = _bootstrap_ci(delta_nm_dir_tpp, args.bootstrap_B, rng)
        ctrl_mean, ctrl_lo, ctrl_hi = _bootstrap_ci(delta_ctrl_dir_tpp, args.bootstrap_B, rng)

        # H2 — paired per-prompt gap (frozen - tpp).
        gap = [f - t for f, t in zip(delta_nm_frozen, delta_nm_dir_tpp, strict=True)]
        gap_mean, gap_lo, gap_hi = _bootstrap_ci(gap, args.bootstrap_B, rng)

        # H3 — paired head-specificity (nm_tpp - ctrl_tpp).
        spec = [a - b for a, b in zip(delta_nm_dir_tpp, delta_ctrl_dir_tpp, strict=True)]
        spec_mean, spec_lo, spec_hi = _bootstrap_ci(spec, args.bootstrap_B, rng)

        # Reproduction check: in-run frozen mean must land within EXP-064b CI.
        # Only meaningful on the full n=96 prompt set (the target was computed
        # over exactly those 96 prompts); a partial run uses a prefix subset so
        # its mean is expected to differ and the check is not applicable.
        repro_applicable = len(rows) == DEFAULT_N
        repro_within = REPRO_TARGET_CI_LO <= frozen_mean <= REPRO_TARGET_CI_HI
        repro_ok = repro_within if repro_applicable else None
        repro_abs_err = abs(frozen_mean - REPRO_TARGET_MEAN)

        # H1 gate: mean > 1.0 AND CI_lo > 0.
        h1 = "PASS" if (tpp_mean > 1.0 and tpp_lo > 0.0) else "FAIL"
        # H3 gate: control null AND treatment head-specific (paired CI_lo > 0).
        # Two null criteria (always both recorded for transparency):
        #  - brackets-zero (original H3): CI_lo <= 0 <= CI_hi.
        #  - equivalence  (Amendment 2026-07-08): whole CI within +/- margin
        #    (LN-floor TOST; the correct null under true path patching).
        margin = args.null_equiv_margin
        ctrl_brackets_zero = ctrl_lo <= 0.0 <= ctrl_hi
        ctrl_within_equiv = (ctrl_lo >= -margin) and (ctrl_hi <= margin)
        if args.h3_null == "equivalence":
            ctrl_null = ctrl_within_equiv
            h3_null_criterion = f"equivalence(|CI|<={margin})"
        else:
            ctrl_null = ctrl_brackets_zero
            h3_null_criterion = "brackets-zero"
        h3 = "PASS" if (ctrl_null and spec_lo > 0.0) else "FAIL"
        overall = "PASS" if (h1 == "PASS" and h3 == "PASS") else "FAIL"

        # H2 directional score (not a gate): predicted freeze ≥ tpp.
        if gap_lo > 0.0:
            h2_direction = "CONFIRMED"  # freeze over-states (gap > 0 with CI excluding 0)
        elif gap_hi < 0.0:
            h2_direction = "CONTRADICTED"  # freeze under-states
        else:
            h2_direction = "NULL"  # gap CI brackets 0 — freeze is an unbiased stand-in

        payload: dict[str, Any] = {
            "pre_reg": PRE_REG,
            "method": METHOD,
            "model": "gpt2",
            "device": args.device,
            "n_prompts": len(rows),
            "bootstrap_B": args.bootstrap_B,
            "bootstrap_seed": BOOTSTRAP_SEED,
            "wall_seconds": wall,
            "run_id": exp_run.run_id,
            "trace_path": str(exp_run.trace_path),
            "name_mover_heads": [list(h) for h in NAME_MOVER_HEADS],
            "control_heads": [list(h) for h in control_heads],
            "control_heads_are_prereg": is_prereg_controls,
            "control_arm": control_arm,
            "h3_null_criterion": h3_null_criterion,
            "null_equiv_margin": margin,
            "freeze_layers": list(FREEZE_LAYERS),
            "clean_logit_diff": {"mean": clean_mean, "ci_lo": clean_lo, "ci_hi": clean_hi},
            "delta_nm_frozen": {"mean": frozen_mean, "ci_lo": frozen_lo, "ci_hi": frozen_hi},
            "delta_nm_dir_tpp": {"mean": tpp_mean, "ci_lo": tpp_lo, "ci_hi": tpp_hi},
            "delta_ctrl_dir_tpp": {
                "mean": ctrl_mean,
                "ci_lo": ctrl_lo,
                "ci_hi": ctrl_hi,
                "brackets_zero": ctrl_brackets_zero,
                "within_equiv": ctrl_within_equiv,
                "null_verdict": ctrl_null,
            },
            "delta_h2_gap": {
                "mean": gap_mean,
                "ci_lo": gap_lo,
                "ci_hi": gap_hi,
                "definition": "delta_nm_frozen - delta_nm_dir_tpp",
                "direction": h2_direction,
            },
            "delta_nm_minus_ctrl_tpp": {"mean": spec_mean, "ci_lo": spec_lo, "ci_hi": spec_hi},
            "reproduction_check": {
                "target_mean": REPRO_TARGET_MEAN,
                "target_ci": [REPRO_TARGET_CI_LO, REPRO_TARGET_CI_HI],
                "in_run_frozen_mean": frozen_mean,
                "abs_err": repro_abs_err,
                "within_ci": repro_ok,
                "applicable": repro_applicable,
            },
            "h1_direct_effect_verdict": h1,
            "h2_approximation_direction": h2_direction,
            "h3_specificity_verdict": h3,
            "overall_verdict": overall,
        }
        exp_run.write_final_to(result_path, payload)
        exp_run.log_metric("delta_nm_dir_tpp_mean", tpp_mean)
        exp_run.log_metric("delta_nm_dir_tpp_ci_lo", tpp_lo)
        exp_run.log_metric("delta_h2_gap_mean", gap_mean)
        exp_run.log_metric("delta_h2_gap_ci_lo", gap_lo)
        exp_run.log_metric("delta_ctrl_dir_tpp_mean", ctrl_mean)
        exp_run.log_metric("nm_minus_ctrl_tpp_ci_lo", spec_lo)
        exp_run.log_metric("repro_frozen_mean", frozen_mean)
        exp_run.set_tag("exp_slug", "EXP-069")
        exp_run.set_tag("control_arm", control_arm)
        exp_run.set_tag("h3_null_criterion", h3_null_criterion)
        exp_run.set_tag("h1_verdict", h1)
        exp_run.set_tag("h2_direction", h2_direction)
        exp_run.set_tag("h3_verdict", h3)
        exp_run.set_tag("overall_verdict", overall)
        exp_run.set_tag("repro_within_ci", str(repro_ok))

        if not repro_applicable:
            repro_flag = f"N/A (partial run n={len(rows)}, target is n={DEFAULT_N})"
        elif repro_ok:
            repro_flag = "OK"
        else:
            repro_flag = "*** REPRODUCTION FAILED ***"
        print(
            f"[exp069] n={len(rows)} arm={control_arm} clean={clean_mean:.3f} | "
            f"frozen={frozen_mean:.3f} (CI [{frozen_lo:.3f},{frozen_hi:.3f}]) "
            f"tpp={tpp_mean:.3f} (CI_lo={tpp_lo:.3f}) ctrl_tpp={ctrl_mean:.3f} "
            f"(CI [{ctrl_lo:.3f},{ctrl_hi:.3f}]) | H2gap={gap_mean:.3f} "
            f"(CI [{gap_lo:.3f},{gap_hi:.3f}] {h2_direction}) | "
            f"repro={repro_flag} (in-run frozen={frozen_mean:.4f} vs "
            f"target={REPRO_TARGET_MEAN:.4f}, abs_err={repro_abs_err:.4f}) | "
            f"null={h3_null_criterion} brackets0={ctrl_brackets_zero} "
            f"equiv={ctrl_within_equiv} spec_lo={spec_lo:.3f} | "
            f"H1={h1} H3={h3} => {overall}",
            file=sys.stderr,
        )

    job.log(f"H1={h1} H3={h3} H2={h2_direction} overall={overall} repro_within_ci={repro_ok}")
    job.__exit__(None, None, None)
    print(
        json.dumps(
            {
                "overall": overall,
                "h1": h1,
                "h2_direction": h2_direction,
                "h3": h3,
                "repro_within_ci": repro_ok,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
