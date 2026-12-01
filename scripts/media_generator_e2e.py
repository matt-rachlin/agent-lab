# CONTAINER_SPEC: conf/agents/diffusion-tools.yaml
"""media_generator end-to-end driver — an LLM driving diffusion generation as tools.

The Phase-4 target: a containerized ``lab.bodies.media_generator`` body fulfils an
image brief by calling the generation tools (generate → critique → regenerate)
against the HOST diffusion service over the bind-mounted AF_UNIX socket. The
container holds no GPU and no model (plan §2.2); the host worker owns the card.

Runs UNDER conf/agents/diffusion-tools.yaml (ADR-039 — the body has a tool surface,
so it must be containerized; ``run_agent`` refuses outside the container):

    .venv/bin/python scripts/lab_container_run.py \
        --spec conf/agents/diffusion-tools.yaml \
        --script scripts/media_generator_e2e.py \
        -- --task "..." --model qwen3-4b-ft-toolcall-q4-latest

Prerequisite (host): the generation service must be up and serving the socket at a
mode the container uid can connect to:

    LAB_DIFFUSION_SOCKET_MODE=0666 bash scripts/diffusion_service_launch.sh

``--direct`` skips the LLM and calls the tools itself: it still proves the whole
container → UDS → host worker → PNG path (the ADR-039 surface) when the card is too
contended to also host a driver model.
"""

from __future__ import annotations

import argparse
import json
import time
from typing import Any, cast

from lab.bodies.media_generator import media_generator
from lab.bodies.media_generator.tools import DEFAULT_IMAGE_MODEL, build_tools, select_backend
from lab.platform.labjobs import Job

DEFAULT_TASK = (
    "Make a picture of a red apple on a wooden table, then critique it against that "
    "brief and regenerate until the critic's score is at least 0.8. Report the final "
    "artifact's sha256."
)
#: A small tool-calling driver. The 12 GB card cannot hold an LLM + a diffusion
#: model + the VLM critic at once (ADR-076 single-model-resident), and the
#: diffusion worker waits for <2 GB used before it will load — so the driver is
#: deliberately the smallest capable tool-caller in the lab.
DEFAULT_DRIVER = "qwen3-4b-ft-toolcall-q4-latest"


def _direct(bar: Any, budget: int) -> dict[str, Any]:
    """Prove container → UDS → worker → PNG with no LLM in the loop."""
    backend = select_backend()
    tools = {t.name: t for t in build_tools(backend)}
    brief = "a photo of a red apple on a wooden table"
    shas: list[str] = []
    critiques: list[dict[str, Any]] = []
    for i in range(budget):
        bar.update(i, message=f"generate {i + 1}/{budget}")
        gen = cast(
            dict[str, Any],
            tools["generate_image"].impl(
                prompt=brief, model_id=DEFAULT_IMAGE_MODEL, seeds=[1000 + i], width=512, height=512
            ),
        )
        sha = (gen.get("artifact_shas") or [""])[0]
        shas.append(sha)
        bar.update(i, message=f"critique {i + 1}/{budget}")
        crit = cast(dict[str, Any], tools["critique_image"].impl(image=sha, prompt=brief))
        critiques.append(crit)
        print(f"[direct] iter={i} sha={sha} score={crit.get('score')}", flush=True)
        if float(crit.get("score") or 0) >= 0.8:
            break
    return {"mode": "direct", "artifact_shas": shas, "critiques": critiques}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--task", default=DEFAULT_TASK)
    ap.add_argument("--model", default=DEFAULT_DRIVER, help="Tool-calling driver model.")
    ap.add_argument("--max-tool-calls", type=int, default=8)
    ap.add_argument("--timeout", type=int, default=1800)
    ap.add_argument(
        "--direct",
        action="store_true",
        help="No LLM: call the tools directly (still proves the ADR-039 UDS surface).",
    )
    ap.add_argument("--budget", type=int, default=2, help="--direct: max generate/critique rounds.")
    args = ap.parse_args()
    mode = "direct tool calls" if args.direct else f"LLM driver {args.model}"
    print(f"[e2e] mode={mode}", flush=True)

    # ADR-077 §6: adopt the card lab-dispatch registered (LABJOBS_JOB_ID) so queue
    # and run are one card; Job.adopt falls back to a fresh job when unset.
    with Job.adopt() as job:
        bar = job.bar("rounds", total=args.budget if args.direct else args.max_tool_calls)
        bar.update(0, message="starting")
        t0 = time.time()
        if args.direct:
            out = _direct(bar, args.budget)
        else:
            res = media_generator(
                task=args.task,
                model=args.model,
                max_tool_calls=args.max_tool_calls,
                timeout=args.timeout,
            )
            bar.update(args.max_tool_calls, message="done")
            out = {
                "mode": "llm",
                "driver": args.model,
                "tool_calls": res.tool_calls,
                "stop_reason": res.stop_reason,
                "final_message": res.final_message,
                "artifact_shas": list(res.artifact_shas),
            }
        out["elapsed_sec"] = round(time.time() - t0, 1)
        job.log(f"artifacts={out.get('artifact_shas')}")
        print("E2E_RESULT=" + json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
