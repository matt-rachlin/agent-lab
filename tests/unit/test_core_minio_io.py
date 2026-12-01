"""Unit tests for ``lab.core.minio_io`` — shared MinIO key layout + upload.

Two behaviours are load-bearing and shared by the single-turn sweep runner and
the multi-turn log writer, so a drift here silently mis-files every run trace:

* ``run_key`` — the object-key layout ``runs/YYYY-MM/DD/<run_id>/<name>``.
* ``upload_bytes`` — bucket + length + BytesIO wiring, and the returned
  ``s3://bucket/key`` URI.
* ``make_minio_client`` — endpoint scheme stripping and the ``secure`` flag.

The MinIO client (network) is mocked at the boundary; the tested logic is the
key formatting and the client-call arguments, never a live object store.
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

import pytest

import lab.core.minio_io as minio_io

# ---- run_key -------------------------------------------------------------


def test_run_key_exact_layout_with_explicit_ts() -> None:
    ts = datetime(2026, 7, 4, 13, 30, tzinfo=UTC)
    assert (
        minio_io.run_key("run-abc", "trace.jsonl", ts=ts) == "runs/2026-07/04/run-abc/trace.jsonl"
    )


def test_run_key_zero_pads_month_and_day() -> None:
    ts = datetime(2026, 1, 5, tzinfo=UTC)
    assert minio_io.run_key("r", "n", ts=ts) == "runs/2026-01/05/r/n"


def test_run_key_default_ts_is_wellformed(monkeypatch: pytest.MonkeyPatch) -> None:
    """With no ts, the key is stamped from now(UTC); pin the structure."""
    fixed = datetime(2026, 12, 31, 23, 59, tzinfo=UTC)

    class _FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:  # type: ignore[override]
            return fixed

    monkeypatch.setattr(minio_io, "datetime", _FrozenDatetime)
    assert minio_io.run_key("run-9", "trajectory.jsonl") == (
        "runs/2026-12/31/run-9/trajectory.jsonl"
    )


def test_run_key_preserves_nested_name() -> None:
    ts = datetime(2026, 3, 9, tzinfo=UTC)
    assert (
        minio_io.run_key("rid", "cells/0/out.txt", ts=ts) == "runs/2026-03/09/rid/cells/0/out.txt"
    )


# ---- upload_bytes --------------------------------------------------------


class _RecordingClient:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def put_object(
        self, bucket: str, key: str, stream: Any, length: int, content_type: str
    ) -> None:
        self.calls.append(
            {
                "bucket": bucket,
                "key": key,
                "body": stream.read(),
                "length": length,
                "content_type": content_type,
            }
        )


@pytest.fixture
def recording(monkeypatch: pytest.MonkeyPatch) -> _RecordingClient:
    client = _RecordingClient()
    monkeypatch.setattr(minio_io, "make_minio_client", lambda: client)
    monkeypatch.setattr(minio_io, "get_settings", lambda: SimpleNamespace(s3_bucket="labruns"))
    return client


def test_upload_bytes_returns_s3_uri(recording: _RecordingClient) -> None:
    uri = minio_io.upload_bytes(key="runs/x/trace.jsonl", data=b"payload")
    assert uri == "s3://labruns/runs/x/trace.jsonl"


def test_upload_bytes_sends_correct_length_and_body(recording: _RecordingClient) -> None:
    data = b"line1\nline2\n"
    minio_io.upload_bytes(key="k", data=data, content_type="application/jsonl")
    (call,) = recording.calls
    assert call["bucket"] == "labruns"
    assert call["key"] == "k"
    assert call["body"] == data
    assert call["length"] == len(data)  # 12, not 0 — pins the length wiring
    assert call["content_type"] == "application/jsonl"


def test_upload_bytes_default_content_type(recording: _RecordingClient) -> None:
    minio_io.upload_bytes(key="k", data=b"x")
    assert recording.calls[0]["content_type"] == "application/octet-stream"


# ---- make_minio_client ---------------------------------------------------


def _patch_minio(monkeypatch: pytest.MonkeyPatch, settings: SimpleNamespace) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def _fake_minio(endpoint: str, **kwargs: Any) -> str:
        captured["endpoint"] = endpoint
        captured["kwargs"] = kwargs
        return "client"

    import minio as minio_pkg

    monkeypatch.setattr(minio_pkg, "Minio", _fake_minio)
    monkeypatch.setattr(minio_io, "get_settings", lambda: settings)
    return captured


def test_make_client_strips_http_and_is_insecure(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = SimpleNamespace(
        s3_endpoint="http://localhost:9000",
        s3_access_key="labadmin",
        s3_secret_key="pw",
    )
    captured = _patch_minio(monkeypatch, settings)
    minio_io.make_minio_client()
    assert captured["endpoint"] == "localhost:9000"  # scheme stripped
    assert captured["kwargs"]["secure"] is False
    assert captured["kwargs"]["access_key"] == "labadmin"
    assert captured["kwargs"]["secret_key"] == "pw"


def test_make_client_https_is_secure(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = SimpleNamespace(
        s3_endpoint="https://minio.internal:443",
        s3_access_key="a",
        s3_secret_key="s",
    )
    captured = _patch_minio(monkeypatch, settings)
    minio_io.make_minio_client()
    assert captured["endpoint"] == "minio.internal:443"
    assert captured["kwargs"]["secure"] is True
