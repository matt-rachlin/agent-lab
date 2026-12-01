"""Read helpers over the lab's infra state (Phase 3: fleet infra endpoints).

GPU/models, the container fleet detail, the service x consumer health matrix, and
the network/forwarder topology. All read-only + defensive (a down probe → a
degraded shape, never a raised request). Container *stop* is a control action in
``rest.py``; this module only observes.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any


def _run(argv: list[str], timeout: int = 10) -> tuple[int, str, str]:
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
        return p.returncode, p.stdout, p.stderr
    except Exception as exc:
        return 1, "", str(exc)


def _podman_bin() -> str:
    for cand in ("/usr/bin/podman", "podman"):
        if cand == "podman" or Path(cand).exists():
            return cand
    return "podman"


#: A container name must match this to reach any podman argv. Excludes leading
#: `-` (so a name can never be parsed as a flag like `--all`/`--latest`, which
#: on `stop` would hit every container) and anything exotic. Not shell injection
#: (argv is a list, no shell) — this closes podman FLAG injection.
_VALID_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


def _safe_name(name: str) -> bool:
    return bool(_VALID_NAME.match(name))


# --------------------------------------------------------------------------- #
# GPU + model serving (spec §5 D5)
# --------------------------------------------------------------------------- #
def gpu_console() -> dict[str, Any]:
    from lab.platform.gpu_probe import gpu_state_summary

    try:
        summary = gpu_state_summary()
    except Exception:
        summary = {}
    # nvidia-smi live line (util/temp/power) — best-effort.
    rc, out, _ = _run(
        [
            "nvidia-smi",
            "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
            "--format=csv,noheader,nounits",
        ]
    )
    smi: dict[str, Any] = {}
    if rc == 0 and out.strip():
        parts = [p.strip() for p in out.strip().splitlines()[0].split(",")]
        if len(parts) >= 5:
            smi = {
                "util_pct": _num(parts[0]),
                "mem_used_mb": _num(parts[1]),
                "mem_total_mb": _num(parts[2]),
                "temp_c": _num(parts[3]),
                "power_w": _num(parts[4]),
            }
    return {"summary": summary, "smi": smi}


def _num(s: str) -> float | None:
    try:
        return float(s)
    except Exception:
        return None


def model_catalog() -> dict[str, Any]:
    """Cross-source loaded/servable model view (ollama + llama-swap + litellm)."""
    catalog: dict[str, Any] = {
        "ollama_loaded": [],
        "ollama_tags": [],
        "llama_swap": [],
        "litellm": [],
    }
    # ollama loaded + tags
    import httpx

    ollama = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
    with _suppress():
        r = httpx.get(f"{ollama}/api/ps", timeout=3)
        catalog["ollama_loaded"] = [m.get("name") for m in r.json().get("models", [])]
    with _suppress():
        r = httpx.get(f"{ollama}/api/tags", timeout=3)
        catalog["ollama_tags"] = [m.get("name") for m in r.json().get("models", [])]
    # llama-swap running
    with _suppress():
        r = httpx.get("http://127.0.0.1:8080/v1/models", timeout=3)
        catalog["llama_swap"] = [m.get("id") for m in r.json().get("data", [])]
    # litellm servable routes. Prefer the LIVE list (needs the master key); the
    # column was previously ALWAYS empty because it was initialized to [] and
    # never fetched. Fall back to the configured route names so the column is
    # populated even when the server has no litellm key (the common case).
    litellm_url = os.environ.get("LITELLM_HOST", "http://127.0.0.1:14000")
    key = os.environ.get("LITELLM_MASTER_KEY") or os.environ.get("LITELLM_API_KEY")
    if key:
        with _suppress():
            r = httpx.get(
                f"{litellm_url}/v1/models",
                timeout=3,
                headers={"Authorization": f"Bearer {key}"},
            )
            catalog["litellm"] = [m.get("id") for m in r.json().get("data", [])]
    if not catalog["litellm"]:
        catalog["litellm"] = _litellm_configured_routes()
    return catalog


def _litellm_configured_routes() -> list[str]:
    """The model_name routes litellm is configured to serve (key-free fallback)."""
    try:
        import yaml

        from lab.core.settings import get_settings

        cfg = get_settings().code_root / "conf" / "serving" / "litellm-config.yaml"
        data = yaml.safe_load(cfg.read_text())
        return [
            str(m["model_name"])
            for m in data.get("model_list", [])
            if isinstance(m, dict) and m.get("model_name")
        ]
    except Exception:
        return []


# --------------------------------------------------------------------------- #
# Container fleet detail (spec §5 D1)
# --------------------------------------------------------------------------- #
def container_detail(name: str) -> dict[str, Any]:
    if not _safe_name(name):
        return {"name": name, "found": False, "error": "invalid container name"}
    rc, out, err = _run([_podman_bin(), "inspect", "--", name])
    if rc != 0:
        return {"name": name, "found": False, "error": err[:200]}
    try:
        data = json.loads(out)[0]
    except Exception:
        return {"name": name, "found": False, "error": "inspect parse failed"}
    cfg = data.get("Config", {})
    host = data.get("HostConfig", {})
    mounts = [
        {
            "source": m.get("Source"),
            "target": m.get("Destination"),
            "rw": m.get("RW"),
            "mode": m.get("Mode"),
        }
        for m in data.get("Mounts", [])
    ]
    # env: NAMES + presence only (never values — secrets hygiene, spec §6.6).
    env_names = sorted(e.split("=", 1)[0] for e in cfg.get("Env", []) if "=" in e)
    return {
        "name": name,
        "found": True,
        "image": cfg.get("Image") or data.get("ImageName"),
        "state": data.get("State", {}).get("Status"),
        "started_at": data.get("State", {}).get("StartedAt"),
        "networks": list((data.get("NetworkSettings", {}).get("Networks") or {}).keys()),
        "mounts": mounts,
        "env_names": env_names,
        "memory_limit": host.get("Memory"),
        "runtime": host.get("Runtime"),
    }


def container_logs(name: str, *, tail: int = 200) -> dict[str, Any]:
    if not _safe_name(name):
        return {"name": name, "lines": [], "error": "invalid container name"}
    rc, out, err = _run([_podman_bin(), "logs", "--tail", str(tail), "--", name], timeout=8)
    if rc != 0 and not out:
        return {"name": name, "lines": [], "error": err[:200]}
    return {"name": name, "lines": (out + err).splitlines()[-tail:]}


# --------------------------------------------------------------------------- #
# Service health — a service x consumer matrix (spec §5 D8)
# --------------------------------------------------------------------------- #
_SERVICES: list[dict[str, Any]] = [
    {"name": "postgres-lab", "kind": "pg", "probe": "pg"},
    {"name": "valkey-host", "kind": "valkey", "probe": "valkey"},
    {
        "name": "litellm :14000",
        "kind": "http",
        "probe": "http",
        "url": "http://127.0.0.1:14000/health/liveliness",
    },
    {
        "name": "mlflow :5050",
        "kind": "http",
        "probe": "http",
        "url": "http://127.0.0.1:5050/health",
    },
    {
        "name": "ollama :11434",
        "kind": "http",
        "probe": "http",
        "url": "http://127.0.0.1:11434/api/version",
    },
    {
        "name": "llama-swap :8080",
        "kind": "http",
        "probe": "http",
        "url": "http://127.0.0.1:8080/v1/models",
    },
    {
        "name": "searxng :8888",
        "kind": "http",
        "probe": "http",
        "url": "http://127.0.0.1:8888/",
    },
]


def service_health() -> list[dict[str, Any]]:
    import httpx

    out: list[dict[str, Any]] = []
    for svc in _SERVICES:
        state = "unknown"
        detail = ""
        if svc["probe"] == "http":
            with _suppress():
                r = httpx.get(svc["url"], timeout=3)
                state = "up" if r.status_code < 500 else "degraded"
                detail = f"HTTP {r.status_code}"
            if state == "unknown":
                state = "down"
                detail = "unreachable"
        elif svc["probe"] == "pg":
            import psycopg

            try:
                with psycopg.connect(
                    os.environ.get("LAB_PG_DSN", "postgresql:///lab"), connect_timeout=3
                ):
                    state = "up"
            except Exception as exc:
                state, detail = "down", str(exc)[:80]
        elif svc["probe"] == "valkey":
            with _suppress():
                import redis

                url = os.environ.get("LAB_REDIS_URL") or "redis://127.0.0.1:6379/0"
                redis.Redis.from_url(url, socket_timeout=3).ping()
                state = "up"
            if state == "unknown":
                state, detail = "down", "unreachable"
        out.append({"name": svc["name"], "kind": svc["kind"], "state": state, "detail": detail})
    return out


# --------------------------------------------------------------------------- #
# Network topology (spec §5 D3)
# --------------------------------------------------------------------------- #
def network_topology() -> dict[str, Any]:
    rc, out, _ = _run([_podman_bin(), "network", "ls", "--format", "json"])
    networks: list[dict[str, Any]] = []
    if rc == 0:
        try:
            for n in json.loads(out):
                networks.append(
                    {
                        "name": n.get("Name") or n.get("name"),
                        "driver": n.get("Driver") or n.get("driver"),
                        "internal": n.get("Internal") or n.get("internal", False),
                    }
                )
        except Exception:  # noqa: S110 — network ls parse best-effort
            pass
    # forwarders: known socat sidecars (from the compose stack) → host targets.
    # Stamp each with its LIVE running state (from `podman ps`) rather than
    # presenting the static list as if it were probed — a stopped forwarder must
    # not read as healthy in a health view.
    running: set[str] = set()
    prc, pout, _ = _run([_podman_bin(), "ps", "--format", "{{.Names}}"])
    if prc == 0:
        running = {line.strip() for line in pout.splitlines() if line.strip()}
    known = [
        {"name": "lab-pg", "target": "tailnet:5432 (host postgres)"},
        {"name": "lab-mlflow", "target": ":5050"},
        {"name": "lab-ollama", "target": ":11434"},
        {"name": "lab-minicheck", "target": ":8765"},
        {"name": "lab-litellm-hostfwd", "target": ":14000 → litellm:4000"},
    ]
    forwarders = [{**f, "running": f["name"] in running} for f in known]
    return {
        "networks": networks,
        "forwarders": forwarders,
        "egress_proxy": "lab-web-egress (Squid, allowlist)",
    }


def _suppress() -> Any:
    import contextlib

    return contextlib.suppress(Exception)


def stop_container(name: str) -> dict[str, Any]:
    """Verified stop (spec §5 D1): podman stop, then confirm it's no longer running."""
    if not _safe_name(name):
        return {"ok": False, "confirmed_stopped": False, "detail": "invalid container name"}
    rc, _out, err = _run([_podman_bin(), "stop", "--time", "20", "--", name], timeout=40)
    detail = container_detail(name)
    existed = bool(detail.get("found"))
    gone = not str(detail.get("state", "")).lower().startswith("running")
    # "Confirmed stopped" means the stop command succeeded AND the container is
    # still visible but no longer running — not merely that an unknown name has
    # no state. A name that never existed can't be "confirmed stopped".
    confirmed = rc == 0 and existed and gone
    detail_msg = err or ("" if existed else "no such container")
    return {"ok": rc == 0, "confirmed_stopped": confirmed, "detail": detail_msg[:200]}
