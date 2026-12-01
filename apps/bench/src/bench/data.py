"""Aggregate runs across experiments → model × experiment matrix + scoreboard tier tags."""

from __future__ import annotations

import json
import os
import statistics
from dataclasses import dataclass, field

import httpx

MLFLOW_URI = os.environ.get("MLFLOW_TRACKING_URI") or "http://localhost:5050"
HTTP_TIMEOUT = 8.0


@dataclass
class ExperimentSummary:
    experiment_id: str
    name: str
    slug: str
    title: str
    # scoreboard.tier-N-LABEL.status / .detail tags
    tier_status: dict[str, str] = field(default_factory=dict)
    tier_detail: dict[str, str] = field(default_factory=dict)


@dataclass
class Cell:
    n_runs: int = 0
    mean_score: float | None = None
    pass_rate: float | None = None
    latency_ms: float | None = None


@dataclass
class Matrix:
    experiments: list[ExperimentSummary] = field(default_factory=list)
    models: list[str] = field(default_factory=list)
    cells: dict[tuple[str, str], Cell] = field(default_factory=dict)  # (exp_slug, model) -> Cell

    def cell(self, slug: str, model: str) -> Cell:
        return self.cells.get((slug, model), Cell())


def _post(path: str, body: dict):
    r = httpx.post(f"{MLFLOW_URI}{path}", json=body, timeout=HTTP_TIMEOUT)
    r.raise_for_status()
    return r.json()


def list_experiments() -> list[ExperimentSummary]:
    try:
        d = _post("/api/2.0/mlflow/experiments/search", {"max_results": 1000})
    except Exception:
        return []
    out: list[ExperimentSummary] = []
    for e in d.get("experiments", []) or []:
        tags = {t["key"]: t.get("value", "") for t in e.get("tags") or []}
        tier_status = {
            k: v for k, v in tags.items() if k.startswith("scoreboard.") and k.endswith(".status")
        }
        tier_detail = {
            k: v for k, v in tags.items() if k.startswith("scoreboard.") and k.endswith(".detail")
        }
        out.append(
            ExperimentSummary(
                experiment_id=str(e["experiment_id"]),
                name=str(e.get("name", "")),
                slug=tags.get("lab.slug", e.get("name", "")),
                title=tags.get("lab.title", ""),
                tier_status=tier_status,
                tier_detail=tier_detail,
            )
        )
    return out


def fetch_matrix(top_n_experiments: int = 12, runs_per_exp: int = 200) -> Matrix:
    """Return a model × experiment matrix of aggregated scores."""
    exps = list_experiments()[:top_n_experiments]
    matrix = Matrix(experiments=exps)
    models_seen: set[str] = set()
    by_pair: dict[tuple[str, str], list[float]] = {}
    by_pair_latency: dict[tuple[str, str], list[float]] = {}

    for e in exps:
        try:
            d = _post(
                "/api/2.0/mlflow/runs/search",
                {
                    "experiment_ids": [e.experiment_id],
                    "max_results": runs_per_exp,
                    "order_by": ["attribute.start_time DESC"],
                },
            )
        except Exception:
            continue
        for r in d.get("runs", []) or []:
            tags = {
                t["key"]: t.get("value", "") for t in (r.get("data") or {}).get("tags", []) or []
            }
            metrics = {
                m["key"]: float(m["value"]) for m in (r.get("data") or {}).get("metrics", []) or []
            }
            model = tags.get("lab.model") or tags.get("model") or "—"
            models_seen.add(model)
            key = (e.slug, model)
            if "score" in metrics:
                by_pair.setdefault(key, []).append(metrics["score"])
            if "latency_ms" in metrics:
                by_pair_latency.setdefault(key, []).append(metrics["latency_ms"])

    matrix.models = sorted(models_seen)
    for (slug, model), scores in by_pair.items():
        cell = Cell(n_runs=len(scores))
        cell.mean_score = statistics.fmean(scores)
        cell.pass_rate = sum(1 for s in scores if s >= 1.0) / len(scores)
        lats = by_pair_latency.get((slug, model), [])
        if lats:
            cell.latency_ms = statistics.fmean(lats)
        matrix.cells[(slug, model)] = cell
    return matrix


def scoreboard_rows(exps: list[ExperimentSummary]) -> list[tuple[str, str, str, str]]:
    """Returns (slug, tier_key, status, detail_summary) rows."""
    rows: list[tuple[str, str, str, str]] = []
    for e in exps:
        for tier_key, status in e.tier_status.items():
            base = tier_key.removesuffix(".status")
            detail_raw = e.tier_detail.get(base + ".detail", "")
            try:
                parts = json.loads(detail_raw) if detail_raw else []
                summary = "; ".join(
                    f"{p.get('axis', '?')}={p.get('status', '?')}" for p in parts[:4]
                )
            except json.JSONDecodeError:
                summary = detail_raw[:80]
            short = base.removeprefix("scoreboard.")
            rows.append((e.slug, short, status, summary))
    return rows


def score_color(v: float | None) -> str:
    if v is None:
        return "dim"
    if v >= 0.8:
        return "bold green"
    if v >= 0.5:
        return "yellow"
    return "red"


def tier_color(status: str) -> str:
    return {
        "pass": "green",
        "fail": "red",
        "incomplete": "yellow",
        "unknown": "dim",
    }.get(status.lower(), "white")
