"""Shared SSRF-guarded HTTP helper for the sandbox-side tool servers.

The scout side (`lab.bodies.scout.tools`) has its own version; we duplicate
the small surface here so the sandbox image doesn't have to carry the
full `lab.bodies` dependency tree. Keep this in sync with
`packages/lab-bodies/src/lab/bodies/scout/tools.py::_safe_get` when the
guard list changes.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

USER_AGENT = "Mozilla/5.0 (compatible; lab-agent/0.2)"

# Redirects are followed manually (see `_follow`) so every hop is re-validated
# against `is_public_host`. httpx's own `follow_redirects=True` only checks the
# *initial* host, letting a public URL 302 to 127.0.0.1:4000 / 169.254.169.254
# (2026-07-10 security review, finding 2). Mirrors http_fetch.py's
# `follow_redirects=False` posture.
_MAX_REDIRECTS = 5
_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})


def is_public_host(host: str) -> bool:
    """True iff every resolved IP for `host` is a public address."""
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return False
    return True


def _guard_url(url: str) -> None:
    """Raise `ValueError` unless `url` is http(s) to a public host."""
    parsed = urlparse(url)
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.hostname
        or not is_public_host(parsed.hostname)
    ):
        raise ValueError(f"blocked url (non-public host or bad scheme): {url}")


def _follow(client: httpx.Client, method: str, url: str) -> httpx.Response:
    """Issue `method url`, manually following up to `_MAX_REDIRECTS` hops.

    Every redirect target is re-validated with `is_public_host` BEFORE the
    next request, so a public entry URL cannot bounce us onto a loopback /
    link-local / private address. Assumes `client` was built with
    `follow_redirects=False`. `_guard_url` must already have passed for `url`.
    """
    current = url
    for _ in range(_MAX_REDIRECTS + 1):
        resp = client.request(method, current)
        location = resp.headers.get("location")
        if resp.status_code in _REDIRECT_CODES and location:
            current = urljoin(current, location)
            _guard_url(current)  # refuse a redirect to a non-public host
            continue
        return resp
    raise ValueError(f"too many redirects (>{_MAX_REDIRECTS}): {url}")


def safe_get(url: str, *, timeout: float = 15.0) -> httpx.Response:
    """GET `url` with SSRF guard + 15-second default timeout.

    Redirects are followed manually with per-hop re-validation. Raises
    `ValueError` on non-public hosts (initial or any redirect target) or
    non-http(s) schemes; `httpx.HTTPError` on network failure.
    """
    _guard_url(url)
    with httpx.Client(
        follow_redirects=False, headers={"User-Agent": USER_AGENT}, timeout=timeout
    ) as client:
        return _follow(client, "GET", url)


def safe_head(url: str, *, timeout: float = 5.0) -> dict[str, Any]:
    """Probe `url` with HEAD (falling back to GET on 405). Returns
    `{status, alive, error, final_url}`. Never raises.

    Redirects are followed manually with per-hop re-validation; a redirect to
    a non-public host is refused (reported as a blocked url, not followed)."""
    try:
        _guard_url(url)
    except ValueError:
        return {"status": 0, "alive": False, "error": "blocked url", "final_url": url}
    try:
        with httpx.Client(
            follow_redirects=False, headers={"User-Agent": USER_AGENT}, timeout=timeout
        ) as client:
            r = _follow(client, "HEAD", url)
            if r.status_code in (405, 501):
                r = _follow(client, "GET", str(r.url))
            return {
                "status": r.status_code,
                "alive": 200 <= r.status_code < 400,
                "error": None,
                "final_url": str(r.url),
            }
    except ValueError as exc:
        # A redirect hop pointed at a non-public host (or too many hops).
        return {"status": 0, "alive": False, "error": str(exc), "final_url": url}
    except (httpx.HTTPError, OSError) as exc:
        return {"status": 0, "alive": False, "error": str(exc), "final_url": url}


__all__ = ["USER_AGENT", "is_public_host", "safe_get", "safe_head"]
