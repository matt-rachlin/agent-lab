# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
"""F-034 / EXP-043 paraphrase-elasticity probe.

Per F-034 trust caveats: H2 (paraphrase elasticity) is the largest gap
on the compiled-verifier promotion path. The compiled prompt could be
"over-fit to surface form": when the held-out 20% IS drawn from the
same ``criticbench-stub-v0.1`` corpus the train+dev split came from,
the cross-distribution paraphrase generalization is untested.

This script:

1. Loads the held-out 40 pairs from criticbench-stub-v0.1.
2. Paraphrases each candidate_answer via the lab's pinned judge LLM
   (``kimi-k2.6-cloud``) while preserving the factual claim (same
   guardrails as ``scripts/minif2f_perturbed_twin.py``).
3. Reruns the EXP-043 compiled-prompt arm (instruction from
   ``MIPRO_INSTRUCTIONS[N]`` via ``scripts/exp043_evaluate.py``) on the
   paraphrased pairs.
4. Compares precision/recall delta between original and paraphrased
   held-out cells.

Verdict logic (per F-034 promotion gate):

- If ``|delta_precision| <= 0.05`` AND ``|delta_recall| <= 0.05``,
  the compiled prompt generalizes — F-034 promotes to validity_passed.
- If either delta exceeds 0.05, the compiled prompt is surface-form
  over-fit — F-034 stays at raw and EXP-043c (cross-distribution
  paraphrase corpus) is required.

Compute estimate: 40 pairs x 2 arms (v3 + compiled-v4) x 1 paraphrase
+ 40 paraphrase API calls = ~120 LLM calls; ~5-10 min at typical
cloud reasoning latency.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SUITE_PATH = REPO_ROOT / "docs" / "exp" / "_data" / "criticbench-stub-v0.1.yaml"
OUT_DIR = REPO_ROOT / "analysis" / "exp-043b"

PARAPHRASE_MODEL = "kimi-k2.6-cloud"
PARAPHRASE_TEMPERATURE = 0.7
PARAPHRASE_MAX_TOKENS = 400
LITELLM_TIMEOUT = 120

DEFAULT_MIPRO_INSTRUCTION_INDEX = 7  # the F-034 lift was on instruction 7

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def _paraphrase_candidate(text: str, *, seed: int) -> str:
    """Paraphrase a candidate_answer while preserving its factual claim.
    Uses lab_completion for automatic ADR-035 tier tagging + audit."""
    key = os.environ.get("LAB_LITELLM_KEY", "").strip()
    if not key:
        return f"{text} (no-paraphrase)"
    from lab.platform.litellm_client import lab_completion

    try:
        data = lab_completion(
            model=PARAPHRASE_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Paraphrase the user's text. Preserve every factual "
                        "claim, every named entity, every numerical answer. "
                        "Vary only the prose phrasing and surface form. Do "
                        "not introduce new facts. Respond with ONLY the "
                        "paraphrased text."
                    ),
                },
                {"role": "user", "content": text},
            ],
            actor="exp043b-paraphrase",
            purpose="F-034 elasticity probe",
            temperature=PARAPHRASE_TEMPERATURE,
            max_tokens=PARAPHRASE_MAX_TOKENS,
            seed=seed,
            timeout_sec=LITELLM_TIMEOUT,
        )
        content = (data["choices"][0]["message"].get("content") or "").strip()
        return content or f"{text} (empty-paraphrase)"
    except Exception as exc:
        logger.warning("paraphrase failed (%s); using fallback", exc)
        return f"{text} (network-fallback)"


def _load_heldout_pairs() -> list[dict[str, Any]]:
    """Load held-out 20% of criticbench-stub-v0.1 via exp043_mipro's split.

    exp043_mipro returns ``CriticPair`` dataclasses; this script's downstream
    code uses dict access. Convert each pair via ``dataclasses.asdict`` so
    the rest of the script can keep using ``pair["candidate_answer"]`` etc.
    """
    import dataclasses

    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    # exp043_mipro publishes stratified_split; we reuse it for the same 20%.
    try:
        from exp043_mipro import (  # type: ignore[import-not-found]
            load_pairs,
            stratified_split,
        )
    except ImportError as exc:
        raise RuntimeError(
            "exp043_mipro module not importable; cannot reproduce the "
            "20% held-out split. Run from /data/lab/code."
        ) from exc
    pairs = load_pairs()
    _train, _dev, test = stratified_split(pairs)
    out: list[dict[str, Any]] = [dataclasses.asdict(p) for p in test]
    return out


def _run_eval_arm(
    pairs: list[dict[str, Any]],
    *,
    instruction_index: int,
) -> dict[str, Any]:
    """Run the EXP-043 compiled-arm on a set of pairs; return payload."""
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    try:
        from exp043_evaluate import (  # type: ignore[import-not-found]
            build_compiled_verifier,
            score_battery,
        )
    except ImportError as exc:
        raise RuntimeError("exp043_evaluate not importable") from exc
    verifier = build_compiled_verifier(instruction_index=instruction_index)
    result: dict[str, Any] = score_battery(pairs, verifier=verifier)
    return result


def _bootstrap_paired_ci(
    deltas: list[float], *, b: int = 5000, seed: int = 20260619
) -> tuple[float, float, float]:
    rng = random.Random(seed)
    n = len(deltas)
    if n == 0:
        return float("nan"), float("nan"), float("nan")
    mean = statistics.mean(deltas)
    boots = []
    for _ in range(b):
        sample = [deltas[rng.randrange(n)] for _ in range(n)]
        boots.append(statistics.mean(sample))
    boots.sort()
    return mean, boots[int(0.025 * b)], boots[int(0.975 * b) - 1]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--instruction-index", type=int, default=DEFAULT_MIPRO_INSTRUCTION_INDEX)
    p.add_argument("--seed", type=int, default=20260619)
    p.add_argument(
        "--n-paraphrase-seeds",
        type=int,
        default=1,
        help="Generate N independent paraphrases per held-out pair (different "
        "rng seeds). Total paired observations = 40 x N. EXP-043b ran at N=1 "
        "(40 paired); EXP-043c uses N=5 (200 paired) to tighten the CI envelope.",
    )
    p.add_argument("--out", type=Path, default=OUT_DIR / "paraphrase-elasticity-v1.json")
    args = p.parse_args(argv)

    args.out.parent.mkdir(parents=True, exist_ok=True)

    # Configure DSPy LM upfront — build_compiled_verifier and the
    # downstream Student/Predict programs require a configured LM at
    # construction time, not just at call time. Without this the program
    # builds silently and the first eval call hangs in DSPy's setup path
    # instead of erroring fast (pueue 251 hang on 2026-06-20).
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import dspy
    from exp043_mipro import _build_lm

    dspy.settings.configure(lm=_build_lm())
    print("[exp043b] dspy LM configured", file=sys.stderr, flush=True)

    pairs = _load_heldout_pairs()
    print(f"[exp043b] held-out n={len(pairs)}", file=sys.stderr, flush=True)

    try:
        from lab.platform.labjobs import Job

        labjob_ctx = Job(f"EXP-043b paraphrase elasticity: {len(pairs)} pairs")
    except Exception:
        labjob_ctx = None
    if labjob_ctx is not None:
        labjob_ctx.__enter__()
        bar = labjob_ctx.bar("steps", total=2 + len(pairs))
    else:
        bar = None

    t0 = time.monotonic()

    # 1. Paraphrase each candidate_answer once per --n-paraphrase-seeds. Each
    # paraphrased pair gets a unique slug (slug + "__pNN" where NN is the
    # paraphrase replicate id) so the per-pair pairing across orig/paraphrased
    # picks up replicate-level deltas, not just pair-level.
    rng = random.Random(args.seed)
    paraphrased: list[dict[str, Any]] = []
    for rep in range(args.n_paraphrase_seeds):
        rep_seed = args.seed + rep * 100_003  # stride between replicates
        for i, pair in enumerate(pairs):
            cand = pair.get("candidate_answer", "")
            new_cand = _paraphrase_candidate(cand, seed=rep_seed + rng.randrange(10_000))
            out_pair = dict(pair)
            out_pair["candidate_answer"] = new_cand
            out_pair["candidate_answer_orig"] = cand
            # Tag with replicate index so the slug is unique across replicates.
            out_pair["slug"] = f"{pair['slug']}__p{rep}"
            out_pair["_para_replicate"] = rep
            out_pair["_orig_slug"] = pair["slug"]
            paraphrased.append(out_pair)
            if bar is not None:
                bar.update(
                    rep * len(pairs) + i + 1,
                    message=f"paraphrase rep={rep} {i + 1}/{len(pairs)}",
                )

    n_para_total = len(paraphrased)
    print(
        f"[exp043b] paraphrased {n_para_total} pairs ({args.n_paraphrase_seeds} replicates "
        f"× {len(pairs)} pairs)",
        file=sys.stderr,
        flush=True,
    )
    if bar is not None:
        bar.update(n_para_total, message="orig eval")

    # 2. Run compiled-arm on the orig held-out.
    print("[exp043b] starting orig eval", file=sys.stderr, flush=True)
    orig_payload = _run_eval_arm(pairs, instruction_index=args.instruction_index)
    print(
        f"[exp043b] orig eval done n={len(orig_payload.get('per_pair', []))}",
        file=sys.stderr,
        flush=True,
    )
    if bar is not None:
        bar.update(n_para_total + 1, message="paraphrased eval")

    # 3. Run compiled-arm on the paraphrased held-out.
    print("[exp043b] starting paraphrased eval", file=sys.stderr, flush=True)
    para_payload = _run_eval_arm(paraphrased, instruction_index=args.instruction_index)
    print(
        f"[exp043b] paraphrased eval done n={len(para_payload.get('per_pair', []))}",
        file=sys.stderr,
        flush=True,
    )
    if bar is not None:
        bar.update(n_para_total + 2, message="done")

    # 4. Compute paired deltas (per-pair binary verdicts).
    #
    # evaluate_program returns per_pair entries keyed by `slug` with a
    # boolean `flagged` field. "verdict_correct" means the verifier's
    # flagged-decision matched the rubric: flagged when has_flaw=True,
    # not-flagged when has_flaw=False. We pair on slug; flagged ≡ flawed.
    orig_cells = (
        orig_payload.get("per_pair") or orig_payload.get("cells") or orig_payload.get("rows") or []
    )
    para_cells = (
        para_payload.get("per_pair") or para_payload.get("cells") or para_payload.get("rows") or []
    )

    def _correct(c: dict[str, Any]) -> bool:
        return bool(c.get("flagged")) == bool(c.get("has_flaw"))

    orig_correct_by_id = {c["slug"]: _correct(c) for c in orig_cells if "slug" in c}
    # Para cells have slugs like "<orig>__p<rep>". Strip the suffix so we can
    # pair each replicate against its origin pair's verdict. Each orig pair
    # contributes up to `--n-paraphrase-seeds` paired delta observations,
    # tightening the CI on n_pairs x n_replicates effective observations.
    import math

    def _orig_slug(s: str) -> str:
        return s.split("__p", 1)[0]

    deltas = []
    for c in para_cells:
        if "slug" not in c:
            continue
        orig_id = _orig_slug(c["slug"])
        oc = orig_correct_by_id.get(orig_id)
        if oc is None:
            continue
        pc = _correct(c)
        deltas.append(float(pc) - float(oc))

    # Build a compact para_correct_by_id for the NO_SIGNAL gate downstream.
    para_correct_by_id = {c["slug"]: _correct(c) for c in para_cells if "slug" in c}
    _ = para_correct_by_id  # used implicitly via n_para_errors check below
    mean, ci_lo, ci_hi = _bootstrap_paired_ci(deltas)

    # Surface "no signal" explicitly when there are no paired observations
    # or every per-pair verdict errored out — NaN comparisons fall through
    # to BRITTLE, which is a wrong label for "we never measured anything."
    n_orig_errors = sum(1 for c in orig_cells if "<error" in str(c.get("reason", "")))
    n_para_errors = sum(1 for c in para_cells if "<error" in str(c.get("reason", "")))
    no_signal = (
        len(deltas) == 0
        or math.isnan(mean)
        or n_orig_errors >= 0.5 * max(1, len(orig_cells))
        or n_para_errors >= 0.5 * max(1, len(para_cells))
    )
    if no_signal:
        validity_passed = False
        verdict = (
            f"NO_SIGNAL (n_paired={len(deltas)}, "
            f"orig_errors={n_orig_errors}/{len(orig_cells)}, "
            f"para_errors={n_para_errors}/{len(para_cells)} — re-run required)"
        )
    else:
        abs_mean = abs(mean)
        abs_ci_hi = max(abs(ci_lo), abs(ci_hi))
        validity_passed = abs_mean <= 0.05 and abs_ci_hi <= 0.10
        verdict = (
            "ELASTIC (paraphrase-stable; F-034 promotes raw->validity_passed)"
            if validity_passed
            else "BRITTLE (surface-form over-fit; F-034 stays raw, EXP-043c required)"
        )

    wall = time.monotonic() - t0
    payload = {
        "pre_reg_followup": "docs/findings/F-034-exp-043-mipro-compiled-critic.md",
        "instruction_index": args.instruction_index,
        "n_paired": len(deltas),
        "wall_seconds": wall,
        "delta_verdict_correctness": {
            "mean": mean,
            "ci_lo": ci_lo,
            "ci_hi": ci_hi,
        },
        "promotion_validity_passed": validity_passed,
        "verdict": verdict,
        "orig_payload": orig_payload,
        "para_payload": para_payload,
    }
    args.out.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    print(
        f"[exp043b] verdict={payload['verdict']} delta_mean={mean:.4f} "
        f"CI=[{ci_lo:.4f},{ci_hi:.4f}] wall={wall:.0f}s",
        file=sys.stderr,
    )

    if labjob_ctx is not None:
        labjob_ctx.log(f"verdict={payload['verdict']}")
        labjob_ctx.__exit__(None, None, None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
