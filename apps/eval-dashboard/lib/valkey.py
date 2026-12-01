"""Best-effort Valkey access shared by dashboard pages and health checks."""

from __future__ import annotations

import os
import socket
from urllib.parse import urlparse


def _url() -> str:
    return os.environ.get("LAB_REDIS_URL", "redis://localhost:6379/0")


def _endpoint(url: str) -> tuple[str, int]:
    """Parse a Redis URL without making redis-py a health-check dependency."""
    host = "localhost"
    port = 6379
    try:
        parsed = urlparse(url)
        if parsed.hostname:
            host = parsed.hostname
        if parsed.port:
            port = parsed.port
    except Exception:
        pass
    return host, port


def health() -> tuple[bool, str]:
    """Return TCP reachability for the configured Valkey endpoint."""
    host, port = _endpoint(_url())
    try:
        with socket.create_connection((host, port), timeout=1.0):
            return True, f"{host}:{port} reachable"
    except Exception as exc:
        return False, type(exc).__name__


def gpu_lease() -> dict[str, str | None]:
    """Read GPU lease state from Valkey, returning empty fields on failure."""
    out: dict[str, str | None] = {"holder": None, "ttl_s": None}
    try:
        import redis

        client = redis.Redis.from_url(_url(), socket_timeout=1.0)
        for key in ("lab:gpu:lease", "lab:gpu_lease", "gpu_lease"):
            holder = client.get(key)
            if holder:
                out["holder"] = holder.decode() if isinstance(holder, bytes) else str(holder)
                ttl = client.ttl(key)
                if ttl is not None and ttl >= 0:
                    out["ttl_s"] = str(ttl)
                break
    except Exception:
        pass
    return out
