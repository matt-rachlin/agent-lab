"""Compose dataset → config → ai-toolkit subprocess under ADR-076 discipline.

This module is the seam between the lab's typed config and the **third-party**
ai-toolkit trainer. ai-toolkit is training code, not agent-tool code, so ADR-039
containerization does not bind (plan §4 Phase 6); but ADR-076 fully binds — a LoRA
train is a **multi-hour GPU lease hold** and the box has been OOM-killed twice by a
foreground uncapped load. So the run:

* holds ``lab.core.gpu_lease`` and waits with ``wait_for_gpu_free`` before touching
  the card (rule 1, lease-and-wait; diffusion yields to any incumbent EXP);
* is a **fresh process per job** that exits so VRAM release is provable (rule 4);
* is launched **detached + memory-capped** via ``systemd-run --user -p
  MemoryMax=40G -p MemorySwapMax=0 --collect`` as an **overnight ``pueue`` batch**
  (rule 3 + rule 5 priority (4) "long training runs — overnight pueue batches");
* is wrapped in a labjobs :class:`Job` with a ``bar`` that advances on the trainer's
  ``step N/T`` progress lines for TUI visibility.

ai-toolkit is **invoked via its own venv, never imported** — its deps (a specific
diffusers/torch pin) must not enter a lab venv. :func:`plan_training` builds the
argv + the detached ``systemd-run`` command + the ``pueue`` dispatch line **without
running anything** (the path used in this CPU-only task and by an operator preparing
the overnight batch). :func:`run_training` is the supervised in-process path (holds
the lease + labjobs while shelling out); it is itself the unit an operator wraps in
``systemd-run`` for the actual overnight run.

Pure stdlib at import; ``gpu_lease`` / ``gpu_probe`` / labjobs are imported lazily.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from lab.diffusion.training.lora_config import LoRATrainConfig

__all__ = [
    "AI_TOOLKIT_DEFAULT_DIR",
    "AI_TOOLKIT_DEFAULT_PYTHON",
    "LoraRunResult",
    "LoraRunSpec",
    "plan_training",
    "run_training",
    "write_config",
]

#: Where scripts/diffusion_lora_env_bootstrap.sh clones ai-toolkit + its venv.
#: /data/lab/tools is the on-box third-party-tool convention (fast-downward,
#: garak, nemo-agent-toolkit already live there; surfaced to the spine as
#: ~/lab/store/tools). ai-toolkit is a re-downloadable tool, so RAID0 /data is
#: fine for it (this is not unique work, and it is a tool not a model weight —
#: ADR-076 rule 6's /home rule governs *weights*, not the trainer checkout).
AI_TOOLKIT_DEFAULT_DIR: Path = Path(
    os.environ.get("LAB_AITOOLKIT_DIR", "/data/lab/tools/ai-toolkit")
)

#: ai-toolkit's own venv python (created by the bootstrap from its requirements).
AI_TOOLKIT_DEFAULT_PYTHON: Path = AI_TOOLKIT_DEFAULT_DIR / ".venv" / "bin" / "python"

#: ai-toolkit's entrypoint (``python run.py <config.yaml>``).
AI_TOOLKIT_ENTRYPOINT = "run.py"

#: systemd-run memory cap — ADR-076 rule 3 (converts an OOM cascade into a single
#: killed unit; the value memory/GPU-load discipline uses box-wide).
SYSTEMD_MEMORY_MAX = "40G"

_STEP_RE = re.compile(r"(\d+)\s*/\s*(\d+)")


@dataclass(slots=True)
class LoraRunSpec:
    """An immutable, ready-to-dispatch training invocation (no GPU touched)."""

    config: LoRATrainConfig
    config_path: Path
    ai_toolkit_dir: Path
    venv_python: Path
    unit_name: str

    @property
    def argv(self) -> list[str]:
        """The bare trainer command: ``<venv_python> run.py <config.yaml>``."""
        return [str(self.venv_python), AI_TOOLKIT_ENTRYPOINT, str(self.config_path)]

    @property
    def systemd_run_argv(self) -> list[str]:
        """The detached + memory-capped launch command (ADR-076 rule 3)."""
        return [
            "systemd-run",
            "--user",
            "-p",
            f"MemoryMax={SYSTEMD_MEMORY_MAX}",
            "-p",
            "MemorySwapMax=0",
            "--collect",
            "--unit",
            self.unit_name,
            "--working-directory",
            str(self.ai_toolkit_dir),
            *self.argv,
        ]

    def pueue_dispatch(self) -> str:
        """The overnight ``pueue`` batch line (rule 5 priority (4)).

        A LoRA train is a long job → an overnight ``pueue`` batch, launched detached
        + mem-capped so ``pueue kill`` failure modes are contained. (Orphan-container
        check is N/A here — ai-toolkit runs in a venv, not a container — but a killed
        ``systemd-run`` unit is reclaimed by ``--collect``.)
        """
        inner = " ".join(shlex.quote(a) for a in self.systemd_run_argv)
        return f"pueue add -g gpu -- {inner}"

    def guidance(self) -> str:
        """A human-readable dispatch runbook for the overnight batch."""
        return (
            f"# LoRA train: {self.config.name} ({self.config.base_family}/{self.config.kind})\n"
            f"# 1. Ensure ai-toolkit + venv exist (scripts/diffusion_lora_env_bootstrap.sh).\n"
            f"# 2. Confirm the GPU is free / no incumbent EXP holds it (diffusion yields).\n"
            f"# 3. Dispatch as an overnight batch (detached + mem-capped, ADR-076):\n"
            f"{self.pueue_dispatch()}\n"
            f"# 4. After any `pueue kill`, verify the systemd unit is gone: "
            f"systemctl --user status {self.unit_name}\n"
        )


@dataclass(slots=True)
class LoraRunResult:
    """The outcome of a supervised :func:`run_training`."""

    config_name: str
    returncode: int
    wall_clock_sec: float
    output_folder: Path
    safetensors: list[Path] = field(default_factory=list)
    last_step: int | None = None
    total_steps: int | None = None
    gpu_lease_held_ms: int | None = None
    #: The captured trainer stdout/stderr — the only diagnosis for a failed run.
    log_path: Path | None = None

    @property
    def succeeded(self) -> bool:
        return self.returncode == 0


def write_config(config: LoRATrainConfig, config_path: Path) -> Path:
    """Serialize ``config`` to ``config_path`` (parents created); returns the path."""
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(config.to_yaml(), encoding="utf-8")
    return config_path


def plan_training(
    config: LoRATrainConfig,
    *,
    config_path: Path | None = None,
    ai_toolkit_dir: Path | None = None,
    venv_python: Path | None = None,
    unit_name: str | None = None,
    write: bool = True,
) -> LoraRunSpec:
    """Build the dispatch spec for a LoRA train **without running anything**.

    Writes the ai-toolkit YAML (unless ``write`` is False) and returns a
    :class:`LoraRunSpec` carrying the bare argv, the detached ``systemd-run``
    command, and the ``pueue`` overnight-batch line. This is the path used to
    prepare the EXP-083 overnight runs (no GPU is touched here).
    """
    a_dir = ai_toolkit_dir or AI_TOOLKIT_DEFAULT_DIR
    py = venv_python or AI_TOOLKIT_DEFAULT_PYTHON
    cfg_path = config_path or (Path(config.output_folder) / f"{config.name}.aitk.yaml")
    unit = unit_name or f"lora-train-{_slug(config.name)}"
    if write:
        write_config(config, cfg_path)
    return LoraRunSpec(
        config=config,
        config_path=cfg_path,
        ai_toolkit_dir=a_dir,
        venv_python=py,
        unit_name=unit,
    )


def run_training(
    config: LoRATrainConfig,
    *,
    config_path: Path | None = None,
    ai_toolkit_dir: Path | None = None,
    venv_python: Path | None = None,
    gpu_wait_sec: float = 1800.0,
    vram_reserve_mb: int = 11000,
    busy_threshold_mb: int = 2000,
    check_paths: bool = True,
) -> LoraRunResult:
    """Supervised in-process LoRA train (holds the lease + labjobs, shells out).

    Acquires ``gpu_lease`` + waits for the card to free (ADR-076 rule 1), then runs
    ai-toolkit's ``run.py`` in **its own venv** as a subprocess, streaming its
    stdout to advance a labjobs bar on the trainer's ``step N/T`` lines. The process
    exits after the run (rule 4, provable VRAM release). This function is itself the
    unit an operator wraps in ``systemd-run`` (rule 3) for the overnight batch — see
    :meth:`LoraRunSpec.guidance`.

    Args:
        gpu_wait_sec: max seconds to wait for the shared card (diffusion yields).
        vram_reserve_mb: the size of the reservation *declared* on the lease, so
            other probes/schedulers treat that envelope as spoken for before the
            trainer's VRAM actually shows up in ``nvidia-smi``. Advisory metadata —
            it gates nothing by itself.
        busy_threshold_mb: the **used**-VRAM ceiling the card must fall below before
            the trainer starts. NOTE the polarity: ``wait_for_gpu_free`` compares
            *used* memory (``used <= threshold``), it is not a free-VRAM floor.
            Passing a free-floor-shaped number here (e.g. 11000 on a 12 GB card)
            silently makes the wait a no-op — ``used <= 11000`` is true even while a
            foreign tenant holds 7 GB — and the trainer then OOMs on a busy card.
            The default (2000) is ``gpu_probe.DEFAULT_BUSY_THRESHOLD_MB``: an
            otherwise-idle card. This is what makes "diffusion yields" real.
        check_paths: when True, verify ai-toolkit + its venv python exist before
            acquiring the lease (fail fast with an install hint, never hold the card
            for a missing dependency).
    """
    a_dir = ai_toolkit_dir or AI_TOOLKIT_DEFAULT_DIR
    py = venv_python or AI_TOOLKIT_DEFAULT_PYTHON
    if check_paths:
        _require_ai_toolkit(a_dir, py)

    spec = plan_training(
        config,
        config_path=config_path,
        ai_toolkit_dir=a_dir,
        venv_python=py,
        write=True,
    )
    output_folder = Path(config.output_folder)
    output_folder.mkdir(parents=True, exist_ok=True)

    from lab.core.gpu_lease import gpu_lease
    from lab.platform.gpu_probe import wait_for_gpu_free

    with _make_job(
        f"lora train: {config.name}",
        "pipeline",
        f"Train the {config.name} LoRA for {config.steps} steps via ai-toolkit, holding the "
        f"authoritative GPU lease for the duration and writing adapters to "
        f"{config.output_folder}.",
    ) as job:
        bar = job.bar("steps", total=config.steps)
        bar.update(0, message="waiting for GPU")
        t_lease0 = time.monotonic()
        with gpu_lease(
            owner=f"diffusion-train:{config.name}",
            vram_threshold_mb=vram_reserve_mb,
            wait_sec=gpu_wait_sec,
        ):
            if not wait_for_gpu_free(
                threshold_mb=busy_threshold_mb,
                timeout_sec=gpu_wait_sec,
                respect_lease=False,  # we already hold the authoritative lease
            ):
                raise RuntimeError("GPU did not free within timeout; diffusion yields (ADR-076)")
            bar.update(0, message="training")
            rc, last, total = _run_subprocess(spec, bar, log_path=output_folder / "train.log")
        held_ms = int((time.monotonic() - t_lease0) * 1000)
        safetensors = sorted(output_folder.rglob("*.safetensors"))
        job.log(f"rc={rc} last_step={last}/{total} safetensors={len(safetensors)}")

    return LoraRunResult(
        config_name=config.name,
        returncode=rc,
        wall_clock_sec=held_ms / 1000.0,
        output_folder=output_folder,
        safetensors=safetensors,
        last_step=last,
        total_steps=total or config.steps,
        gpu_lease_held_ms=held_ms,
        log_path=output_folder / "train.log",
    )


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------
def _run_subprocess(spec: LoraRunSpec, bar, log_path: Path | None = None):  # type: ignore[no-untyped-def]
    """Run ai-toolkit, streaming stdout to the labjobs bar; return (rc, last, total).

    Every trainer line is mirrored to ``log_path`` (default ``<output>/train.log``).
    Without this the child's output is consumed purely to parse ``step N/T`` and
    then dropped, so a crash surfaces as a bare ``rc=1`` with no traceback — the
    trainer's own stderr (an OOM, a bad arch, a missing module) is the *only*
    diagnosis available for a third-party subprocess, and it must be retained.
    """
    proc = subprocess.Popen(
        spec.argv,
        cwd=str(spec.ai_toolkit_dir),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        env=_subprocess_env(),
    )
    last: int | None = None
    total: int | None = None
    assert proc.stdout is not None
    log_fh = log_path.open("w", encoding="utf-8") if log_path is not None else None
    try:
        for line in proc.stdout:
            if log_fh is not None:
                log_fh.write(line)
                log_fh.flush()  # a killed run must leave its tail on disk
            step, tot = _parse_step(line)
            if step is not None:
                last = step
                if tot is not None:
                    total = tot
                msg = f"step {step}/{tot}" if tot else f"step {step}"
                bar.update(step, message=msg)
    finally:
        if log_fh is not None:
            log_fh.close()
    proc.wait()
    return proc.returncode, last, total


def _subprocess_env() -> dict[str, str]:
    """Child env with the HF cache pinned to the /home diffusion cache.

    ai-toolkit resolves ``model.name_or_path`` through huggingface_hub, which
    defaults to ``~/.cache/huggingface`` — where the lab's bases are NOT: they live
    in the dedicated diffusion cache (ADR-074 rule 6, weights on /home). Without
    this the trainer silently re-downloads a base it already has (6.7 GB for SDXL).
    Delegated to :mod:`lab.diffusion.hf_env` so the ``HF_TOKEN_PATH`` rule (moving
    ``HF_HOME`` orphans the token and 401s gated repos) stays in one place.
    """
    env = dict(os.environ)
    try:
        from lab.diffusion.hf_env import diffusion_cache_root
    except Exception:  # pragma: no cover - lab.diffusion.hf_env absent
        return env
    root = diffusion_cache_root()
    env.setdefault("HF_TOKEN_PATH", str(Path("~/.cache/huggingface/token").expanduser()))
    env["HF_HOME"] = str(root)
    env["HF_HUB_CACHE"] = str(root / "hub")
    return env


def _parse_step(line: str) -> tuple[int | None, int | None]:
    """Parse a trainer progress line like ``... 350/2000 ...`` → (350, 2000)."""
    m = _STEP_RE.search(line)
    if not m:
        return None, None
    return int(m.group(1)), int(m.group(2))


def _require_ai_toolkit(ai_toolkit_dir: Path, venv_python: Path) -> None:
    entry = ai_toolkit_dir / AI_TOOLKIT_ENTRYPOINT
    if not entry.is_file() or not venv_python.is_file():
        raise FileNotFoundError(
            f"ai-toolkit not found ({entry} / {venv_python}). Run "
            "scripts/diffusion_lora_env_bootstrap.sh to clone ostris/ai-toolkit at the "
            "pinned commit and build its venv, then retry."
        )


def _slug(name: str) -> str:
    return (
        "".join(c if (c.isalnum() or c in "-_") else "-" for c in name).strip("-").lower() or "lora"
    )


def _make_job(title: str, kind: str, description: str):  # type: ignore[no-untyped-def]
    """labjobs Job, or a no-op stub when lab.platform.labjobs is unavailable."""
    try:
        from lab.platform.labjobs import Job

        return Job.submit(title=title, kind=kind, description=description)
    except Exception:  # pragma: no cover - platform absent
        return _StubJob(title)


class _StubBar:
    def update(self, *_a: object, **_k: object) -> None: ...


class _StubJob:
    def __init__(self, label: str) -> None:
        self.id = "stub"
        self.label = label

    def __enter__(self) -> _StubJob:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def bar(self, name: str, total: int) -> _StubBar:
        return _StubBar()

    def log(self, *_a: object, **_k: object) -> None: ...
