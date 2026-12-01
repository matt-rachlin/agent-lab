"""Unit tests for the thin MLflow REST helper (mlflow_client.py).

Mocks httpx at the module boundary and asserts URL construction (env-var vs
explicit tracking_uri), that raise_for_status is honored, and that the decoded
JSON body is returned.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from lab.observability import mlflow_client as mc


class _FakeResp:
    def __init__(self, payload: dict[str, Any], *, raise_exc: Exception | None = None) -> None:
        self._payload = payload
        self._raise = raise_exc

    def raise_for_status(self) -> None:
        if self._raise is not None:
            raise self._raise

    def json(self) -> dict[str, Any]:
        return self._payload


def test_configured_uri_env_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://host:9999")
    assert mc._configured_tracking_uri() == "http://host:9999"
    monkeypatch.delenv("MLFLOW_TRACKING_URI", raising=False)
    assert mc._configured_tracking_uri() == mc.DEFAULT_MLFLOW_URI


def test_post_json_builds_url_and_returns_body(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_post(url: str, **kwargs: Any) -> _FakeResp:
        seen["url"] = url
        seen["json"] = kwargs["json"]
        return _FakeResp({"experiment_id": "7"})

    monkeypatch.setattr(mc.httpx, "post", fake_post)
    out = mc.post_json(
        "/api/2.0/mlflow/experiments/create",
        {"name": "exp"},
        tracking_uri="http://tracker:5050",
    )
    assert out == {"experiment_id": "7"}
    assert seen["url"] == "http://tracker:5050/api/2.0/mlflow/experiments/create"
    assert seen["json"] == {"name": "exp"}


def test_get_json_uses_configured_uri(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://env-host:5050")
    seen: dict[str, Any] = {}

    def fake_get(url: str, **kwargs: Any) -> _FakeResp:
        seen["url"] = url
        seen["params"] = kwargs["params"]
        return _FakeResp({"runs": []})

    monkeypatch.setattr(mc.httpx, "get", fake_get)
    out = mc.get_json("/api/2.0/mlflow/runs/search", {"max_results": 1})
    assert out == {"runs": []}
    assert seen["url"] == "http://env-host:5050/api/2.0/mlflow/runs/search"
    assert seen["params"] == {"max_results": 1}


def test_post_json_propagates_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    err = httpx.HTTPStatusError("500", request=None, response=None)  # type: ignore[arg-type]
    monkeypatch.setattr(mc.httpx, "post", lambda *a, **k: _FakeResp({}, raise_exc=err))
    with pytest.raises(httpx.HTTPStatusError):
        mc.post_json("/x", {}, tracking_uri="http://t")
