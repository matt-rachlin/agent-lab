"""Manifest — the keystone helper.

Every run (sweep iteration, ad-hoc script, eval) captures an immutable manifest
that proves what produced the result. Without a manifest, the result does not
exist.

Usage:

    from lab.core.manifest import capture
    m = capture(extra={"config_hash": "...", "task_id": 42})
    # m.sha is the canonical id; m.payload is the full dict
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import psycopg

from lab.core.settings import get_settings


@dataclass(frozen=True)
class Manifest:
    sha: str
    payload: dict[str, Any]
    captured_at: datetime


# Partial-executable-path warnings (S607) are accepted for lab tooling that
# intentionally relies on PATH for git/nvidia-smi/uv/nvcc.


def _git_state(repo: Path) -> tuple[str, bool]:
    try:
        sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
        dirty = bool(
            subprocess.check_output(["git", "status", "--porcelain"], cwd=repo, text=True).strip()
        )
        return sha, dirty
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "unknown", True


def _uv_pip_freeze() -> tuple[str, str]:
    try:
        out = subprocess.check_output(["uv", "pip", "freeze"], text=True, stderr=subprocess.DEVNULL)
    except (subprocess.CalledProcessError, FileNotFoundError):
        try:
            out = subprocess.check_output(
                [sys.executable, "-m", "pip", "freeze"], text=True, stderr=subprocess.DEVNULL
            )
        except subprocess.CalledProcessError:
            out = ""
    sha = hashlib.sha256(out.encode()).hexdigest()
    return out, sha


def _nvidia_info() -> dict[str, str]:
    """Probe the NVIDIA driver/GPU via nvidia-smi.

    Audit P3.3 (2026-06-15 / A3 F-16): distinguishes the three failure modes
    instead of collapsing them all to "unknown".
    """
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,driver_version,memory.total,memory.free",
                "--format=csv,noheader",
            ],
            text=True,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        return {
            "gpu_name": "missing: nvidia-smi not on PATH",
            "driver_version": "missing: nvidia-smi not on PATH",
        }
    except subprocess.CalledProcessError as exc:
        msg = f"error: nvidia-smi exited {exc.returncode}"
        return {"gpu_name": msg, "driver_version": msg}
    if not out.strip():
        return {
            "gpu_name": "empty: command returned no output",
            "driver_version": "empty: command returned no output",
        }
    line = out.strip().splitlines()[0]
    parts = [p.strip() for p in line.split(",")]
    if len(parts) >= 4:
        return {
            "gpu_name": parts[0],
            "driver_version": parts[1],
            "memory_total": parts[2],
            "memory_free": parts[3],
        }
    return {
        "gpu_name": "empty: command returned no output",
        "driver_version": "empty: command returned no output",
    }


def _cuda_version() -> str:
    """Probe nvcc for the installed CUDA version.

    Audit P3.3 (2026-06-15 / A3 F-16): distinguishes missing/error/empty.
    """
    try:
        out = subprocess.check_output(["nvcc", "--version"], text=True, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        return "missing: nvcc not on PATH"
    except subprocess.CalledProcessError as exc:
        return f"error: nvcc exited {exc.returncode}"
    if not out.strip():
        return "empty: command returned no output"
    for line in out.splitlines():
        if "release" in line.lower():
            return line.strip()
    return "empty: command returned no output"


def _sha256_of_path(p: Path) -> str | None:
    """Return hex sha256 of file at ``p``, or None if it doesn't exist.

    Added by 2026-06-15 audit P3.3 — used for manifest v2 lock/config hashes.
    """
    try:
        data = p.read_bytes()
    except (FileNotFoundError, IsADirectoryError, PermissionError):
        return None
    return hashlib.sha256(data).hexdigest()


def _resolve_code_root() -> Path:
    """Best-effort resolution of the lab code root for v2 hash fields."""
    import contextlib

    with contextlib.suppress(Exception):
        settings = get_settings()
        candidate = getattr(settings, "code_root", None)
        if candidate is not None:
            return Path(candidate)
    return Path("/data/lab/code")  # audit-P3.1-fallback: Settings unavailable


def capture(
    *,
    repo: Path | None = None,
    extra: dict[str, Any] | None = None,
    persist: bool = True,
    active_sweep_yaml: Path | None = None,
    resolved_hydra_cfg: dict[str, Any] | None = None,
) -> Manifest:
    """Capture the full environment manifest for a run.

    Args:
        repo: Path to the git repo; defaults to the lab code repo.
        extra: Caller-supplied fields (config_hash, seeds, model ids, etc.).
        persist: If True, write to MinIO + insert row in `manifests` table.
        active_sweep_yaml: Optional path to the sweep YAML this run came from;
            its sha256 is captured into ``sweep_yaml_sha`` (manifest v2).
        resolved_hydra_cfg: Optional fully-resolved Hydra config dict; its
            canonical JSON sha256 is captured into ``resolved_cfg_sha`` (v2).

    Returns:
        Manifest with deterministic sha256 id.
    """
    if repo is None:
        repo = Path(__file__).resolve().parents[2]

    git_sha, git_dirty = _git_state(repo)
    deps_blob, deps_sha = _uv_pip_freeze()
    nv = _nvidia_info()
    captured_at = datetime.now(UTC)

    # Manifest v2 (2026-06-15 audit P3.3): pin lock/sweep/proxy/model-pool hashes.
    code_root = _resolve_code_root()
    lock_sha = _sha256_of_path(code_root / "uv.lock")
    sweep_yaml_sha = _sha256_of_path(active_sweep_yaml) if active_sweep_yaml else None
    if resolved_hydra_cfg is not None:
        cfg_blob = json.dumps(resolved_hydra_cfg, sort_keys=True).encode()
        resolved_cfg_sha: str | None = hashlib.sha256(cfg_blob).hexdigest()
    else:
        resolved_cfg_sha = None
    litellm_cfg_sha = _sha256_of_path(code_root / "conf" / "serving" / "litellm-config.yaml")
    llama_swap_sha = _sha256_of_path(code_root / "conf" / "serving" / "llama-swap.yaml")
    model_pool_sha = _sha256_of_path(code_root / "packages/lab-cli/src/lab/models/register.py")

    payload: dict[str, Any] = {
        "manifest_version": 2,
        "captured_at": captured_at.isoformat(),
        "git": {"sha": git_sha, "dirty": git_dirty, "repo": str(repo)},
        "python": {
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
            "executable": sys.executable,
        },
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
        },
        "deps_sha256": deps_sha,
        "lock_sha": lock_sha,
        "sweep_yaml_sha": sweep_yaml_sha,
        "resolved_cfg_sha": resolved_cfg_sha,
        "litellm_cfg_sha": litellm_cfg_sha,
        "llama_swap_sha": llama_swap_sha,
        "model_pool_sha": model_pool_sha,
        "nvidia": nv,
        "cuda_version": _cuda_version(),
        "env": {k: os.environ.get(k, "") for k in ("USER", "HOSTNAME", "SHELL")},
        "extra": extra or {},
    }

    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    sha = hashlib.sha256(canonical).hexdigest()

    if persist:
        _persist(sha, payload, deps_blob)

    return Manifest(sha=sha, payload=payload, captured_at=captured_at)


def _persist(sha: str, payload: dict[str, Any], deps_blob: str) -> None:
    """Write manifest to MinIO + Postgres `manifests` table."""
    settings = get_settings()
    s3_path = f"s3://{settings.s3_bucket}/manifests/{sha}.json"

    # Postgres insert
    with psycopg.connect(settings.pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO manifests
                (manifest_sha, s3_path, captured_at, git_sha, git_dirty,
                 python_version, deps_sha256, nvidia_driver, cuda_version,
                 gpu_name, payload)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (manifest_sha) DO NOTHING
            """,
            (
                sha,
                s3_path,
                payload["captured_at"],
                payload["git"]["sha"],
                payload["git"]["dirty"],
                payload["python"]["version"],
                payload["deps_sha256"],
                payload["nvidia"].get("driver_version"),
                payload["cuda_version"],
                payload["nvidia"].get("gpu_name"),
                json.dumps(payload),
            ),
        )

    # MinIO upload — manifest json + deps blob for re-creation
    try:
        from minio import Minio

        client = Minio(
            settings.s3_endpoint.removeprefix("http://").removeprefix("https://"),
            access_key=settings.s3_access_key,
            secret_key=settings.s3_secret_key,
            secure=settings.s3_endpoint.startswith("https://"),
        )
        from io import BytesIO

        manifest_bytes = json.dumps(payload, indent=2).encode()
        client.put_object(
            settings.s3_bucket,
            f"manifests/{sha}.json",
            BytesIO(manifest_bytes),
            length=len(manifest_bytes),
            content_type="application/json",
        )
        deps_bytes = deps_blob.encode()
        client.put_object(
            settings.s3_bucket,
            f"manifests/{sha}.deps.txt",
            BytesIO(deps_bytes),
            length=len(deps_bytes),
            content_type="text/plain",
        )
    except Exception as exc:
        # MinIO not yet up is OK during bootstrap — postgres row is the source of truth
        print(f"[manifest] minio upload skipped: {exc}", file=sys.stderr)


def main() -> None:
    """`uv run python -m lab.manifest --test` — capture a manifest and print summary."""
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--no-persist", action="store_true")
    args = parser.parse_args()

    m = capture(persist=not args.no_persist)
    print(f"manifest sha: {m.sha}")
    print(f"git: {m.payload['git']}")
    print(f"gpu: {m.payload['nvidia'].get('gpu_name')}")
    print(f"deps_sha256: {m.payload['deps_sha256']}")
    print(f"captured_at: {m.captured_at.isoformat()}")
    if args.test:
        # Verify it's in the DB
        with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM manifests WHERE manifest_sha = %s", (m.sha,))
            row = cur.fetchone()
            count = row[0] if row else 0
            assert count == 1, f"expected 1 row, got {count}"
            print("postgres: row found OK")


if __name__ == "__main__":
    main()
