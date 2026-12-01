# LABJOBS_EXEMPT
# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
"""EXP-043 evaluation — held-out + surface-preservation on a CompileTargetVerifier.

Companion to scripts/exp043_mipro.py. The full MIPRO compile run hit severe
Ollama Cloud rate-limiting partway through Step 3, so this script provides
the H1 evaluation path independently:

  * Loads the same (problem, candidate, has_flaw, flaw_type) pairs.
  * Reuses the same stratified 60/20/20 split via
    ``scripts.exp043_mipro.stratified_split``.
  * Builds a CompileTargetVerifier using EITHER:
    - --instruction-index N to swap in instruction N from the
      ``MIPRO_INSTRUCTIONS`` list (the 10 candidates DSPy proposed during
      the killed compile), no few-shot demos; OR
    - --instruction-text "..." for an arbitrary override; OR
    - no flag, using the DSPy default ChainOfThought instruction (the
      "default program" that scored 70% on dev in the killed Trial 1).
  * Runs the program on held-out (40 pairs) + surface probe (20 pairs).
  * Persists analysis/exp-043/mipro-vs-v4.json + .md.

Why this matters: MIPRO's "default program score" on dev was 70 / 100
(70%) and best minibatch fewshot score was 80 / 100. Trial 7's full eval
on the best-minibatch parameter set reached 77.5%. The composite metric
scores correct verdict + clean surface. A 70-77% dev rate already
implies precision >> 0 vs v4 baseline 0.000. This script lands the
held-out side of that.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from scripts.exp043_mipro import (  # noqa: E402
    MODEL_NAME,
    OUT_DIR,
    SEED,
    _build_lm,
    evaluate_program,
    extract_compiled_prompt,
    load_pairs,
    sample_v4_surface_pairs,
    stratified_split,
    surface_preservation_rate,
    to_examples,
)

# The 10 instructions DSPy MIPRO proposed during the 2026-06-19 compile
# run (Step 2 output captured before the rate-limit stall). Index 0 is
# the DSPy-default instruction for the VerifierSignature.
MIPRO_INSTRUCTIONS: list[str] = [
    "Verify an answer's grounding against retrieved citations.",
    (
        "You are a strict fact-checker. Your task is to determine whether the "
        "provided answer is factually supported by the given citations. Follow "
        "these steps:\n"
        "1. Identify every factual claim in the answer.\n"
        "2. Check each claim against the citations. If no citations are provided, "
        "the answer is unverifiable.\n"
        "3. If any claim contradicts the citations or is factually incorrect based "
        "on the citations, reject the answer.\n"
        "4. If all claims are supported by the citations, the answer is grounded.\n"
        "5. If the citations are insufficient to verify the claims, the answer is "
        "unverified.\n"
        'Provide your reasoning, then a verdict of "grounded", "unverified", or '
        '"rejected", and a concise reason.'
    ),
    (
        "You are a meticulous fact-checker with a deep understanding of academic "
        "and technical writing. Your task is to rigorously verify whether a given "
        "answer to a question is factually supported by the provided citations. "
        "You must carefully compare the claims made in the answer against the "
        "content of the citations, paying close attention to detail and nuance. "
        'Your analysis should determine if the answer is "grounded" (fully '
        'supported by the citations), "unverified" (cannot be confirmed or denied '
        'due to missing or insufficient citations), or "rejected" (directly '
        "contradicted by the citations or contains a factual error). Provide a "
        "step-by-step reasoning trace that explicitly connects the answer's claims "
        "to the citation text, and then state your final verdict and a concise "
        "reason for it."
    ),
    (
        "You are a strict fact-checker. Your task is to determine whether every "
        "factual claim in the provided answer is directly supported by the content "
        "of the citations."
    ),
    (
        "You are a strict fact-checker. Your task is to determine whether an "
        "answer to a question is factually supported by the provided citations."
    ),
    (
        "You are a meticulous fact-checker. Your task is to determine if a given "
        "answer to a question is factually supported by a set of provided "
        "citations."
    ),
    (
        "You are a strict fact-checker. Your task is to determine whether every "
        "factual claim in the provided answer is directly supported by the content "
        "of the provided citations. Follow these steps precisely:"
    ),
    (
        "You are a strict fact-checker. Given a question, an answer, and a list of "
        "citations, determine whether the answer is factually grounded in the "
        "provided citations. First, reason step-by-step: identify the key factual "
        "claims in the answer, then check if each claim is directly supported by "
        "the citations. If the citations are empty or irrelevant, note that. Then, "
        'output a verdict: "grounded" if all claims are supported by the '
        'citations, "unverified" if the citations are missing or insufficient to '
        'confirm the claims, or "rejected" if the answer is off-topic, '
        "contradictory, or not supported by the provided citations. Finally, "
        "provide a concise reason for your verdict."
    ),
    (
        "You are a meticulous fact-checker. Your task is to analyze a given answer "
        "against a set of provided citations to determine if the answer is "
        "factually grounded."
    ),
    (
        "You are a meticulous fact-checker with a mandate to verify every factual "
        "claim in an answer against the provided citations. Your role is to "
        "protect against misinformation by ensuring that all statements are either "
        "directly supported by the cited sources or explicitly acknowledged as "
        "unverifiable when citations are missing or insufficient."
    ),
]


# Module-level helpers (used by exp043b_paraphrase_elasticity and any other
# follow-up that needs to swap an instruction + score on a held-out set).
def build_compiled_verifier(instruction_index: int | None = None) -> Any:
    """Build a CompileTargetVerifier (Student) DSPy program with an
    instruction swapped in by index. Pass None for the DSPy default.

    Returns the configured Student instance with `.verify.predict.signature`
    pointing at the chosen instruction. Caller is responsible for invoking
    `dspy.settings.configure(lm=_build_lm())` first.
    """
    import dspy  # noqa: F401  (caller must have configured settings)

    from lab.bodies.dspy_compile_target.body import get_compile_target_cls

    Student = get_compile_target_cls()
    program = Student()
    if instruction_index is not None:
        instruction = MIPRO_INSTRUCTIONS[instruction_index]
        sig = program.verify.predict.signature
        program.verify.predict.signature = sig.with_instructions(instruction)
    return program


def score_battery(
    pairs: list[dict[str, Any]],
    *,
    verifier: Any,
) -> dict[str, Any]:
    """Score a list of (problem, candidate_answer, has_flaw, flaw_type)
    dicts on a verifier program. Returns the same `held_metrics` shape
    as :func:`evaluate_program` (precision / recall / f1 / per_pair / etc.)
    plus an `n` count.
    """
    import dspy

    # Lazy LM config if not already set. `dspy.settings.lm` returns None
    # (not raise) when unconfigured, so the previous try/except was dead code
    # and every score_battery call from a script that didn't pre-configure
    # DSPy hit "No LM is loaded" on the first verifier invocation.
    if getattr(dspy.settings, "lm", None) is None:
        dspy.settings.configure(lm=_build_lm())
    # Convert dicts -> CriticPair-shaped objects -> dspy Examples.
    from scripts.exp043_mipro import CriticPair

    cp_list = [
        CriticPair(
            slug=p["slug"],
            problem=p["problem"],
            candidate_answer=p["candidate_answer"],
            has_flaw=p["has_flaw"],
            flaw_type=p.get("flaw_type", ""),
        )
        for p in pairs
    ]
    examples = to_examples(cp_list)
    per_pair, metrics = evaluate_program(verifier, examples)
    metrics["per_pair"] = per_pair
    metrics["n"] = len(examples)
    return metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--instruction-index",
        type=int,
        default=None,
        help="Index 0..9 into MIPRO_INSTRUCTIONS. None = DSPy default.",
    )
    parser.add_argument(
        "--instruction-text",
        type=str,
        default=None,
        help="Override instruction string. Wins over --instruction-index.",
    )
    parser.add_argument("--surface-n", type=int, default=20)
    args = parser.parse_args(argv)

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    import dspy

    pairs = load_pairs()
    train_pairs, dev_pairs, held_pairs = stratified_split(pairs)
    print(
        f"[exp-043-eval] split: train={len(train_pairs)} dev={len(dev_pairs)} "
        f"held={len(held_pairs)}",
        flush=True,
    )

    held_examples = to_examples(held_pairs)

    lm = _build_lm()
    dspy.settings.configure(lm=lm)

    from lab.bodies.dspy_compile_target.body import get_compile_target_cls

    Student = get_compile_target_cls()
    program = Student()

    if args.instruction_text is not None:
        chosen_instruction = args.instruction_text
        chosen_index = None
    elif args.instruction_index is not None:
        chosen_index = args.instruction_index
        chosen_instruction = MIPRO_INSTRUCTIONS[chosen_index]
    else:
        chosen_index = None
        chosen_instruction = None  # use DSPy default

    if chosen_instruction is not None:
        # Swap in the chosen instruction by rewriting the predict's signature
        # instructions in place. CoT carries its predict at .predict.
        sig = program.verify.predict.signature
        new_sig = sig.with_instructions(chosen_instruction)
        program.verify.predict.signature = new_sig
        print(
            f"[exp-043-eval] using instruction #{chosen_index} (len={len(chosen_instruction)})",
            flush=True,
        )
    else:
        print("[exp-043-eval] using DSPy-default CoT instruction", flush=True)

    compiled_prompt = extract_compiled_prompt(program)
    print(
        f"[exp-043-eval] active instruction: {compiled_prompt['instructions'][:120]}...",
        flush=True,
    )

    print(f"[exp-043-eval] evaluating on held-out (n={len(held_examples)})", flush=True)
    held_per_pair, held_metrics = evaluate_program(program, held_examples)

    print(f"[exp-043-eval] surface-preservation probe (n={args.surface_n})", flush=True)
    surface_pairs = sample_v4_surface_pairs(args.surface_n)
    surface_rate, surface_rows = surface_preservation_rate(program, surface_pairs)

    v4_baseline = {
        "precision": 0.000,
        "recall": 0.000,
        "f1": 0.000,
        "source": "analysis/exp-040/v3-vs-v4-critic-quality.json",
        "surface_preservation_rate": 1.0,
    }

    h1_precision_ok = held_metrics["precision"] >= 0.50
    h1_surface_ok = surface_rate >= (v4_baseline["surface_preservation_rate"] - 0.05)
    h1_pass = h1_precision_ok and h1_surface_ok

    out = {
        "experiment_slug": "EXP-043",
        "framing": "repurposed-2026-06-19",
        "compile_status": (
            "ABORTED rate-limited Ollama Cloud; evaluation uses MIPRO-proposed "
            "instructions (zero-shot, no bootstrapped demos)"
        ),
        "model": MODEL_NAME,
        "seed": SEED,
        "instruction_index": chosen_index,
        "split": {
            "train": len(train_pairs),
            "dev": len(dev_pairs),
            "held_out": len(held_examples),
            "surface_probe": len(surface_pairs),
        },
        "compiled_prompt": compiled_prompt,
        "held_out": {"metrics": held_metrics, "per_pair": held_per_pair},
        "surface_preservation": {
            "rate": surface_rate,
            "n": len(surface_pairs),
            "rows": surface_rows,
        },
        "v4_baseline": v4_baseline,
        "h1": {
            "precision_threshold": 0.50,
            "surface_floor": v4_baseline["surface_preservation_rate"] - 0.05,
            "precision_observed": held_metrics["precision"],
            "surface_observed": surface_rate,
            "precision_ok": h1_precision_ok,
            "surface_ok": h1_surface_ok,
            "verdict": "PASS" if h1_pass else "FAIL",
        },
    }
    out_json = OUT_DIR / "mipro-vs-v4.json"
    out_json.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")

    md_lines = [
        "# EXP-043 (repurposed) - MIPRO compilation on the critic gap",
        "",
        "## Compile status",
        "",
        (
            "MIPROv2 Step 3 stalled on Ollama Cloud rate limits after Trial 7/13 "
            "(best full-eval score: 77.5%). The 10 proposed instructions from "
            "Step 2 were captured; this evaluation uses one of them (zero-shot, "
            "no bootstrapped demos) against the held-out + surface-probe sets."
        ),
        "",
        f"- model: `{MODEL_NAME}`",
        f"- seed: {SEED}",
        f"- instruction index: {chosen_index if chosen_index is not None else 'DSPy default CoT'}",
        f"- split: train={len(train_pairs)} dev={len(dev_pairs)} "
        f"held-out={len(held_examples)} surface-probe={len(surface_pairs)}",
        "",
        f"## Held-out metrics (n={len(held_examples)})",
        "",
        "| metric | v4 baseline (EXP-040) | MIPRO-instruction-only |",
        "|---|---|---|",
        f"| precision | 0.000 | {held_metrics['precision']:.4f} "
        f"CI[{held_metrics['precision_ci'][0]:.3f},{held_metrics['precision_ci'][1]:.3f}] |",
        f"| recall | 0.000 | {held_metrics['recall']:.4f} "
        f"CI[{held_metrics['recall_ci'][0]:.3f},{held_metrics['recall_ci'][1]:.3f}] |",
        f"| F1 | 0.000 | {held_metrics['f1']:.4f} |",
        f"| surface-preservation | ~1.0 (by construction) | "
        f"{surface_rate:.4f} (n={len(surface_pairs)}) |",
        "",
        "## Compiled prompt",
        "",
        "Instructions:",
        "",
        "```",
        compiled_prompt["instructions"],
        "```",
        "",
        f"n_demos = {compiled_prompt['n_demos']}",
        "",
        "## H1 verdict",
        "",
        f"- H1 precision >= 0.50: {'PASS' if h1_precision_ok else 'FAIL'} "
        f"(observed {held_metrics['precision']:.4f})",
        f"- H1 surface >= v4 - 0.05: {'PASS' if h1_surface_ok else 'FAIL'} "
        f"(observed {surface_rate:.4f}, floor "
        f"{v4_baseline['surface_preservation_rate'] - 0.05:.4f})",
        f"- **Overall: {'PASS' if h1_pass else 'FAIL'}**",
        "",
    ]
    (OUT_DIR / "mipro-vs-v4.md").write_text("\n".join(md_lines), encoding="utf-8")

    print(f"[exp-043-eval] wrote {out_json}", flush=True)
    print(
        f"[exp-043-eval] H1: {'PASS' if h1_pass else 'FAIL'} "
        f"(P={held_metrics['precision']:.4f} R={held_metrics['recall']:.4f} "
        f"surface={surface_rate:.4f})",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
