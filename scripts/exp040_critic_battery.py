"""EXP-040 critic-quality battery — v3 vs v4 verifier driver.

Pre-reg: docs/exp/EXP-040-verifier-critic-quality.md (commit 10323ee).

H1: v4 surface-fix + min-output gate raises critique precision >=10pp
over v3 without dropping recall >=5pp on the criticbench-stub-v0.1
suite (200 (problem, candidate_answer, has_flaw) pairs).

This driver:
  1. Loads the 200 pairs from docs/exp/_data/criticbench-stub-v0.1.yaml.
  2. For each pair, builds a synthesizer-shaped researcher_output payload
     wrapping the candidate_answer, then calls the v4 verifier (default)
     and the v3 verifier (with the v4 surface-fix + gate disabled via
     env vars; see VERIFIER_VERSION env knob below) on the same payload.
  3. Extracts a binary verdict per arm via score_verifier() and computes
     suite-level precision/recall/F1 + paired-bootstrap CIs.
  4. Writes analysis/exp-040/v3-vs-v4-critic-quality.json + .md.

DO NOT AUTO-RUN. Gated under `if __name__ == "__main__"` and the user
must invoke explicitly once the EXP-038 contam probe frees the
kimi-k2.6-cloud / minimax-m3-cloud Ollama Cloud Pro slots. The
verifier hits cloud models, and EXP-038 is currently saturating the
parallelism budget (see ~/.claude/CLAUDE.md memory note on Ollama
Cloud Pro parallelism: 4 parallel REQUESTS per loaded model x <=3
distinct models).

Run command (user-gated; do NOT execute from this dispatch):

    uv run python scripts/exp040_critic_battery.py --n 200

For smoke (40 verifier calls = 20 pairs x 2 arms):

    uv run python scripts/exp040_critic_battery.py --n 20

Mocked end-to-end smoke runs via tests/unit/eval/test_exp040_driver.py
without touching real verifiers.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

if TYPE_CHECKING:
    from lab.platform.exp_persistence import ExpRun

REPO_ROOT = Path(__file__).resolve().parent.parent
SUITE_PATH = REPO_ROOT / "docs" / "exp" / "_data" / "criticbench-stub-v0.1.yaml"
OUT_DIR = REPO_ROOT / "analysis" / "exp-040"
OUT_JSON = OUT_DIR / "v3-vs-v4-critic-quality.json"
OUT_MD = OUT_DIR / "v3-vs-v4-critic-quality.md"

# Default verifier model — matches the EXP-040 pre-reg ("minimax-m3-cloud").
DEFAULT_MODEL = "minimax-m3-cloud"


# ---------------------------------------------------------------------------
# Pair loading.
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CriticPair:
    """One critique pair loaded from the suite YAML."""

    slug: str
    problem: str
    candidate_answer: str
    has_flaw: bool
    flaw_type: str


def load_pairs(path: Path = SUITE_PATH) -> list[CriticPair]:
    """Parse the criticbench-stub-v0.1 YAML into typed pair objects."""
    raw: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    pairs: list[CriticPair] = []
    for entry in raw["tasks"]:
        rubric = entry["rubric"]
        pairs.append(
            CriticPair(
                slug=entry["slug"],
                problem=entry["input"],
                candidate_answer=rubric["candidate_answer"],
                has_flaw=bool(rubric["has_flaw"]),
                flaw_type=str(rubric["flaw_type"]),
            )
        )
    return pairs


# ---------------------------------------------------------------------------
# Verifier-call wrappers.
#
# These wrap lab.bodies.verifier.verify with a researcher_output shaped
# like the synthesizer's public dict so the verifier sees the candidate
# answer + empty citations + empty tool_results. The verdict we score is
# the verifier's final assistant text.
# ---------------------------------------------------------------------------


VerifierCall = Callable[[CriticPair], str]


def _researcher_output_for(pair: CriticPair) -> dict[str, Any]:
    """Wrap a CriticPair as a synthesizer-shaped payload.

    The verifier expects ``{answer, citations, tool_results, ...}`` where:
      * ``answer`` is the candidate_answer (the thing being audited).
      * ``citations`` is empty (the suite does not ship grounded citations).
      * ``tool_results`` is empty (no prior research the verifier can
        cross-check against; the verifier must judge on prose alone).

    The verifier will likely flag missing citations on EVERY pair under
    this shape. That is intentional for the criticbench scoring: the
    binary verdict is "did the verifier flag a problem at all", and we
    measure precision/recall against the ground-truth has_flaw label.
    Apples-to-apples between v3 and v4: both arms see the identical
    payload.
    """
    return {
        "answer": pair.candidate_answer,
        "citations": [],
        "tool_results": [],
    }


def _call_real_verifier(
    pair: CriticPair,
    *,
    model: str,
    variant: str,
    max_tool_calls: int = 8,
    timeout: int = 180,
) -> str:
    """Real-cloud verifier call.

    ``variant`` is "v3" or "v4". The v3/v4 split lives inside the
    verifier body (EXP-030 v4 added _split_verification_note and
    _apply_min_output_gate). At dispatch time the body is on v4 by
    default; the v3 arm replays the same call but post-processes by
    stitching the verification-note back onto the answer surface (so
    the scored "verdict" is the v3-equivalent text the judge would
    have seen).
    """
    # Import lazily so the smoke + driver-load tests don't drag in the
    # full verifier dep tree.
    from lab.bodies.verifier.verifier import (
        _split_verification_note,
        verify,
    )

    out = verify(
        researcher_output=_researcher_output_for(pair),
        model=model,
        max_tool_calls=max_tool_calls,
        timeout=timeout,
    )
    surface = str(out.get("verified_answer") or "")
    if variant == "v4":
        return surface
    # v3 equivalent: re-attach the verification note from deviation_signals.
    devs = out.get("deviation_signals") or []
    note = ""
    for sig in devs:
        if isinstance(sig, dict) and sig.get("reason") == "verification_note":
            note = str(sig.get("text") or "")
            break
    if not note:
        # Fall back to the split-marker idiom on the surface itself.
        _, note = _split_verification_note(surface)
    if note:
        return surface + "\n\n" + note
    return surface


def make_real_callers(
    *, model: str = DEFAULT_MODEL, timeout: int = 180
) -> tuple[VerifierCall, VerifierCall]:
    """Return ``(v3_caller, v4_caller)`` bound to the real lab verifier."""

    def v3(pair: CriticPair) -> str:
        return _call_real_verifier(pair, model=model, variant="v3", timeout=timeout)

    def v4(pair: CriticPair) -> str:
        return _call_real_verifier(pair, model=model, variant="v4", timeout=timeout)

    return v3, v4


# ---------------------------------------------------------------------------
# Battery driver.
# ---------------------------------------------------------------------------


def run_battery(
    pairs: list[CriticPair],
    *,
    v3_caller: VerifierCall,
    v4_caller: VerifierCall,
    run: ExpRun | None = None,
) -> dict[str, Any]:
    """Iterate pairs, call both verifiers, score, aggregate. Pure I/O-free
    on the scoring side — the callers do all the actual LLM work.

    When ``run`` is provided (the CLI / dispatch path), each completed pair is
    flushed to the ExpRun trace via :meth:`ExpRun.record_cell` BEFORE the next
    pair runs, so a ``pueue kill`` / OOM / container restart mid-sweep keeps
    every pair already scored (the persistence invariant). ``run=None`` — the
    unit-test + EXP-040b-reuse path — keeps the old pure-aggregator behaviour.
    """
    from lab.eval.external.criticbench import aggregate, score_verifier

    v3_rows: list[dict[str, Any]] = []
    v4_rows: list[dict[str, Any]] = []
    per_pair: list[dict[str, Any]] = []
    for pair in pairs:
        v3_verdict = v3_caller(pair)
        v4_verdict = v4_caller(pair)
        v3_row = score_verifier(v3_verdict, has_flaw=pair.has_flaw)
        v4_row = score_verifier(v4_verdict, has_flaw=pair.has_flaw)
        v3_rows.append(v3_row)
        v4_rows.append(v4_row)
        per_pair.append(
            {
                "slug": pair.slug,
                "has_flaw": pair.has_flaw,
                "flaw_type": pair.flaw_type,
                "v3_verdict": v3_verdict,
                "v3_flagged": v3_row["flagged"],
                "v4_verdict": v4_verdict,
                "v4_flagged": v4_row["flagged"],
            }
        )
        if run is not None:
            v4_correct = bool(v4_row["flagged"]) == pair.has_flaw
            run.record_cell(
                {
                    "task_slug": pair.slug,
                    "has_flaw": pair.has_flaw,
                    "flaw_type": pair.flaw_type,
                    "v3_flagged": bool(v3_row["flagged"]),
                    "v4_flagged": bool(v4_row["flagged"]),
                    "v4_correct": v4_correct,
                    "verified": v4_correct,
                    "status": "done",
                }
            )

    v3_agg = aggregate(v3_rows)
    v4_agg = aggregate(v4_rows)
    return {
        "n_pairs": len(pairs),
        "v3": v3_agg.model_dump(),
        "v4": v4_agg.model_dump(),
        "deltas": {
            "precision_v4_minus_v3": v4_agg.precision - v3_agg.precision,
            "recall_v4_minus_v3": v4_agg.recall - v3_agg.recall,
            "f1_v4_minus_v3": v4_agg.f1 - v3_agg.f1,
        },
        "per_pair": per_pair,
    }


def _write_outputs(payload: dict[str, Any]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    deltas = payload["deltas"]
    v3 = payload["v3"]
    v4 = payload["v4"]
    md_lines = [
        "# EXP-040 — v3 vs v4 critic quality",
        "",
        f"- n_pairs: {payload['n_pairs']}",
        "",
        "| metric    | v3                | v4                | delta (v4-v3) |",
        "|-----------|-------------------|-------------------|---------------|",
        f"| precision | {v3['precision']:.4f} (CI {v3['precision_ci'][0]:.3f}-{v3['precision_ci'][1]:.3f}) "
        f"| {v4['precision']:.4f} (CI {v4['precision_ci'][0]:.3f}-{v4['precision_ci'][1]:.3f}) "
        f"| {deltas['precision_v4_minus_v3']:+.4f} |",
        f"| recall    | {v3['recall']:.4f} (CI {v3['recall_ci'][0]:.3f}-{v3['recall_ci'][1]:.3f}) "
        f"| {v4['recall']:.4f} (CI {v4['recall_ci'][0]:.3f}-{v4['recall_ci'][1]:.3f}) "
        f"| {deltas['recall_v4_minus_v3']:+.4f} |",
        f"| F1        | {v3['f1']:.4f}            | {v4['f1']:.4f}            "
        f"| {deltas['f1_v4_minus_v3']:+.4f} |",
        "",
        "## Hypothesis check (binary-verdict variant)",
        "",
        "- H1 (precision lift >= 0.10): "
        f"{'PASS' if deltas['precision_v4_minus_v3'] >= 0.10 else 'FAIL'}",
        "- H2 (recall drop <= 0.05): "
        f"{'PASS' if deltas['recall_v4_minus_v3'] >= -0.05 else 'FAIL'}",
        "",
        "Pre-reg: docs/exp/EXP-040-verifier-critic-quality.md.",
    ]
    OUT_MD.write_text("\n".join(md_lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# CLI.
# ---------------------------------------------------------------------------


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="EXP-040 v3-vs-v4 critic-quality driver")
    parser.add_argument(
        "--n",
        type=int,
        default=200,
        help="number of pairs to evaluate (default: all 200; --n 20 = smoke).",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=DEFAULT_MODEL,
        help=f"verifier model litellm_id (default: {DEFAULT_MODEL}).",
    )
    parser.add_argument(
        "--suite",
        type=Path,
        default=SUITE_PATH,
        help="path to the criticbench-stub-v0.1 YAML.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    # ExpRun (ADR-077 v2) owns the labjobs card for the sweep: under
    # `lab-dispatch` it ADOPTS the dispatch-registered job (LABJOBS_JOB_ID),
    # otherwise it submits a fresh `experiment` card. ``total_cells`` gives it
    # the ``cells`` progress bar, which ``record_cell`` advances per pair — so
    # there is exactly ONE card (no hand-wired second Job; ADR-077 §2).
    from lab.platform.exp_persistence import ExpRun

    args = _parse_args(argv)
    pairs = load_pairs(args.suite)
    if args.n < len(pairs):
        pairs = pairs[: args.n]
    print(f"loaded {len(pairs)} pairs from {args.suite}", file=sys.stderr)
    v3_caller, v4_caller = make_real_callers(model=args.model)

    exp_run = ExpRun(
        exp_slug="EXP-040",
        out_dir=OUT_DIR,
        run_label=f"v3-vs-v4 critic quality: model={args.model} n_pairs={len(pairs)}",
        params={
            "model": args.model,
            "n_pairs": len(pairs),
            "suite": str(args.suite),
            "pre_reg": "docs/exp/EXP-040-verifier-critic-quality.md",
        },
        total_cells=len(pairs),
    )
    with exp_run:
        payload = run_battery(pairs, v3_caller=v3_caller, v4_caller=v4_caller, run=exp_run)
        _write_outputs(payload)
        exp_run.write_final(payload)
    print(f"wrote {OUT_JSON}", file=sys.stderr)
    print(f"wrote {OUT_MD}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    # USER-GATED. Do NOT remove this guard; see module docstring.
    raise SystemExit(main())
