# EXP_PERSISTENCE_EXEMPT  # TODO 2026-06-20: migrate to lab.platform.exp_persistence.ExpRun
# LABJOBS_EXEMPT: legacy script — finding shipped, not re-running.
# LAB_COMPLETION_EXEMPT: legacy script — finding shipped, not re-running.
"""EXP-044: Contextual Retrieval bake-off on lab-self KB.

4 arms x 209 queries; recall@10 with paired bootstrap CIs.

  (a) naive          : naive 512-tok chunked KB, dense + BM25 hybrid, no rerank
  (b) +contextual    : contextual-prepend KB (Anthropic 2024), dense + BM25 hybrid
  (c) +ctx +rerank   : arm (b) + Qwen3-Reranker-0.6B cross-encoder rerank
  (d) +ctx +rk +HyDE : arm (c) with HyDE-generated hypothetical doc as query

H1: arm (b) mean recall@10 >= arm (a) mean recall@10 * 1.30, with the
paired-bootstrap 95% CI lower bound on the relative ratio > 1.0 (the
task brief asks "with CI lower bound positive" on the lift, so we
require ratio_CI_low > 1.0 equivalently to lift_CI_low > 0).

Per dispatch:
  * source_url is "docs://lab/<doc_path>" — strip the prefix to compare.
  * Naive KB = /home/user/db/kb/lab-self (built 2026-06-17).
  * Contextual KB = /home/user/db/kb/lab-self-contextual (pueue 199, 2026-06-18).
  * HyDE driver = LiteLLM-proxied local model; auth via LAB_LITELLM_KEY.

Outputs:
  analysis/exp-044/rag-bakeoff.json   per-query and per-arm results
  analysis/exp-044/rag-bakeoff.md     human-readable verdict
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import yaml

# Ensure the lab packages are importable when run as a script.
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "packages" / "lab-core" / "src"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "lab-rag" / "src"))

from lab.rag.embedder import embed_texts  # noqa: E402
from lab.rag.index import Hit, hybrid_query  # noqa: E402

NAIVE_KB = Path("/home/user/db/kb/lab-self")
CTX_KB = Path("/home/user/db/kb/lab-self-contextual")
QUERY_PATH = REPO_ROOT / "docs" / "exp" / "_data" / "lab-self-queries-v0.1.yaml"
OUT_DIR = REPO_ROOT / "analysis" / "exp-044"
SOURCE_URL_PREFIX = "docs://lab/"

# HyDE driver pinned. The hypothetical-doc generation task is small per
# Gao et al. 2023. We route via LiteLLM (LAB_LITELLM_URL / LAB_LITELLM_KEY).
# Choice = `gpt-oss-20b-cloud`: hosted by Ollama Cloud (free, fast), avoids
# contention with the local qwen3-embedding:8b-q8_0 on the 12 GB GPU
# (qwen3:8b at 8.6 GB + embedder at 10 GB would swap-thrash). The HyDE
# arm is the only arm that calls the driver; embedder + cross-encoder are
# unaffected.
HYDE_MODEL = "gpt-oss-20b-cloud"
HYDE_SYSTEM = (
    "You write a short hypothetical passage that would answer the user's "
    "question if it appeared in a technical doc. Do not preface, do not "
    "ask for clarification. Output 3-5 sentences of plausible-sounding "
    "domain content. Cite no sources. No markdown headings."
)


def strip_source_prefix(source_url: str) -> str:
    if source_url.startswith(SOURCE_URL_PREFIX):
        return source_url[len(SOURCE_URL_PREFIX) :]
    return source_url


def load_queries() -> list[dict[str, Any]]:
    doc = yaml.safe_load(QUERY_PATH.read_text(encoding="utf-8"))
    return list(doc["tasks"])


def hyde_generate(query: str, *, base_url: str, api_key: str, timeout: float = 60.0) -> str:
    """Generate a hypothetical answer doc for ``query`` via LiteLLM.

    On failure, fall back to the original query so the arm degrades to a
    no-op (cleaner than a hard halt; the falled-back rate is logged).
    """
    body = {
        "model": HYDE_MODEL,
        "messages": [
            {"role": "system", "content": HYDE_SYSTEM},
            {"role": "user", "content": query},
        ],
        "temperature": 0.0,
        "max_tokens": 600,
    }
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        with httpx.Client(timeout=timeout) as client:
            r = client.post(f"{base_url}/v1/chat/completions", headers=headers, json=body)
            r.raise_for_status()
            data = r.json()
            msg = data["choices"][0]["message"]
            text = (msg.get("content") or "").strip()
            # gpt-oss-20b puts the user-visible answer in `content` and the
            # think trace in `reasoning_content`. When content is empty
            # (output cut off in reasoning), fall back to reasoning_content
            # so the HyDE arm has *some* hypothetical doc.
            if not text:
                text = (msg.get("reasoning_content") or "").strip()
            # qwen-style <think>...</think> wrappers — take the body after.
            if "<think>" in text and "</think>" in text:
                text = text.split("</think>", 1)[1].strip()
            if not text:
                return query
            return text
    except Exception as exc:
        print(f"  [hyde-warn] {exc.__class__.__name__}: {exc}", file=sys.stderr)
        return query


def recall_at_10(expected_paths: list[str], hits: list[Hit]) -> int:
    """1 if any expected_path appears in the top-10 hits' source paths, else 0."""
    top_paths = {strip_source_prefix(h.source_url) for h in hits[:10]}
    return int(any(ep in top_paths for ep in expected_paths))


def bootstrap_ci_mean(
    values: list[float], *, n_boot: int = 2000, seed: int = 0, alpha: float = 0.05
) -> tuple[float, float, float]:
    """Return (mean, ci_low, ci_high) via empirical bootstrap percentile."""
    rng = random.Random(seed)
    if not values:
        return 0.0, 0.0, 0.0
    n = len(values)
    means = []
    for _ in range(n_boot):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    lo_idx = int((alpha / 2) * n_boot)
    hi_idx = int((1 - alpha / 2) * n_boot) - 1
    return (sum(values) / n, means[lo_idx], means[hi_idx])


def paired_bootstrap_ratio_ci(
    arm_a: list[int],
    arm_b: list[int],
    *,
    n_boot: int = 2000,
    seed: int = 0,
    alpha: float = 0.05,
) -> tuple[float, float, float]:
    """Bootstrap the relative-lift ratio b/a (paired by index)."""
    rng = random.Random(seed)
    n = len(arm_a)
    assert len(arm_b) == n, "paired arms must be same length"
    mean_a = sum(arm_a) / n if n else 0.0
    mean_b = sum(arm_b) / n if n else 0.0
    point_ratio = mean_b / mean_a if mean_a > 0 else float("inf")
    ratios = []
    for _ in range(n_boot):
        idxs = [rng.randrange(n) for _ in range(n)]
        a = sum(arm_a[i] for i in idxs) / n
        b = sum(arm_b[i] for i in idxs) / n
        ratios.append((b / a) if a > 0 else (float("inf") if b > 0 else 1.0))
    finite = [r for r in ratios if r != float("inf")]
    finite.sort()
    if not finite:
        return point_ratio, float("inf"), float("inf")
    lo_idx = int((alpha / 2) * len(finite))
    hi_idx = int((1 - alpha / 2) * len(finite)) - 1
    return point_ratio, finite[lo_idx], finite[hi_idx]


def paired_bootstrap_diff_ci(
    arm_a: list[int],
    arm_b: list[int],
    *,
    n_boot: int = 2000,
    seed: int = 0,
    alpha: float = 0.05,
) -> tuple[float, float, float]:
    rng = random.Random(seed)
    n = len(arm_a)
    mean_diff = (sum(arm_b) - sum(arm_a)) / n if n else 0.0
    diffs = []
    for _ in range(n_boot):
        idxs = [rng.randrange(n) for _ in range(n)]
        a = sum(arm_a[i] for i in idxs) / n
        b = sum(arm_b[i] for i in idxs) / n
        diffs.append(b - a)
    diffs.sort()
    lo_idx = int((alpha / 2) * n_boot)
    hi_idx = int((1 - alpha / 2) * n_boot) - 1
    return mean_diff, diffs[lo_idx], diffs[hi_idx]


def run_arm_naive(queries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    print(f"[arm-a-naive] {len(queries)} queries against {NAIVE_KB}")
    results = []
    t0 = time.time()
    for i, q in enumerate(queries):
        hits = hybrid_query(NAIVE_KB, q["input"], k=10, rerank=False)
        rec = recall_at_10(q["rubric"]["expected_doc_path"], hits)
        results.append(
            {
                "slug": q["slug"],
                "query_type": q["rubric"].get("query_type"),
                "expected_doc_path": q["rubric"]["expected_doc_path"],
                "top_paths": [strip_source_prefix(h.source_url) for h in hits[:10]],
                "recall_at_10": rec,
            }
        )
        if (i + 1) % 50 == 0:
            print(f"  [arm-a] {i + 1}/{len(queries)} elapsed={time.time() - t0:.1f}s")
    print(f"[arm-a-naive] done in {time.time() - t0:.1f}s")
    return results


def run_arm_contextual(queries: list[dict[str, Any]], *, rerank: bool) -> list[dict[str, Any]]:
    arm = "arm-c-ctx-rerank" if rerank else "arm-b-contextual"
    print(f"[{arm}] {len(queries)} queries against {CTX_KB} (rerank={rerank})")
    results = []
    t0 = time.time()
    for i, q in enumerate(queries):
        hits = hybrid_query(CTX_KB, q["input"], k=10, rerank=rerank)
        rec = recall_at_10(q["rubric"]["expected_doc_path"], hits)
        results.append(
            {
                "slug": q["slug"],
                "query_type": q["rubric"].get("query_type"),
                "expected_doc_path": q["rubric"]["expected_doc_path"],
                "top_paths": [strip_source_prefix(h.source_url) for h in hits[:10]],
                "recall_at_10": rec,
            }
        )
        if (i + 1) % 50 == 0:
            print(f"  [{arm}] {i + 1}/{len(queries)} elapsed={time.time() - t0:.1f}s")
    print(f"[{arm}] done in {time.time() - t0:.1f}s")
    return results


def run_arm_hyde(
    queries: list[dict[str, Any]], *, litellm_url: str, litellm_key: str
) -> tuple[list[dict[str, Any]], int]:
    print(f"[arm-d-ctx-rerank-hyde] {len(queries)} queries against {CTX_KB}")
    results = []
    hyde_fallbacks = 0
    t0 = time.time()
    for i, q in enumerate(queries):
        hyde_doc = hyde_generate(q["input"], base_url=litellm_url, api_key=litellm_key)
        if hyde_doc == q["input"]:
            hyde_fallbacks += 1
        # Concatenate hypothetical doc with original query so the embedded
        # representation contains both — Gao et al. 2023 §3.1 averages or
        # concatenates; concat is simpler and works.
        retrieval_text = f"{hyde_doc}\n\n{q['input']}"
        hits = hybrid_query(CTX_KB, retrieval_text, k=10, rerank=True)
        rec = recall_at_10(q["rubric"]["expected_doc_path"], hits)
        results.append(
            {
                "slug": q["slug"],
                "query_type": q["rubric"].get("query_type"),
                "expected_doc_path": q["rubric"]["expected_doc_path"],
                "top_paths": [strip_source_prefix(h.source_url) for h in hits[:10]],
                "recall_at_10": rec,
                "hyde_doc_preview": hyde_doc[:160],
            }
        )
        if (i + 1) % 25 == 0:
            print(f"  [arm-d] {i + 1}/{len(queries)} elapsed={time.time() - t0:.1f}s")
    print(f"[arm-d-ctx-rerank-hyde] done in {time.time() - t0:.1f}s")
    return results, hyde_fallbacks


def summarize(arm_name: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    values = [r["recall_at_10"] for r in rows]
    mean, lo, hi = bootstrap_ci_mean(values, seed=42)
    return {
        "arm": arm_name,
        "n": len(values),
        "recall_at_10_mean": round(mean, 4),
        "recall_at_10_ci95_low": round(lo, 4),
        "recall_at_10_ci95_high": round(hi, 4),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None, help="cap queries (debug)")
    parser.add_argument("--skip-hyde", action="store_true", help="skip arm (d) — debug")
    args = parser.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Confirm KBs queryable.
    for kb in (NAIVE_KB, CTX_KB):
        if not (kb / "index").exists():
            print(f"ERROR: KB index missing at {kb / 'index'}", file=sys.stderr)
            return 2

    queries = load_queries()
    if args.limit:
        queries = queries[: args.limit]
    n = len(queries)
    print(f"loaded {n} queries from {QUERY_PATH}")

    # Verify embedder warm by running one tiny embed up-front so the
    # per-arm timers measure retrieval, not model swap-in.
    print("warming embedder...")
    _ = embed_texts(["warmup"]).vectors[0]
    print("embedder warm")

    t_start = time.time()

    # ARM A: naive KB
    a_rows = run_arm_naive(queries)
    # ARM B: contextual KB, no rerank
    b_rows = run_arm_contextual(queries, rerank=False)
    # ARM C: contextual KB, rerank ON
    c_rows = run_arm_contextual(queries, rerank=True)

    # ARM D: contextual + rerank + HyDE
    hyde_fallbacks = 0
    if args.skip_hyde:
        print("[arm-d] SKIPPED (--skip-hyde)")
        d_rows = []
    else:
        litellm_url = os.environ.get("LAB_LITELLM_URL", "http://localhost:4000")
        litellm_key = os.environ.get("LAB_LITELLM_KEY", "")
        if not litellm_key:
            # Fall back to the on-disk master key file.
            key_file = Path("/data/lab/services/litellm-master-key")
            if key_file.exists():
                litellm_key = key_file.read_text(encoding="utf-8").strip()
        if not litellm_key:
            print("ERROR: LAB_LITELLM_KEY not set and no master-key file found", file=sys.stderr)
            return 3
        d_rows, hyde_fallbacks = run_arm_hyde(
            queries, litellm_url=litellm_url, litellm_key=litellm_key
        )

    wall = time.time() - t_start

    # Per-arm summaries.
    summaries = [
        summarize("a-naive", a_rows),
        summarize("b-contextual", b_rows),
        summarize("c-contextual-rerank", c_rows),
    ]
    if d_rows:
        summaries.append(summarize("d-contextual-rerank-hyde", d_rows))

    # H1: arm-b vs arm-a, paired ratio CI.
    a_vals = [r["recall_at_10"] for r in a_rows]
    b_vals = [r["recall_at_10"] for r in b_rows]
    ratio_point, ratio_lo, ratio_hi = paired_bootstrap_ratio_ci(a_vals, b_vals, seed=42)
    diff_point, diff_lo, diff_hi = paired_bootstrap_diff_ci(a_vals, b_vals, seed=42)

    h1_threshold = 1.30
    h1_pass = (ratio_point >= h1_threshold) and (ratio_lo > 1.0) and (diff_lo > 0.0)

    h1 = {
        "claim": "arm-b recall@10 >= arm-a recall@10 * 1.30, with CI lower bound > 0",
        "ratio_point": round(ratio_point, 4) if ratio_point != float("inf") else "inf",
        "ratio_ci95_low": round(ratio_lo, 4) if ratio_lo != float("inf") else "inf",
        "ratio_ci95_high": round(ratio_hi, 4) if ratio_hi != float("inf") else "inf",
        "abs_diff_point": round(diff_point, 4),
        "abs_diff_ci95_low": round(diff_lo, 4),
        "abs_diff_ci95_high": round(diff_hi, 4),
        "threshold_ratio": h1_threshold,
        "verdict": "PASS" if h1_pass else "FAIL",
    }

    out = {
        "exp": "EXP-044",
        "suite": "lab-self-queries-v0.1",
        "n_queries": n,
        "wall_clock_seconds": round(wall, 1),
        "hyde_fallbacks": hyde_fallbacks,
        "arms": {
            "a-naive": {"kb": str(NAIVE_KB), "rerank": False, "hyde": False, "rows": a_rows},
            "b-contextual": {"kb": str(CTX_KB), "rerank": False, "hyde": False, "rows": b_rows},
            "c-contextual-rerank": {
                "kb": str(CTX_KB),
                "rerank": True,
                "hyde": False,
                "rows": c_rows,
            },
            "d-contextual-rerank-hyde": {
                "kb": str(CTX_KB),
                "rerank": True,
                "hyde": True,
                "rows": d_rows,
            },
        },
        "summaries": summaries,
        "h1": h1,
    }
    json_path = OUT_DIR / "rag-bakeoff.json"
    json_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"wrote {json_path}")

    # Human-readable markdown.
    md_lines = [
        "# EXP-044 — Contextual Retrieval bake-off on lab-self KB",
        "",
        f"- Suite: `lab-self-queries-v0.1` ({n} queries)",
        f"- Naive KB: `{NAIVE_KB}`",
        f"- Contextual KB: `{CTX_KB}`",
        f"- Wall-clock: {wall:.1f} s",
        f"- HyDE fallbacks (gen failed → original query): {hyde_fallbacks} / {n if d_rows else 0}",
        "",
        "## Per-arm recall@10",
        "",
        "| Arm | n | recall@10 | 95% CI |",
        "| --- | --- | --- | --- |",
    ]
    for s in summaries:
        md_lines.append(
            f"| `{s['arm']}` | {s['n']} | {s['recall_at_10_mean']:.4f} "
            f"| [{s['recall_at_10_ci95_low']:.4f}, {s['recall_at_10_ci95_high']:.4f}] |"
        )
    md_lines.append("")
    md_lines.append("## H1 verdict")
    md_lines.append("")
    md_lines.append(
        f"H1: arm-b recall@10 >= arm-a recall@10 x {h1_threshold} with CI lower bound > 0."
    )
    md_lines.append("")
    md_lines.append(
        f"- Ratio (b/a) point: **{h1['ratio_point']}** "
        f"(CI95 [{h1['ratio_ci95_low']}, {h1['ratio_ci95_high']}])"
    )
    md_lines.append(
        f"- Absolute diff (b-a) point: **{h1['abs_diff_point']:.4f}** "
        f"(CI95 [{h1['abs_diff_ci95_low']:.4f}, {h1['abs_diff_ci95_high']:.4f}])"
    )
    md_lines.append("")
    md_lines.append(f"**Verdict: {h1['verdict']}**")
    md_lines.append("")
    md_path = OUT_DIR / "rag-bakeoff.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    print(f"wrote {md_path}")

    print("\n=== EXP-044 summary ===")
    for s in summaries:
        print(
            f"  {s['arm']:32s} recall@10={s['recall_at_10_mean']:.4f} "
            f"CI=[{s['recall_at_10_ci95_low']:.4f}, {s['recall_at_10_ci95_high']:.4f}]"
        )
    print(
        f"  H1 verdict: {h1['verdict']} (ratio={h1['ratio_point']}, CI low={h1['ratio_ci95_low']})"
    )
    print(f"  wall_clock={wall:.1f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
