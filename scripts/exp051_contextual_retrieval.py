"""EXP-051 contextual retrieval + reranker quality driver — REAL COMPUTE.

Pre-reg: docs/exp/EXP-051-contextual-retrieval-quality.md.

Measures **recall@k** (headline recall@10) of the ADR-040 retrieval stack over
a 4-arm matrix, per (arm, reranker, suite, seed), with paired-bootstrap CIs
(ADR-004: N>=8 seeds). No model is given tools — this is a pure
retrieval-quality measurement — so there is no CONTAINER_SPEC and the EXP runs
under ``.venv-interp`` (which carries torch + sentence_transformers for the
cross-encoder rerankers) via ``systemd-run``, like the interp EXPs. It does NOT
go through ``lab-dispatch`` (that wrapper hardcodes ``.venv``, which lacks
torch).

Arms (reuse ``lab.rag.index.hybrid_query`` verbatim — no retrieval is
reinvented; the arms only vary which KB is queried and whether stage-2 rerank
is enabled):

    raw_hybrid   base KB,        rerank=False   (control = today's stack)
    +contextual  contextual KB,  rerank=False   (Anthropic-style prepend chunks)
    +reranker    base KB,        rerank=True     (stage-1 top-100 -> cross-encoder -> top-10)
    +both        contextual KB,  rerank=True     (stacked)

The reranker model per (+reranker / +both) arm is selected by exporting
``LAB_RAG_RERANKER=<hf-id>`` and resetting ``lab.rag.rerank``'s process-wide
singleton, so the exact same ``hybrid_query`` call path picks up the chosen
cross-encoder. Two variants per the pre-reg picking rule: Qwen3-Reranker-0.6B
and BGE-reranker-base.

Ground truth is doc-level (``ground_truth_kind: by_document``): a query scores
recall@k=1 iff any ``rubric.expected_doc_path`` appears among the top-k hits'
source paths (``Hit.source_url`` with the suite's ``docs://lab/`` prefix
stripped) — the exact recall function F-035 / EXP-044 used.

Embedder is held fixed per KB and resolved from the KB manifest (lab-self KBs
were built with ``qwen3-embedding:8b-q8_0`` @ 4096d; the mathlib4 KB with
Qwen3-Embedding-0.6B @ 1024d). ``hybrid_query`` fails loud on a
query/index dimension mismatch, so a wrong embedder can't silently corrupt a
run.

Graceful degradation: a suite whose query YAML or KB index is missing is
SKIPPED with a clear message (the miniF2F retrieval probe + mathlib4-contextual
KB are un-met dispatch deps per the pre-reg); a reranker that fails to load
(e.g. not pulled, offline) has its arms SKIPPED with a clear message rather
than aborting the whole sweep.

House invariants: ``ExpRun`` (incremental trace + checkpoint + MLflow) wraps the
cell loop with a ``record_cell`` per (arm, reranker, suite, seed, query); its
labjobs card, reached through ``run.job``, drives the progress bar.

Usage:

    # Full matrix (dispatched centrally under .venv-interp):
    python scripts/exp051_contextual_retrieval.py \
        --suite lab-self-queries-v0.1 --suite minif2f-valid-retrieval-v0.1 \
        --reranker Qwen3-Reranker-0.6B --reranker BGE-reranker-base \
        --seeds 8

    # Tiny validation (1 suite, 1 reranker, 4 queries, 1 seed):
    python scripts/exp051_contextual_retrieval.py \
        --suite lab-self-queries-v0.1 --reranker Qwen3-Reranker-0.6B \
        --n 4 --seeds 1

Outputs under ``--out`` (default ``analysis/exp-051``):
    trace-<run_id>.jsonl        append-only per-cell trace (fsync per cell)
    checkpoint-<run_id>.json    rewritten every N cells
    result.json                 final aggregate: per-arm recall@k + H1/H3 lifts
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import statistics
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
for _pkg in ("lab-core", "lab-platform", "lab-rag"):
    _p = REPO_ROOT / "packages" / _pkg / "src"
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from lab.platform.exp_persistence import ExpRun  # noqa: E402

if TYPE_CHECKING:
    pass

logger = logging.getLogger("exp051")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

# ---------------------------------------------------------------------------
# Static plan / registries
# ---------------------------------------------------------------------------

KB_ROOT = Path.home() / "db" / "kb"
OUT_DIR = REPO_ROOT / "analysis" / "exp-051"
DATA_DIR = REPO_ROOT / "docs" / "exp" / "_data"

ARMS = ("raw_hybrid", "+contextual", "+reranker", "+both")
#: arm -> (which KB: "base"|"contextual", whether stage-2 rerank is on).
ARM_PLAN: dict[str, tuple[str, bool]] = {
    "raw_hybrid": ("base", False),
    "+contextual": ("contextual", False),
    "+reranker": ("base", True),
    "+both": ("contextual", True),
}
#: arms that don't depend on the reranker choice — run once with reranker="".
NO_RERANKER_ARMS = ("raw_hybrid", "+contextual")
RERANKER_ARMS = ("+reranker", "+both")

#: pre-reg reranker label -> HuggingFace cross-encoder id.
RERANKER_HF: dict[str, str] = {
    "Qwen3-Reranker-0.6B": "Qwen/Qwen3-Reranker-0.6B",
    "BGE-reranker-base": "BAAI/bge-reranker-base",
    # Convenience alias for the locally-cached mature fallback (used for a
    # tiny validation when BGE-reranker-base has not been pulled yet).
    "BGE-reranker-v2-m3": "BAAI/bge-reranker-v2-m3",
}

TOP_K_STAGE1 = 100
DEFAULT_RECALL_KS = (1, 3, 5, 10)
HEADLINE_K = 10
OLLAMA_HOST = os.environ.get("OLLAMA_HOST", "http://localhost:11434")


@dataclass(frozen=True)
class SuiteSpec:
    name: str
    yaml_path: Path
    base_kb: Path
    contextual_kb: Path
    #: Ollama embedding tag the KB was built with; used to embed queries so the
    #: query vector dimension matches the index. Falls back to the KB manifest.
    default_embedder: str
    #: prefix stripped from Hit.source_url before comparing to expected_doc_path.
    source_prefix: str


SUITES: dict[str, SuiteSpec] = {
    "lab-self-queries-v0.1": SuiteSpec(
        name="lab-self-queries-v0.1",
        yaml_path=DATA_DIR / "lab-self-queries-v0.1.yaml",
        base_kb=KB_ROOT / "lab-self",
        contextual_kb=KB_ROOT / "lab-self-contextual",
        default_embedder="qwen3-embedding:8b-q8_0",
        source_prefix="docs://lab/",
    ),
    "minif2f-valid-retrieval-v0.1": SuiteSpec(
        name="minif2f-valid-retrieval-v0.1",
        yaml_path=DATA_DIR / "minif2f-valid-retrieval-v0.1.yaml",
        base_kb=KB_ROOT / "mathlib4",
        contextual_kb=KB_ROOT / "mathlib4-contextual",
        # mathlib4 KB was built with Qwen3-Embedding-0.6B (1024d). The Ollama
        # tag is a model-pull prerequisite; overridable via --embedder.
        default_embedder="qwen3-embedding:0.6b",
        source_prefix="",
    ),
}


@dataclass(frozen=True)
class Query:
    slug: str
    text: str
    gold: tuple[str, ...]
    stratum: str


# ---------------------------------------------------------------------------
# lancedb compat shim
# ---------------------------------------------------------------------------


def patch_lancedb_full_scan() -> bool:
    """Restore full-table scan for ``LanceTable.to_arrow()``.

    lancedb 0.19.0 (both lab venvs) returns only the first 10 rows from
    ``Table.to_arrow()`` even though ``count_rows()`` is correct. The BM25
    sparse path in ``lab.rag.index._stage1_candidates`` does
    ``tbl.to_arrow().to_pylist()`` to score every chunk — under this cap it
    would only ever see 10 rows, silently gutting the sparse half of hybrid
    retrieval. We patch ``to_arrow`` to delegate to the full Lance dataset
    (``to_lance().to_table()``), which is not capped. Returns True if the
    patch was applied (i.e. the cap was observed).
    """
    try:
        from lancedb.table import LanceTable
    except Exception as exc:  # pragma: no cover - lancedb always present here
        logger.warning("could not import LanceTable for compat shim: %s", exc)
        return False

    _orig = LanceTable.to_arrow

    def _full_to_arrow(self: Any) -> Any:
        return self.to_lance().to_table()

    LanceTable.to_arrow = _full_to_arrow
    _ = _orig
    return True


# ---------------------------------------------------------------------------
# suite + embedder resolution
# ---------------------------------------------------------------------------


def resolve_embedder(kb_dir: Path, suite: SuiteSpec, override: str | None) -> str:
    """Pick the query embedder for a KB: --embedder override wins, else the KB
    manifest's recorded embedding model, else the suite default."""
    if override:
        return override
    man = kb_dir / "manifest.yaml"
    if man.exists():
        try:
            d = yaml.safe_load(man.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            d = {}
        emb = ((d.get("models") or {}).get("embedding") or {}).get("name")
        if isinstance(emb, str) and emb:
            return emb
    return suite.default_embedder


def load_queries(suite: SuiteSpec, *, n: int | None, sample_seed: int) -> list[Query]:
    """Load the suite's gold-labeled queries. Ground truth is
    ``rubric.expected_doc_path`` (by_document). Stratified-cap to ``n`` with a
    fixed seed so the query SET is identical across every arm/seed (pairing)."""
    doc = yaml.safe_load(suite.yaml_path.read_text(encoding="utf-8")) or {}
    tasks = doc.get("tasks") or []
    out: list[Query] = []
    for t in tasks:
        rub = t.get("rubric") or {}
        gold = [g for g in (rub.get("expected_doc_path") or []) if g]
        text = t.get("input") or t.get("prompt") or ""
        if not gold or not text:
            continue
        out.append(
            Query(
                slug=str(t.get("slug") or text[:40]),
                text=str(text),
                gold=tuple(str(g) for g in gold),
                stratum=str(rub.get("query_type") or t.get("category") or "_"),
            )
        )
    if n is not None and n < len(out):
        out = _stratified_sample(out, n, random.Random(sample_seed))
    return out


def _stratified_sample(queries: list[Query], n: int, rnd: random.Random) -> list[Query]:
    buckets: dict[str, list[Query]] = {}
    for q in queries:
        buckets.setdefault(q.stratum, []).append(q)
    for b in buckets.values():
        rnd.shuffle(b)
    keys = sorted(buckets)
    picked: list[Query] = []
    while len(picked) < n and any(buckets[k] for k in keys):
        for k in keys:
            if buckets[k]:
                picked.append(buckets[k].pop())
                if len(picked) >= n:
                    break
    picked.sort(key=lambda q: q.slug)
    return picked


# ---------------------------------------------------------------------------
# retrieval + scoring (thin wrappers over lab.rag primitives)
# ---------------------------------------------------------------------------


def _strip_prefix(url: str, prefix: str) -> str:
    if prefix and url.startswith(prefix):
        return url[len(prefix) :]
    return url


def recall_at_k(gold: tuple[str, ...], hits: list[Any], k: int, prefix: str) -> int:
    """1 iff any expected doc path is in the top-k hits' source paths."""
    top = {_strip_prefix(str(getattr(h, "source_url", "")), prefix) for h in hits[:k]}
    return int(any(g in top for g in gold))


def hit_rank(gold: tuple[str, ...], hits: list[Any], prefix: str) -> int:
    """1-based rank of the first gold hit, or 0 if absent from the returned list."""
    for i, h in enumerate(hits, start=1):
        if _strip_prefix(str(getattr(h, "source_url", "")), prefix) in gold:
            return i
    return 0


def retrieve(
    kb_dir: Path, text: str, *, k: int, rerank: bool, embedder: str, top_k_stage1: int
) -> list[Any]:
    from lab.rag.index import hybrid_query

    return list(
        hybrid_query(
            kb_dir,
            text,
            k=k,
            rerank=rerank,
            top_k_stage1=top_k_stage1,
            model=embedder,
        )
    )


def select_reranker(hf_id: str | None) -> None:
    """Point the process-wide reranker singleton at ``hf_id`` (or disable it)."""
    from lab.rag.rerank import reset_default_reranker

    os.environ["LAB_RAG_RERANKER"] = hf_id if hf_id else "none"
    # Force the sandbox HTTP path off — we want in-process cross-encoder scoring.
    os.environ.pop("LAB_RAG_RERANKER_URL", None)
    reset_default_reranker()


def reranker_loads(hf_id: str) -> tuple[bool, str]:
    """Preflight a cross-encoder: construct + score one dummy pair. Returns
    (ok, detail). A failure (not pulled / offline / no torch) is reported so the
    caller can SKIP that reranker's arms instead of aborting the whole sweep."""
    try:
        from lab.rag.rerank import LabReranker
    except Exception as exc:  # pragma: no cover
        return False, f"import lab.rag.rerank failed: {exc}"
    try:
        rr = LabReranker(model_name=hf_id, idle_unload_sec=0)
        rr.rerank("smoke query", [{"chunk_id": "x", "text": "smoke candidate"}], top_n=1)
        return True, "loaded"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {exc}"


# ---------------------------------------------------------------------------
# preflight
# ---------------------------------------------------------------------------


def ollama_has_model(tag: str) -> tuple[bool, str]:
    """Check the Ollama /api/tags list for ``tag`` (prefix match on name)."""
    try:
        with urllib.request.urlopen(f"{OLLAMA_HOST}/api/tags", timeout=5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return False, f"ollama unreachable at {OLLAMA_HOST}: {exc}"
    names = [m.get("name", "") for m in body.get("models", [])]
    base = tag.split(":")[0]
    if any(n == tag or n.split(":")[0] == base for n in names):
        return True, "present"
    return False, f"embedder {tag!r} not in ollama (have: {', '.join(names) or 'none'})"


def suite_ready(suite: SuiteSpec, embedder: str) -> tuple[bool, list[str]]:
    """Return (ready, skip_reasons). Ready means base KB + query YAML exist and
    the embedder is pulled. Missing contextual KB is not fatal here — it only
    disables the +contextual / +both arms (reported per-arm)."""
    reasons: list[str] = []
    if not suite.yaml_path.exists():
        reasons.append(f"query suite YAML missing: {suite.yaml_path}")
    if not (suite.base_kb / "index").exists():
        reasons.append(f"base KB index missing: {suite.base_kb / 'index'}")
    ok, detail = ollama_has_model(embedder)
    if not ok:
        reasons.append(detail)
    return (not reasons), reasons


# ---------------------------------------------------------------------------
# stats
# ---------------------------------------------------------------------------


def bootstrap_ci(
    values: list[float], *, b: int = 5000, seed: int = 20260714
) -> tuple[float, float]:
    if not values:
        return (float("nan"), float("nan"))
    rng = random.Random(seed)
    n = len(values)
    means: list[float] = []
    for _ in range(b):
        means.append(sum(values[rng.randrange(n)] for _ in range(n)) / n)
    means.sort()
    return means[int(0.025 * b)], means[int(0.975 * b) - 1]


def bootstrap_paired_ci(
    deltas: list[float], *, b: int = 5000, seed: int = 20260714
) -> tuple[float, float]:
    if not deltas:
        return (float("nan"), float("nan"))
    rng = random.Random(seed)
    n = len(deltas)
    means: list[float] = []
    for _ in range(b):
        means.append(sum(deltas[rng.randrange(n)] for _ in range(n)) / n)
    means.sort()
    return means[int(0.025 * b)], means[int(0.975 * b) - 1]


# ---------------------------------------------------------------------------
# sweep
# ---------------------------------------------------------------------------


@dataclass
class ArmVariant:
    suite: str
    arm: str
    reranker: str  # "" for the no-reranker arms
    kb_dir: Path
    rerank: bool
    embedder: str
    prefix: str


def plan_variants(
    suite: SuiteSpec, rerankers: list[str], arms: list[str], embedders: dict[str, str]
) -> tuple[list[ArmVariant], list[str]]:
    """Build the ArmVariants for a suite, skipping arms whose KB is absent."""
    variants: list[ArmVariant] = []
    skips: list[str] = []

    def kb_for(kind: str) -> Path:
        return suite.base_kb if kind == "base" else suite.contextual_kb

    for arm in arms:
        kind, rerank = ARM_PLAN[arm]
        kb_dir = kb_for(kind)
        if not (kb_dir / "index").exists():
            skips.append(f"{suite.name}/{arm}: KB index missing ({kb_dir / 'index'}) — arm skipped")
            continue
        emb = embedders[kind]
        if arm in NO_RERANKER_ARMS:
            variants.append(
                ArmVariant(suite.name, arm, "", kb_dir, rerank, emb, suite.source_prefix)
            )
        else:
            for rr in rerankers:
                variants.append(
                    ArmVariant(suite.name, arm, rr, kb_dir, rerank, emb, suite.source_prefix)
                )
    return variants, skips


def run_variant(
    var: ArmVariant,
    queries: list[Query],
    *,
    seed: int,
    ks: tuple[int, ...],
    top_k_stage1: int,
    run: ExpRun,
    bar: Any | None,
    bar_offset: int,
) -> list[dict[str, Any]]:
    """Run one (suite, arm, reranker) variant at one seed over the query set.
    Records a cell per query. Returns the per-query cell dicts."""
    select_reranker(RERANKER_HF.get(var.reranker) if var.reranker else None)
    order = list(queries)
    random.Random(seed).shuffle(order)  # pre-reg: query order randomized per seed
    max_k = max(ks)
    cells: list[dict[str, Any]] = []
    for i, q in enumerate(order):
        try:
            hits = retrieve(
                var.kb_dir,
                q.text,
                k=max_k,
                rerank=var.rerank,
                embedder=var.embedder,
                top_k_stage1=top_k_stage1,
            )
            status = "ok"
            err = None
        except Exception as exc:
            hits = []
            status = "error"
            err = f"{type(exc).__name__}: {exc}"
            logger.warning(
                "retrieval failed %s/%s seed=%d q=%s: %s", var.arm, var.reranker, seed, q.slug, err
            )
        rank = hit_rank(q.gold, hits, var.prefix)
        recalls = {f"recall_at_{k}": recall_at_k(q.gold, hits, k, var.prefix) for k in ks}
        cell = {
            "task_slug": q.slug,
            "suite": var.suite,
            "arm": var.arm,
            "reranker": var.reranker,
            "seed": seed,
            "category": q.stratum,
            "stratum": q.stratum,
            "hit_rank": rank,
            "verified": bool(recalls.get(f"recall_at_{HEADLINE_K}", 0)),
            "status": status,
            "error": err,
            **recalls,
        }
        run.record_cell(cell)
        cells.append(cell)
        if bar is not None:
            bar.update(
                bar_offset + i + 1,
                message=(
                    f"{var.suite[:10]} {var.arm}/{var.reranker or '-'} "
                    f"s{seed} r@10={cell['verified']:d}"
                ),
            )
    return cells


def aggregate(
    all_cells: list[dict[str, Any]], suites: list[str], rerankers: list[str], ks: tuple[int, ...]
) -> dict[str, Any]:
    """Per (suite, arm, reranker) recall@k means + CIs, and the H1/H3 lifts."""

    def key(c: dict[str, Any]) -> tuple[str, str, str]:
        return (c["suite"], c["arm"], c["reranker"])

    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for c in all_cells:
        if c["status"] == "ok":
            groups.setdefault(key(c), []).append(c)

    arm_stats: dict[str, Any] = {}
    for (suite, arm, rr), cells in groups.items():
        gid = f"{suite}::{arm}" + (f"::{rr}" if rr else "")
        per_k = {}
        for k in ks:
            vals = [float(c[f"recall_at_{k}"]) for c in cells]
            lo, hi = bootstrap_ci(vals)
            per_k[f"recall_at_{k}"] = {
                "mean": statistics.mean(vals) if vals else float("nan"),
                "ci95_lo": lo,
                "ci95_hi": hi,
            }
        arm_stats[gid] = {
            "suite": suite,
            "arm": arm,
            "reranker": rr,
            "n_cells": len(cells),
            **per_k,
        }

    # Per-query recall@10 (averaged over seeds) for paired lifts.
    def per_query_r10(suite: str, arm: str, rr: str) -> dict[str, float]:
        acc: dict[str, list[float]] = {}
        for c in groups.get((suite, arm, rr), []):
            acc.setdefault(c["task_slug"], []).append(float(c[f"recall_at_{HEADLINE_K}"]))
        return {slug: statistics.mean(v) for slug, v in acc.items()}

    hypotheses: dict[str, Any] = {}
    for suite in suites:
        raw = per_query_r10(suite, "raw_hybrid", "")
        ctx = per_query_r10(suite, "+contextual", "")
        # H1: +contextual vs raw_hybrid, paired per query.
        if raw and ctx:
            slugs = sorted(set(raw) & set(ctx))
            deltas = [ctx[s] - raw[s] for s in slugs]
            lo, hi = bootstrap_paired_ci(deltas)
            hypotheses[f"{suite}::H1_contextual_minus_raw"] = {
                "n_paired": len(slugs),
                "raw_mean": statistics.mean([raw[s] for s in slugs]),
                "contextual_mean": statistics.mean([ctx[s] for s in slugs]),
                "lift_mean": statistics.mean(deltas) if deltas else float("nan"),
                "lift_ci95_lo": lo,
                "lift_ci95_hi": hi,
                "gate_5pp": (statistics.mean(deltas) >= 0.05) if deltas else False,
                "ci_lower_gt_0": (lo > 0.0) if deltas else False,
            }
        # H3: +both vs +contextual, per reranker.
        for rr in rerankers:
            both = per_query_r10(suite, "+both", rr)
            if both and ctx:
                slugs = sorted(set(both) & set(ctx))
                deltas = [both[s] - ctx[s] for s in slugs]
                lo, hi = bootstrap_paired_ci(deltas)
                hypotheses[f"{suite}::H3_both_minus_contextual::{rr}"] = {
                    "n_paired": len(slugs),
                    "contextual_mean": statistics.mean([ctx[s] for s in slugs]),
                    "both_mean": statistics.mean([both[s] for s in slugs]),
                    "lift_mean": statistics.mean(deltas) if deltas else float("nan"),
                    "lift_ci95_lo": lo,
                    "lift_ci95_hi": hi,
                    "gate_3pp": (statistics.mean(deltas) >= 0.03) if deltas else False,
                }
    return {"arm_stats": arm_stats, "hypotheses": hypotheses}


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--suite", action="append", default=None, help="suite name (repeatable). Default: all."
    )
    parser.add_argument(
        "--reranker",
        action="append",
        default=None,
        help="reranker label (repeatable). Default: Qwen3-Reranker-0.6B + BGE-reranker-base.",
    )
    parser.add_argument("--arms", default=",".join(ARMS), help="comma-sep arms (default all).")
    parser.add_argument("--seeds", type=int, default=8, help="seed count (ADR-004 N>=8).")
    parser.add_argument("--seed-start", type=int, default=0)
    parser.add_argument("--n", type=int, default=None, help="cap queries per suite (stratified).")
    parser.add_argument(
        "--sample-seed", type=int, default=20260714, help="fixed query-sample seed."
    )
    parser.add_argument("--recall-ks", default=",".join(str(k) for k in DEFAULT_RECALL_KS))
    parser.add_argument("--top-k-stage1", type=int, default=TOP_K_STAGE1)
    parser.add_argument("--embedder", default=None, help="override query embedder for all suites.")
    parser.add_argument("--out", type=Path, default=OUT_DIR)
    args = parser.parse_args(argv)

    suite_names = args.suite or list(SUITES)
    rerankers = args.reranker or ["Qwen3-Reranker-0.6B", "BGE-reranker-base"]
    arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    ks = tuple(int(x) for x in args.recall_ks.split(","))
    seeds = list(range(args.seed_start, args.seed_start + args.seeds))

    for s in suite_names:
        if s not in SUITES:
            parser.error(f"unknown suite {s!r}; known: {', '.join(SUITES)}")
    for rr in rerankers:
        if rr not in RERANKER_HF:
            parser.error(f"unknown reranker {rr!r}; known: {', '.join(RERANKER_HF)}")
    bad_arms = [a for a in arms if a not in ARM_PLAN]
    if bad_arms:
        parser.error(f"unknown arm(s) {bad_arms}; known: {', '.join(ARMS)}")

    patched = patch_lancedb_full_scan()
    logger.info("lancedb full-scan shim applied=%s", patched)

    # Preflight rerankers once (skip an unavailable one's arms globally).
    need_rerankers = any(a in RERANKER_ARMS for a in arms)
    live_rerankers: list[str] = []
    reranker_skips: list[str] = []
    if need_rerankers:
        for rr in rerankers:
            ok, detail = reranker_loads(RERANKER_HF[rr])
            if ok:
                live_rerankers.append(rr)
                logger.info("reranker %s (%s): %s", rr, RERANKER_HF[rr], detail)
            else:
                reranker_skips.append(f"reranker {rr} ({RERANKER_HF[rr]}): {detail} — arms skipped")
                logger.warning("reranker %s unavailable: %s", rr, detail)
    else:
        live_rerankers = rerankers

    # Build the per-suite plan, skipping unready suites / missing-KB arms.
    suite_plan: list[tuple[SuiteSpec, list[Query], list[ArmVariant]]] = []
    skips: list[str] = list(reranker_skips)
    for name in suite_names:
        suite = SUITES[name]
        embedders = {
            "base": resolve_embedder(suite.base_kb, suite, args.embedder),
            "contextual": resolve_embedder(suite.contextual_kb, suite, args.embedder),
        }
        ready, reasons = suite_ready(suite, embedders["base"])
        if not ready:
            for r in reasons:
                skips.append(f"{name}: {r} — SUITE SKIPPED")
            continue
        queries = load_queries(suite, n=args.n, sample_seed=args.sample_seed)
        if not queries:
            skips.append(f"{name}: 0 gold-labeled queries loaded — SUITE SKIPPED")
            continue
        variants, arm_skips = plan_variants(suite, live_rerankers, arms, embedders)
        skips.extend(arm_skips)
        # Reranker arms only make sense if at least one reranker loaded.
        if not live_rerankers:
            variants = [v for v in variants if v.arm not in RERANKER_ARMS]
        if variants:
            suite_plan.append((suite, queries, variants))

    if not suite_plan:
        logger.error("nothing to run. Skips:\n%s", "\n".join(skips) or "(none)")
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / "result.json").write_text(
            json.dumps({"exp": "EXP-051", "status": "no_runnable_cells", "skips": skips}, indent=2),
            encoding="utf-8",
        )
        return 1

    total_cells = sum(len(qs) * len(vs) * len(seeds) for _, qs, vs in suite_plan)
    logger.info(
        "plan: %d suite(s), %d seed(s), %d total query-cells",
        len(suite_plan),
        len(seeds),
        total_cells,
    )

    all_cells: list[dict[str, Any]] = []
    with ExpRun(
        exp_slug="EXP-051",
        out_dir=args.out,
        run_label=(
            f"{len(suite_plan)} suite x {len(arms)} arm x "
            f"{len(live_rerankers)} rerank x {len(seeds)} seed"
        ),
        params={
            "suites": suite_names,
            "arms": arms,
            "rerankers": rerankers,
            "live_rerankers": live_rerankers,
            "seeds": seeds,
            "n_cap": args.n,
            "recall_ks": list(ks),
            "top_k_stage1": args.top_k_stage1,
            "embedder_override": args.embedder,
            "sample_seed": args.sample_seed,
            "lancedb_full_scan_shim": patched,
        },
    ) as run:
        job = run.job
        bar = job.bar("query-cells", total=total_cells) if job is not None else None
        done = 0
        for _suite, queries, variants in suite_plan:
            for seed in seeds:
                for var in variants:
                    cells = run_variant(
                        var,
                        queries,
                        seed=seed,
                        ks=ks,
                        top_k_stage1=args.top_k_stage1,
                        run=run,
                        bar=bar,
                        bar_offset=done,
                    )
                    all_cells.extend(cells)
                    done += len(cells)

        agg = aggregate(all_cells, [s.name for s, _, _ in suite_plan], live_rerankers, ks)
        payload = {
            "exp": "EXP-051",
            "pre_reg": "docs/exp/EXP-051-contextual-retrieval-quality.md",
            "n_cells": len(all_cells),
            "suites_run": [s.name for s, _, _ in suite_plan],
            "seeds": seeds,
            "recall_ks": list(ks),
            "top_k_stage1": args.top_k_stage1,
            "lancedb_full_scan_shim": patched,
            "skips": skips,
            **agg,
        }
        run.write_final(payload)

    # Console summary.
    print("=" * 72)
    print("EXP-051 contextual-retrieval quality — summary")
    print("=" * 72)
    for gid, st in sorted(agg["arm_stats"].items()):
        r10 = st[f"recall_at_{HEADLINE_K}"]
        print(
            f"  {gid:52s} recall@{HEADLINE_K}={r10['mean']:.3f} "
            f"[{r10['ci95_lo']:.3f},{r10['ci95_hi']:.3f}] n={st['n_cells']}"
        )
    for hid, hv in sorted(agg["hypotheses"].items()):
        lift = hv["lift_mean"]
        print(
            f"  {hid:52s} lift={lift:+.3f} "
            f"[{hv['lift_ci95_lo']:+.3f},{hv['lift_ci95_hi']:+.3f}] n={hv['n_paired']}"
        )
    if skips:
        print("\nSKIPPED (did not run end-to-end):")
        for s in skips:
            print(f"  - {s}")
    print(f"\nresult.json -> {args.out / 'result.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
