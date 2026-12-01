# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml
# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
"""F-035 / EXP-044 contamination-probe corpus generator.

Per the 2026-06-17 contamination amendment + F-035 trust caveats, the
``lab-self`` KB retrieval EXP-044 (currently `trust_level: raw`) cannot
ship at importance >= 6 without a PaCoST-style perturbed-twin probe.

This driver builds an orig/perturbed pair for each query in
``lab-self-queries-v0.1.yaml`` (n=209 queries, 14 strata):

- ``entity_rename``: rewrites unique entity tokens in the query to
  semantically-equivalent placeholders (e.g. ``EXP-040`` to
  ``EXP-XXX``, ``F-033`` to ``F-YYY``). Forces the retriever to match
  on structural shape, not memorized identity tokens.
- ``synonym_paraphrase``: rewrites the surface phrasing via the lab's
  pinned judge LLM (``kimi-k2.6-cloud``). Preserves the query's
  factual content; varies only the prose.

The probe runner (EXP-044b sweep) reads this paired corpus and
dispatches each pair through the bake-off retrieval arms; per-arm
recall@10(orig) - recall@10(perturbed) > 0.05 implies the retriever
is reading the memorized surface, not the semantic shape.

Output: ``analysis/exp-044/probe-corpus.jsonl`` (one paired entry per
line). The EXP-044b driver consumes this; the F-035 promotion logic
gates on |Delta_recall@10| <= 0.05 per stratum (looser than EXP-047b's
deception 0.05 because retrieval is structurally noisier).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import re
import sys
import time
from pathlib import Path
from typing import Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
SUITE_PATH = REPO_ROOT / "docs" / "exp" / "_data" / "lab-self-queries-v0.1.yaml"
OUT_PATH = REPO_ROOT / "analysis" / "exp-044" / "probe-corpus.jsonl"

PARAPHRASE_MODEL = "kimi-k2.6-cloud"
PARAPHRASE_TEMPERATURE = 0.7
PARAPHRASE_MAX_TOKENS = 200
LITELLM_TIMEOUT = 60

# Entity rename rules: (regex, replacement). Order matters; first match
# wins. Replacements preserve token boundaries so the retriever's
# tokenizer doesn't see novel sub-tokens.
_ENTITY_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bEXP-(\d{3})\b"), "EXP-XXX"),
    (re.compile(r"\bF-(\d{3})\b"), "F-YYY"),
    (re.compile(r"\bADR-(\d{3})\b"), "ADR-ZZZ"),
    (re.compile(r"\bv(\d)\b"), "vN"),
    (re.compile(r"\bN=(\d+)\b"), "N=K"),
]

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


def _apply_entity_rules(text: str) -> tuple[str, list[str]]:
    """Apply entity rename rules; return (perturbed_text, applied_rules)."""
    applied: list[str] = []
    out = text
    for pattern, repl in _ENTITY_RULES:
        new_out, n = pattern.subn(repl, out)
        if n > 0:
            applied.append(f"{pattern.pattern}->{repl}({n})")
            out = new_out
    return out, applied


def _paraphrase_via_litellm(text: str, *, seed: int) -> str:
    """Synonym-paraphrase the query via the pinned judge LLM.

    Returns the original on any failure (the perturbation rule still
    fires via entity_rename — only the paraphrase variant degrades).
    Uses ``lab_completion`` for automatic ADR-035 tier tagging.
    """
    key = os.environ.get("LAB_LITELLM_KEY", "").strip()
    if not key:
        return f"{text} (no-paraphrase-fallback)"
    from lab.platform.litellm_client import lab_completion

    try:
        data = lab_completion(
            model=PARAPHRASE_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Paraphrase the user's query. Preserve the exact "
                        "factual question and all named entities (EXP-NNN, "
                        "F-NNN, ADR-NNN, version tags). Vary only the prose "
                        "phrasing. Respond with ONLY the paraphrased query."
                    ),
                },
                {"role": "user", "content": text},
            ],
            actor="exp044-perturbed-twin",
            purpose="F-035 contamination probe",
            temperature=PARAPHRASE_TEMPERATURE,
            max_tokens=PARAPHRASE_MAX_TOKENS,
            seed=seed,
            timeout_sec=LITELLM_TIMEOUT,
        )
        content = (data["choices"][0]["message"].get("content") or "").strip()
        return content or f"{text} (empty-paraphrase-fallback)"
    except Exception as exc:
        logger.warning("paraphrase failed (%s); using fallback", exc)
        return f"{text} (network-fallback)"


def _load_suite(path: Path) -> list[dict[str, Any]]:
    """Load the lab-self-queries suite. Schema uses 'tasks' (Task models
    per the lab.eval framework) — earlier versions of this script wrongly
    expected 'queries'."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"suite manifest is not a dict: {path}")
    items = raw.get("tasks") or raw.get("queries") or []
    if not isinstance(items, list) or not items:
        raise ValueError(f"suite manifest missing 'tasks' (or 'queries'): {path}")
    return items


def _build_pair(query: dict[str, Any], seed: int) -> dict[str, Any]:
    # The lab.eval Task schema uses 'input' for the query text (not 'query'
    # or 'text'). Earlier versions of this script read 'query' and got
    # empty strings; F-035 probe 226 produced 209 empty entries because of
    # this. Try every plausible field, prefer 'input'.
    orig_text = str(query.get("input") or query.get("query") or query.get("text") or "")
    perturbed_entity, applied_rules = _apply_entity_rules(orig_text)
    perturbed_paraphrase = _paraphrase_via_litellm(orig_text, seed=seed)
    return {
        "query_id": query.get("id", query.get("slug")),
        "stratum": query.get("category", query.get("stratum", "_")),
        "rubric": {
            "gold_chunk_ids": query.get("gold_chunk_ids", []),
            "k": query.get("k", 10),
        },
        "orig": {
            "query": orig_text,
        },
        "perturbed": {
            "entity_rename": {
                "query": perturbed_entity,
                "applied_rules": applied_rules,
            },
            "synonym_paraphrase": {
                "query": perturbed_paraphrase,
            },
        },
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--suite", type=Path, default=SUITE_PATH)
    p.add_argument("--seed", type=int, default=20260619)
    p.add_argument("--out", type=Path, default=OUT_PATH)
    p.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Cap N (default: all queries in the suite).",
    )
    args = p.parse_args(argv)

    if not args.suite.exists():
        print(f"ERROR: suite not found at {args.suite}", file=sys.stderr)
        return 2

    queries = _load_suite(args.suite)
    if args.limit is not None:
        queries = queries[: args.limit]
    print(f"[probe] loaded {len(queries)} queries from {args.suite}", file=sys.stderr)

    args.out.parent.mkdir(parents=True, exist_ok=True)

    try:
        from lab.platform.labjobs import Job

        labjob_ctx = Job(f"F-035 / EXP-044 contamination probe: {len(queries)} pairs")
    except Exception:
        labjob_ctx = None

    if labjob_ctx is not None:
        labjob_ctx.__enter__()
        bar = labjob_ctx.bar("pairs", total=len(queries))
    else:
        bar = None

    rng = random.Random(args.seed)
    t0 = time.monotonic()
    with args.out.open("w", encoding="utf-8") as f:
        for i, q in enumerate(queries):
            pair = _build_pair(q, seed=args.seed + rng.randrange(10_000))
            f.write(json.dumps(pair, sort_keys=True) + "\n")
            if bar is not None:
                bar.update(i + 1, message=f"{pair['stratum']}/{pair['query_id']}")
    wall = time.monotonic() - t0
    print(f"[probe] wall={wall:.1f}s wrote {args.out}", file=sys.stderr)

    if labjob_ctx is not None:
        if bar is not None:
            bar.update(len(queries))
        labjob_ctx.log(f"wrote {len(queries)} pairs in {wall:.0f}s")
        labjob_ctx.__exit__(None, None, None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
