"""Data collectors for nvidia-smi, ollama, llama-swap, SGLang."""

from __future__ import annotations

import csv
import io
import subprocess
from dataclasses import dataclass, field
from typing import Literal

import httpx

OLLAMA_BASE = "http://localhost:11434"
LLAMA_SWAP_BASE = "http://localhost:8080"
SGLANG_PORTS = (30000, 30001)  # common SGLang ports
HTTP_TIMEOUT = 1.5

Provider = Literal["ollama", "llama-swap", "sglang", "other"]


@dataclass
class GPU:
    name: str = "—"
    mem_total_mib: int = 0
    mem_used_mib: int = 0
    mem_free_mib: int = 0
    util_gpu_pct: int = 0
    temp_c: int = 0
    power_w: float = 0.0
    power_limit_w: float = 0.0
    ok: bool = False
    err: str = ""

    @property
    def mem_pct(self) -> float:
        return 100.0 * self.mem_used_mib / self.mem_total_mib if self.mem_total_mib else 0.0

    @property
    def power_pct(self) -> float:
        return 100.0 * self.power_w / self.power_limit_w if self.power_limit_w else 0.0


@dataclass
class Proc:
    pid: int
    name: str
    used_mib: int


@dataclass
class LoadedModel:
    provider: Provider
    name: str
    size_mib: int = 0  # weights on disk / loaded total
    size_vram_mib: int = 0  # active VRAM use, when known
    context_len: int = 0
    expires_at: str = ""
    quant: str = ""
    family: str = ""


@dataclass
class Snapshot:
    gpu: GPU = field(default_factory=GPU)
    procs: list[Proc] = field(default_factory=list)
    models: list[LoadedModel] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def collect_gpu() -> GPU:
    fields = (
        "name",
        "memory.total",
        "memory.used",
        "memory.free",
        "utilization.gpu",
        "temperature.gpu",
        "power.draw",
        "power.limit",
    )
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                f"--query-gpu={','.join(fields)}",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=2,
            stderr=subprocess.STDOUT,
        )
    except FileNotFoundError:
        return GPU(err="nvidia-smi not found")
    except subprocess.CalledProcessError as e:
        return GPU(err=f"nvidia-smi failed: {e.output.strip()[:80]}")
    except subprocess.TimeoutExpired:
        return GPU(err="nvidia-smi timeout")
    row = next(csv.reader(io.StringIO(out)), None)
    if not row:
        return GPU(err="empty nvidia-smi output")
    parts = [p.strip() for p in row]
    try:
        return GPU(
            name=parts[0],
            mem_total_mib=int(float(parts[1])),
            mem_used_mib=int(float(parts[2])),
            mem_free_mib=int(float(parts[3])),
            util_gpu_pct=int(float(parts[4])),
            temp_c=int(float(parts[5])),
            power_w=float(parts[6]),
            power_limit_w=float(parts[7]),
            ok=True,
        )
    except (ValueError, IndexError) as e:
        return GPU(err=f"parse error: {e}")


def collect_procs() -> list[Proc]:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-compute-apps=pid,process_name,used_memory",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=2,
            stderr=subprocess.STDOUT,
        )
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return []
    procs: list[Proc] = []
    for row in csv.reader(io.StringIO(out)):
        if len(row) < 3:
            continue
        try:
            pid = int(row[0].strip())
            mib = int(float(row[2].strip()))
        except ValueError:
            continue
        # process_name field may contain commas — but we used CSV so it's quoted properly
        name = row[1].strip()
        # Trim absurd-length comm lines
        if len(name) > 80:
            name = name[:77] + "…"
        procs.append(Proc(pid=pid, name=name, used_mib=mib))
    procs.sort(key=lambda p: p.used_mib, reverse=True)
    return procs


def collect_ollama() -> list[LoadedModel]:
    try:
        r = httpx.get(f"{OLLAMA_BASE}/api/ps", timeout=HTTP_TIMEOUT)
        r.raise_for_status()
    except Exception:
        return []
    out: list[LoadedModel] = []
    for m in r.json().get("models") or []:
        details = m.get("details") or {}
        out.append(
            LoadedModel(
                provider="ollama",
                name=m.get("name") or m.get("model") or "?",
                size_mib=int((m.get("size") or 0) / (1024 * 1024)),
                size_vram_mib=int((m.get("size_vram") or 0) / (1024 * 1024)),
                context_len=int(m.get("context_length") or 0),
                expires_at=m.get("expires_at") or "",
                quant=details.get("quantization_level") or "",
                family=details.get("family") or "",
            )
        )
    return out


def collect_llama_swap() -> list[LoadedModel]:
    try:
        r = httpx.get(f"{LLAMA_SWAP_BASE}/running", timeout=HTTP_TIMEOUT)
        r.raise_for_status()
    except Exception:
        return []
    data = r.json() or {}
    out: list[LoadedModel] = []
    for entry in data.get("running") or []:
        # llama-swap returns at minimum {"model": "...", "state": "..."}
        name = entry.get("model") if isinstance(entry, dict) else str(entry)
        if not name:
            continue
        out.append(LoadedModel(provider="llama-swap", name=name))
    return out


def collect_sglang() -> list[LoadedModel]:
    for port in SGLANG_PORTS:
        try:
            r = httpx.get(f"http://localhost:{port}/v1/models", timeout=HTTP_TIMEOUT)
            r.raise_for_status()
            data = r.json() or {}
        except Exception:
            continue
        out: list[LoadedModel] = []
        for m in data.get("data") or []:
            out.append(LoadedModel(provider="sglang", name=m.get("id") or "?"))
        if out:
            return out
    return []


def collect_snapshot() -> Snapshot:
    snap = Snapshot()
    snap.gpu = collect_gpu()
    if not snap.gpu.ok and snap.gpu.err:
        snap.errors.append(snap.gpu.err)
    snap.procs = collect_procs()
    snap.models = collect_ollama() + collect_llama_swap() + collect_sglang()
    return snap


# --- actions ----------------------------------------------------------


def unload(model: LoadedModel) -> tuple[bool, str]:
    """Try to unload `model`. Returns (ok, message)."""
    if model.provider == "ollama":
        try:
            r = httpx.post(
                f"{OLLAMA_BASE}/api/generate",
                json={"model": model.name, "keep_alive": 0, "prompt": ""},
                timeout=10,
            )
            r.raise_for_status()
            return True, f"unload requested: {model.name}"
        except Exception as e:
            return False, f"ollama unload failed: {e}"
    if model.provider == "llama-swap":
        # llama-swap unloads ALL loaded backends on POST /unload (per v217).
        try:
            r = httpx.post(f"{LLAMA_SWAP_BASE}/unload", timeout=10)
            r.raise_for_status()
            return True, "llama-swap unloaded all"
        except Exception as e:
            return False, f"llama-swap unload failed: {e}"
    if model.provider == "sglang":
        return False, "sglang: no dynamic unload API"
    return False, f"unknown provider: {model.provider}"


def unload_all_known() -> list[str]:
    msgs: list[str] = []
    # Ollama: iterate currently-loaded
    for m in collect_ollama():
        ok, msg = unload(m)
        msgs.append(("✓ " if ok else "✗ ") + msg)
    # llama-swap: single call
    try:
        r = httpx.post(f"{LLAMA_SWAP_BASE}/unload", timeout=10)
        if r.status_code < 400:
            msgs.append("✓ llama-swap unloaded all")
        else:
            msgs.append(f"✗ llama-swap /unload: HTTP {r.status_code}")
    except Exception as e:
        msgs.append(f"✗ llama-swap /unload: {e}")
    return msgs
