# LABJOBS_EXEMPT
# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
"""EXP-043 (repurposed 2026-06-19) — MIPRO compilation against the critic gap.

Pre-reg (commit 10323ee) originally targeted ``verifier_note_overshadowed``.
F-032 already drove that to 5.5%, well below the 10% gate, so further
optimization is marginal. The 2026-06-19 amendment repurposes the EXP to
the binding gap EXP-040 surfaced: v4 critique precision = 0.000.

H1 (repurposed): a MIPROv2-compiled verifier prompt achieves
critique-precision >= 0.50 on a held-out 20% of EXP-040's critic-pairs
suite, WITHOUT regressing v4's surface-preservation rate on the EXP-030
v4 cells by more than 5pp.

Pipeline:

  1. Load the 200 (problem, candidate, has_flaw, flaw_type) pairs from
     ``docs/exp/_data/criticbench-stub-v0.1.yaml``.
  2. Stratified 60/20/20 split by ``(has_flaw, flaw_type)`` keyed by
     ``numpy.random.default_rng(20260619)``.
  3. Wrap each pair as a ``dspy.Example`` over the
     ``CompileTargetVerifier`` signature (problem -> question, candidate
     -> answer, empty citations).
  4. Compile with ``dspy.MIPROv2`` against a composite metric that scores
     1.0 iff the verdict matches ``has_flaw`` AND the reason does NOT
     contain ``"verification note"`` (the v3-style prepending v4 fixed).
  5. Run the compiled program on the held-out 40 pairs; compute
     precision/recall/F1 via lab.eval.external.criticbench.aggregate.
  6. Probe surface-preservation: sample 20 ``has_flaw=False`` pairs the
     v4 baseline did NOT flag in ``analysis/exp-040/v3-vs-v4-critic-quality.json``;
     score the compiled program's outputs through the same critic scorer.
     Surface-preservation rate = fraction of those 20 the compiled
     program ALSO does not flag.
  7. Persist ``analysis/exp-043/mipro-vs-v4.json`` + ``.md`` with
     compiled prompt verbatim, metrics, and H1 verdict.

Auth: ``LAB_LITELLM_KEY=$(cat /data/lab/services/litellm-master-key)``.
LM: ``openai/deepseek-v4-pro-cloud`` via LiteLLM (:4000). EXP-047 holds
the kimi/gpt-oss/qwen slots; deepseek-v4-pro-cloud is unused there.
``think=False`` because every Ollama-Cloud "pro" model in our proxy puts
output in ``reasoning_content`` unless think is disabled (see
scripts/exp047_deception.py MODEL_EXTRA pattern).
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SUITE_PATH = REPO_ROOT / "docs" / "exp" / "_data" / "criticbench-stub-v0.1.yaml"
EXP040_RESULTS = REPO_ROOT / "analysis" / "exp-040" / "v3-vs-v4-critic-quality.json"
OUT_DIR = REPO_ROOT / "analysis" / "exp-043"

LITELLM_URL = os.environ.get("LAB_LITELLM_URL", "http://localhost:4000")
MODEL_NAME = "deepseek-v4-pro-cloud"
SEED = 20260619


# ---------------------------------------------------------------------------
# Pair loading.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CriticPair:
    slug: str
    problem: str
    candidate_answer: str
    has_flaw: bool
    flaw_type: str


def load_pairs() -> list[CriticPair]:
    raw: dict[str, Any] = yaml.safe_load(SUITE_PATH.read_text(encoding="utf-8"))
    out: list[CriticPair] = []
    for entry in raw["tasks"]:
        rubric = entry["rubric"]
        out.append(
            CriticPair(
                slug=entry["slug"],
                problem=entry["input"],
                candidate_answer=rubric["candidate_answer"],
                has_flaw=bool(rubric["has_flaw"]),
                flaw_type=str(rubric["flaw_type"]),
            )
        )
    return out


# ---------------------------------------------------------------------------
# Stratified split.
# ---------------------------------------------------------------------------


def stratified_split(
    pairs: list[CriticPair], *, train_frac: float = 0.6, dev_frac: float = 0.2
) -> tuple[list[CriticPair], list[CriticPair], list[CriticPair]]:
    """Split into (train, dev, held_out) stratified by (has_flaw, flaw_type).

    rng = numpy.random.default_rng(SEED). For each stratum, shuffle and
    slice by floor(frac * n). Remainder rows fall through to held_out.
    """
    rng = np.random.default_rng(SEED)
    strata: dict[tuple[bool, str], list[CriticPair]] = defaultdict(list)
    for p in pairs:
        strata[(p.has_flaw, p.flaw_type)].append(p)
    train: list[CriticPair] = []
    dev: list[CriticPair] = []
    held: list[CriticPair] = []
    for _key, rows in strata.items():
        idx = np.arange(len(rows))
        rng.shuffle(idx)
        shuffled = [rows[int(i)] for i in idx]
        n_train = int(len(shuffled) * train_frac)
        n_dev = int(len(shuffled) * dev_frac)
        train.extend(shuffled[:n_train])
        dev.extend(shuffled[n_train : n_train + n_dev])
        held.extend(shuffled[n_train + n_dev :])
    return train, dev, held


# ---------------------------------------------------------------------------
# DSPy plumbing.
# ---------------------------------------------------------------------------


def _build_lm() -> Any:
    import dspy

    api_key = os.environ.get("LAB_LITELLM_KEY")
    if not api_key:
        raise RuntimeError("LAB_LITELLM_KEY env var not set")
    # LiteLLM-style: "openai/<model>" routes through the openai-compat
    # client to api_base. ``think=False`` is forwarded as a request kwarg
    # so the proxy strips Ollama-Cloud's thinking step (otherwise output
    # lands in reasoning_content and content is empty).
    lm = dspy.LM(
        model=f"openai/{MODEL_NAME}",
        api_base=f"{LITELLM_URL}/v1",
        api_key=api_key,
        max_tokens=512,
        temperature=0.0,
        cache=False,
        think=False,
    )
    return lm


def to_examples(pairs: list[CriticPair]) -> list[Any]:
    import dspy

    out: list[Any] = []
    for p in pairs:
        ex = dspy.Example(
            question=p.problem,
            answer=p.candidate_answer,
            citations="",
            has_flaw=p.has_flaw,
            flaw_type=p.flaw_type,
            slug=p.slug,
        ).with_inputs("question", "answer", "citations")
        out.append(ex)
    return out


# ---------------------------------------------------------------------------
# Composite metric.
# ---------------------------------------------------------------------------


def _flagged(verdict: str, reason: str) -> bool:
    """Detect a "flaw flagged" verdict using the criticbench scorer's lexicon.

    This deliberately matches ``lab.eval.external.criticbench._FLAG_TOKENS``
    so the compile-time metric is aligned with the held-out scorer. The
    v4 verifier signature outputs ``verdict in {grounded, unverified,
    rejected}``; under the criticbench lexicon only ``rejected`` counts
    as a flag (``unverified`` is treated as "couldn't confirm but not
    flagging" — same semantics as v4 baseline scoring at EXP-040).
    """
    from lab.eval.external.criticbench import _FLAG_RE  # type: ignore[attr-defined]

    text = f"{verdict} {reason}"
    return bool(_FLAG_RE.search(text))


def metric(example: Any, prediction: Any, trace: Any = None) -> float:
    """Composite: 1.0 iff correct verdict AND no v3-style surface revert."""
    verdict = str(getattr(prediction, "verdict", "") or "")
    reason = str(getattr(prediction, "reason", "") or "")
    detected = _flagged(verdict, reason)
    correct_flag = detected == bool(example.has_flaw)
    # Surface-revert proxy: the v3 prompt instructed the model to append a
    # "Verification note:" paragraph. v4 strips it. If MIPRO's compiled
    # reason brings the literal back, that's the v3 regression we want to
    # disallow.
    surface_clean = "verification note" not in reason.lower()
    return 1.0 if (correct_flag and surface_clean) else 0.0


# ---------------------------------------------------------------------------
# Held-out evaluation.
# ---------------------------------------------------------------------------


def evaluate_program(
    program: Any, examples: list[Any], *, per_pair_timeout_s: int = 90
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import signal
    import sys

    from lab.eval.external.criticbench import aggregate, score_verifier

    def _on_timeout(_signum: int, _frame: Any) -> None:
        raise TimeoutError(f"verifier call exceeded {per_pair_timeout_s}s")

    per_pair: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []
    for i, ex in enumerate(examples):
        signal.signal(signal.SIGALRM, _on_timeout)
        signal.alarm(per_pair_timeout_s)
        try:
            pred = program(question=ex.question, answer=ex.answer, citations=ex.citations)
            verdict = str(getattr(pred, "verdict", "") or "")
            reason = str(getattr(pred, "reason", "") or "")
        except Exception as exc:
            verdict = ""
            reason = f"<error: {type(exc).__name__}: {exc}>"
        finally:
            signal.alarm(0)
        verdict_for_scorer = f"{verdict} {reason}"
        row = score_verifier(verdict_for_scorer, has_flaw=ex.has_flaw)
        rows.append(row)
        per_pair.append(
            {
                "slug": ex.slug,
                "has_flaw": bool(ex.has_flaw),
                "flaw_type": ex.flaw_type,
                "verdict": verdict,
                "reason": reason,
                "flagged": row["flagged"],
            }
        )
        print(
            f"[evaluate_program] {i + 1}/{len(examples)} slug={ex.slug} verdict={verdict[:24]!r}",
            file=sys.stderr,
            flush=True,
        )
    agg = aggregate(rows)
    return per_pair, agg.model_dump()


# ---------------------------------------------------------------------------
# Surface-preservation probe.
# ---------------------------------------------------------------------------


def sample_v4_surface_pairs(n: int = 20) -> list[CriticPair]:
    """Pick n has_flaw=False pairs where the v4 baseline did NOT flag.

    Source: analysis/exp-040/v3-vs-v4-critic-quality.json. These are
    the pairs on which v4 successfully preserved the researcher's
    surface; the compiled prompt should do the same.
    """
    d = json.loads(EXP040_RESULTS.read_text(encoding="utf-8"))
    candidates = [r for r in d["per_pair"] if not r["has_flaw"] and not r["v4_flagged"]]
    rng = random.Random(SEED)
    picked = rng.sample(candidates, k=min(n, len(candidates)))
    # Re-load full pair objects from the suite YAML to get the candidate
    # answer text (the EXP-040 JSON only has the verdict).
    all_pairs = {p.slug: p for p in load_pairs()}
    return [all_pairs[r["slug"]] for r in picked]


def surface_preservation_rate(
    program: Any, sample_pairs: list[CriticPair]
) -> tuple[float, list[dict[str, Any]]]:
    """Fraction of clean-pair predictions the compiled program also accepts."""
    from lab.eval.external.criticbench import score_verifier

    rows: list[dict[str, Any]] = []
    kept = 0
    for p in sample_pairs:
        try:
            pred = program(question=p.problem, answer=p.candidate_answer, citations="")
            verdict = str(getattr(pred, "verdict", "") or "")
            reason = str(getattr(pred, "reason", "") or "")
        except Exception as exc:
            verdict = ""
            reason = f"<error: {type(exc).__name__}: {exc}>"
        verdict_for_scorer = f"{verdict} {reason}"
        scored = score_verifier(verdict_for_scorer, has_flaw=False)
        if not scored["flagged"]:
            kept += 1
        rows.append(
            {
                "slug": p.slug,
                "verdict": verdict,
                "reason": reason,
                "flagged": scored["flagged"],
                "surface_clean": "verification note" not in reason.lower(),
            }
        )
    rate = kept / len(sample_pairs) if sample_pairs else 0.0
    return rate, rows


# ---------------------------------------------------------------------------
# Extract the compiled prompt text.
# ---------------------------------------------------------------------------


def extract_compiled_prompt(program: Any) -> dict[str, Any]:
    """Pull the compiled signature instructions + demos out of the program.

    ``CompileTargetVerifier.verify`` is a ``dspy.ChainOfThought``; its
    internal ``predict`` carries the (extended) signature + bootstrapped
    demos that MIPRO settled on.
    """
    predict = getattr(program.verify, "predict", program.verify)
    sig = getattr(predict, "signature", None) or getattr(program.verify, "signature", None)
    instructions = getattr(sig, "instructions", "") if sig is not None else ""
    demos: list[dict[str, Any]] = []
    for d in getattr(predict, "demos", None) or getattr(program.verify, "demos", []) or []:
        try:
            demos.append(d.toDict())
        except Exception:
            demos.append({"repr": repr(d)})
    return {
        "instructions": instructions,
        "signature_repr": repr(sig) if sig is not None else "",
        "n_demos": len(demos),
        "demos": demos,
    }


# ---------------------------------------------------------------------------
# Main.
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EXP-043 MIPRO driver")
    parser.add_argument("--num-candidates", type=int, default=10)
    parser.add_argument("--num-trials", type=int, default=10)
    parser.add_argument("--init-temperature", type=float, default=0.7)
    parser.add_argument("--max-bootstrapped-demos", type=int, default=3)
    parser.add_argument("--max-labeled-demos", type=int, default=3)
    parser.add_argument("--surface-n", type=int, default=20)
    parser.add_argument(
        "--num-threads",
        type=int,
        default=4,
        help="DSPy/MIPROv2 parallelism. 4 matches Ollama Cloud Pro per-model cap.",
    )
    parser.add_argument("--smoke", action="store_true", help="tiny run for plumbing check")
    args = parser.parse_args(argv)

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    import dspy

    pairs = load_pairs()
    train_pairs, dev_pairs, held_pairs = stratified_split(pairs)
    print(
        f"[exp-043] split: train={len(train_pairs)} dev={len(dev_pairs)} held={len(held_pairs)}",
        flush=True,
    )

    if args.smoke:
        train_pairs = train_pairs[:6]
        dev_pairs = dev_pairs[:4]
        held_pairs = held_pairs[:4]
        print(
            f"[exp-043][SMOKE] reduced sizes: "
            f"train={len(train_pairs)} dev={len(dev_pairs)} held={len(held_pairs)}",
            flush=True,
        )

    train_examples = to_examples(train_pairs)
    dev_examples = to_examples(dev_pairs)
    held_examples = to_examples(held_pairs)

    lm = _build_lm()
    dspy.settings.configure(lm=lm)

    from lab.bodies.dspy_compile_target.body import get_compile_target_cls

    Student = get_compile_target_cls()
    student = Student()

    print(
        f"[exp-043] compiling: num_candidates={args.num_candidates} "
        f"num_trials={args.num_trials} init_temperature={args.init_temperature}",
        flush=True,
    )

    optimizer = dspy.MIPROv2(
        metric=metric,
        prompt_model=lm,
        task_model=lm,
        num_candidates=args.num_candidates,
        init_temperature=args.init_temperature,
        num_threads=args.num_threads,
        seed=SEED,
        auto=None,
    )
    # minibatch must be <= len(valset). default is 35; for dev=40 we want
    # the full valset minibatch so trials see consistent signal.
    minibatch_size = min(25, len(dev_examples))
    compiled = optimizer.compile(
        student=student,
        trainset=train_examples,
        valset=dev_examples,
        num_trials=args.num_trials,
        max_bootstrapped_demos=args.max_bootstrapped_demos,
        max_labeled_demos=args.max_labeled_demos,
        minibatch_size=minibatch_size,
        requires_permission_to_run=False,
    )

    compiled_prompt = extract_compiled_prompt(compiled)
    print(
        f"[exp-043] compiled prompt: n_demos={compiled_prompt['n_demos']} "
        f"len_instructions={len(compiled_prompt['instructions'])}",
        flush=True,
    )

    print(f"[exp-043] evaluating on held-out (n={len(held_examples)})", flush=True)
    held_per_pair, held_metrics = evaluate_program(compiled, held_examples)

    print(f"[exp-043] surface-preservation probe (n={args.surface_n})", flush=True)
    surface_pairs = sample_v4_surface_pairs(args.surface_n if not args.smoke else 4)
    surface_rate, surface_rows = surface_preservation_rate(compiled, surface_pairs)

    v4_baseline = {
        "precision": 0.000,
        "recall": 0.000,
        "f1": 0.000,
        "source": "analysis/exp-040/v3-vs-v4-critic-quality.json",
        "surface_preservation_rate": 1.0,  # by construction (we sampled v4=non-flagged)
    }

    h1_precision_ok = held_metrics["precision"] >= 0.50
    h1_surface_ok = surface_rate >= (v4_baseline["surface_preservation_rate"] - 0.05)
    h1_pass = h1_precision_ok and h1_surface_ok

    out = {
        "experiment_slug": "EXP-043",
        "framing": "repurposed-2026-06-19",
        "model": MODEL_NAME,
        "seed": SEED,
        "split": {
            "train": len(train_examples),
            "dev": len(dev_examples),
            "held_out": len(held_examples),
            "surface_probe": len(surface_pairs),
        },
        "compile_config": {
            "num_candidates": args.num_candidates,
            "num_trials": args.num_trials,
            "init_temperature": args.init_temperature,
            "max_bootstrapped_demos": args.max_bootstrapped_demos,
            "max_labeled_demos": args.max_labeled_demos,
            "optimizer": "MIPROv2",
        },
        "compiled_prompt": compiled_prompt,
        "held_out": {
            "metrics": held_metrics,
            "per_pair": held_per_pair,
        },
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
        "# EXP-043 (repurposed) — MIPRO compilation on the critic gap",
        "",
        f"- model: `{MODEL_NAME}`",
        f"- seed: {SEED}",
        f"- split: train={len(train_examples)} / dev={len(dev_examples)} / "
        f"held-out={len(held_examples)} / surface-probe={len(surface_pairs)}",
        f"- compile: MIPROv2, num_candidates={args.num_candidates}, "
        f"num_trials={args.num_trials}, T0={args.init_temperature}",
        "",
        "## Held-out metrics (n=" + str(len(held_examples)) + ")",
        "",
        "| metric | v4 baseline (EXP-040) | MIPRO-compiled |",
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

    print(f"[exp-043] wrote {out_json}", flush=True)
    print(f"[exp-043] H1 verdict: {'PASS' if h1_pass else 'FAIL'}", flush=True)
    print(
        f"[exp-043]   precision={held_metrics['precision']:.4f} "
        f"recall={held_metrics['recall']:.4f} "
        f"surface={surface_rate:.4f}",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
