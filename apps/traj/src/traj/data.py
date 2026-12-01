"""Walk /data/lab/runs/harbor-jobs/* and parse ATIF trajectories."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

HARBOR_JOBS = Path("/data/lab/runs/harbor-jobs")


@dataclass
class Job:
    name: str
    path: Path
    n_trials: int = 0
    n_completed: int = 0
    n_errored: int = 0
    n_passed: int = 0
    pass_rate: float = 0.0
    started: str = ""
    finished: str = ""
    model: str = ""
    exception_stats: dict[str, int] = field(default_factory=dict)


@dataclass
class Trial:
    name: str
    task_name: str
    path: Path
    reward: float | None = None
    exception: str = ""
    started: str = ""
    finished: str = ""
    duration_s: float = 0.0
    n_steps: int = 0
    has_trajectory: bool = False

    @property
    def status(self) -> str:
        if self.exception:
            return self.exception
        if self.reward is None:
            return "running"
        if self.reward >= 1.0:
            return "pass"
        if self.reward > 0:
            return "partial"
        return "fail"


@dataclass
class Step:
    step_id: int
    timestamp: str
    source: str  # user / assistant / tool / system / etc.
    message: str
    extra: dict = field(default_factory=dict)

    def headline(self, width: int = 100) -> str:
        msg = self.message.replace("\n", " ⏎ ").strip()
        if len(msg) > width:
            msg = msg[: width - 1] + "…"
        return msg


@dataclass
class Trajectory:
    session_id: str = ""
    schema_version: str = ""
    agent_name: str = ""
    model_name: str = ""
    steps: list[Step] = field(default_factory=list)
    err: str = ""


# --- loaders ----------------------------------------------------------


def _read_json(p: Path):
    try:
        return json.loads(p.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def list_jobs() -> list[Job]:
    if not HARBOR_JOBS.exists():
        return []
    jobs: list[Job] = []
    for child in sorted(HARBOR_JOBS.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not child.is_dir():
            continue
        jobs.append(_load_job(child))
    return jobs


def _load_job(path: Path) -> Job:
    j = Job(name=path.name, path=path)
    result = _read_json(path / "result.json") or {}
    j.started = (result.get("started_at") or "")[:19]
    j.finished = (result.get("finished_at") or "")[:19]
    j.n_trials = int(result.get("n_total_trials") or 0)
    stats = result.get("stats") or {}
    j.n_completed = int(stats.get("n_completed_trials") or 0)
    j.n_errored = int(stats.get("n_errored_trials") or 0)
    # Pass count from per-eval reward_stats.
    passes = 0
    for ev in (stats.get("evals") or {}).values():
        for k, lst in (ev.get("reward_stats") or {}).get("reward", {}).items():
            try:
                if float(k) >= 1.0:
                    passes += len(lst or [])
            except ValueError:
                continue
    j.n_passed = passes
    if j.n_trials:
        j.pass_rate = passes / j.n_trials
    # Aggregate exception counts. exception_stats values may be ints or lists of trial names.
    ex: dict[str, int] = {}
    for ev in (stats.get("evals") or {}).values():
        for kind, n in (ev.get("exception_stats") or {}).items():
            try:
                count = len(n) if isinstance(n, list) else int(n)
            except (TypeError, ValueError):
                count = 0
            ex[kind] = ex.get(kind, 0) + count
    j.exception_stats = ex
    # Pull model from lock.json invocation if possible.
    lock = _read_json(path / "lock.json") or {}
    inv = lock.get("invocation") or []
    if "--model" in inv:
        import contextlib

        with contextlib.suppress(ValueError, IndexError):
            j.model = inv[inv.index("--model") + 1]
    # If no model in lock, infer from one of the trial subdirs.
    if not j.model:
        for sub in path.iterdir():
            if sub.is_dir():
                tcfg = _read_json(sub / "config.json") or {}
                m = (tcfg.get("agent") or {}).get("model_name")
                if m:
                    j.model = m
                    break
    return j


def list_trials(job: Job) -> list[Trial]:
    if not job.path.exists():
        return []
    trials: list[Trial] = []
    for child in sorted(job.path.iterdir()):
        if not child.is_dir() or "__" not in child.name:
            continue
        trials.append(_load_trial(child))
    trials.sort(key=lambda t: (t.status not in ("pass", "partial"), t.task_name))
    return trials


def _load_trial(path: Path) -> Trial:
    name = path.name
    task_name = name.split("__")[0]
    t = Trial(name=name, task_name=task_name, path=path)
    result = _read_json(path / "result.json") or {}
    t.started = (result.get("started_at") or "")[:19]
    t.finished = (result.get("finished_at") or "")[:19]
    if t.started and t.finished:
        try:
            d = datetime.fromisoformat(t.finished) - datetime.fromisoformat(t.started)
            t.duration_s = d.total_seconds()
        except ValueError:
            pass
    # reward.txt is the canonical reward
    reward_p = path / "verifier" / "reward.txt"
    if reward_p.exists():
        try:
            t.reward = float(reward_p.read_text().strip() or "nan")
        except ValueError:
            t.reward = None
    # exception.txt — first line is usually "Traceback (most recent call last):".
    # Pull the last non-empty line, which holds the exception class + message.
    exc_p = path / "exception.txt"
    if exc_p.exists():
        try:
            lines = [ln.strip() for ln in exc_p.read_text().splitlines() if ln.strip()]
            t.exception = (lines[-1] if lines else "ERROR")[:80]
        except OSError:
            t.exception = "ERROR"
    traj_p = path / "agent" / "trajectory.json"
    t.has_trajectory = traj_p.exists()
    if t.has_trajectory:
        # Cheap step count — parse minimally.
        try:
            data = json.loads(traj_p.read_text())
            t.n_steps = len(data.get("steps") or [])
        except (OSError, json.JSONDecodeError):
            t.n_steps = 0
    return t


def load_trajectory(trial: Trial) -> Trajectory:
    p = trial.path / "agent" / "trajectory.json"
    if not p.exists():
        return Trajectory(err="no trajectory.json")
    try:
        data = json.loads(p.read_text())
    except (OSError, json.JSONDecodeError) as e:
        return Trajectory(err=f"parse: {e}")
    tr = Trajectory(
        session_id=str(data.get("session_id", "")),
        schema_version=str(data.get("schema_version", "")),
        agent_name=((data.get("agent") or {}).get("name") or ""),
        model_name=((data.get("agent") or {}).get("model_name") or ""),
    )
    for s in data.get("steps") or []:
        msg = s.get("message")
        if not isinstance(msg, str):
            msg = json.dumps(msg, indent=2)
        tr.steps.append(
            Step(
                step_id=int(s.get("step_id", 0)),
                timestamp=str(s.get("timestamp", "")),
                source=str(s.get("source", "")),
                message=msg,
                extra={
                    k: v
                    for k, v in s.items()
                    if k not in ("step_id", "timestamp", "source", "message")
                },
            )
        )
    return tr


# --- formatting helpers ----------------------------------------------


def status_color(t: Trial) -> str:
    if t.exception:
        return "red"
    if t.reward is None:
        return "yellow"
    if t.reward >= 1.0:
        return "green"
    if t.reward > 0:
        return "cyan"
    return "red"


def source_color(s: str) -> str:
    return {
        "user": "cyan",
        "assistant": "green",
        "tool": "magenta",
        "system": "yellow",
        "agent": "green",
        "environment": "magenta",
    }.get(s.lower(), "white")
