"""Unit tests for the one-time MLflow backfill (mlflow_backfill.py).

Mocks psycopg (a fake connection yielding canned rows) and the MlflowMirror at
their boundaries. Asserts: the already-mirrored skip guard, dry-run counting
without mirror calls, the confidence string->float mapping fed to log_finding,
the summary error cap, and the disabled-mirror early return.
"""

from __future__ import annotations

from typing import Any

import pytest

from lab.observability import mlflow_backfill as bf
from lab.observability.mlflow_backfill import BackfillSummary, backfill_all


class _Cur:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def __enter__(self) -> _Cur:
        return self

    def __exit__(self, *a: Any) -> None:
        return None

    def execute(self, *a: Any, **k: Any) -> None:
        return None

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._rows


class _Conn:
    def __init__(self, rows: list[tuple[Any, ...]]) -> None:
        self._rows = rows

    def __enter__(self) -> _Conn:
        return self

    def __exit__(self, *a: Any) -> None:
        return None

    def cursor(self) -> _Cur:
        return _Cur(self._rows)


def _patch_db(monkeypatch: pytest.MonkeyPatch, rows: list[tuple[Any, ...]]) -> None:
    def _fake_settings() -> Any:
        return type("S", (), {"pg_dsn": "postgresql://x/lab"})()

    monkeypatch.setattr(bf.psycopg, "connect", lambda *a, **k: _Conn(rows))
    monkeypatch.setattr(bf, "get_settings", _fake_settings)


class FakeMirror:
    def __init__(self, *, enabled: bool = True) -> None:
        self.enabled = enabled
        self.upserts: list[str] = []
        self.findings: list[dict[str, Any]] = []

    def upsert_experiment(self, slug: str, **kwargs: Any) -> str:
        self.upserts.append(slug)
        return f"exp-{slug}"

    def log_finding(self, slug: str, **kwargs: Any) -> str:
        self.findings.append({"slug": slug, **kwargs})
        return f"run-{slug}"


# --------------------------------------------------------------------------- #
# summary
# --------------------------------------------------------------------------- #
def test_summary_as_dict_caps_errors_at_20() -> None:
    s = BackfillSummary(errors=[f"e{i}" for i in range(30)])
    assert len(s.as_dict()["errors"]) == 20


# --------------------------------------------------------------------------- #
# backfill_all disabled guard
# --------------------------------------------------------------------------- #
def test_backfill_all_disabled_mirror_is_noop() -> None:
    mirror = FakeMirror(enabled=False)
    summary = backfill_all(dry_run=False, mirror=mirror)  # type: ignore[arg-type]
    assert summary.experiments == 0
    assert mirror.upserts == []


# --------------------------------------------------------------------------- #
# experiments: skip if already mirrored
# --------------------------------------------------------------------------- #
def test_experiments_skip_already_mirrored(monkeypatch: pytest.MonkeyPatch) -> None:
    # row: (slug, title, plan_path, hypothesis, mlflow_experiment_id)
    _patch_db(monkeypatch, [("EXP-1", "t", "p", "h", "existing-exp-id")])
    mirror = FakeMirror()
    summary = BackfillSummary()
    out = bf.backfill_experiments(mirror, dry_run=False, force=False, summary=summary)  # type: ignore[arg-type]
    assert summary.experiments_skipped == 1
    assert summary.experiments == 0
    assert mirror.upserts == []  # never re-upserted
    assert out["EXP-1"] == "existing-exp-id"


def test_experiments_force_reupserts(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_db(monkeypatch, [("EXP-1", "t", "p", "h", "existing-exp-id")])
    mirror = FakeMirror()
    summary = BackfillSummary()
    bf.backfill_experiments(mirror, dry_run=False, force=True, summary=summary)  # type: ignore[arg-type]
    assert mirror.upserts == ["EXP-1"]
    assert summary.experiments == 1


def test_experiments_dry_run_counts_without_mirror(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_db(monkeypatch, [("EXP-1", "t", "p", "h", None)])
    mirror = FakeMirror()
    summary = BackfillSummary()
    bf.backfill_experiments(mirror, dry_run=True, force=False, summary=summary)  # type: ignore[arg-type]
    assert summary.experiments == 1
    assert mirror.upserts == []  # dry run never calls the mirror


# --------------------------------------------------------------------------- #
# findings: confidence string -> float mapping
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    ("confidence", "expected"),
    [("high", 0.9), ("medium", 0.6), ("low", 0.3), ("unknown", 0.3), (None, 0.3)],
)
def test_findings_confidence_mapping(
    monkeypatch: pytest.MonkeyPatch, confidence: str | None, expected: float
) -> None:
    # row: (slug, claim, confidence, source_exp_slug, mlflow_run_id)
    _patch_db(monkeypatch, [("F-1", "the claim", confidence, "EXP-3", None)])
    mirror = FakeMirror()
    summary = BackfillSummary()
    bf.backfill_findings(mirror, dry_run=False, force=False, summary=summary)  # type: ignore[arg-type]
    assert mirror.findings[0]["confidence"] == expected
    assert mirror.findings[0]["evidence"] == ["EXP-3"]
    assert summary.findings == 1
