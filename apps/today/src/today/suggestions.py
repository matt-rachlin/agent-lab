"""Pre-fill suggestions: git commits, MLflow runs, touched lab docs."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from today.mlflow_client import post_json

LAB_REPO = Path("/data/lab/code")
EXP_DIR = LAB_REPO / "docs" / "exp"
FIND_DIR = LAB_REPO / "docs" / "findings"
ADR_DIR = LAB_REPO / "docs" / "adr"

MLFLOW_URI = os.environ.get("MLFLOW_TRACKING_URI") or "http://localhost:5050"


@dataclass
class Suggestion:
    kind: str  # commit / mlflow / touched
    text: str
    detail: str = ""
    bullet: str = ""  # the markdown to insert


@dataclass
class SuggestionBundle:
    commits: list[Suggestion] = field(default_factory=list)
    runs: list[Suggestion] = field(default_factory=list)
    touched: list[Suggestion] = field(default_factory=list)

    @property
    def total(self) -> int:
        return len(self.commits) + len(self.runs) + len(self.touched)


# --- commits ---------------------------------------------------------


def git_commits_today(d: date | None = None) -> list[Suggestion]:
    d = d or date.today()
    since = f"{d.isoformat()} 00:00:00"
    try:
        out = subprocess.check_output(
            ["git", "log", f"--since={since}", "--pretty=%h\t%s\t%an", "--no-merges"],
            cwd=LAB_REPO,
            text=True,
            timeout=5,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError):
        return []
    out_list: list[Suggestion] = []
    for line in out.splitlines():
        parts = line.split("\t", 2)
        if len(parts) < 2:
            continue
        sha, subject = parts[0], parts[1]
        out_list.append(
            Suggestion(
                kind="commit",
                text=f"{sha}  {subject}",
                detail=parts[2] if len(parts) > 2 else "",
                bullet=f"- `{sha}` {subject}",
            )
        )
    return out_list


# --- MLflow runs -----------------------------------------------------


def mlflow_runs_today(d: date | None = None) -> list[Suggestion]:
    d = d or date.today()
    start_ms = int(datetime.combine(d, datetime.min.time()).timestamp() * 1000)
    try:
        response = post_json(
            "/api/2.0/mlflow/experiments/search",
            {"max_results": 1000},
            tracking_uri=MLFLOW_URI,
            timeout=5,
        )
        exps = response.get("experiments", []) or []
    except Exception:
        return []
    out: list[Suggestion] = []
    exp_by_id = {e["experiment_id"]: e for e in exps}
    # Search runs across all experiments started today
    try:
        response = post_json(
            "/api/2.0/mlflow/runs/search",
            {
                "experiment_ids": [e["experiment_id"] for e in exps],
                "filter": f"attribute.start_time >= {start_ms}",
                "max_results": 200,
                "order_by": ["attribute.start_time DESC"],
            },
            tracking_uri=MLFLOW_URI,
            timeout=10,
        )
        runs = response.get("runs", []) or []
    except Exception:
        return []
    for run in runs:
        info = run.get("info") or {}
        eid = info.get("experiment_id", "")
        e = exp_by_id.get(eid, {})
        slug = ""
        for t in e.get("tags") or []:
            if t.get("key") == "lab.slug":
                slug = t.get("value", "")
                break
        ename = slug or e.get("name") or eid
        run_id = (info.get("run_id") or "")[:10]
        status = info.get("status", "?")
        # Pick a primary metric (score) if present
        metrics = {m["key"]: m["value"] for m in (run.get("data") or {}).get("metrics", []) or []}
        score = metrics.get("score")
        suffix = f" score={score:.3f}" if score is not None else ""
        text = f"{ename}  {run_id}  {status}{suffix}"
        bullet = f"- MLflow `{ename}` run `{run_id}` — {status}{suffix}"
        out.append(Suggestion(kind="mlflow", text=text, bullet=bullet))
    return out


# --- touched lab docs ------------------------------------------------


def touched_lab_docs(d: date | None = None) -> list[Suggestion]:
    d = d or date.today()
    start = datetime.combine(d, datetime.min.time()).timestamp()
    end = start + 86400
    out: list[Suggestion] = []
    for label, dpath in (("exp", EXP_DIR), ("finding", FIND_DIR), ("adr", ADR_DIR)):
        if not dpath.exists():
            continue
        for p in dpath.glob("*.md"):
            try:
                m = p.stat().st_mtime
            except OSError:
                continue
            if start <= m < end:
                slug = _slug_of(p, label)
                out.append(
                    Suggestion(
                        kind="touched",
                        text=f"{label}  {slug}  ({p.name})",
                        detail=str(p),
                        bullet=f"- {label} **{slug}** touched",
                    )
                )
    return out


def _slug_of(p: Path, label: str) -> str:
    import re

    pat = {
        "exp": re.compile(r"^(EXP-\d+[a-z]?(?:-r\d+)?)", re.IGNORECASE),
        "finding": re.compile(r"^(F-\d+[a-z]?)", re.IGNORECASE),
        "adr": re.compile(r"^(ADR-\d+[a-z]?)", re.IGNORECASE),
    }[label]
    m = pat.match(p.stem)
    return m.group(1) if m else p.stem


def collect(d: date | None = None) -> SuggestionBundle:
    return SuggestionBundle(
        commits=git_commits_today(d),
        runs=mlflow_runs_today(d),
        touched=touched_lab_docs(d),
    )
