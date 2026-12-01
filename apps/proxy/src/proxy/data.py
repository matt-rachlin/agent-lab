"""Collectors for llama-swap (:8080) and litellm (:4000)."""

from __future__ import annotations

import os
import re
import subprocess
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import httpx

LLAMA_SWAP_BASE = "http://localhost:8080"
LITELLM_BASE = "http://localhost:4000"
# Read-scoped LiteLLM virtual key for this status TUI. Minted via the admin
# API and scoped to /v1/models + /health (2026-07-10 security review, finding
# 8) — the TUI no longer sends the *master* key (which can mint keys, change
# budgets, read /spend/logs) and no longer parses the world-readable .env.
READONLY_KEY_FILE = Path("/data/lab/services/litellm-readonly-key")


def _litellm_key() -> str:
    """Return the read-scoped LiteLLM key for status probes.

    Order: env `LITELLM_READONLY_KEY`, then the 0600 key file. Never falls
    back to the master key or parses `.env`.
    """
    val = os.environ.get("LITELLM_READONLY_KEY") or ""
    if val:
        return val
    if READONLY_KEY_FILE.exists():
        try:
            return READONLY_KEY_FILE.read_text().strip()
        except OSError:
            pass
    return ""


@dataclass
class ServiceStatus:
    name: str
    base: str
    ok: bool = False
    version: str = ""
    n_models: int = 0
    n_loaded: int = 0
    detail: str = ""


@dataclass
class ProxyModel:
    provider: str  # llama-swap / litellm
    model_id: str
    description: str = ""
    state: str = ""  # running / idle / unknown


@dataclass
class LogLine:
    source: str  # llama-swap / litellm
    text: str


@dataclass
class ProxySnapshot:
    llama_swap: ServiceStatus = field(
        default_factory=lambda: ServiceStatus("llama-swap", LLAMA_SWAP_BASE)
    )
    litellm: ServiceStatus = field(default_factory=lambda: ServiceStatus("litellm", LITELLM_BASE))
    models: list[ProxyModel] = field(default_factory=list)
    logs: list[LogLine] = field(default_factory=list)
    counters: Counter = field(default_factory=Counter)


def _llama_swap_running() -> set[str]:
    try:
        r = httpx.get(f"{LLAMA_SWAP_BASE}/running", timeout=1.5)
        r.raise_for_status()
    except Exception:
        return set()
    out: set[str] = set()
    for entry in r.json().get("running") or []:
        name = entry.get("model") if isinstance(entry, dict) else str(entry)
        if name:
            out.add(name)
    return out


def _llama_swap_models() -> list[ProxyModel]:
    try:
        r = httpx.get(f"{LLAMA_SWAP_BASE}/v1/models", timeout=1.5)
        r.raise_for_status()
    except Exception:
        return []
    running = _llama_swap_running()
    out: list[ProxyModel] = []
    for m in r.json().get("data") or []:
        mid = m.get("id") or "?"
        out.append(
            ProxyModel(
                provider="llama-swap",
                model_id=mid,
                description=(m.get("description") or "")[:80],
                state="running" if mid in running else "idle",
            )
        )
    return out


def _litellm_models() -> list[ProxyModel]:
    key = _litellm_key()
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        r = httpx.get(f"{LITELLM_BASE}/v1/models", headers=headers, timeout=1.5)
        r.raise_for_status()
    except Exception:
        return []
    out: list[ProxyModel] = []
    for m in r.json().get("data") or []:
        mid = m.get("id") or "?"
        out.append(ProxyModel(provider="litellm", model_id=mid, state="declared"))
    return out


def _llama_swap_status() -> ServiceStatus:
    s = ServiceStatus("llama-swap", LLAMA_SWAP_BASE)
    try:
        # /api/version returns build info; /health returns "OK".
        r = httpx.get(f"{LLAMA_SWAP_BASE}/api/version", timeout=1.0)
        r.raise_for_status()
        d = r.json()
        s.ok = True
        s.version = str(d.get("version", ""))
    except Exception as e:
        # Fall back to /health
        try:
            r2 = httpx.get(f"{LLAMA_SWAP_BASE}/health", timeout=1.0)
            r2.raise_for_status()
            s.ok = True
        except Exception as e2:
            s.detail = str(e2 or e)[:60]
            return s
    try:
        s.n_models = len(_llama_swap_models())
        s.n_loaded = len(_llama_swap_running())
    except Exception:
        pass
    return s


def _litellm_status() -> ServiceStatus:
    s = ServiceStatus("litellm", LITELLM_BASE)
    key = _litellm_key()
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    try:
        r = httpx.get(f"{LITELLM_BASE}/health/liveliness", timeout=1.0)
        r.raise_for_status()
        s.ok = True
    except Exception as e:
        s.detail = str(e)[:60]
        return s
    try:
        models = _litellm_models()
        s.n_models = len(models)
    except Exception:
        pass
    return s


# --- logs ------------------------------------------------------------


def _llama_swap_logs(n: int = 30) -> list[LogLine]:
    try:
        out = subprocess.check_output(
            [
                "journalctl",
                "--user",
                "-u",
                "llama-swap",
                "--no-pager",
                "-n",
                str(n),
                "-o",
                "cat",
            ],
            text=True,
            timeout=3,
            stderr=subprocess.STDOUT,
        )
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return []
    return [LogLine("llama-swap", line) for line in out.splitlines() if line.strip()]


def _litellm_logs(n: int = 30) -> list[LogLine]:
    try:
        out = subprocess.check_output(
            ["podman", "logs", "--tail", str(n), "lab-litellm"],
            text=True,
            timeout=3,
            stderr=subprocess.STDOUT,
        )
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return []
    return [LogLine("litellm", line) for line in out.splitlines() if line.strip()]


_REQ_LINE_RE = re.compile(r'"\s*(GET|POST|DELETE|PUT)\s+([^\s"]+)\s+HTTP/[^"]+"\s+(\d{3})')


def parse_counters(lines: list[LogLine]) -> Counter:
    c: Counter = Counter()
    for ln in lines:
        m = _REQ_LINE_RE.search(ln.text)
        if not m:
            continue
        _method, path, status = m.groups()
        c[f"{ln.source}:status:{status[0]}xx"] += 1
        if int(status) >= 400:
            c[f"{ln.source}:errors"] += 1
        if "/v1/chat/completions" in path:
            c[f"{ln.source}:chat_completions"] += 1
        if "/v1/models" in path:
            c[f"{ln.source}:models_list"] += 1
        if "/unload" in path:
            c[f"{ln.source}:unload"] += 1
    return c


def collect(log_lines_each: int = 50) -> ProxySnapshot:
    snap = ProxySnapshot()
    snap.llama_swap = _llama_swap_status()
    snap.litellm = _litellm_status()
    snap.models = _llama_swap_models() + _litellm_models()
    snap.logs = _llama_swap_logs(log_lines_each) + _litellm_logs(log_lines_each)
    # Keep newest N combined
    snap.logs = snap.logs[-log_lines_each * 2 :]
    snap.counters = parse_counters(snap.logs)
    return snap
