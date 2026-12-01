"""Verifier tools (EXP-018, ADR-014): `quote` + `link_check`.

`quote` is strictly READ-ONLY — it operates on the researcher's already-fetched
`tool_results` (bound via closure), never the network. `link_check` does a
single HEAD/GET for liveness (`external_read`). Together they let the verifier
audit the researcher's grounded citations without doing any new research.

The closure-factory pattern (`verification_tools(researcher_output)`) mirrors
`lab.bodies.analyst.build_tools(slug, cursor_factory)` — it binds the
researcher's data into each tool's impl rather than threading it through a new
`run_agent` context parameter. Tool impls keep the kwargs-only model signature
the runtime expects.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse

import httpx

from lab.platform.agent_runtime import Tool

#: HTTP status codes treated as "URL resolves" by `link_check` and as
#: "fetch succeeded" by the researcher's `fetch_url` shape. Aligned with
#: `lab.bodies.synthesizer.synthesizer._FETCH_OK` so both bodies agree
#: what "grounded" means.
_FETCH_OK = frozenset({200, 301, 302, 303, 307, 308})

_UA = "Mozilla/5.0 (compatible; lab-verifier/0.1)"

#: Number of characters of surrounding context to include in a successful
#: `quote` result's `page_excerpt`. Keeps tool outputs bounded.
_EXCERPT_CONTEXT = 120


def _is_public_host(host: str) -> bool:
    """SSRF guard mirroring `lab.bodies.scout.tools._is_public_host`.

    Returns True only when every resolved address for ``host`` is a public
    unicast IP. Private/loopback/link-local/reserved/multicast/unspecified
    addresses all return False. An empty resolution set is treated as not-
    public (refuse rather than guess).
    """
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
    return bool(infos)


def _find_fetched_page(
    researcher_tool_results: list[dict[str, Any]], url: str
) -> dict[str, Any] | None:
    """Return the most recent successful fetch_url result dict for `url`, or None.

    "Successful" = status code in `_FETCH_OK`. Iterates newest-first so the
    latest fetch wins if the researcher fetched the same URL twice.
    """
    for entry in reversed(researcher_tool_results):
        if entry.get("name") != "fetch_url":
            continue
        if ((entry.get("args") or {}).get("url") or "") != url:
            continue
        result = entry.get("result")
        if not isinstance(result, dict):
            continue
        if result.get("status") not in _FETCH_OK:
            continue
        return result
    return None


def _quote_against(
    researcher_tool_results: list[dict[str, Any]], url: str, substring: str
) -> dict[str, Any]:
    """Verify that `substring` literally appears in the cached fetch for `url`.

    Returns:
        {ok: True,  page_excerpt: str, error: None}     — substring found
        {ok: False, page_excerpt: "",  error: <reason>} — not found / no page

    Match is case-insensitive (research questions and source pages often differ
    in case for the same term). The returned excerpt is the substring plus
    `_EXCERPT_CONTEXT` characters of surrounding context, clipped to page
    bounds.
    """
    if not url or not substring:
        return {"ok": False, "page_excerpt": "", "error": "url and substring required"}
    page = _find_fetched_page(researcher_tool_results, url)
    if page is None:
        return {
            "ok": False,
            "page_excerpt": "",
            "error": "url not in researcher tool_results (or fetch failed)",
        }
    text = page.get("text") or ""
    if not isinstance(text, str) or not text:
        return {"ok": False, "page_excerpt": "", "error": "fetched page has no extracted text"}
    needle = substring.lower()
    haystack = text.lower()
    idx = haystack.find(needle)
    if idx < 0:
        return {
            "ok": False,
            "page_excerpt": "",
            "error": "substring not in fetched page text",
        }
    lo = max(0, idx - _EXCERPT_CONTEXT)
    hi = min(len(text), idx + len(substring) + _EXCERPT_CONTEXT)
    return {"ok": True, "page_excerpt": text[lo:hi], "error": None}


def link_check(url: str = "") -> dict[str, Any]:
    """Re-validate that `url` still resolves. SSRF-guarded.

    A single GET with `stream=True` so the body is never downloaded — we only
    need the status line. HEAD would be cheaper but many servers return 405 on
    HEAD; GET-stream is more reliable for "does it resolve" semantics.

    Returns:
        {ok: bool, status_code: int, error: str | None}

    ok = status_code in `_FETCH_OK`. On any network/parse error, ok=False,
    status_code=0, and error carries the reason.
    """
    if not url:
        return {"ok": False, "status_code": 0, "error": "url required"}
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return {"ok": False, "status_code": 0, "error": "bad scheme or missing host"}
    if not _is_public_host(parsed.hostname):
        return {"ok": False, "status_code": 0, "error": "non-public host (SSRF blocked)"}
    try:
        with httpx.stream(
            "GET",
            url,
            follow_redirects=True,
            headers={"User-Agent": _UA},
            timeout=10.0,
        ) as resp:
            status = resp.status_code
    except (httpx.HTTPError, OSError) as exc:
        return {"ok": False, "status_code": 0, "error": str(exc)}
    return {"ok": status in _FETCH_OK, "status_code": status, "error": None}


def _make_quote_impl(
    researcher_tool_results: list[dict[str, Any]],
) -> Callable[..., dict[str, Any]]:
    """Bind `researcher_tool_results` into a `quote` impl via closure.

    The returned callable matches the runtime's tool-dispatch signature
    (kwargs-only, defensive defaults) and routes through `_quote_against`.
    """

    def quote(url: str = "", substring: str = "", **_: Any) -> dict[str, Any]:
        return _quote_against(researcher_tool_results, url, substring)

    return quote


def verification_tools(researcher_output: dict[str, Any]) -> list[Tool]:
    """Build the verifier's tool list, binding researcher's cached fetches into
    `quote` via closure. `link_check` is stateless and is reused as-is.

    `researcher_output` must include a `tool_results` list (the synthesizer's
    public return shape includes it; missing or non-list defaults to empty).
    """
    raw = researcher_output.get("tool_results")
    researcher_tool_results: list[dict[str, Any]] = list(raw) if isinstance(raw, list) else []
    return [
        Tool(
            name="quote",
            description=(
                "Verify that a substring literally appears in the researcher's "
                "already-fetched page for a given URL. Read-only (no network). "
                "Returns {ok, page_excerpt, error}."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "substring": {"type": "string"},
                },
                "required": ["url", "substring"],
            },
            impl=_make_quote_impl(researcher_tool_results),
            side_effect="read",
        ),
        Tool(
            name="link_check",
            description=(
                "Re-validate that a URL still resolves. SSRF-guarded; minimal "
                "GET-stream (no content download). Returns "
                "{ok, status_code, error}."
            ),
            parameters={
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
            impl=link_check,
            side_effect="external_read",
        ),
    ]
