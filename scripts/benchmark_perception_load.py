#!/usr/bin/env python3
"""Measure cold CPU construction/loading versus warm CPU-to-CUDA transfer.

Run from the repository root under the required memory cap::

    systemd-run --user --scope --quiet -p MemoryMax=40G -p MemorySwapMax=0 \
        python scripts/benchmark_perception_load.py

Only immutable, registry-approved safetensors snapshots are downloaded. The
cold measurement disables safetensors mmap and advises the kernel to evict the
snapshot's clean file-cache pages first, so disk-to-CPU work is not deferred
into the H2D timing.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_RUNTIME_PYTHON = _REPO_ROOT / ".venv-diffusion/bin/python"
_MAX_MEMORY_BYTES = 40 * 1024**3

# The requested wrapper invokes ``python``. On this host that resolves to the
# torch-less system interpreter, so enter the dedicated runtime without leaving
# the systemd scope or weakening its memory properties.
if Path(sys.executable).resolve() != _RUNTIME_PYTHON.resolve():
    if not _RUNTIME_PYTHON.is_file():
        raise SystemExit(f"diffusion runtime not found: {_RUNTIME_PYTHON}")
    os.execv(str(_RUNTIME_PYTHON), [str(_RUNTIME_PYTHON), *sys.argv])

# House rule: pin before importing huggingface_hub/transformers/diffusers.
from lab.diffusion.hf_env import pin_hf_cache  # noqa: E402

_CACHE_ROOT = pin_hf_cache()

from huggingface_hub import snapshot_download  # noqa: E402, I001
from lab.platform.model_registry import ModelEntry, ProvenanceSource, Registry  # noqa: E402


@dataclass(frozen=True)
class ModelSpec:
    label: str
    entry: ModelEntry
    loader_name: str


@dataclass(frozen=True)
class Result:
    label: str
    cold_seconds: float
    h2d_seconds: float

    @property
    def ratio(self) -> float:
        return self.cold_seconds / self.h2d_seconds


def _entry(
    *,
    model_id: str,
    family: str,
    params: str,
    repo_id: str,
    revision: str,
) -> ModelEntry:
    return ModelEntry(
        id=model_id,
        family=family,
        modality="image",
        params=params,
        quant="fp16",
        path=repo_id,
        vram_class="perception-small",
        revision=revision,
        license_id="Apache-2.0",
        commercial_ok=True,
        output_rights="full-commercial",
        provenance_source=ProvenanceSource.HF_CANONICAL,
        format="safetensors",
        scanned=True,
        provenance_reviewed=True,
    )


_SPECS = (
    ModelSpec(
        label="SAM2.1-tiny",
        entry=_entry(
            model_id="sam2.1-tiny",
            family="sam2",
            params="39M",
            repo_id="facebook/sam2.1-hiera-tiny",
            revision="de431c4043854a71d8101e17995dfe596bf101a5",
        ),
        loader_name="sam2",
    ),
    ModelSpec(
        label="DA-V2-Small",
        entry=_entry(
            model_id="depth-anything-v2-small",
            family="depth-anything-v2",
            params="24.8M",
            repo_id="depth-anything/Depth-Anything-V2-Small-hf",
            revision="5426e4f0f36572d16453bbda7a8389317b1bef99",
        ),
        loader_name="depth",
    ),
)


def _memory_limits() -> tuple[str, int | None, int | None]:
    """Read this process's effective cgroup-v2 memory limits."""
    cgroup_line = next(
        (
            line
            for line in Path("/proc/self/cgroup").read_text(encoding="utf-8").splitlines()
            if line.startswith("0::")
        ),
        None,
    )
    if cgroup_line is None:
        raise RuntimeError("cgroup v2 is required to prove the benchmark memory cap")
    relative = cgroup_line.split("::", 1)[1]
    cgroup = Path("/sys/fs/cgroup") / relative.lstrip("/")

    def read_limit(name: str) -> int | None:
        value = (cgroup / name).read_text(encoding="utf-8").strip()
        return None if value == "max" else int(value)

    return relative, read_limit("memory.max"), read_limit("memory.swap.max")


def _require_memory_cap(*, announce: bool) -> None:
    """Refuse model loading unless systemd applied the required hard limits."""
    cgroup, memory_max, swap_max = _memory_limits()
    if memory_max is None or memory_max > _MAX_MEMORY_BYTES or swap_max != 0:
        raise RuntimeError(
            "benchmark must run under systemd-run with MemoryMax=40G and "
            f"MemorySwapMax=0; observed memory.max={memory_max!r}, "
            f"memory.swap.max={swap_max!r} in {cgroup}"
        )
    if announce:
        print(
            f"cgroup cap: memory.max={memory_max} bytes, "
            f"memory.swap.max={swap_max} bytes ({cgroup})"
        )


def _foreign_gpu_processes_over(limit_mib: int = 3 * 1024) -> list[tuple[int, int]]:
    completed = subprocess.run(
        [
            "nvidia-smi",
            "--query-compute-apps=pid,used_memory",
            "--format=csv,noheader,nounits",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    busy: list[tuple[int, int]] = []
    for line in completed.stdout.splitlines():
        fields = [field.strip() for field in line.split(",")]
        if len(fields) != 2:
            continue
        try:
            pid, used_mib = int(fields[0]), int(fields[1])
        except ValueError:
            continue
        if pid != os.getpid() and used_mib > limit_mib:
            busy.append((pid, used_mib))
    return busy


def _wait_for_gpu() -> None:
    while busy := _foreign_gpu_processes_over():
        detail = ", ".join(f"pid={pid} {used}MiB" for pid, used in busy)
        print(f"GPU busy above 3GiB ({detail}); waiting 15s", flush=True)
        time.sleep(15)


def _prefetch(entry: ModelEntry) -> Path:
    """Fetch only safe model/config files at the registry's immutable pin."""
    entry.ensure_loadable()
    assert entry.revision is not None
    snapshot = snapshot_download(
        repo_id=entry.path,
        revision=entry.revision,
        allow_patterns=["*.json", "*.safetensors"],
    )
    snapshot_path = Path(snapshot)
    unsafe = sorted(
        path.name
        for path in snapshot_path.rglob("*")
        if path.is_file() and path.suffix.lower() in {".pt", ".pth", ".ckpt", ".bin", ".pkl"}
    )
    if unsafe:
        raise RuntimeError(f"unsafe pickle-class files entered benchmark snapshot: {unsafe}")
    if not any(snapshot_path.rglob("*.safetensors")):
        raise RuntimeError(f"no safetensors found in {snapshot_path}")
    return snapshot_path


def _evict_clean_file_pages(snapshot: Path) -> None:
    """Best-effort per-file cold-cache setup without privileged global drops."""
    if not hasattr(os, "posix_fadvise") or not hasattr(os, "POSIX_FADV_DONTNEED"):
        return
    for path in snapshot.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in {".json", ".safetensors"}:
            continue
        descriptor = os.open(path, os.O_RDONLY)
        try:
            os.posix_fadvise(descriptor, 0, 0, os.POSIX_FADV_DONTNEED)
        finally:
            os.close(descriptor)


def _worker(spec: ModelSpec, snapshot: Path) -> int:
    """Measure one genuinely cold runtime/model load in this fresh process."""
    _require_memory_cap(announce=False)
    entry = Registry([spec.entry]).load(spec.entry.id)
    assert entry.revision is not None
    _evict_clean_file_pages(snapshot)

    # A process-per-job cold call pays runtime and model implementation imports
    # before it can execute from_pretrained. A long-lived sidecar avoids exactly
    # this work, so include it in cold-load latency for each fresh worker.
    started = time.perf_counter()
    import torch

    if spec.loader_name == "sam2":
        from transformers import Sam2Model

        loader = Sam2Model
    elif spec.loader_name == "depth":
        from transformers import AutoModelForDepthEstimation

        loader = AutoModelForDepthEstimation
    else:  # pragma: no cover - fixed table above
        raise RuntimeError(f"unknown loader {spec.loader_name!r}")
    model = loader.from_pretrained(
        entry.path,
        revision=entry.revision,
        local_files_only=True,
        use_safetensors=True,
        dtype=torch.float16,
        low_cpu_mem_usage=False,
        disable_mmap=True,
    )
    model.eval()
    cold_seconds = time.perf_counter() - started

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable")
    _wait_for_gpu()
    torch.cuda.empty_cache()
    torch.cuda.synchronize()
    started = time.perf_counter()
    model.to("cuda")
    torch.cuda.synchronize()
    h2d_seconds = time.perf_counter() - started

    print(
        "BENCHMARK_RESULT="
        + json.dumps(
            {
                "label": spec.label,
                "cold_seconds": cold_seconds,
                "h2d_seconds": h2d_seconds,
            },
            sort_keys=True,
        )
    )
    return 0


def _measure_fresh_process(spec: ModelSpec, snapshot: Path) -> Result:
    completed = subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--worker", spec.entry.id, str(snapshot)],
        cwd=_REPO_ROOT,
        env={**os.environ, "HF_HUB_DISABLE_PROGRESS_BARS": "1"},
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        sys.stderr.write(completed.stdout)
        sys.stderr.write(completed.stderr)
        raise RuntimeError(f"cold worker for {spec.label} exited {completed.returncode}")
    marker = next(
        (line for line in completed.stdout.splitlines() if line.startswith("BENCHMARK_RESULT=")),
        None,
    )
    if marker is None:
        raise RuntimeError(f"cold worker for {spec.label} printed no result")
    payload = json.loads(marker.removeprefix("BENCHMARK_RESULT="))
    return Result(
        label=str(payload["label"]),
        cold_seconds=float(payload["cold_seconds"]),
        h2d_seconds=float(payload["h2d_seconds"]),
    )


def _print_table(results: list[Result]) -> None:
    print()
    print("model         from_pretrained cold   model.to('cuda') H2D   ratio")
    print("------------  ---------------------  ----------------------  -------")
    for result in results:
        print(
            f"{result.label:<12}  {result.cold_seconds:>19.3f}s  "
            f"{result.h2d_seconds:>20.3f}s  {result.ratio:>6.1f}x"
        )


def main() -> int:
    is_worker = len(sys.argv) == 4 and sys.argv[1] == "--worker"
    _require_memory_cap(announce=not is_worker)
    if is_worker:
        model_id, snapshot = sys.argv[2], Path(sys.argv[3])
        spec = next((item for item in _SPECS if item.entry.id == model_id), None)
        if spec is None:
            raise RuntimeError(f"unknown benchmark model id {model_id!r}")
        return _worker(spec, snapshot)

    print(f"HF cache: {_CACHE_ROOT}")
    device = subprocess.run(
        ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    print(f"device: {device}")
    _wait_for_gpu()

    registry = Registry(spec.entry for spec in _SPECS)
    snapshots: dict[str, Path] = {}
    for spec in _SPECS:
        entry = registry.load(spec.entry.id)
        snapshots[entry.id] = _prefetch(entry)

    results = [_measure_fresh_process(spec, snapshots[spec.entry.id]) for spec in _SPECS]
    _print_table(results)

    failures: list[str] = []
    for result in results:
        if result.cold_seconds <= 1.0:
            failures.append(f"{result.label}: cold {result.cold_seconds:.3f}s <= 1.0s")
        if result.h2d_seconds >= 0.1:
            failures.append(f"{result.label}: H2D {result.h2d_seconds:.3f}s >= 0.1s")
        if result.ratio < 10.0:
            failures.append(f"{result.label}: ratio {result.ratio:.1f}x < 10x")
    if failures:
        raise RuntimeError("benchmark gate failed: " + "; ".join(failures))
    print("gate: PASS (cold > 1.0s, H2D < 0.1s, ratio >= 10x for every model)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
