"""Fail-safe data collectors for the live GPU monitor page."""

from __future__ import annotations

import csv
import io
import json
import subprocess
from dataclasses import dataclass
from typing import Any
from urllib.request import urlopen

from . import valkey

NVIDIA_SMI_TIMEOUT_S = 2.0
OLLAMA_TIMEOUT_S = 1.5
OLLAMA_PS_URL = "http://localhost:11434/api/ps"
GPU_LEASE_KEY = "lab:gpu:lease:0"
_MIB = 1024 * 1024


@dataclass(frozen=True)
class GPUStats:
    """Current utilization statistics for one NVIDIA GPU."""

    index: int
    name: str
    memory_used_mib: int
    memory_total_mib: int
    utilization_pct: int
    temperature_c: int
    power_w: float | None


@dataclass(frozen=True)
class OllamaModel:
    """An Ollama model currently resident in memory."""

    name: str
    vram_mib: int
    size_mib: int
    processor: str
    expires_at: str


@dataclass(frozen=True)
class GPULease:
    """The holder and remaining lifetime of the GPU lease."""

    holder: str | None = None
    ttl_s: int | None = None


def _number(value: str) -> float | None:
    """Parse an nvidia-smi numeric field, including its N/A representation."""
    try:
        return float(value.strip())
    except (TypeError, ValueError):
        return None


def get_gpu_stats() -> list[GPUStats]:
    """Return per-GPU nvidia-smi statistics, or an empty list on failure."""
    fields = (
        "index",
        "name",
        "memory.used",
        "memory.total",
        "utilization.gpu",
        "temperature.gpu",
        "power.draw",
    )
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                f"--query-gpu={','.join(fields)}",
                "--format=csv,noheader,nounits",
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=NVIDIA_SMI_TIMEOUT_S,
        )
        gpus: list[GPUStats] = []
        for row in csv.reader(io.StringIO(result.stdout)):
            if len(row) != len(fields):
                continue
            index = _number(row[0])
            used = _number(row[2])
            total = _number(row[3])
            utilization = _number(row[4])
            temperature = _number(row[5])
            power = _number(row[6])
            if None in (index, used, total, utilization, temperature):
                continue
            assert index is not None
            assert used is not None
            assert total is not None
            assert utilization is not None
            assert temperature is not None
            gpus.append(
                GPUStats(
                    index=int(index),
                    name=row[1].strip(),
                    memory_used_mib=int(used),
                    memory_total_mib=int(total),
                    utilization_pct=int(utilization),
                    temperature_c=int(temperature),
                    power_w=power,
                )
            )
        return gpus
    except Exception:
        return []


def _as_int(value: Any) -> int:
    """Coerce an Ollama numeric field to an integer without raising."""
    try:
        return int(value or 0)
    except (TypeError, ValueError, OverflowError):
        return 0


def get_ollama_models() -> list[OllamaModel]:
    """Return models reported by Ollama's process endpoint, or an empty list."""
    try:
        # The URL is a fixed HTTP localhost endpoint, never caller-controlled.
        with urlopen(OLLAMA_PS_URL, timeout=OLLAMA_TIMEOUT_S) as response:  # noqa: S310
            payload: object = json.load(response)
        if not isinstance(payload, dict):
            return []
        raw_models = payload.get("models")
        if not isinstance(raw_models, list):
            return []

        models: list[OllamaModel] = []
        for item in raw_models:
            if not isinstance(item, dict):
                continue
            size = _as_int(item.get("size"))
            size_vram = _as_int(item.get("size_vram"))
            processor = "GPU" if size_vram else "CPU"
            if size and 0 < size_vram < size:
                processor = "CPU/GPU"
            models.append(
                OllamaModel(
                    name=str(item.get("name") or item.get("model") or "unknown"),
                    vram_mib=size_vram // _MIB,
                    size_mib=size // _MIB,
                    processor=processor,
                    expires_at=str(item.get("expires_at") or ""),
                )
            )
        return models
    except Exception:
        return []


def get_gpu_lease() -> GPULease:
    """Return the exact GPU-0 lease from Valkey, or an empty lease on failure."""
    try:
        import redis

        client = redis.Redis.from_url(
            valkey._url(),
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
        raw_holder = client.get(GPU_LEASE_KEY)
        if raw_holder is None:
            return GPULease()
        holder = (
            raw_holder.decode("utf-8", errors="replace")
            if isinstance(raw_holder, bytes)
            else str(raw_holder)
        )
        raw_ttl = client.ttl(GPU_LEASE_KEY)
        ttl = int(raw_ttl) if raw_ttl is not None and raw_ttl >= 0 else None
        return GPULease(holder=holder, ttl_s=ttl)
    except Exception:
        return GPULease()
