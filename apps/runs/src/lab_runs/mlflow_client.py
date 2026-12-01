"""Small synchronous MLflow REST helper, safe to vendor into isolated apps."""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any, cast

import httpx

DEFAULT_MLFLOW_URI = "http://localhost:5050"


def _configured_tracking_uri() -> str:
    """Return the configured MLflow tracking URI."""
    return os.environ.get("MLFLOW_TRACKING_URI") or DEFAULT_MLFLOW_URI


def post_json(
    path: str,
    body: Mapping[str, Any],
    *,
    tracking_uri: str | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """POST an MLflow REST request and return its decoded JSON body."""
    response = httpx.post(
        f"{tracking_uri or _configured_tracking_uri()}{path}",
        json=body,
        timeout=timeout,
    )
    response.raise_for_status()
    return cast(dict[str, Any], response.json())


def get_json(
    path: str,
    params: Mapping[str, Any],
    *,
    tracking_uri: str | None = None,
    timeout: float = 5.0,
) -> dict[str, Any]:
    """GET an MLflow REST request and return its decoded JSON body."""
    response = httpx.get(
        f"{tracking_uri or _configured_tracking_uri()}{path}",
        params=params,
        timeout=timeout,
    )
    response.raise_for_status()
    return cast(dict[str, Any], response.json())
