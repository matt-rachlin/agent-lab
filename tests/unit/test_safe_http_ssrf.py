"""SSRF redirect-revalidation tests for `lab.agent.tools._safe_http`.

2026-07-10 security review finding 2: `safe_get`/`safe_head` validated only the
initial host then followed redirects blindly, so a public URL could 302 to
`http://127.0.0.1:4000` (LiteLLM master-key endpoint) or a link-local metadata
address. These tests mock httpx entirely (no network) and assert that a
public->loopback redirect is refused and never requested.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.agent.tools import _safe_http

# Hosts we treat as non-public for the purposes of these tests. The real
# `is_public_host` would reject these too (loopback / link-local), but we stub
# it so the tests never touch DNS.
_NON_PUBLIC = {"127.0.0.1", "169.254.169.254", "localhost"}


class _FakeResp:
    def __init__(self, status_code: int, headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self.headers = headers or {}
        self.url = ""


class _FakeClient:
    """Stand-in for `httpx.Client` that replays queued responses per URL."""

    def __init__(self, responses: dict[str, _FakeResp], **_: Any) -> None:
        self._responses = responses
        self.requested: list[tuple[str, str]] = []

    def __enter__(self) -> _FakeClient:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def request(self, method: str, url: str) -> _FakeResp:
        self.requested.append((method, url))
        resp = self._responses[url]
        resp.url = url
        return resp


@pytest.fixture(autouse=True)
def _stub_public_host(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_is_public(host: str) -> bool:
        return host not in _NON_PUBLIC

    monkeypatch.setattr(_safe_http, "is_public_host", fake_is_public)


def _install_client(
    monkeypatch: pytest.MonkeyPatch, responses: dict[str, _FakeResp]
) -> list[_FakeClient]:
    created: list[_FakeClient] = []

    def factory(**kwargs: Any) -> _FakeClient:
        c = _FakeClient(responses, **kwargs)
        created.append(c)
        return c

    monkeypatch.setattr(_safe_http.httpx, "Client", factory)
    return created


def test_safe_get_refuses_redirect_to_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = {
        "http://public.example/": _FakeResp(302, {"location": "http://127.0.0.1:4000/v1/models"}),
    }
    created = _install_client(monkeypatch, responses)

    with pytest.raises(ValueError, match="blocked url"):
        _safe_http.safe_get("http://public.example/")

    # The loopback target must never have been requested.
    requested_urls = [u for c in created for _m, u in c.requested]
    assert "http://127.0.0.1:4000/v1/models" not in requested_urls


def test_safe_get_follows_public_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = {
        "http://public.example/": _FakeResp(302, {"location": "http://other.example/final"}),
        "http://other.example/final": _FakeResp(200),
    }
    _install_client(monkeypatch, responses)

    resp = _safe_http.safe_get("http://public.example/")
    assert resp.status_code == 200
    assert resp.url == "http://other.example/final"


def test_safe_get_caps_redirect_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    # A chain longer than _MAX_REDIRECTS between public hosts must be refused.
    responses: dict[str, _FakeResp] = {}
    for i in range(_safe_http._MAX_REDIRECTS + 2):
        responses[f"http://h{i}.example/"] = _FakeResp(
            302, {"location": f"http://h{i + 1}.example/"}
        )
    _install_client(monkeypatch, responses)

    with pytest.raises(ValueError, match="too many redirects"):
        _safe_http.safe_get("http://h0.example/")


def test_safe_head_refuses_redirect_to_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = {
        "http://public.example/": _FakeResp(
            301, {"location": "http://169.254.169.254/latest/meta-data/"}
        ),
    }
    created = _install_client(monkeypatch, responses)

    out = _safe_http.safe_head("http://public.example/")
    assert out["alive"] is False
    assert out["status"] == 0
    requested_urls = [u for c in created for _m, u in c.requested]
    assert "http://169.254.169.254/latest/meta-data/" not in requested_urls


class _MethodAwareClient:
    """Fake client keyed by (method, url) so HEAD/GET can differ."""

    def __init__(self, responses: dict[tuple[str, str], _FakeResp], **_: Any) -> None:
        self._responses = responses
        self.requested: list[tuple[str, str]] = []

    def __enter__(self) -> _MethodAwareClient:
        return self

    def __exit__(self, *_: object) -> None:
        return None

    def request(self, method: str, url: str) -> _FakeResp:
        self.requested.append((method, url))
        resp = self._responses[(method, url)]
        resp.url = url
        return resp


def test_safe_head_head_405_falls_back_to_get(monkeypatch: pytest.MonkeyPatch) -> None:
    responses = {
        ("HEAD", "http://public.example/"): _FakeResp(405),
        ("GET", "http://public.example/"): _FakeResp(200),
    }
    created: list[_MethodAwareClient] = []

    def factory(**kwargs: Any) -> _MethodAwareClient:
        c = _MethodAwareClient(responses, **kwargs)
        created.append(c)
        return c

    monkeypatch.setattr(_safe_http.httpx, "Client", factory)

    out = _safe_http.safe_head("http://public.example/")
    assert out["status"] == 200
    assert out["alive"] is True
    methods = [m for c in created for m, _u in c.requested]
    assert methods == ["HEAD", "GET"]
