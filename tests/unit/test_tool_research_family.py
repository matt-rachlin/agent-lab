"""Unit tests for the 6 research-family FastMCP tool servers added per
F-025 P10.1: web_search, arxiv_search, github_search, fetch_url, quote,
link_check.

We exercise each ``@mcp.tool()``-decorated function directly (the FastMCP
stdio wiring is shared and covered by `test_tool_http_fetch.py`); the
SSRF guard helper lives in `_safe_http.py` and is tested via the tools'
public surface.
"""

from __future__ import annotations

import json
import subprocess
from typing import Any
from unittest.mock import patch

import httpx
import pytest

from lab.agent.tools import (
    TOOL_SERVERS,
)
from lab.agent.tools import (
    arxiv_search as arxiv_mod,
)
from lab.agent.tools import (
    fetch_url as fetch_mod,
)
from lab.agent.tools import (
    github_search as github_mod,
)
from lab.agent.tools import (
    link_check as link_mod,
)
from lab.agent.tools import (
    quote as quote_mod,
)
from lab.agent.tools import (
    web_search as web_mod,
)
from lab.agent.tools._safe_http import is_public_host, safe_get, safe_head

# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------


def test_all_six_servers_registered() -> None:
    """Each new server module must be in TOOL_SERVERS so
    `discover_tool_schemas()` picks it up."""
    for name in (
        "web_search",
        "arxiv_search",
        "github_search",
        "fetch_url",
        "quote",
        "link_check",
    ):
        assert name in TOOL_SERVERS, f"{name} missing from TOOL_SERVERS"
        assert TOOL_SERVERS[name] == f"lab.agent.tools.{name}"


# ---------------------------------------------------------------------------
# _safe_http
# ---------------------------------------------------------------------------


def test_is_public_host_rejects_loopback() -> None:
    assert is_public_host("localhost") is False


def test_is_public_host_rejects_private_range() -> None:
    # 192.168.0.1 → private range (RFC 1918).
    with patch("socket.getaddrinfo") as ga:
        ga.return_value = [(0, 0, 0, "", ("192.168.0.1", 0))]
        assert is_public_host("internal.lab") is False


def test_is_public_host_accepts_public() -> None:
    with patch("socket.getaddrinfo") as ga:
        ga.return_value = [(0, 0, 0, "", ("8.8.8.8", 0))]
        assert is_public_host("dns.google") is True


def test_safe_get_rejects_non_http_scheme() -> None:
    with pytest.raises(ValueError, match="blocked url"):
        safe_get("file:///etc/passwd")


def test_safe_get_rejects_loopback() -> None:
    with pytest.raises(ValueError, match="blocked url"):
        safe_get("http://localhost:8080/x")


class _FakeHttpClient:
    """Stand-in for `httpx.Client` used by `_safe_http` after the SSRF-redirect
    hardening (safe_head/safe_get now drive `httpx.Client().request`, not the
    module-level `httpx.head`/`httpx.get`)."""

    def __init__(self, by_method: dict[str, Any], **_kw: Any) -> None:
        self._by_method = by_method

    def __enter__(self) -> _FakeHttpClient:
        return self

    def __exit__(self, *_a: object) -> None:
        return None

    def request(self, method: str, url: str) -> httpx.Response:
        outcome = self._by_method[method]
        if isinstance(outcome, Exception):
            raise outcome
        return httpx.Response(outcome, request=httpx.Request(method, url))


def _patch_client(monkeypatch: pytest.MonkeyPatch, by_method: dict[str, Any]) -> None:
    monkeypatch.setattr(
        "lab.agent.tools._safe_http.httpx.Client",
        lambda **kw: _FakeHttpClient(by_method, **kw),
    )


def test_safe_head_returns_alive_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    with patch("lab.agent.tools._safe_http.is_public_host", return_value=True):
        _patch_client(monkeypatch, {"HEAD": 200})
        out = safe_head("https://example.com/")
    assert out["alive"] is True
    assert out["status"] == 200
    assert out["error"] is None


def test_safe_head_falls_back_to_get_on_405(monkeypatch: pytest.MonkeyPatch) -> None:
    """Some servers refuse HEAD; safe_head must retry with GET."""
    with patch("lab.agent.tools._safe_http.is_public_host", return_value=True):
        _patch_client(monkeypatch, {"HEAD": 405, "GET": 200})
        out = safe_head("https://example.com/")
    assert out["alive"] is True
    assert out["status"] == 200


def test_safe_head_captures_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    with patch("lab.agent.tools._safe_http.is_public_host", return_value=True):
        _patch_client(monkeypatch, {"HEAD": httpx.ConnectError("connection refused")})
        out = safe_head("https://example.com/")
    assert out["alive"] is False
    assert "connection refused" in (out["error"] or "")


# ---------------------------------------------------------------------------
# fetch_url
# ---------------------------------------------------------------------------


def test_fetch_url_returns_extracted_text(monkeypatch: pytest.MonkeyPatch) -> None:
    req = httpx.Request("GET", "https://example.com/x")
    resp = httpx.Response(
        200,
        request=req,
        content=b"<html><body><p>Hello world</p></body></html>",
        headers={"content-type": "text/html"},
    )
    monkeypatch.setattr(fetch_mod, "safe_get", lambda url: resp)
    out = fetch_mod.fetch_url("https://example.com/x")
    assert out["status"] == 200
    assert "Hello" in out["text"]
    assert out["error"] is None


def test_fetch_url_returns_error_on_ssrf(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_url: str) -> httpx.Response:
        raise ValueError("blocked url")

    monkeypatch.setattr(fetch_mod, "safe_get", boom)
    out = fetch_mod.fetch_url("http://localhost/x")
    assert out["status"] == 0
    assert "blocked" in (out["error"] or "")
    assert out["text"] == ""


def test_fetch_url_caps_text_at_8000_chars(monkeypatch: pytest.MonkeyPatch) -> None:
    big = "x" * 20000
    req = httpx.Request("GET", "https://example.com/big")
    resp = httpx.Response(200, request=req, content=big.encode())
    monkeypatch.setattr(fetch_mod, "safe_get", lambda url: resp)
    out = fetch_mod.fetch_url("https://example.com/big")
    assert len(out["text"]) <= fetch_mod.MAX_TEXT_CHARS


# ---------------------------------------------------------------------------
# link_check
# ---------------------------------------------------------------------------


def test_link_check_delegates_to_safe_head(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        link_mod,
        "safe_head",
        lambda url: {"status": 200, "alive": True, "error": None, "final_url": url},
    )
    out = link_mod.link_check("https://example.com/")
    assert out["alive"] is True
    assert out["status"] == 200


# ---------------------------------------------------------------------------
# web_search
# ---------------------------------------------------------------------------


def test_web_search_returns_capped_results(monkeypatch: pytest.MonkeyPatch) -> None:
    req = httpx.Request("GET", "http://localhost:8888/search")
    payload = {
        "results": [
            {"title": f"r{i}", "url": f"https://e.x/{i}", "content": f"snippet {i}"}
            for i in range(15)
        ]
    }
    resp = httpx.Response(200, request=req, content=json.dumps(payload).encode())
    monkeypatch.setattr(web_mod.httpx, "get", lambda *a, **kw: resp)
    out = web_mod.web_search("test", max_results=5)
    assert len(out) == 5
    assert out[0]["title"] == "r0"
    assert out[0]["url"] == "https://e.x/0"


def test_web_search_falls_back_to_general_for_unknown_category(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_get(*_a: Any, **kw: Any) -> httpx.Response:
        captured.update(kw.get("params") or {})
        return httpx.Response(
            200,
            request=httpx.Request("GET", "http://x/"),
            content=b'{"results": []}',
        )

    monkeypatch.setattr(web_mod.httpx, "get", fake_get)
    web_mod.web_search("q", categories="bogus")
    assert captured.get("categories") == "general"


def test_web_search_error_path_returns_single_item(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: Any, **_kw: Any) -> httpx.Response:
        raise httpx.ConnectError("down")

    monkeypatch.setattr(web_mod.httpx, "get", boom)
    out = web_mod.web_search("q")
    assert len(out) == 1
    assert "down" in (out[0].get("error") or "")


# ---------------------------------------------------------------------------
# arxiv_search
# ---------------------------------------------------------------------------


_ARXIV_FEED = """\
<feed>
  <entry>
    <id>http://arxiv.org/abs/1234.5678</id>
    <title>Attention Is All You Need</title>
    <summary>We propose a new simple network architecture.</summary>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2345.6789</id>
    <title>BERT</title>
    <summary>Bidirectional encoder representations.</summary>
  </entry>
</feed>
"""


def test_arxiv_search_parses_feed(monkeypatch: pytest.MonkeyPatch) -> None:
    req = httpx.Request("GET", "http://export.arxiv.org/api/query")
    resp = httpx.Response(200, request=req, content=_ARXIV_FEED.encode())
    monkeypatch.setattr(arxiv_mod, "safe_get", lambda *_a, **_kw: resp)
    out = arxiv_mod.arxiv_search("attention", max_results=5)
    assert len(out) == 2
    assert out[0]["title"] == "Attention Is All You Need"
    assert "1234.5678" in out[0]["url"]
    assert "simple network" in out[0]["summary"]


def test_arxiv_search_error_path(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: Any, **_kw: Any) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    monkeypatch.setattr(arxiv_mod, "safe_get", boom)
    out = arxiv_mod.arxiv_search("x")
    assert len(out) == 1
    assert "slow" in (out[0].get("error") or "")


# ---------------------------------------------------------------------------
# github_search
# ---------------------------------------------------------------------------


def test_github_search_parses_gh_json(monkeypatch: pytest.MonkeyPatch) -> None:
    body = json.dumps(
        [
            {"fullName": "torvalds/linux", "url": "https://x", "description": "kernel"},
        ]
    )

    def fake_run(*_a: Any, **_kw: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=[], returncode=0, stdout=body, stderr="")

    monkeypatch.setattr(github_mod.subprocess, "run", fake_run)
    out = github_mod.github_search("linux")
    assert len(out) == 1
    assert out[0]["fullName"] == "torvalds/linux"


def test_github_search_returns_error_on_nonzero_exit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_run(*_a: Any, **_kw: Any) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="rate limited")

    monkeypatch.setattr(github_mod.subprocess, "run", fake_run)
    out = github_mod.github_search("x")
    assert len(out) == 1
    assert "rate limited" in (out[0].get("error") or "")


def test_github_search_handles_oserror(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*_a: Any, **_kw: Any) -> Any:
        raise FileNotFoundError("gh not found")

    monkeypatch.setattr(github_mod.subprocess, "run", boom)
    out = github_mod.github_search("x")
    assert "gh not found" in (out[0].get("error") or "")


# ---------------------------------------------------------------------------
# quote
# ---------------------------------------------------------------------------


def test_quote_finds_substring_case_insensitive(monkeypatch: pytest.MonkeyPatch) -> None:
    req = httpx.Request("GET", "https://example.com/x")
    body = "<html><body><p>The Transformer architecture is fast.</p></body></html>"
    resp = httpx.Response(200, request=req, content=body.encode())
    monkeypatch.setattr(quote_mod, "safe_get", lambda url: resp)
    out = quote_mod.quote("https://example.com/x", "transformer architecture")
    assert out["found"] is True
    assert out["match_index"] >= 0
    assert "transformer architecture" in out["context"]
    assert out["status"] == 200


def test_quote_missing_substring_returns_false(monkeypatch: pytest.MonkeyPatch) -> None:
    req = httpx.Request("GET", "https://example.com/x")
    resp = httpx.Response(200, request=req, content=b"<p>nothing here</p>")
    monkeypatch.setattr(quote_mod, "safe_get", lambda url: resp)
    out = quote_mod.quote("https://example.com/x", "zoological gardens")
    assert out["found"] is False
    assert out["match_index"] == -1
    assert out["status"] == 200


def test_quote_normalizes_whitespace(monkeypatch: pytest.MonkeyPatch) -> None:
    """An HTML page may emit '<p>a   b</p>' but the substring search should
    still find 'a b'. Whitespace normalisation is what makes the match
    robust to HTML reformatting."""
    req = httpx.Request("GET", "https://example.com/x")
    resp = httpx.Response(200, request=req, content=b"<p>a   b   c</p>")
    monkeypatch.setattr(quote_mod, "safe_get", lambda url: resp)
    out = quote_mod.quote("https://example.com/x", "a b c")
    assert out["found"] is True


def test_quote_empty_substring_short_circuits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Empty substring is a caller error — refuse without fetching."""
    called = {"n": 0}

    def fake_get(_url: str) -> httpx.Response:
        called["n"] += 1
        return httpx.Response(200, request=httpx.Request("GET", _url))

    monkeypatch.setattr(quote_mod, "safe_get", fake_get)
    out = quote_mod.quote("https://example.com/x", "   ")
    assert out["found"] is False
    assert "empty substring" in (out["error"] or "")
    assert called["n"] == 0


def test_quote_fetch_error_propagates(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(_url: str) -> httpx.Response:
        raise ValueError("blocked url")

    monkeypatch.setattr(quote_mod, "safe_get", boom)
    out = quote_mod.quote("http://localhost/x", "x")
    assert out["found"] is False
    assert "blocked" in (out["error"] or "")
