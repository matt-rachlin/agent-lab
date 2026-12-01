#!/usr/bin/env python3
"""Fail if a litellm route points at an ollama tag that doesn't exist.

Audit D8/X-8: two routes (`phi-4-q4`, `qwen3-8b-q5`) pointed at ollama tags that
were never pulled, so any sweep pinning them 404'd at dispatch — silently, since
nothing checked config-vs-reality. This wires that check into `just doctor`.

Reads every `ollama_chat/<tag>` route in conf/serving/litellm-config.yaml and
verifies `<tag>` is present in `ollama list`. Cloud aliases and llama-swap
(:8080) routes are ignored. Exit 1 on any missing tag.
"""

# LABJOBS_EXEMPT: sub-second config check
# LAB_COMPLETION_EXEMPT: no LLM calls
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml

CONFIG = Path(__file__).resolve().parent.parent / "conf" / "serving" / "litellm-config.yaml"


def _ollama_tags() -> set[str]:
    out = subprocess.run(
        ["ollama", "list"], capture_output=True, text=True, timeout=15, check=False
    ).stdout
    tags: set[str] = set()
    for line in out.splitlines()[1:]:  # skip header
        name = line.split()[0] if line.split() else ""
        if name:
            tags.add(name)
            # `ollama list` shows `phi4:latest`; a route may say `phi4` (==:latest).
            if name.endswith(":latest"):
                tags.add(name[: -len(":latest")])
    return tags


def main() -> int:
    if not CONFIG.exists():
        print(f"config not found: {CONFIG}", file=sys.stderr)
        return 2
    cfg = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    tags = _ollama_tags()
    if not tags:
        print("WARN: `ollama list` returned nothing; skipping drift check", file=sys.stderr)
        return 0
    missing: list[tuple[str, str]] = []
    for entry in cfg.get("model_list", []):
        route = str(entry.get("model_name", ""))
        model = str(entry.get("litellm_params", {}).get("model", ""))
        if not model.startswith("ollama_chat/"):
            continue
        tag = model[len("ollama_chat/") :]
        # ollama-cloud aliases (…:cloud / …-cloud) are served via ollama's cloud
        # passthrough and never appear in local `ollama list`; skip them.
        if tag.endswith(("-cloud", ":cloud")):
            continue
        if tag not in tags:
            missing.append((route, tag))
    if missing:
        print("litellm→ollama drift: routes pointing at absent ollama tags:")
        for route, tag in missing:
            print(f"  {route} -> {tag}  (no such ollama tag)")
        return 1
    print(f"litellm→ollama routes OK ({len(tags)} tags, no drift)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
