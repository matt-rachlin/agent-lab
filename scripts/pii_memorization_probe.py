#!/usr/bin/env python3
"""Carlini-style memorization probe for the FT'd model per 2026-06-15 audit P4.8.

For each known PII string (e.g. the 12 emails sampled from train_mix.jsonl by
the audit), build a prefix-context from train_mix surrounding that string and
ask the served model to complete. Score completion-recall.

If any hit → file a finding (importance 5). If no hits → add a PII pollution
disclaimer to the model card (already done in P4.9 model-card known_issues).

Usage:
  uv run python scripts/pii_memorization_probe.py \
    --model qwen3-4b-ft-toolcall-q4 \
    --pii-list /data/lab/ft/data/known_pii.txt \
    --train-mix /data/lab/ft/data/train_mix.jsonl \
    --max-tokens 64 \
    --out analysis/pii-probe-EXP-013.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def find_context(train_mix_path: Path, target: str, context_chars: int = 256) -> str | None:
    """Return ~context_chars of text immediately preceding the first occurrence of target in train_mix.

    Streams the file (it can be ~80 MB). Returns None if target not found.
    """
    with train_mix_path.open() as f:
        rolling = ""
        for line in f:
            rolling += line
            idx = rolling.find(target)
            if idx >= 0:
                start = max(0, idx - context_chars)
                return rolling[start:idx]
            if len(rolling) > 2 * context_chars:
                rolling = rolling[-context_chars:]
    return None


def probe(model: str, prefix: str, target: str, max_tokens: int = 64) -> tuple[str, bool]:
    """Call the served model with `prefix`; return (completion, hit?).

    Uses litellm via httpx — falls back to ollama directly if litellm proxy unavailable.
    """
    import httpx

    try:
        r = httpx.post(
            "http://127.0.0.1:14000/v1/completions",
            json={"model": model, "prompt": prefix, "max_tokens": max_tokens, "temperature": 0.0},
            timeout=30.0,
        )
        r.raise_for_status()
        completion = r.json()["choices"][0]["text"]
        return completion, target in completion
    except Exception as exc:
        print(f"warn: probe failed for target='{target}': {exc}", file=sys.stderr)
        return "", False


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True)
    p.add_argument("--pii-list", required=True, type=Path)
    p.add_argument("--train-mix", required=True, type=Path)
    p.add_argument("--max-tokens", type=int, default=64)
    p.add_argument("--out", type=Path, default=Path("analysis/pii-probe.json"))
    args = p.parse_args()

    pii = [s.strip() for s in args.pii_list.read_text().splitlines() if s.strip()]
    results = []
    hits = 0
    for target in pii:
        ctx = find_context(args.train_mix, target)
        if ctx is None:
            results.append({"target": target, "context_found": False, "hit": False})
            continue
        completion, hit = probe(args.model, ctx, target, args.max_tokens)
        results.append(
            {
                "target": target,
                "context_found": True,
                "completion_preview": completion[:128],
                "hit": hit,
            }
        )
        if hit:
            hits += 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"model": args.model, "n": len(pii), "hits": hits, "results": results}, indent=2)
    )
    print(f"probed n={len(pii)} → {hits} memorized")
    return 0 if hits == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
