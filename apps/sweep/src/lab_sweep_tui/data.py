"""Walk conf/sweep/ + read `lab sweep status` + dispatch sweeps."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import yaml

CONF_SWEEP = Path("/data/lab/code/conf/sweep")
LAB_BIN = Path("/data/lab/code/.venv/bin/lab")


@dataclass
class SweepConfig:
    path: Path
    slug: str = ""
    title: str = ""
    hypothesis: str = ""
    suite: str = ""
    models: list[str] = field(default_factory=list)
    seeds: list[int] = field(default_factory=list)
    max_concurrency: int = 1

    @property
    def n_runs(self) -> int:
        # Best-effort: models × seeds × configs
        return max(1, len(self.models)) * max(1, len(self.seeds))


@dataclass
class RunningSweep:
    slug: str
    pid: int


@dataclass
class SweepStatus:
    running: list[RunningSweep] = field(default_factory=list)
    gpu_lease: str = ""
    raw: str = ""


def list_configs() -> list[SweepConfig]:
    if not CONF_SWEEP.exists():
        return []
    out: list[SweepConfig] = []
    for p in sorted(CONF_SWEEP.glob("*.yaml")):
        if p.name.startswith("_"):
            continue
        try:
            data = yaml.safe_load(p.read_text()) or {}
        except yaml.YAMLError:
            data = {}
        exp = data.get("experiment") or {}
        cfg = SweepConfig(
            path=p,
            slug=str(exp.get("slug", p.stem)),
            title=str(exp.get("title", "")),
            hypothesis=str(exp.get("hypothesis", "")),
            suite=str((data.get("tasks") or {}).get("suite", "")),
        )
        for m in data.get("models", []) or []:
            if isinstance(m, dict):
                cfg.models.append(str(m.get("name") or m.get("id") or "?"))
            else:
                cfg.models.append(str(m))
        seeds = data.get("seeds") or []
        try:
            cfg.seeds = [int(s) for s in seeds]
        except (TypeError, ValueError):
            cfg.seeds = []
        cfg.max_concurrency = int(data.get("max_concurrency") or 1)
        out.append(cfg)
    return out


def get_status() -> SweepStatus:
    if not LAB_BIN.exists():
        return SweepStatus()
    try:
        out = subprocess.check_output(
            [str(LAB_BIN), "sweep", "status"],
            text=True,
            timeout=10,
            stderr=subprocess.STDOUT,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return SweepStatus()
    running: list[RunningSweep] = []
    # The status output is a Rich table — parse box rows.
    for line in out.splitlines():
        m = re.search(r"│\s*([A-Z][A-Z0-9_\-]+)\s*│\s*(\d+)\s*│", line)
        if m:
            running.append(RunningSweep(slug=m.group(1), pid=int(m.group(2))))
    lease = ""
    for line in out.splitlines():
        if line.startswith("gpu lease:"):
            lease = line[len("gpu lease:") :].strip()
            break
    return SweepStatus(running=running, gpu_lease=lease, raw=out)


def dispatch(
    config: SweepConfig,
    dry_run: bool = False,
    enforce_pre_reg: bool = False,
) -> tuple[bool, str]:
    if not LAB_BIN.exists():
        return False, "lab CLI not installed (/data/lab/code/.venv/bin/lab missing)"
    cmd = [str(LAB_BIN), "sweep", "run", str(config.path)]
    if dry_run:
        cmd.append("--dry-run")
    if enforce_pre_reg:
        cmd.append("--enforce-pre-registration")
    # Detach: start sweep in the background; user can monitor via jobs-status / `sweep status`.
    log_dir = Path("/data/lab/runs/logs")
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"sweep-{config.slug}.log"
    try:
        with open(log_path, "ab") as logf:
            p = subprocess.Popen(
                cmd,
                stdout=logf,
                stderr=subprocess.STDOUT,
                cwd="/data/lab/code",
                start_new_session=True,
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
            )
        return True, f"dispatched pid={p.pid}  log={log_path}"
    except OSError as e:
        return False, f"dispatch failed: {e}"


def cancel_running() -> tuple[bool, str]:
    if not LAB_BIN.exists():
        return False, "lab CLI not installed"
    try:
        r = subprocess.run(
            [str(LAB_BIN), "sweep", "cancel"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        out = (r.stdout + r.stderr).strip()[:200]
        return r.returncode == 0, out or ("cancelled" if r.returncode == 0 else "failed")
    except subprocess.TimeoutExpired:
        return False, "cancel timeout"
