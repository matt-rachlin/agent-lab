# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
#!/usr/bin/env python3
"""EXP-085b dispatch/promotion driver for every Trust Spine eval family.

Artifact families consume the immutable JSON bundle emitted by their model or
Harbor executor. BFCL and constraint call their shipped live batteries directly.
No upper-rung transition is attempted unless the custodian supplies the exact
Ed25519 signature for that run's canonical promotion payload.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from lab.eval.family_promoters import load_bundle
from lab.eval.promotion import get_promoter, load_builtin_promoters
from lab.platform.certification import promote
from lab.platform.exp_persistence import ExpRun

EXP_SLUG = "EXP-085B-TRUST-SPINE-PROMOTION"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--family", required=True)
    parser.add_argument("--model", default="qwen3-8b")
    parser.add_argument("--run-id", required=True, help="candidate experiment_run to promote")
    parser.add_argument("--config-hash")
    parser.add_argument("--artifact", type=Path, help="normalized bundle for artifact families")
    parser.add_argument(
        "--signature", help="custodian Ed25519 signature; absent means no promotion"
    )
    parser.add_argument("--out-dir", type=Path, default=Path("/data/lab/runs/exp085b"))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    load_builtin_promoters()
    promoter = get_promoter(args.family)
    if promoter is None:
        raise SystemExit(f"no registered promoter for {args.family!r}")

    config: dict[str, object] = {"run_id": args.run_id, "config_hash": args.config_hash}
    cells: list[dict[str, object]] = []
    if args.artifact is not None:
        config["artifact_path"] = str(args.artifact)
        raw_cells, _anchors, _anchor_map = load_bundle(args.artifact)
        cells = [dict(cell) for cell in raw_cells]
    elif args.family not in {"bfcl-v3-ast", "pbs-agent-constraint-v0.1"}:
        raise SystemExit("artifact family requires --artifact from its live model/Harbor executor")
    if args.family == "bfcl-v3-ast":
        config["anchors_by_class"] = {
            "tool_tuned": ["qwen3-4b-ft-toolcall-q4-latest", "gemma4-12b"],
            "general": ["qwen3-14b-q4", "llama3.1-8b-q4"],
        }

    out_dir = args.out_dir / args.family.replace("/", "_")
    with ExpRun(
        exp_slug=EXP_SLUG,
        out_dir=out_dir,
        run_label=f"{args.family}:{args.model}",
        params={"family": args.family, "model": args.model, "candidate_run": args.run_id},
        total_cells=max(1, len(cells)),
    ) as run:
        # Artifact executors have already persisted their raw model cells. This
        # second trace is the certification-normalized, independently regraded view.
        for cell in cells or [{"task_slug": "battery-aggregate", "seed": 0}]:
            run.record_cell(
                {
                    **cell,
                    "category": cell.get("category", args.family),
                    "status": "artifact_loaded",
                    "verified": False,
                }
            )
        evidence = promoter.run(args.model, config)
        payload = evidence.as_evidence_dict()
        payload["candidate_run_id"] = args.run_id
        payload["promotion_written"] = False
        if args.signature:
            payload["promotion_path"] = promote(
                evidence,
                actor=f"system:family-driver:{args.family}",
                signature=args.signature,
            )
            payload["promotion_written"] = True
        else:
            payload["promotion_blocked"] = "custodian signature not supplied"
        path = run.write_final(payload)
    print(
        json.dumps(
            {
                "family": args.family,
                "verdict": evidence.verdict,
                "result": str(path),
                "promotion_written": payload["promotion_written"],
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
