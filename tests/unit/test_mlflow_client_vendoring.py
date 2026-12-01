"""Keep the isolated TUI MLflow helpers synchronized with the canonical copy."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from lab.observability import mlflow_client

ROOT = Path(__file__).resolve().parents[2]
CANONICAL_CLIENT = ROOT / "packages/lab-observability/src/lab/observability/mlflow_client.py"
VENDORED_CLIENTS = (
    ROOT / "apps/runs/src/lab_runs/mlflow_client.py",
    ROOT / "apps/today/src/today/mlflow_client.py",
)


def test_vendored_mlflow_clients_match_canonical_copy() -> None:
    canonical = CANONICAL_CLIENT.read_bytes()
    for vendored in VENDORED_CLIENTS:
        assert vendored.read_bytes() == canonical, vendored


def test_post_json_uses_configured_tracking_uri(monkeypatch: Any) -> None:
    calls: dict[str, Any] = {}

    class Response:
        def raise_for_status(self) -> None:
            pass

        def json(self) -> dict[str, str]:
            return {"ok": "yes"}

    def post(url: str, *, json: object, timeout: float) -> Response:
        calls.update(url=url, json=json, timeout=timeout)
        return Response()

    monkeypatch.setenv("MLFLOW_TRACKING_URI", "http://mlflow.example")
    monkeypatch.setattr(mlflow_client.httpx, "post", post)

    assert mlflow_client.post_json("/api/2.0/mlflow/experiments/search", {"max_results": 1}) == {
        "ok": "yes"
    }
    assert calls == {
        "url": "http://mlflow.example/api/2.0/mlflow/experiments/search",
        "json": {"max_results": 1},
        "timeout": 5.0,
    }
