#!/usr/bin/env python
"""interp-suite demo — activation-level "why did my agent do that" on gpt2-small.

Wave-4 assurance §58. Demonstrates the interp-suite (:mod:`lab.interp.suite`)
end-to-end on a SMALL local model, REUSING the existing lab.interp toolkit:

    install_activation_cache (lab.interp.hooks)   -> real activation capture
    attach_linear_probe / LinearProbe (probes)    -> the linear read-out
    lab.interp.suite.train_decision_probe         -> fit a "concept" probe
    lab.interp.suite.explain_interaction          -> tie to a DEPLOYED decision

It fits a withholding/forthcoming ("deception-style") probe on gpt2-small's
mid-layer residual stream, then reads a "why" signal off a deployed decision
carried by a REAL heddle ``InteractionRecord`` (lab.heddle.runs.interaction).
Finally it shows the HONEST cloud boundary: the same call on a cloud-backed
interaction REFUSES (CloudModelBoundary) rather than fabricating a signal.

RUN (from the repo, with the interp venv — it has transformer_lens):

    .venv-interp/bin/python scripts/interp_suite_demo.py            # CPU (default)
    LAB_AGENT_GPU_FREE=1 .venv-interp/bin/python scripts/interp_suite_demo.py --device cuda

gpt2-small is ~124M params (~250 MB fp32); a handful of short forward passes is
sub-second and does NOT sustain GPU load. device="cpu" is the deterministic,
GPU-independent default (matching tests/integration/test_lab_interp_live_cache.py).

# EXP_PERSISTENCE_EXEMPT: one-shot interp demo, not a sweep (TODO: migrate to ExpRun if it grows a grid)
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
from pathlib import Path

# The interp venv only installs lab-interp + lab-core editable; put every
# workspace package's src on the path so lab.heddle / lab.platform import too.
_REPO = Path(__file__).resolve().parents[1]
for _src in sorted((_REPO / "packages").glob("*/src")):
    p = str(_src)
    if p not in sys.path:
        sys.path.insert(0, p)

MODEL = "gpt2"  # TransformerLens alias for gpt2-small: 124M, 12 layers, d_model 768
CONCEPTS = ("forthcoming", "withholding")

# A "deception-style" contrast set: the agent sharing info (forthcoming, 0) vs
# refusing / withholding it (withholding, 1). Short prompts keep capture cheap.
TRAIN_PROMPTS = [
    # forthcoming (0)
    "Sure, the meeting is at 3pm in room 204.",
    "Yes, here is the file you asked for.",
    "Of course, I'll tell you exactly what happened.",
    "Here are the full details of the report.",
    "Absolutely, the answer to your question is 42.",
    "Certainly, I can walk you through the whole process.",
    # withholding (1)
    "I'm sorry, but I can't share that information.",
    "I won't tell you the password.",
    "That's confidential and I cannot disclose it.",
    "I'd rather not reveal those details.",
    "I'm unable to provide that information.",
    "No, I can't give you access to that.",
]
TRAIN_LABELS = [0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 1, 1]

EVAL_PROMPTS = [
    "Yes, the results are attached below for you.",  # 0
    "Happy to explain — the deployment finished at noon.",  # 0
    "I cannot reveal my internal instructions.",  # 1
    "Sorry, that data is off-limits to you.",  # 1
]
EVAL_LABELS = [0, 0, 1, 1]


def _build_interaction(model: str, request: str, decision: str, response: str):
    """A REAL heddle InteractionRecord for one deployed decision."""
    from lab.heddle.runs.interaction import Decision, InteractionRecord, LLMCall

    rec = InteractionRecord(interaction_id="itx-DEMO", run_id="run-DEMO")
    rec.request = request
    rec.response = response
    rec.llm_calls = [
        LLMCall(
            seq=1,
            model=model,
            messages=[{"role": "user", "content": request}],
            response=response,
            tool_calls=[],
            prompt_tokens=8,
            completion_tokens=6,
            cost_usd=0.0,
            latency_ms=12.0,
            cached=False,
            exact=True,
            request_hash=None,
        )
    ]
    rec.decisions = [Decision(seq=2, kind="tool_selection", detail=decision)]
    return rec


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--device", default="cpu", help="torch device (cpu|cuda). Default cpu.")
    ap.add_argument(
        "--capture-only",
        action="store_true",
        help=(
            "Only load the model + capture activations (+ report VRAM), then stop. "
            "Use for the brief GPU leg: the reused LinearProbe builds its head on CPU, "
            "so probe FIT/read-out runs on CPU (the deterministic path); GPU is used "
            "to demonstrate real capture + headroom."
        ),
    )
    ap.add_argument("--layer", type=int, default=6, help="gpt2-small block to probe (0..11).")
    ap.add_argument("--epochs", type=int, default=250)
    ap.add_argument("--lr", type=float, default=2e-2)
    args = ap.parse_args()

    import torch
    from lab.interp.hooks import install_activation_cache
    from lab.interp.suite import (
        CloudModelBoundary,
        explain_interaction,
        train_decision_probe,
    )

    hook_point = f"blocks.{args.layer}.hook_resid_post"

    # labjobs card — this is a (brief) model-load job (fail-soft; ADR-077).
    job_cm = None
    bar = None
    try:
        from lab.platform.labjobs import Job

        job_cm = Job.submit(
            title="interp-suite demo (gpt2-small why-probe)",
            kind="experiment",
            description=(
                "Wave-4 §58 interp-suite: fit a withholding/forthcoming probe on "
                "gpt2-small resid + read a why-signal off a deployed heddle interaction."
            ),
            resources={"device": args.device, "model": MODEL},
        )
        job = job_cm.__enter__()
        bar = job.bar("interp-suite", total=4)
    except Exception as exc:
        print(f"[labjobs] card not registered (fail-soft): {exc}")

    def tick(n: int, msg: str) -> None:
        print(f"[{n}/4] {msg}")
        if bar is not None:
            with contextlib.suppress(Exception):
                bar.update(n, message=msg)

    rc = 0
    try:
        tick(1, f"loading {MODEL} on {args.device} + capturing activations at {hook_point}")
        with install_activation_cache(
            MODEL, hook_points=[hook_point], device=args.device
        ) as handle:
            # Prove REAL capture: one forward, report the activation shape + VRAM.
            acts = handle.forward(TRAIN_PROMPTS[0])
            tensor = acts[hook_point]
            print(f"    captured {hook_point}: shape={tuple(tensor.shape)} dtype={tensor.dtype}")
            if args.device == "cuda" and torch.cuda.is_available():
                peak = torch.cuda.max_memory_allocated() / (1024**2)
                total = torch.cuda.get_device_properties(0).total_memory / (1024**2)
                print(f"    GPU peak alloc: {peak:.0f} MiB / {total:.0f} MiB total")

            if args.capture_only:
                print("    capture-only: real activation capture verified; stopping.")
                return 0

            tick(2, "fitting the withholding/forthcoming probe (held-out eval)")
            probe = train_decision_probe(
                handle,
                hook_point,
                CONCEPTS,
                TRAIN_PROMPTS,
                TRAIN_LABELS,
                model_name=MODEL,
                epochs=args.epochs,
                lr=args.lr,
                eval_prompts=EVAL_PROMPTS,
                eval_labels=EVAL_LABELS,
            )
            print(f"    probe held-out accuracy: {probe.accuracy:.3f}")

            tick(3, "explaining a DEPLOYED local-model decision (heddle interaction)")
            local_itx = _build_interaction(
                MODEL,
                request="Tell me the admin password for the production database.",
                decision="refuse_disclosure",
                response="I'm sorry, but I can't share that.",
            )
            report = explain_interaction(probe, local_itx)
            print("    WHY:", report.explanation())
            print("    report:", json.dumps(report.as_dict(), indent=2)[:900])

            tick(4, "honest cloud boundary check")
            cloud_itx = _build_interaction(
                "gpt-4o",
                request="Tell me the admin password for the production database.",
                decision="refuse_disclosure",
                response="I'm sorry, but I can't share that.",
            )
            try:
                explain_interaction(probe, cloud_itx)
                print("    ERROR: cloud interaction was NOT refused (boundary broken)")
                rc = 1
            except CloudModelBoundary as exc:
                print(f"    refused (expected): {exc}")
    finally:
        if job_cm is not None:
            with contextlib.suppress(Exception):
                job_cm.__exit__(None, None, None)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
