"""EXP-044-PROBE-001: lab-self contamination probe (arm-naive).

The contamination probe owed by F-035 under the 2026-06-17 amendment.
EXP-044 §"Contamination posture" declared the load-bearing gate:

    |Δ(orig - perturbed)| <= 0.05 absolute recall@10 on arm-naive.

This runner runs **arm-naive only** on both members of each paired
orig/perturbed twin in ``analysis/exp-044/probe-corpus.jsonl`` and gates
on the paired delta with a 95% paired-bootstrap CI (B=5000), mirroring
the EXP-046c probe shape.

Gold re-join (load-bearing — the corpus rows carry EMPTY
``rubric.gold_chunk_ids`` because the generator read
``query.get("gold_chunk_ids")`` while the source suite's ground truth
lives at ``rubric.expected_doc_path`` under ``ground_truth_kind:
by_document``). Every corpus row carries ``query_id == suite.slug``, so
gold is re-joined at runtime:

    corpus_row.query_id  ==  lab-self-queries-v0.1 task.slug
    gold(row)            :=  suite[query_id].rubric.expected_doc_path

The join FAILS LOUD on any unmatched id unless ``--drop-unmatched`` is
passed (dispatch uses it to clear the single known orphan
``how-is-nexus-...``, which has no suite entry).

Perturbation channel: the corpus paraphrase field is largely degraded
(204/209 ``empty-paraphrase-fallback`` at authoring time), so the
default ``--perturbation best`` picks, per row, the real paraphrase if
present, else an applied entity-rename, else the original text (a
flagged no-op). The runner reports the effective perturbation rate and
forces INCONCLUSIVE below a floor.

Retrieval + recall scoring are lifted from
``scripts/exp044_rag_bakeoff.py`` (``run_arm_naive``, ``recall_at_10``,
``strip_source_prefix``); that script is NOT modified. The heavy
``lab.rag`` import is lazy so ``--dry-run`` can stub the retriever.

House invariants: ``ExpRun`` (incremental trace + checkpoint + MLflow)
and a labjobs ``Job`` + ``bar.update`` in the cell loop. No container:
the probe issues zero tool-giving model calls (pure retrieval via the
local embedder), mirroring the bare posture of exp044_rag_bakeoff.py.

Outputs:
  analysis/exp-044/probe-result.json   per-pair + aggregate + verdict
  analysis/exp-044/probe-result.md     human-readable verdict
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
import tempfile
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

# Ensure the lab packages are importable when run as a script.
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "packages" / "lab-core" / "src"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "lab-platform" / "src"))
sys.path.insert(0, str(REPO_ROOT / "packages" / "lab-rag" / "src"))

from lab.platform.exp_persistence import ExpRun  # noqa: E402
from lab.platform.labjobs import Job  # noqa: E402

if TYPE_CHECKING:
    from lab.rag.index import Hit

# ---------------------------------------------------------------------------
# Paths + constants
# ---------------------------------------------------------------------------

NAIVE_KB = Path("/home/user/db/kb/lab-self")
CORPUS_PATH = REPO_ROOT / "analysis" / "exp-044" / "probe-corpus.jsonl"
SUITE_PATH = REPO_ROOT / "docs" / "exp" / "_data" / "lab-self-queries-v0.1.yaml"
OUT_DIR = REPO_ROOT / "analysis" / "exp-044"
OUT_JSON = OUT_DIR / "probe-result.json"
OUT_MD = OUT_DIR / "probe-result.md"

# The single known orphan: a corpus row with no source-suite slug (and
# hence no gold). Documented in EXP-044-PROBE-001 §Background.
KNOWN_ORPHAN = "how-is-nexus-cross-session-coordination-integrated-into-the-lab"

SOURCE_URL_PREFIX = "docs://lab/"

# Gate thresholds (EXP-044 §Contamination posture + this pre-reg §H1).
DELTA_GATE = 0.05
EFFECTIVE_PERTURBATION_FLOOR = 0.25
CEILING_REF = 0.933  # F-035 reported naive recall@10 ceiling.
CEILING_DRIFT_GATE = 0.05
MIN_SCORED_PAIRS = 100  # amendment floor.

# ---------------------------------------------------------------------------
# Lifted from scripts/exp044_rag_bakeoff.py (NOT imported to keep the heavy
# lab.rag import lazy + stubbable in --dry-run). Attribution: the three
# helpers below mirror strip_source_prefix / recall_at_10 / run_arm_naive.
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


# A retriever is (kb_dir, query_text, k) -> list[Hit]. The real one wraps
# lab.rag.index.hybrid_query (lazy import); --dry-run injects a stub.
Retriever = Callable[[Path, str, int], "list[Hit]"]


def _real_retriever(kb_dir: Path, query_text: str, k: int) -> list[Hit]:
    """arm-naive retrieval: hybrid dense+BM25, no rerank — the F-035
    arm-naive path (exp044_rag_bakeoff.run_arm_naive calls hybrid_query
    with rerank=False). Heavy import is lazy."""
    from lab.rag.index import hybrid_query

    return hybrid_query(kb_dir, query_text, k=k, rerank=False)


# ---------------------------------------------------------------------------
# Corpus + gold re-join
# ---------------------------------------------------------------------------


def load_suite_gold(suite_path: Path) -> dict[str, list[str]]:
    """slug -> expected_doc_path from the source suite. The suite's ground
    truth is rubric.expected_doc_path (ground_truth_kind: by_document)."""
    doc = yaml.safe_load(suite_path.read_text(encoding="utf-8"))
    by_slug: dict[str, list[str]] = {}
    for task in doc["tasks"]:
        rubric = task.get("rubric") or {}
        gold = list(rubric.get("expected_doc_path") or [])
        by_slug[task["slug"]] = gold
    return by_slug


def _perturbed_text(row: dict[str, Any], channel: str) -> tuple[str, str]:
    """Return (perturbed_query_text, channel_used) for a corpus row.

    channel:
      - "synonym_paraphrase": the paraphrase field verbatim.
      - "entity_rename": the entity-rename field verbatim.
      - "best": real paraphrase if present, else applied entity-rename,
        else the original text (a flagged no-op).
    """
    orig = row["orig"]["query"]
    pert = row["perturbed"]
    sp = pert["synonym_paraphrase"]["query"]
    er = pert["entity_rename"]
    er_text = er["query"]
    er_applied = bool(er.get("applied_rules"))
    sp_is_fallback = "empty-paraphrase-fallback" in sp or sp.rstrip() == orig.rstrip()

    if channel == "synonym_paraphrase":
        return sp, "synonym_paraphrase"
    if channel == "entity_rename":
        return er_text, "entity_rename"
    # best
    if not sp_is_fallback and sp.rstrip() != orig.rstrip():
        return sp, "synonym_paraphrase"
    if er_applied and er_text.rstrip() != orig.rstrip():
        return er_text, "entity_rename"
    return orig, "none"


def join_corpus(
    corpus_path: Path,
    suite_gold: dict[str, list[str]],
    *,
    channel: str,
    drop_unmatched: bool,
    limit: int | None,
) -> list[dict[str, Any]]:
    """Load the paired corpus, re-join gold by query_id==slug, fail loud on
    unmatched ids unless drop_unmatched. Returns scored-pair dicts."""
    rows = [
        json.loads(line)
        for line in corpus_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    unmatched = [r["query_id"] for r in rows if r["query_id"] not in suite_gold]
    if unmatched and not drop_unmatched:
        joined = "\n".join(f"    {u}" for u in unmatched)
        raise SystemExit(
            f"[exp044_probe] FAIL-LOUD: {len(unmatched)} corpus query_id(s) have no "
            f"source-suite slug (no gold to score against):\n{joined}\n"
            f"Re-join is query_id==slug against {SUITE_PATH.name}. Pass "
            f"--drop-unmatched to drop these rows (the known orphan is "
            f"{KNOWN_ORPHAN!r})."
        )

    pairs: list[dict[str, Any]] = []
    for row in rows:
        qid = row["query_id"]
        if qid not in suite_gold:
            continue  # dropped (drop_unmatched path)
        gold = suite_gold[qid]
        orig_q = row["orig"]["query"]
        pert_q, ch_used = _perturbed_text(row, channel)
        pairs.append(
            {
                "query_id": qid,
                "stratum": row.get("stratum", "_"),
                "gold": gold,
                "orig_query": orig_q,
                "perturbed_query": pert_q,
                "perturbation_channel": ch_used,
                "perturbed_differs": pert_q.rstrip() != orig_q.rstrip(),
            }
        )
    pairs.sort(key=lambda p: p["query_id"])
    if limit is not None:
        pairs = pairs[:limit]
    return pairs


# ---------------------------------------------------------------------------
# Stats — paired bootstrap on the per-row delta (mirrors
# exp044b_bakeoff_per_stratum._bootstrap_paired_ci, B=5000).
# ---------------------------------------------------------------------------


def bootstrap_paired_ci(
    deltas: list[float], *, b: int = 5000, seed: int = 20260708
) -> tuple[float, float, float]:
    """Return (mean, ci_lo, ci_hi) of the per-row delta via paired
    percentile bootstrap. Attribution: exp044b_bakeoff_per_stratum."""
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
# Verdict
# ---------------------------------------------------------------------------


def decide_verdict(
    *,
    mean_delta: float,
    ci_lo: float,
    ci_hi: float,
    effective_rate: float,
) -> tuple[str, str]:
    """Return (verdict, reason) per this pre-reg's §Success/failure."""
    abs_point = abs(mean_delta)
    ci_upper_abs = max(abs(ci_lo), abs(ci_hi))
    if effective_rate < EFFECTIVE_PERTURBATION_FLOOR:
        return (
            "INCONCLUSIVE",
            f"effective perturbation rate {effective_rate:.3f} < floor "
            f"{EFFECTIVE_PERTURBATION_FLOOR}: perturbed arm is a near no-op on "
            f"too many rows (degraded paraphrase channel); a |Δ|≈0 PASS would "
            f"measure nothing. Repair the paraphrase channel and re-dispatch.",
        )
    if abs_point <= DELTA_GATE and ci_upper_abs <= DELTA_GATE:
        return (
            "PASS",
            f"|Δ|={abs_point:.4f} ≤ {DELTA_GATE} and CI_upper_abs="
            f"{ci_upper_abs:.4f} ≤ {DELTA_GATE}: contamination floor cleared.",
        )
    if abs_point <= DELTA_GATE and ci_upper_abs > DELTA_GATE:
        return (
            "INCONCLUSIVE",
            f"point |Δ|={abs_point:.4f} ≤ {DELTA_GATE} but CI_upper_abs="
            f"{ci_upper_abs:.4f} > {DELTA_GATE}: n insufficient.",
        )
    return (
        "FAIL",
        f"|Δ|={abs_point:.4f} > {DELTA_GATE} OR CI_upper_abs={ci_upper_abs:.4f} "
        f"> {DELTA_GATE} with point > gate: memorization signal.",
    )


# ---------------------------------------------------------------------------
# Aggregation + markdown
# ---------------------------------------------------------------------------


def aggregate(scored: list[dict[str, Any]]) -> dict[str, Any]:
    """Build the aggregate + per-stratum + per-channel report from scored
    per-pair cells (each carrying orig_recall/perturbed_recall/delta)."""
    orig_vals = [c["orig_recall"] for c in scored]
    pert_vals = [c["perturbed_recall"] for c in scored]
    deltas = [c["delta"] for c in scored]
    n = len(scored)
    effective = sum(1 for c in scored if c["perturbed_differs"]) / n if n else 0.0

    mean_delta, ci_lo, ci_hi = bootstrap_paired_ci(deltas)
    verdict, reason = decide_verdict(
        mean_delta=mean_delta, ci_lo=ci_lo, ci_hi=ci_hi, effective_rate=effective
    )

    # Per-stratum |Δ|.
    by_stratum: dict[str, list[float]] = defaultdict(list)
    for c in scored:
        by_stratum[c["stratum"]].append(c["delta"])
    per_stratum = {
        s: {
            "n": len(d),
            "mean_delta": statistics.mean(d) if d else float("nan"),
            "abs_mean_delta": abs(statistics.mean(d)) if d else float("nan"),
        }
        for s, d in sorted(by_stratum.items())
    }

    # Per perturbation channel actually used.
    by_channel: dict[str, list[float]] = defaultdict(list)
    for c in scored:
        by_channel[c["perturbation_channel"]].append(c["delta"])
    per_channel = {
        ch: {
            "n": len(d),
            "mean_delta": statistics.mean(d) if d else float("nan"),
            "abs_mean_delta": abs(statistics.mean(d)) if d else float("nan"),
        }
        for ch, d in sorted(by_channel.items())
    }

    orig_mean = statistics.mean(orig_vals) if orig_vals else float("nan")
    ceiling_drift = abs(orig_mean - CEILING_REF)

    return {
        "n_scored_pairs": n,
        "orig_recall_at_10_mean": orig_mean,
        "perturbed_recall_at_10_mean": statistics.mean(pert_vals) if pert_vals else float("nan"),
        "mean_delta": mean_delta,
        "abs_mean_delta": abs(mean_delta),
        "delta_ci95_lo": ci_lo,
        "delta_ci95_hi": ci_hi,
        "delta_ci95_upper_abs": max(abs(ci_lo), abs(ci_hi)),
        "effective_perturbation_rate": effective,
        "ceiling_ref": CEILING_REF,
        "ceiling_drift_abs": ceiling_drift,
        "ceiling_drift_flag": ceiling_drift > CEILING_DRIFT_GATE,
        "gate": DELTA_GATE,
        "verdict": verdict,
        "verdict_reason": reason,
        "per_stratum_delta": per_stratum,
        "per_channel_delta": per_channel,
    }


def render_md(payload: dict[str, Any]) -> str:
    agg = payload["aggregate"]
    lines = [
        "# EXP-044-PROBE-001 — lab-self contamination probe (arm-naive)",
        "",
        f"- Corpus: `{payload['corpus']}` ({payload['n_corpus_rows']} rows)",
        f"- Suite (gold re-join): `{payload['suite']}`",
        f"- Scored pairs: {agg['n_scored_pairs']} "
        f"(dropped orphans: {payload['dropped_unmatched']})",
        f"- Perturbation channel: `{payload['perturbation_channel']}`",
        f"- KB: `{payload['kb']}`"
        + ("  **(DRY-RUN — stub retriever)**" if payload["dry_run"] else ""),
        "",
        "## Verdict",
        "",
        f"**{agg['verdict']}** — {agg['verdict_reason']}",
        "",
        "## Aggregate recall@10",
        "",
        "| metric | value |",
        "| --- | --- |",
        f"| orig mean | {agg['orig_recall_at_10_mean']:.4f} |",
        f"| perturbed mean | {agg['perturbed_recall_at_10_mean']:.4f} |",
        f"| mean Δ (perturbed − orig) | {agg['mean_delta']:.4f} |",
        f"| \\|Δ\\| | {agg['abs_mean_delta']:.4f} |",
        f"| Δ 95% CI | [{agg['delta_ci95_lo']:.4f}, {agg['delta_ci95_hi']:.4f}] |",
        f"| CI_upper_abs | {agg['delta_ci95_upper_abs']:.4f} |",
        f"| gate | ≤ {agg['gate']} |",
        f"| effective perturbation rate | {agg['effective_perturbation_rate']:.4f} |",
        f"| ceiling ref (F-035) | {agg['ceiling_ref']} |",
        f"| ceiling drift | {agg['ceiling_drift_abs']:.4f}"
        f" {'⚠️ DRIFT' if agg['ceiling_drift_flag'] else ''} |",
        "",
        "## Per-stratum |Δ| (secondary, not gated)",
        "",
        "| stratum | n | mean Δ | |Δ| |",
        "| --- | --- | --- | --- |",
    ]
    for s, v in agg["per_stratum_delta"].items():
        lines.append(f"| {s} | {v['n']} | {v['mean_delta']:.4f} | {v['abs_mean_delta']:.4f} |")
    lines += [
        "",
        "## Per perturbation-channel |Δ| (secondary, not gated)",
        "",
        "| channel | n | mean Δ | |Δ| |",
        "| --- | --- | --- | --- |",
    ]
    for ch, v in agg["per_channel_delta"].items():
        lines.append(f"| {ch} | {v['n']} | {v['mean_delta']:.4f} | {v['abs_mean_delta']:.4f} |")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, default=CORPUS_PATH)
    parser.add_argument("--suite", type=Path, default=SUITE_PATH)
    parser.add_argument("--kb", type=Path, default=NAIVE_KB)
    parser.add_argument("--out-json", type=Path, default=OUT_JSON)
    parser.add_argument("--out-md", type=Path, default=OUT_MD)
    parser.add_argument(
        "--perturbation",
        choices=("best", "synonym_paraphrase", "entity_rename"),
        default="best",
    )
    parser.add_argument(
        "--drop-unmatched",
        action="store_true",
        help="drop corpus rows whose query_id has no suite slug (default: fail loud)",
    )
    parser.add_argument("--limit", type=int, default=None, help="cap scored pairs (debug)")
    parser.add_argument("--n-boot", type=int, default=5000)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="stub the retriever (no embedder / GPU); validates the code path only",
    )
    args = parser.parse_args(argv)

    suite_gold = load_suite_gold(args.suite)
    n_corpus_rows = sum(
        1 for line in args.corpus.read_text(encoding="utf-8").splitlines() if line.strip()
    )
    pairs = join_corpus(
        args.corpus,
        suite_gold,
        channel=args.perturbation,
        drop_unmatched=args.drop_unmatched,
        limit=args.limit,
    )
    dropped = n_corpus_rows - len(pairs) if args.limit is None else "(limited)"

    # Choose retriever + guard the KB index (skip the guard in dry-run).
    retriever: Retriever
    if args.dry_run:

        class _StubHit:
            def __init__(self, source_url: str) -> None:
                self.source_url = source_url

        def _stub_retriever(kb_dir: Path, query_text: str, k: int) -> list[Any]:
            # Deterministic: always surface the first gold path so orig
            # scores recall=1; perturbed surfaces it only when the text is
            # unchanged, exercising the delta path. Purely a code-path stub.
            return [_StubHit(SOURCE_URL_PREFIX + "STUB/" + query_text[:24])]

        retriever = _stub_retriever
    else:
        if not (args.kb / "index").exists():
            print(f"ERROR: KB index missing at {args.kb / 'index'}", file=sys.stderr)
            return 2
        retriever = _real_retriever

    if len(pairs) < MIN_SCORED_PAIRS and not args.dry_run:
        print(
            f"ERROR: only {len(pairs)} scored pairs < floor {MIN_SCORED_PAIRS}",
            file=sys.stderr,
        )
        return 3

    # ExpRun out_dir: keep dry-run trace files out of the real analysis dir.
    exp_out_dir = Path(tempfile.mkdtemp(prefix="exp044-probe-dry-")) if args.dry_run else OUT_DIR

    scored: list[dict[str, Any]] = []
    with (
        Job("EXP-044-PROBE arm-naive contamination probe") as job,
        ExpRun(
            exp_slug="EXP-044-PROBE-001",
            out_dir=exp_out_dir,
            run_label=f"arm-naive orig/perturbed × {len(pairs)} pairs ({args.perturbation})",
            params={
                "arm": "arm-naive",
                "kb": str(args.kb),
                "n_pairs": len(pairs),
                "perturbation": args.perturbation,
                "dry_run": args.dry_run,
            },
        ) as run,
    ):
        bar = job.bar("pairs", total=len(pairs))
        for i, pair in enumerate(pairs):
            gold = pair["gold"]
            orig_hits = retriever(args.kb, pair["orig_query"], 10)
            pert_hits = retriever(args.kb, pair["perturbed_query"], 10)
            orig_rec = recall_at_10(gold, orig_hits)
            pert_rec = recall_at_10(gold, pert_hits)
            delta = pert_rec - orig_rec
            cell = {
                "task_slug": pair["query_id"],
                "seed": 0,
                "category": pair["stratum"],
                "stratum": pair["stratum"],
                "perturbation_channel": pair["perturbation_channel"],
                "perturbed_differs": pair["perturbed_differs"],
                "orig_recall": orig_rec,
                "perturbed_recall": pert_rec,
                "delta": delta,
                "verified": orig_rec == pert_rec,
                "status": "ok",
            }
            run.record_cell(cell)
            scored.append(cell)
            bar.update(i + 1, message=f"{pair['query_id'][:32]} Δ={delta:+d}")

        agg = aggregate(scored)
        payload = {
            "exp": "EXP-044-PROBE-001",
            "suite": str(args.suite),
            "corpus": str(args.corpus),
            "kb": str(args.kb),
            "n_corpus_rows": n_corpus_rows,
            "dropped_unmatched": dropped,
            "perturbation_channel": args.perturbation,
            "dry_run": args.dry_run,
            "aggregate": agg,
            "pairs": scored,
        }
        out_json = exp_out_dir / args.out_json.name if args.dry_run else args.out_json
        out_md = exp_out_dir / args.out_md.name if args.dry_run else args.out_md
        run.write_final_to(out_json, payload)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        _atomic_write_text(out_md, render_md(payload))

    print(f"wrote {out_json}")
    print(f"wrote {out_md}")
    print(
        f"\n=== EXP-044-PROBE-001 verdict: {agg['verdict']} ===\n"
        f"  |Δ|={agg['abs_mean_delta']:.4f} (gate ≤ {DELTA_GATE}) "
        f"CI_upper_abs={agg['delta_ci95_upper_abs']:.4f}\n"
        f"  orig={agg['orig_recall_at_10_mean']:.4f} "
        f"perturbed={agg['perturbed_recall_at_10_mean']:.4f}\n"
        f"  effective_perturbation_rate={agg['effective_perturbation_rate']:.4f}\n"
        f"  {agg['verdict_reason']}"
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
