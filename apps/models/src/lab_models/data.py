"""Inventory across ollama, llama-swap, HF cache, local GGUF, lab fine-tunes."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Literal

import httpx

OLLAMA_BASE = "http://localhost:11434"
LLAMA_SWAP_BASE = "http://localhost:8080"
HF_CACHE = Path.home() / ".cache" / "huggingface" / "hub"
LAB_FT_DIRS = [
    Path("/data/lab/ft/out"),
]
PINS_FILE = Path.home() / ".config" / "lab-models-pins.txt"

HTTP_TIMEOUT = 2.0

Source = Literal["ollama", "llama-swap", "hf-cache", "local-gguf", "lab-ft"]


@dataclass
class Model:
    name: str
    source: Source
    size_bytes: int = 0
    quant: str = ""
    family: str = ""
    modified: str = ""  # ISO date string, best-effort
    path: str = ""  # filesystem path or registry id
    extra: dict[str, str] = field(default_factory=dict)
    pinned: bool = False

    @property
    def size_mib(self) -> int:
        return int(self.size_bytes / (1024 * 1024))

    @property
    def size_gib(self) -> float:
        return self.size_bytes / (1024 * 1024 * 1024)


# --- pins -------------------------------------------------------------


def load_pins() -> set[str]:
    if not PINS_FILE.exists():
        return set()
    try:
        return {
            line.strip()
            for line in PINS_FILE.read_text().splitlines()
            if line.strip() and not line.startswith("#")
        }
    except OSError:
        return set()


def save_pins(pins: set[str]) -> None:
    PINS_FILE.parent.mkdir(parents=True, exist_ok=True)
    PINS_FILE.write_text("\n".join(sorted(pins)) + "\n")


def toggle_pin(name: str) -> bool:
    pins = load_pins()
    if name in pins:
        pins.discard(name)
        save_pins(pins)
        return False
    pins.add(name)
    save_pins(pins)
    return True


# --- collectors -------------------------------------------------------


def collect_ollama() -> list[Model]:
    try:
        r = httpx.get(f"{OLLAMA_BASE}/api/tags", timeout=HTTP_TIMEOUT)
        r.raise_for_status()
    except Exception:
        return []
    out: list[Model] = []
    for m in r.json().get("models", []) or []:
        d = m.get("details") or {}
        out.append(
            Model(
                name=m.get("name") or m.get("model") or "?",
                source="ollama",
                size_bytes=int(m.get("size") or 0),
                quant=d.get("quantization_level") or "",
                family=d.get("family") or "",
                modified=(m.get("modified_at") or "")[:10],
                path=m.get("digest", "")[:12],
            )
        )
    return out


def collect_llama_swap() -> list[Model]:
    try:
        r = httpx.get(f"{LLAMA_SWAP_BASE}/v1/models", timeout=HTTP_TIMEOUT)
        r.raise_for_status()
    except Exception:
        return []
    out: list[Model] = []
    for m in r.json().get("data", []) or []:
        out.append(
            Model(
                name=m.get("id") or "?",
                source="llama-swap",
                family=(m.get("description") or "")[:60],
                extra={"display_name": m.get("name") or ""},
            )
        )
    return out


def _parse_hf_dirname(dirname: str) -> str:
    # models--BAAI--bge-reranker-v2-m3 -> BAAI/bge-reranker-v2-m3
    if not dirname.startswith("models--"):
        return dirname
    return dirname.removeprefix("models--").replace("--", "/", 1)


def _dir_size(p: Path, max_files: int = 5000) -> int:
    total = 0
    n = 0
    try:
        for sub in p.rglob("*"):
            n += 1
            if n > max_files:
                break
            try:
                if sub.is_file() and not sub.is_symlink():
                    total += sub.stat().st_size
            except OSError:
                pass
    except OSError:
        pass
    return total


def _mtime_iso(p: Path) -> str:
    try:
        return datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="minutes")[:16]
    except OSError:
        return ""


def collect_hf_cache() -> list[Model]:
    if not HF_CACHE.exists():
        return []
    out: list[Model] = []
    for child in sorted(HF_CACHE.iterdir()):
        if not child.is_dir() or not child.name.startswith("models--"):
            continue
        name = _parse_hf_dirname(child.name)
        # Cheap size: blobs/ subdir contains the actual weights
        blobs = child / "blobs"
        size = _dir_size(blobs) if blobs.exists() else _dir_size(child)
        out.append(
            Model(
                name=name,
                source="hf-cache",
                size_bytes=size,
                modified=_mtime_iso(child),
                path=str(child),
            )
        )
    return out


def _detect_gguf_quant(p: Path) -> str:
    n = p.name.lower()
    for q in (
        "q8_0",
        "q6_k",
        "q5_k_m",
        "q4_k_m",
        "q4_0",
        "q3_k_m",
        "iq4_xs",
        "f16",
        "fp16",
        "bf16",
    ):
        if q in n:
            return q.upper()
    return ""


def collect_local_gguf() -> list[Model]:
    """GGUF files under known ft/ + scratch dirs."""
    roots = [Path("/data/lab/ft/out"), Path("/data/lab/models")]
    seen: set[str] = set()
    out: list[Model] = []
    for root in roots:
        if not root.exists():
            continue
        for p in root.rglob("*.gguf"):
            if not p.is_file() or str(p) in seen:
                continue
            seen.add(str(p))
            try:
                st = p.stat()
            except OSError:
                continue
            out.append(
                Model(
                    name=p.stem,
                    source="local-gguf",
                    size_bytes=st.st_size,
                    quant=_detect_gguf_quant(p),
                    modified=datetime.fromtimestamp(st.st_mtime).isoformat(timespec="minutes")[:16],
                    path=str(p),
                )
            )
    return out


def collect_lab_ft() -> list[Model]:
    """LoRA adapters and merged checkpoints under /data/lab/ft/."""
    out: list[Model] = []
    for root in LAB_FT_DIRS:
        if not root.exists():
            continue
        for adapter in root.rglob("adapter_config.json"):
            d = adapter.parent
            size = _dir_size(d)
            try:
                meta = json.loads(adapter.read_text())
            except Exception:
                meta = {}
            base = meta.get("base_model_name_or_path", "")
            family = (
                f"LoRA r={meta.get('r', '?')} on {base.split('/')[-1]}" if base else "LoRA adapter"
            )
            out.append(
                Model(
                    name=str(d.relative_to(root)) or d.name,
                    source="lab-ft",
                    size_bytes=size,
                    quant="lora",
                    family=family,
                    modified=_mtime_iso(d),
                    path=str(d),
                )
            )
    return out


def collect_all() -> list[Model]:
    pins = load_pins()
    items = (
        collect_ollama()
        + collect_llama_swap()
        + collect_hf_cache()
        + collect_local_gguf()
        + collect_lab_ft()
    )
    for m in items:
        if m.name in pins:
            m.pinned = True
    items.sort(key=lambda m: (not m.pinned, -m.size_bytes, m.name))
    return items


# --- actions ----------------------------------------------------------


def delete(model: Model) -> tuple[bool, str]:
    if model.source == "ollama":
        try:
            r = httpx.request(
                "DELETE",
                f"{OLLAMA_BASE}/api/delete",
                json={"name": model.name},
                timeout=10,
            )
            r.raise_for_status()
            return True, f"deleted ollama: {model.name}"
        except Exception as e:
            return False, f"ollama delete failed: {e}"
    if model.source == "hf-cache" and model.path:
        try:
            import shutil

            shutil.rmtree(model.path)
            return True, f"deleted HF cache: {model.name}"
        except Exception as e:
            return False, f"hf delete failed: {e}"
    if model.source == "local-gguf" and model.path:
        try:
            os.unlink(model.path)
            return True, f"deleted gguf: {model.name}"
        except Exception as e:
            return False, f"gguf delete failed: {e}"
    if model.source == "lab-ft":
        return False, "lab-ft: refusing to auto-delete (use rm manually)"
    if model.source == "llama-swap":
        return False, "llama-swap lane is declared in config — edit conf/serving/"
    return False, f"unsupported source: {model.source}"


def pull(model_name: str) -> tuple[bool, str]:
    """Trigger an ollama pull (streaming response ignored — return as kicked-off)."""
    try:
        r = httpx.post(
            f"{OLLAMA_BASE}/api/pull",
            json={"name": model_name, "stream": False},
            timeout=600,
        )
        if r.status_code < 400:
            return True, f"pulled: {model_name}"
        return False, f"ollama pull HTTP {r.status_code}: {r.text[:80]}"
    except Exception as e:
        return False, f"ollama pull failed: {e}"
