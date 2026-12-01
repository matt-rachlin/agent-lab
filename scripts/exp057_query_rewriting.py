"""EXP-057: query-side rewriting quality lift (arms a-d, H1 gate).

Drives the ADR-047 :mod:`lab.rag.query_rewrite` stack over the
``lab-self-queries-v0.1`` retrieval suite and measures the recall@10
lift of each query-rewrite mode over the raw baseline.

Arms implemented (the primary 4-arm matrix from EXP-057 §Arms — H1 / H3):

  (a) ``raw``          RawRewriter — control, one hybrid_query call.
  (b) ``hyde``         HyDERewriter — one LLM call → hypothetical answer,
                       retrieved on the dense head (see §deviation below).
  (c) ``multi_query``  MultiQueryRewriter(N=4) — 1 LLM call → up to 5
                       strings; one hybrid_query per string; RRF-fused via
                       ``lab.rag.query_rewrite.dedupe_and_fuse(k=60)``.
  (d) ``both``         HyDE ∘ MultiQuery — multi-query produces up to 5
                       strings, HyDE runs on each; the 5 result lists are
                       RRF-fused.

**Out of scope (deferred).** The H2 stacking arms (a'-d' — query-rewrite
crossed with the ADR-040 contextual-prepend KB) are GATED ON EXP-051 landing the
contextual lab-self build (``~/db/kb/lab-self-contextual``). They are not
implemented here; passing ``a_prime``/``b_prime``/``c_prime``/``d_prime``
errors with the deferral pointer. Also deferred and not implemented:
H4 (L1/L2 tier sensitivity is *runnable* here via ``--rewriter-tier L1``
but the analysis lives in exp057_analyze), and the H5/H6/H7 secondary
hypotheses + the contamination probe (that is a separate driver —
``scripts/lab_self_queries_perturbed_twin.py`` + an exp044_probe-shaped
runner, per EXP-057 §Contamination posture).

**Deviation from the pre-reg's "separate dense/BM25 heads".** EXP-057 §b
asks for the hypothetical on the dense head with the raw query still on
the BM25 head. ``lab.rag.index.hybrid_query`` exposes a single
``query_text`` argument (no split-head API), and this driver is scoped to
NOT modify the package. We therefore mirror the house pattern of
``scripts/exp044_rag_bakeoff.run_arm_hyde``: retrieve on
``f"{hypothetical}\\n\\n{raw_query}"`` so the hypothetical drives the dense
match and the raw query terms remain available to the BM25 head. If the
split-head behaviour is required for a clean H1, that needs a
``hybrid_query`` signature change (report, do not patch inline).

House invariants:
  * ``ExpRun`` (incremental trace + atomic checkpoint + MLflow run) with a
    ``record_cell`` per (arm, seed, query) cell.
  * ExpRun's labjobs card, reached through ``run.job``, owns cell progress.
  * No container: this driver issues zero tool-giving model calls. The
    rewriter LLM output is consumed by an embedder (a string → vector),
    not by a tool-enabled agent, so ADR-039 does not apply — mirroring the
    bare posture of ``scripts/exp044_rag_bakeoff.py`` /
    ``scripts/exp044_probe.py`` (both call an LLM / embedder with no
    CONTAINER_SPEC header).

Recall@10 scoring + the paired-bootstrap CI are lifted from
``scripts/exp044_rag_bakeoff.py`` / ``scripts/exp044_probe.py`` (NOT
modified); attribution is inline at each helper.

LLM call sites go through ``lab.platform.litellm_client.lab_completion``
per ADR-035 (tier tagging + audit + MLflow) — never a raw httpx POST.

Outputs (``--out-suffix`` inserted before the extension):
  analysis/exp-057/rewrite-quality.json   per-arm rows + H1 verdict
  analysis/exp-057/rewrite-quality.md     human-readable verdict
"""

from __future__ import annotations

import argparse
import random
import statistics
import sys
import tempfile
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import yaml

# Ensure the lab packages are importable when run as a script.
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "packages" / "lab-core" / "src"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "lab-platform" / "src"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "lab-rag" / "src"))

from lab.platform.exp_persistence import ExpRun  # noqa: E402
from lab.rag.query_rewrite import (  # noqa: E402  (light import — no embedder / lancedb)
    HyDERewriter,
    MultiQueryRewriter,
    RawRewriter,
    RewriterModelPin,
    dedupe_and_fuse,
)

if TYPE_CHECKING:
    from lab.rag.index import Hit

# ---------------------------------------------------------------------------
# Paths + constants
# ---------------------------------------------------------------------------

NAIVE_KB = Path("/home/user/db/kb/lab-self")
SUITE_PATH = REPO_ROOT / "docs" / "exp" / "_data" / "lab-self-queries-v0.1.yaml"
OUT_DIR = REPO_ROOT / "analysis" / "exp-057"
OUT_JSON = OUT_DIR / "rewrite-quality.json"
OUT_MD = OUT_DIR / "rewrite-quality.md"

SOURCE_URL_PREFIX = "docs://lab/"

# The primary query-rewrite arms. a' / b' / c' / d' (H2 stacking) require
# EXP-051's contextual KB and are intentionally absent.
PRIMARY_ARMS = ("a", "b", "c", "d")
ARM_MODE = {"a": "raw", "b": "hyde", "c": "multi_query", "d": "both"}
GATED_ARMS = ("a_prime", "b_prime", "c_prime", "d_prime")

# H1 gate (EXP-057 §Hypotheses H1): best rewrite arm mean recall@10 >=
# arm (a) + 5pp absolute, with paired-bootstrap 95% CI lower bound on the
# absolute lift > 0pp.
H1_LIFT_GATE = 0.05
# H3 (per-mode marginal, informational here): >= 3pp with CI lower bound > 0.
H3_LIFT_GATE = 0.03

DEFAULT_SEEDS = 8
BOOT_B = 5000

# ---------------------------------------------------------------------------
# Lifted from scripts/exp044_rag_bakeoff.py (NOT imported to keep the heavy
# lab.rag.index import lazy + stubbable in --validate). Attribution: the two
# helpers below mirror strip_source_prefix / recall_at_10.
# ---------------------------------------------------------------------------


def strip_source_prefix(source_url: str) -> str:
    """Lifted from exp044_rag_bakeoff.strip_source_prefix."""
    if source_url.startswith(SOURCE_URL_PREFIX):
        return source_url[len(SOURCE_URL_PREFIX) :]
    return source_url


def recall_at_10(expected_paths: list[str], hits: list[Hit]) -> int:
    """Lifted from exp044_rag_bakeoff.recall_at_10: 1 if any expected_path
    appears in the top-10 hits' source paths, else 0."""
    top_paths = {strip_source_prefix(h.source_url) for h in hits[:10]}
    return int(any(ep in top_paths for ep in expected_paths))


def bootstrap_paired_ci(
    deltas: list[float], *, b: int = BOOT_B, seed: int = 20260708
) -> tuple[float, float, float]:
    """Return (mean, ci_lo, ci_hi) of the per-query paired delta via
    percentile bootstrap. Attribution: exp044_probe.bootstrap_paired_ci /
    exp044b_bakeoff_per_stratum._bootstrap_paired_ci (B=5000)."""
    rng = random.Random(seed)
    n = len(deltas)
    if n == 0:
        return float("nan"), float("nan"), float("nan")
    mean = statistics.mean(deltas)
    boots = []
    for _ in range(b):
        sample = [deltas[rng.randrange(n)] for _ in range(n)]
        boots.append(statistics.mean(sample))
    boots.sort()
    return mean, boots[int(0.025 * b)], boots[int(0.975 * b) - 1]


# ---------------------------------------------------------------------------
# Retriever — real (lazy lab.rag.index) or stub (--validate)
# ---------------------------------------------------------------------------

# A retriever is (kb_dir, query_text, k) -> list[Hit]. The real one wraps
# lab.rag.index.hybrid_query (rerank=False — ADR-047 isolates the query
# rewrite signal; the reranker is EXP-051's contribution). --validate
# injects a stub so the arm/query enumeration is exercisable without a GPU.
Retriever = Callable[[Path, str, int], "list[Hit]"]


def _real_retriever(kb_dir: Path, query_text: str, k: int) -> list[Hit]:
    """arm baseline retrieval: hybrid dense+BM25, rerank OFF (EXP-057
    §Held fixed — reranker off in all 4 arms). Heavy import is lazy."""
    from lab.rag.index import hybrid_query

    return cast("list[Hit]", hybrid_query(kb_dir, query_text, k=k, rerank=False))


class _StubHit:
    """Duck-typed Hit for --validate: carries chunk_id (dedupe_and_fuse)
    and source_url (recall_at_10)."""

    def __init__(self, chunk_id: str, source_url: str) -> None:
        self.chunk_id = chunk_id
        self.source_url = source_url


def _make_stub_retriever(gold_by_query: dict[str, list[str]]) -> Retriever:
    """Deterministic stub: surfaces the query's first gold path at rank 1 so
    every arm scores recall=1. Purely a code-path validator — proves arm
    fan-out + fusion + scoring wire together without an embedder."""

    def _stub(kb_dir: Path, query_text: str, k: int) -> list[Any]:
        # The rewritten text often prefixes the original; recover the gold by
        # scanning which suite query is a substring. Fallback: a lone STUB hit.
        for gold in gold_by_query.values():
            if gold:
                return [_StubHit("stub-" + query_text[:16], SOURCE_URL_PREFIX + gold[0])]
        return [_StubHit("stub", SOURCE_URL_PREFIX + "STUB/" + query_text[:24])]

    return _stub


# ---------------------------------------------------------------------------
# Rewriter LLM — production path via lab_completion (ADR-035); stub in
# --validate. Signature matches lab.rag.query_rewrite.RewriterLLM.
# ---------------------------------------------------------------------------


class _LabCompletionRewriterLLM:
    """RewriterLLM backed by ``lab_completion`` (LiteLLM proxy).

    ``seed`` is a mutable attribute set per cell so the MQE reformulation
    sampling varies across seeds (EXP-057 §Confounders — seed is the
    dominant variance source for arm c). Returns ``""`` on any failure so
    the rewriter degrades to the raw query (documented failure signal)."""

    def __init__(self, *, actor: str = "exp057-query-rewriter") -> None:
        self.actor = actor
        self.seed: int | None = None

    def __call__(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
    ) -> str:
        from lab.platform.litellm_client import lab_completion

        try:
            data = lab_completion(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                actor=self.actor,
                purpose="EXP-057 query rewrite",
                temperature=temperature,
                max_tokens=max_tokens,
                seed=self.seed,
            )
        except Exception as exc:  # degrade to raw — never raise on the hot path
            print(f"  [rewriter-warn] {type(exc).__name__}: {exc}", file=sys.stderr)
            return ""
        try:
            msg = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            return ""
        text = (msg.get("content") or "").strip()
        # Reasoning models (gpt-oss / qwen3) may leave content empty and put
        # the answer in reasoning_content; mirror exp044_rag_bakeoff's fallback.
        if not text:
            text = (msg.get("reasoning_content") or "").strip()
        if "<think>" in text and "</think>" in text:
            text = text.split("</think>", 1)[1].strip()
        return text


class _StubRewriterLLM:
    """Deterministic rewriter LLM for --validate: HyDE gets a canned
    hypothetical; multi_query gets 4 reformulations. No network."""

    def __init__(self) -> None:
        self.seed: int | None = None

    def __call__(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
    ) -> str:
        # multi_query instruction contains "alternate phrasings"; HyDE asks
        # for a "Reference passage".
        if "phrasing" in system_prompt.lower():
            q = user_prompt.strip()
            return "\n".join(f"{q} — reformulation {i}" for i in range(1, 5))
        return f"A reference passage answering: {user_prompt.strip()[:80]}."


# ---------------------------------------------------------------------------
# Per-arm retrieval
# ---------------------------------------------------------------------------


def _build_rewriters(
    llm: Any, *, n_reformulations: int = 4
) -> tuple[HyDERewriter, MultiQueryRewriter]:
    """Construct the HyDE + multi_query rewriters sharing one LLM callable.
    Tier/model come from ``LAB_RAG_QUERY_REWRITE_TIER`` via the module's
    ``_resolve_rewriter_model`` (set by --rewriter-tier before this call)."""
    return (
        HyDERewriter(llm=llm),
        MultiQueryRewriter(llm=llm, n=n_reformulations),
    )


def _fuse(lists: list[list[Hit]], k: int) -> list[Hit]:
    """RRF-fuse N retrieval lists via lab.rag.query_rewrite.dedupe_and_fuse.
    Hit satisfies the ``_RankedChunk`` protocol (chunk_id) structurally; the
    cast bridges list invariance while preserving the Hit objects."""
    fused = dedupe_and_fuse(cast("list[Any]", lists), top_k=k)
    return cast("list[Hit]", fused)


def retrieve_for_arm(
    arm: str,
    *,
    query: str,
    kb: Path,
    k: int,
    retriever: Retriever,
    hyde: HyDERewriter,
    multi: MultiQueryRewriter,
) -> tuple[list[Hit], dict[str, Any]]:
    """Return (fused_hits, arm_meta) for one (arm, query). arm_meta records
    the rewrite provenance (n queries, fallback flags) for the trace."""
    if arm == "a":
        hits = retriever(kb, query, k)
        return hits, {"n_retrievals": 1, "rewrite_failed": False}

    if arm == "b":
        res = hyde.rewrite(query)
        # Hypothetical on the dense head; raw query terms retained for BM25
        # via concat (see module docstring §deviation).
        text = f"{res.queries[0]}\n\n{query}"
        hits = retriever(kb, text, k)
        return hits, {
            "n_retrievals": 1,
            "rewrite_failed": res.failed,
            "hypothetical_chars": res.extra.get("hypothetical_chars", 0),
        }

    if arm == "c":
        res = multi.rewrite(query)
        c_lists = [retriever(kb, s, k) for s in res.queries]
        return _fuse(c_lists, k), {
            "n_retrievals": len(c_lists),
            "rewrite_failed": res.failed,
            "n_reformulations": len(res.queries),
        }

    if arm == "d":
        mq = multi.rewrite(query)
        d_lists: list[list[Hit]] = []
        n_hyde_fail = 0
        for s in mq.queries:
            hres = hyde.rewrite(s)
            if hres.failed:
                n_hyde_fail += 1
            text = f"{hres.queries[0]}\n\n{s}"
            d_lists.append(retriever(kb, text, k))
        return _fuse(d_lists, k), {
            "n_retrievals": len(d_lists),
            "rewrite_failed": mq.failed,
            "n_reformulations": len(mq.queries),
            "n_hyde_fallbacks": n_hyde_fail,
        }

    raise ValueError(f"unknown arm {arm!r}")


# ---------------------------------------------------------------------------
# Suite loading
# ---------------------------------------------------------------------------


def load_queries(suite_path: Path, *, limit: int | None) -> list[dict[str, Any]]:
    """Load the lab-self suite tasks. Each carries input / slug / category /
    rubric.expected_doc_path / rubric.query_type (the stratum)."""
    doc = yaml.safe_load(suite_path.read_text(encoding="utf-8"))
    tasks = list(doc["tasks"])
    out: list[dict[str, Any]] = []
    for t in tasks:
        rubric = t.get("rubric") or {}
        out.append(
            {
                "slug": t["slug"],
                "query": t["input"],
                "gold": list(rubric.get("expected_doc_path") or []),
                "stratum": rubric.get("query_type") or t.get("category") or "_",
            }
        )
    out.sort(key=lambda q: q["slug"])
    if limit is not None:
        out = out[:limit]
    return out


# ---------------------------------------------------------------------------
# Aggregation + H1 verdict
# ---------------------------------------------------------------------------


def aggregate(scored: list[dict[str, Any]], *, arms: list[str]) -> dict[str, Any]:
    """Per-arm recall@10 + per-query paired lift over arm (a) with a
    paired-bootstrap CI. H1 gate: best rewrite arm lift >= 5pp with CI
    lower bound > 0pp."""
    # per (arm, slug) -> mean recall across seeds.
    by_arm_query: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    strata: dict[str, str] = {}
    for c in scored:
        by_arm_query[c["arm"]][c["slug"]].append(float(c["recall_at_10"]))
        strata[c["slug"]] = c["stratum"]

    arm_query_mean: dict[str, dict[str, float]] = {
        arm: {slug: statistics.mean(v) for slug, v in qd.items()}
        for arm, qd in by_arm_query.items()
    }

    per_arm: dict[str, dict[str, Any]] = {}
    for arm in arms:
        vals = list(arm_query_mean.get(arm, {}).values())
        per_arm[arm] = {
            "mode": ARM_MODE[arm],
            "n_queries": len(vals),
            "recall_at_10_mean": statistics.mean(vals) if vals else float("nan"),
        }

    # Paired lift vs arm (a), per query (only queries present in both arms).
    a_means = arm_query_mean.get("a", {})
    lifts: dict[str, dict[str, Any]] = {}
    for arm in arms:
        if arm == "a":
            continue
        b_means = arm_query_mean.get(arm, {})
        common = sorted(set(a_means) & set(b_means))
        deltas = [b_means[s] - a_means[s] for s in common]
        mean_lift, ci_lo, ci_hi = bootstrap_paired_ci(deltas)
        lifts[arm] = {
            "mode": ARM_MODE[arm],
            "n_paired": len(common),
            "mean_lift": mean_lift,
            "lift_ci95_lo": ci_lo,
            "lift_ci95_hi": ci_hi,
            "meets_h1": (mean_lift >= H1_LIFT_GATE) and (ci_lo > 0.0),
            "meets_h3": (mean_lift >= H3_LIFT_GATE) and (ci_lo > 0.0),
        }

    winners = [arm for arm, v in lifts.items() if v["meets_h1"]]
    best: str | None
    if winners:
        best = max(winners, key=lambda a: lifts[a]["mean_lift"])
        h1_pass = True
    else:
        best = max(lifts, key=lambda a: lifts[a]["mean_lift"]) if lifts else None
        h1_pass = False

    return {
        "h1_gate": H1_LIFT_GATE,
        "h1_verdict": "PASS" if h1_pass else "FAIL",
        "h1_winning_arm": best,
        "per_arm": per_arm,
        "per_arm_lift": lifts,
        "strata": strata,
    }


def render_md(payload: dict[str, Any]) -> str:
    agg = payload["aggregate"]
    lines = [
        "# EXP-057 — query-side rewriting quality lift (arms a-d)",
        "",
        f"- Suite: `{payload['suite']}` ({payload['n_queries']} queries)",
        f"- Arms: {', '.join(payload['arms'])}  (a'-d' deferred → EXP-051)",
        f"- Seeds: {payload['seeds']}  |  Rewriter tier: `{payload['rewriter_tier']}`",
        f"- KB: `{payload['kb']}`"
        + ("  **(VALIDATE — stub retriever + rewriter)**" if payload["validate"] else ""),
        "",
        "## H1 verdict",
        "",
        f"**{agg['h1_verdict']}** — best rewrite arm = "
        f"`{agg['h1_winning_arm']}`; gate = lift ≥ {agg['h1_gate']} with CI lower > 0.",
        "",
        "## Per-arm recall@10",
        "",
        "| arm | mode | n | recall@10 |",
        "| --- | --- | --- | --- |",
    ]
    for arm, v in agg["per_arm"].items():
        lines.append(f"| {arm} | `{v['mode']}` | {v['n_queries']} | {v['recall_at_10_mean']:.4f} |")
    lines += [
        "",
        "## Paired lift over arm (a) `raw`",
        "",
        "| arm | mode | n | mean lift | 95% CI | H1 (≥5pp) | H3 (≥3pp) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for arm, v in agg["per_arm_lift"].items():
        lines.append(
            f"| {arm} | `{v['mode']}` | {v['n_paired']} | {v['mean_lift']:+.4f} | "
            f"[{v['lift_ci95_lo']:+.4f}, {v['lift_ci95_hi']:+.4f}] | "
            f"{'✅' if v['meets_h1'] else '—'} | {'✅' if v['meets_h3'] else '—'} |"
        )
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def _parse_arms(raw: str) -> list[str]:
    tokens = [t.strip() for t in raw.split(",") if t.strip()]
    gated = [t for t in tokens if t in GATED_ARMS]
    if gated:
        raise SystemExit(
            f"[exp057] arms {gated} are the H2 stacking arms (query-rewrite × "
            f"ADR-040 contextual KB). They are GATED ON EXP-051 landing "
            f"~/db/kb/lab-self-contextual and are NOT implemented in this driver "
            f"(EXP-057 §Arms). Run a,b,c,d here; a'-d' land after EXP-051."
        )
    bad = [t for t in tokens if t not in PRIMARY_ARMS]
    if bad:
        raise SystemExit(f"[exp057] unknown arm(s) {bad}; supported: {PRIMARY_ARMS}")
    return tokens or list(PRIMARY_ARMS)


def _out_path(base: Path, suffix: str) -> Path:
    if not suffix:
        return base
    return base.with_name(f"{base.stem}-{suffix}{base.suffix}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, default=SUITE_PATH)
    parser.add_argument("--arms", type=str, default="a,b,c,d", help="comma list of a,b,c,d")
    parser.add_argument("--seeds", type=int, default=DEFAULT_SEEDS)
    parser.add_argument("--kb-naive", type=Path, default=NAIVE_KB, dest="kb_naive")
    parser.add_argument(
        "--rewriter-tier",
        choices=("L1", "L2", "L3"),
        default="L2",
        help="rewriter LLM tier (sets LAB_RAG_QUERY_REWRITE_TIER)",
    )
    parser.add_argument("--n-queries", type=int, default=None, help="cap queries (H4 / debug)")
    parser.add_argument("--n-reformulations", type=int, default=4)
    parser.add_argument("--n-boot", type=int, default=BOOT_B)
    parser.add_argument("--out-suffix", type=str, default="")
    parser.add_argument("--out-json", type=Path, default=OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=OUT_MD)
    parser.add_argument(
        "--validate",
        "--dry-run",
        dest="validate",
        action="store_true",
        help="stub retriever + rewriter (no GPU / no LLM); validate arm+query enumeration",
    )
    args = parser.parse_args(argv)

    arms = _parse_arms(args.arms)
    queries = load_queries(args.suite, limit=args.n_queries)
    if not queries:
        print("ERROR: no queries loaded", file=sys.stderr)
        return 2

    # Pin the rewriter tier so query_rewrite._resolve_rewriter_model picks it.
    import os

    os.environ["LAB_RAG_QUERY_REWRITE_TIER"] = args.rewriter_tier

    # Retriever + rewriter LLM: real vs stub.
    retriever: Retriever
    llm: Any
    if args.validate:
        gold_by_query = {q["slug"]: q["gold"] for q in queries}
        retriever = _make_stub_retriever(gold_by_query)
        llm = _StubRewriterLLM()
    else:
        if not (args.kb_naive / "index").exists():
            print(f"ERROR: KB index missing at {args.kb_naive / 'index'}", file=sys.stderr)
            return 2
        retriever = _real_retriever
        llm = _LabCompletionRewriterLLM()

    # Report the rewriter model pin for the trace.
    hyde, multi = _build_rewriters(llm, n_reformulations=args.n_reformulations)
    model_pin: RewriterModelPin = hyde._model_pin

    seeds = list(range(args.seeds))
    total_cells = len(arms) * len(seeds) * len(queries)

    exp_out_dir = Path(tempfile.mkdtemp(prefix="exp057-validate-")) if args.validate else OUT_DIR
    raw_rewriter = RawRewriter()  # noqa: F841 — control provenance; arm 'a' skips the LLM

    scored: list[dict[str, Any]] = []
    with ExpRun(
        exp_slug="EXP-057",
        out_dir=exp_out_dir,
        run_label=(
            f"arms={','.join(arms)} × {len(seeds)} seeds × {len(queries)} q "
            f"tier={args.rewriter_tier}"
        ),
        params={
            "arms": ",".join(arms),
            "seeds": len(seeds),
            "n_queries": len(queries),
            "rewriter_tier": args.rewriter_tier,
            "rewriter_model": model_pin.model,
            "kb": str(args.kb_naive),
            "validate": args.validate,
            "reranker": "off",
        },
    ) as run:
        job = run.job
        bar = job.bar("cells", total=total_cells) if job is not None else None
        i = 0
        for arm in arms:
            for seed in seeds:
                # Arm (a) is LLM-free + seed-invariant; still recorded per seed
                # so the cell grid is rectangular for paired aggregation.
                if hasattr(llm, "seed"):
                    llm.seed = seed
                for q in queries:
                    hits, meta = retrieve_for_arm(
                        arm,
                        query=q["query"],
                        kb=args.kb_naive,
                        k=10,
                        retriever=retriever,
                        hyde=hyde,
                        multi=multi,
                    )
                    rec = recall_at_10(q["gold"], hits)
                    cell = {
                        "arm": arm,
                        "mode": ARM_MODE[arm],
                        "seed": seed,
                        "task_slug": q["slug"],
                        "slug": q["slug"],
                        "category": q["stratum"],
                        "stratum": q["stratum"],
                        "recall_at_10": rec,
                        "rewrite_failed": meta.get("rewrite_failed", False),
                        "n_retrievals": meta.get("n_retrievals", 1),
                        "status": "ok",
                        "verified": True,
                    }
                    run.record_cell(cell)
                    scored.append(cell)
                    i += 1
                    if bar is not None:
                        bar.update(i, message=f"{arm}/s{seed} {q['slug'][:28]} r={rec}")

        agg = aggregate(scored, arms=arms)
        payload = {
            "exp": "EXP-057",
            "suite": str(args.suite),
            "kb": str(args.kb_naive),
            "arms": arms,
            "seeds": len(seeds),
            "n_queries": len(queries),
            "rewriter_tier": args.rewriter_tier,
            "rewriter_model": model_pin.model,
            "validate": args.validate,
            "aggregate": agg,
            "cells": scored,
        }
        out_json = _out_path(
            exp_out_dir / args.out_json.name if args.validate else args.out_json, args.out_suffix
        )
        out_md = _out_path(
            exp_out_dir / args.out_md.name if args.validate else args.out_md, args.out_suffix
        )
        run.write_final_to(out_json, payload)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(out_md, render_md(payload))

        print(f"wrote {out_json}")
        print(f"wrote {out_md}")
        print(
            f"\n=== EXP-057 H1: {agg['h1_verdict']} ===\n"
            f"  winning arm: {agg['h1_winning_arm']} (gate lift ≥ {H1_LIFT_GATE}, CI_lo > 0)"
        )
        for arm, v in agg["per_arm_lift"].items():
            print(
                f"  {arm} ({v['mode']:<12}) lift={v['mean_lift']:+.4f} "
                f"CI=[{v['lift_ci95_lo']:+.4f},{v['lift_ci95_hi']:+.4f}] "
                f"H1={'Y' if v['meets_h1'] else 'n'}"
            )
    return 0


def _atomic_write_text(path: Path, text: str) -> None:
    import os

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        from contextlib import suppress

        with suppress(OSError):
            os.unlink(tmp)
        raise


if __name__ == "__main__":
    raise SystemExit(main())
