"""MLflow REST API client (just what we need for the TUI)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import UTC, datetime

from lab_runs.mlflow_client import get_json, post_json

MLFLOW_URI = os.environ.get("MLFLOW_TRACKING_URI") or "http://localhost:5050"
HTTP_TIMEOUT = 5.0


@dataclass
class Experiment:
    experiment_id: str
    name: str
    last_update_time: int = 0  # ms since epoch
    tags: dict[str, str] = field(default_factory=dict)

    @property
    def slug(self) -> str:
        return self.tags.get("lab.slug", "")

    @property
    def title(self) -> str:
        return self.tags.get("lab.title", "")

    @property
    def last_update_iso(self) -> str:
        if not self.last_update_time:
            return ""
        return _ms_to_iso(self.last_update_time)


@dataclass
class Run:
    run_id: str
    run_name: str
    experiment_id: str
    status: str = ""
    start_time: int = 0  # ms
    end_time: int = 0  # ms
    metrics: dict[str, float] = field(default_factory=dict)
    params: dict[str, str] = field(default_factory=dict)
    tags: dict[str, str] = field(default_factory=dict)

    @property
    def duration_s(self) -> float:
        if self.end_time and self.start_time:
            return (self.end_time - self.start_time) / 1000.0
        return 0.0

    @property
    def start_iso(self) -> str:
        return _ms_to_iso(self.start_time) if self.start_time else ""

    @property
    def model(self) -> str:
        return self.tags.get("lab.model") or self.tags.get("model") or ""


def _ms_to_iso(ms: int) -> str:
    try:
        return (
            datetime.fromtimestamp(ms / 1000.0, tz=UTC)
            .astimezone()
            .isoformat(timespec="seconds")[:19]
        )
    except (OSError, ValueError, OverflowError):
        return ""


# --- HTTP helpers ----------------------------------------------------


def _post(path: str, body: dict) -> dict:
    return post_json(path, body, tracking_uri=MLFLOW_URI, timeout=HTTP_TIMEOUT)


def list_experiments(max_results: int = 1000) -> list[Experiment]:
    try:
        d = _post("/api/2.0/mlflow/experiments/search", {"max_results": max_results})
    except Exception:
        return []
    out: list[Experiment] = []
    for e in d.get("experiments", []) or []:
        tags = {t["key"]: t.get("value", "") for t in e.get("tags") or []}
        out.append(
            Experiment(
                experiment_id=str(e["experiment_id"]),
                name=str(e.get("name", "")),
                last_update_time=int(e.get("last_update_time", 0) or 0),
                tags=tags,
            )
        )
    out.sort(key=lambda x: x.last_update_time, reverse=True)
    return out


def list_runs(experiment_id: str, max_results: int = 200) -> list[Run]:
    try:
        d = _post(
            "/api/2.0/mlflow/runs/search",
            {
                "experiment_ids": [experiment_id],
                "max_results": max_results,
                "order_by": ["attribute.start_time DESC"],
            },
        )
    except Exception:
        return []
    out: list[Run] = []
    for r in d.get("runs", []) or []:
        info = r.get("info") or {}
        data = r.get("data") or {}
        metrics = {m["key"]: float(m["value"]) for m in (data.get("metrics") or [])}
        params = {p["key"]: str(p.get("value", "")) for p in (data.get("params") or [])}
        tags = {t["key"]: str(t.get("value", "")) for t in (data.get("tags") or [])}
        out.append(
            Run(
                run_id=str(info.get("run_id", "")),
                run_name=str(info.get("run_name", "")),
                experiment_id=str(info.get("experiment_id", "")),
                status=str(info.get("status", "")),
                start_time=int(info.get("start_time", 0) or 0),
                end_time=int(info.get("end_time", 0) or 0),
                metrics=metrics,
                params=params,
                tags=tags,
            )
        )
    return out


def get_run(run_id: str) -> Run | None:
    try:
        d = get_json(
            "/api/2.0/mlflow/runs/get",
            {"run_id": run_id},
            tracking_uri=MLFLOW_URI,
            timeout=HTTP_TIMEOUT,
        )
    except Exception:
        return None
    full = d.get("run") or {}
    info = full.get("info") or {}
    data = full.get("data") or {}
    metrics = {m["key"]: float(m["value"]) for m in (data.get("metrics") or [])}
    params = {p["key"]: str(p.get("value", "")) for p in (data.get("params") or [])}
    tags = {t["key"]: str(t.get("value", "")) for t in (data.get("tags") or [])}
    return Run(
        run_id=str(info.get("run_id", "")),
        run_name=str(info.get("run_name", "")),
        experiment_id=str(info.get("experiment_id", "")),
        status=str(info.get("status", "")),
        start_time=int(info.get("start_time", 0) or 0),
        end_time=int(info.get("end_time", 0) or 0),
        metrics=metrics,
        params=params,
        tags=tags,
    )


def status_color(status: str) -> str:
    return {
        "FINISHED": "green",
        "RUNNING": "yellow",
        "FAILED": "red",
        "KILLED": "red",
        "SCHEDULED": "cyan",
    }.get(status.upper(), "white")


def diff_runs(a: Run, b: Run) -> list[tuple[str, str, str, str]]:
    """Returns rows of (kind, key, a_val, b_val) for metric/param differences."""
    rows: list[tuple[str, str, str, str]] = []
    keys = sorted(set(a.metrics) | set(b.metrics))
    for k in keys:
        av = a.metrics.get(k)
        bv = b.metrics.get(k)
        if av is None and bv is None:
            continue
        if av != bv:
            rows.append(("metric", k, _fmt(av), _fmt(bv)))
    keys = sorted(set(a.params) | set(b.params))
    for k in keys:
        av = a.params.get(k)
        bv = b.params.get(k)
        if av != bv:
            rows.append(("param", k, av or "—", bv or "—"))
    return rows


def _fmt(v) -> str:
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.4f}" if abs(v) < 1000 else f"{v:.0f}"
    return str(v)
