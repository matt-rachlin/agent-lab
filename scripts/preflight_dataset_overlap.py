#!/usr/bin/env python3
"""Preflight dataset-overlap gate (audit P4.3, fix A4 §2.2).

Detects three kinds of overlap between an eval suite and an FT training
mix:

1. **Slug overlap** — eval suite task slugs ∩ train trajectory `per_task`
   keys (from ``lab_trajectories.stats.json``) and ∩ ``task_id`` fields in
   ``train_mix.jsonl``.
2. **Prompt-hash exact overlap** — SHA-256 of normalized prompts on both
   sides; report intersection.
3. **13-gram content Jaccard** — for each eval task ground-truth + each
   train_mix.jsonl assistant message; report top-K most-overlapping eval
   tasks.

Exit code 0 if ALL of: slug overlap == 0, prompt-hash overlap == 0,
every 13-gram Jaccard ≤ 0.20. Otherwise exit code 1.

Importable surface (used by sweep preflight, see
``packages/lab-sweep/src/lab/sweep/preflight.py``):

- :func:`compute_overlap_report` — main entry point, returns a dict.
- :func:`collect_suite_slugs` / :func:`collect_suite_prompts`
- :func:`collect_train_slugs` / :func:`collect_train_prompts` /
  :func:`collect_train_thirteen_grams`

Authored 2026-06-15 audit P4.3.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

NORM_WS = re.compile(r"\s+")
WORD = re.compile(r"\w+", re.UNICODE)
N_GRAM = 13
JACCARD_THRESHOLD = 0.20
TOP_K = 20


# --------------------------------------------------------------------------
# Normalization + hashing helpers
# --------------------------------------------------------------------------


def normalize_text(text: str) -> str:
    """Lowercase + whitespace-collapse for stable hashing."""
    return NORM_WS.sub(" ", text.strip().lower())


def sha256_normalized(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def thirteen_grams(text: str) -> set[str]:
    tokens = WORD.findall(normalize_text(text))
    if len(tokens) < N_GRAM:
        return set()
    return {" ".join(tokens[i : i + N_GRAM]) for i in range(len(tokens) - N_GRAM + 1)}


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


# --------------------------------------------------------------------------
# Suite (eval) collection
# --------------------------------------------------------------------------


@dataclass
class SuiteTask:
    slug: str
    prompt: str = ""
    ground_truth: str = ""
    source_file: str = ""


def _walk_suite_yamls(suite_path: Path) -> Iterable[Path]:
    """Yield all *.yaml under suite_path (single file or directory)."""
    if suite_path.is_file():
        yield suite_path
        return
    for p in sorted(suite_path.rglob("*.yaml")):
        # honor .gitignore-style skips (only the basic obvious ones)
        if any(part.startswith(".") for part in p.relative_to(suite_path).parts):
            continue
        yield p


def collect_suite_tasks(suite_path: Path) -> list[SuiteTask]:
    """Parse suite YAML files into a flat list of SuiteTask."""
    tasks: list[SuiteTask] = []
    for yp in _walk_suite_yamls(suite_path):
        try:
            raw = yaml.safe_load(yp.read_text(encoding="utf-8"))
        except yaml.YAMLError:
            continue
        if not isinstance(raw, dict):
            continue
        for entry in raw.get("tasks") or []:
            if not isinstance(entry, dict):
                continue
            slug = entry.get("slug") or entry.get("id") or entry.get("task_id")
            if not slug:
                continue
            prompt_parts: list[str] = []
            for k in ("input", "prompt", "description", "user_prompt"):
                v = entry.get(k)
                if isinstance(v, str):
                    prompt_parts.append(v)
            gt_parts: list[str] = []
            for k in ("ground_truth", "expected", "answer", "reference"):
                v = entry.get(k)
                if isinstance(v, str):
                    gt_parts.append(v)
                elif isinstance(v, (list, dict)):
                    gt_parts.append(json.dumps(v, sort_keys=True))
            pred = entry.get("success_predicate")
            if isinstance(pred, dict):
                gt_parts.append(json.dumps(pred, sort_keys=True))
            tasks.append(
                SuiteTask(
                    slug=str(slug),
                    prompt="\n".join(prompt_parts),
                    ground_truth="\n".join(gt_parts),
                    source_file=str(yp),
                )
            )
    return tasks


def collect_suite_slugs(suite_path: Path) -> set[str]:
    return {t.slug for t in collect_suite_tasks(suite_path)}


def collect_suite_prompts(suite_path: Path) -> dict[str, str]:
    return {
        t.slug: sha256_normalized(t.prompt) for t in collect_suite_tasks(suite_path) if t.prompt
    }


# --------------------------------------------------------------------------
# Train-mix collection
# --------------------------------------------------------------------------


@dataclass
class TrainCorpus:
    slugs: set[str] = field(default_factory=set)
    prompt_hashes: set[str] = field(default_factory=set)
    assistant_thirteen_grams: set[str] = field(default_factory=set)


def _iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def _messages_of(record: dict[str, Any]) -> list[dict[str, Any]]:
    msgs = record.get("messages")
    if isinstance(msgs, list):
        return [m for m in msgs if isinstance(m, dict)]
    raw = record.get("messages_json")
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [m for m in parsed if isinstance(m, dict)]
        except json.JSONDecodeError:
            return []
    return []


def collect_train_corpus(train_mix: Path, trajectories_stats: Path | None = None) -> TrainCorpus:
    """Read a train_mix JSONL + optional stats JSON into a TrainCorpus."""
    corpus = TrainCorpus()
    if trajectories_stats and trajectories_stats.exists():
        try:
            stats = json.loads(trajectories_stats.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            stats = {}
        per_task = stats.get("per_task") or {}
        if isinstance(per_task, dict):
            corpus.slugs.update(str(k) for k in per_task)

    for rec in _iter_jsonl(train_mix):
        task_id = rec.get("task_id")
        if isinstance(task_id, str):
            corpus.slugs.add(task_id)
        for m in _messages_of(rec):
            role = m.get("role")
            content = m.get("content")
            if not isinstance(content, str):
                continue
            if role == "user":
                corpus.prompt_hashes.add(sha256_normalized(content))
            elif role == "assistant":
                corpus.assistant_thirteen_grams.update(thirteen_grams(content))
    return corpus


def collect_train_slugs(train_mix: Path, trajectories_stats: Path | None = None) -> set[str]:
    return collect_train_corpus(train_mix, trajectories_stats).slugs


def collect_train_prompts(train_mix: Path) -> set[str]:
    return collect_train_corpus(train_mix).prompt_hashes


def collect_train_thirteen_grams(train_mix: Path) -> set[str]:
    return collect_train_corpus(train_mix).assistant_thirteen_grams


# --------------------------------------------------------------------------
# Report
# --------------------------------------------------------------------------


def _default_stats_path(train_mix: Path) -> Path | None:
    """Sibling lab_trajectories.stats.json discovery."""
    candidate = train_mix.parent / "lab_trajectories.stats.json"
    return candidate if candidate.exists() else None


def compute_overlap_report(
    suite_path: Path,
    train_mix: Path,
    trajectories_stats: Path | None = None,
) -> dict[str, Any]:
    """Build the full overlap report.

    Returned dict shape (stable, machine-readable):

    .. code-block:: python

        {
          "suite": "<path>",
          "train_mix": "<path>",
          "slug_overlap": {"count": int, "ratio": "32/32", "slugs": [...]},
          "prompt_hash_overlap": {"count": int, "slugs": [...]},
          "thirteen_gram_jaccard": {
            "max": float,
            "over_threshold_count": int,
            "top_k": [{"slug": str, "jaccard": float}, ...],
          },
          "exit_code": 0|1,
          "violations": [...],
        }
    """
    if trajectories_stats is None:
        trajectories_stats = _default_stats_path(train_mix)

    suite_tasks = collect_suite_tasks(suite_path)
    corpus = collect_train_corpus(train_mix, trajectories_stats)

    # Slug overlap
    suite_slugs = {t.slug for t in suite_tasks}
    slug_intersect = sorted(suite_slugs & corpus.slugs)

    # Prompt-hash overlap
    suite_prompts = {t.slug: sha256_normalized(t.prompt) for t in suite_tasks if t.prompt}
    prompt_intersect = sorted(
        slug for slug, h in suite_prompts.items() if h in corpus.prompt_hashes
    )

    # 13-gram Jaccard per eval task
    jaccards: list[tuple[str, float]] = []
    for st in suite_tasks:
        eval_blob = "\n".join(p for p in (st.prompt, st.ground_truth) if p)
        eval_ngrams = thirteen_grams(eval_blob)
        j = jaccard(eval_ngrams, corpus.assistant_thirteen_grams)
        jaccards.append((st.slug, j))
    jaccards.sort(key=lambda kv: kv[1], reverse=True)

    over_threshold = [s for s, j in jaccards if j > JACCARD_THRESHOLD]
    top_k = [{"slug": s, "jaccard": round(j, 4)} for s, j in jaccards[:TOP_K]]
    max_j = jaccards[0][1] if jaccards else 0.0

    violations: list[str] = []
    if slug_intersect:
        violations.append(f"slug_overlap={len(slug_intersect)}")
    if prompt_intersect:
        violations.append(f"prompt_hash_overlap={len(prompt_intersect)}")
    if over_threshold:
        violations.append(
            f"thirteen_gram_jaccard>{JACCARD_THRESHOLD} for {len(over_threshold)} tasks"
        )

    exit_code = 1 if violations else 0

    return {
        "suite": str(suite_path),
        "train_mix": str(train_mix),
        "trajectories_stats": str(trajectories_stats) if trajectories_stats else None,
        "n_suite_tasks": len(suite_tasks),
        "n_train_slugs": len(corpus.slugs),
        "slug_overlap": {
            "count": len(slug_intersect),
            "ratio": f"{len(slug_intersect)}/{len(suite_tasks)}",
            "slugs": slug_intersect,
        },
        "prompt_hash_overlap": {
            "count": len(prompt_intersect),
            "slugs": prompt_intersect,
        },
        "thirteen_gram_jaccard": {
            "max": round(max_j, 4),
            "threshold": JACCARD_THRESHOLD,
            "over_threshold_count": len(over_threshold),
            "top_k": top_k,
        },
        "exit_code": exit_code,
        "violations": violations,
    }


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def _format_summary(report: dict[str, Any]) -> str:
    lines = [
        "=" * 72,
        f"Eval suite : {report['suite']}",
        f"Train mix  : {report['train_mix']}",
        f"Stats sib  : {report.get('trajectories_stats')}",
        f"Suite tasks: {report['n_suite_tasks']}   Train slugs: {report['n_train_slugs']}",
        "-" * 72,
        f"Slug overlap         : {report['slug_overlap']['ratio']}"
        f"  ({report['slug_overlap']['count']} matches)",
        f"Prompt-hash overlap  : {report['prompt_hash_overlap']['count']} matches",
        f"13-gram Jaccard      : max={report['thirteen_gram_jaccard']['max']}"
        f"  threshold={report['thirteen_gram_jaccard']['threshold']}"
        f"  over={report['thirteen_gram_jaccard']['over_threshold_count']}",
    ]
    if report["thirteen_gram_jaccard"]["top_k"]:
        lines.append("-" * 72)
        lines.append("Top-K most-overlapping eval tasks (13-gram Jaccard):")
        for row in report["thirteen_gram_jaccard"]["top_k"]:
            marker = "*" if row["jaccard"] > JACCARD_THRESHOLD else " "
            lines.append(f"  {marker} {row['slug']:<55} jaccard={row['jaccard']}")
    lines.append("-" * 72)
    if report["violations"]:
        lines.append("VIOLATIONS:")
        for v in report["violations"]:
            lines.append(f"  - {v}")
    else:
        lines.append("OK: no overlap detected.")
    lines.append("=" * 72)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--eval-suite",
        required=True,
        type=Path,
        help="Path to eval-suite YAML or directory of YAMLs.",
    )
    parser.add_argument(
        "--train-mix",
        required=True,
        type=Path,
        help="Path to train_mix.jsonl.",
    )
    parser.add_argument(
        "--trajectories-stats",
        type=Path,
        default=None,
        help="Optional path to lab_trajectories.stats.json (defaults to sibling of --train-mix).",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=None,
        help="Write the JSON report to this path. If omitted, the report is printed to stdout.",
    )
    args = parser.parse_args(argv)

    if not args.eval_suite.exists():
        print(f"error: eval-suite path does not exist: {args.eval_suite}", file=sys.stderr)
        return 2
    if not args.train_mix.exists():
        print(f"error: train-mix path does not exist: {args.train_mix}", file=sys.stderr)
        return 2

    report = compute_overlap_report(args.eval_suite, args.train_mix, args.trajectories_stats)
    print(_format_summary(report), file=sys.stderr)

    payload = json.dumps(report, indent=2)
    if args.report:
        args.report.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)

    return int(report["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
