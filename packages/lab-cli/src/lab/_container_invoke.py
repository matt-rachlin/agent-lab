"""Foreground containerized runner for on-demand body CLI verbs.

The async ``lab.platform.dispatch.dispatch`` path queues a runner script
under ``pueue`` (fire-and-forget) — the right shape for sweeps, the wrong
shape for a user who typed ``lab ask "..."`` and wants the answer in the
same terminal. This helper runs the SAME container path
(``scripts/lab_container_run.py`` -> ``run_script_in_container``), but in
the FOREGROUND: it blocks until the container exits, then returns whatever
the runner wrote to its ``--out`` file.

ADR-039 (agents MUST always be containerized) is satisfied because the
invocation goes through ``lab_container_run.py`` with an explicit
``--spec`` — the runner never executes on the host. The runner scripts
each declare their own ``# CONTAINER_SPEC:`` marker so they also pass the
static dispatch gate + pre-commit lint.

Output handoff: both agent specs bind-mount ``<code_root>/analysis``
read-write into the container at ``/lab/code/analysis`` (workdir is
``/lab/code``). The helper allocates a temp file under
``analysis/.cli-runs/`` on the host, hands the runner the
container-relative path via ``--out``, and reads the host side back after
the container exits.
"""

from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path

from lab.core.settings import get_settings

#: Container-writable scratch dir (under the analysis bind mount) for the
#: per-invocation output files. Container workdir is ``/lab/code`` so the
#: container-relative path is ``analysis/.cli-runs/<token><suffix>``.
_CLI_RUNS_SUBDIR = "analysis/.cli-runs"


class ContainerInvokeError(RuntimeError):
    """Raised when the containerized runner fails or produces no output."""


def run_body_in_container(
    *,
    runner: str | Path,
    spec: str,
    args: list[str],
    out_suffix: str,
    label: str,
    timeout: int | None = None,
) -> str:
    """Run ``runner`` in its container (foreground) and return its output.

    Args:
        runner: Path to the runner script (e.g.
            ``scripts/run_research_assistant.py``). Relative paths resolve
            against the lab code root.
        spec: Container spec, repo-relative (e.g.
            ``conf/agents/research-assistant.yaml``). Passed to
            ``lab_container_run.py --spec``.
        args: Positional/optional argv for the runner, EXCLUDING ``--out``
            (the helper appends ``--out <container-path>``).
        out_suffix: File suffix for the output file (``.json`` / ``.md``).
        label: Human-readable label (currently used only for error text).
        timeout: Optional wall-clock cap (seconds) on the foreground
            subprocess. ``None`` defers entirely to the spec's
            ``time_limit_sec``.

    Returns:
        The text the runner wrote to its ``--out`` file.

    Raises:
        ContainerInvokeError: nonzero container exit, or no output file.
    """
    settings = get_settings()
    code_root = Path(settings.code_root)

    runner_path = Path(runner)
    if not runner_path.is_absolute():
        runner_path = code_root / runner_path

    py = code_root / ".venv" / "bin" / "python"
    container_run = code_root / "scripts" / "lab_container_run.py"

    runs_dir = code_root / _CLI_RUNS_SUBDIR
    runs_dir.mkdir(parents=True, exist_ok=True)
    # The container runs as uid 10001; a host-created (uid 1000, 0755)
    # dir is unwritable to it even through the rw analysis bind mount —
    # the same perm class as the exp-053 analysis-dir incident.
    runs_dir.chmod(0o1777)
    token = uuid.uuid4().hex
    host_out = runs_dir / f"{token}{out_suffix}"
    container_out = f"{_CLI_RUNS_SUBDIR}/{token}{out_suffix}"

    cmd: list[str] = [
        str(py),
        str(container_run),
        "--spec",
        spec,
        "--script",
        str(runner_path),
    ]
    env_file = code_root / ".env"
    if env_file.exists():
        cmd += ["--env-from-file", str(env_file)]
    cmd += ["--", *args, "--out", container_out]

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        host_out.unlink(missing_ok=True)
        raise ContainerInvokeError(f"{label}: timed out after {timeout}s") from exc

    # Container stdout/stderr are diagnostics — forward to our stderr so the
    # helper's own stdout stays clean for the caller's rendered result (a
    # bare `lab ask --json` must emit only the JSON).
    if proc.stdout:
        sys.stderr.write(proc.stdout)
    if proc.stderr:
        sys.stderr.write(proc.stderr)
    sys.stderr.flush()

    if proc.returncode != 0:
        host_out.unlink(missing_ok=True)
        raise ContainerInvokeError(
            f"{label}: container exited {proc.returncode} (see stderr above)"
        )
    if not host_out.exists():
        raise ContainerInvokeError(
            f"{label}: container exited 0 but wrote no output to {container_out}"
        )
    try:
        return host_out.read_text(encoding="utf-8")
    finally:
        host_out.unlink(missing_ok=True)


__all__ = ["ContainerInvokeError", "run_body_in_container"]
