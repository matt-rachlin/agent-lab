"""Unit tests for `lab exp watchdog` scan logic (audit P3)."""

from __future__ import annotations

import datetime as dt

import pytest

from lab.cli import exp as exp_cli


def _write_exp(root, name: str, **fm: object) -> None:  # type: ignore[no-untyped-def]
    lines = ["---"]
    for k, v in fm.items():
        lines.append(f"{k}: {v}")
    lines.append("---")
    lines.append("body")
    (root / "docs" / "exp" / name).write_text("\n".join(lines), encoding="utf-8")


def _write_finding(root, name: str, **fm: object) -> None:  # type: ignore[no-untyped-def]
    lines = ["---"]
    for k, v in fm.items():
        lines.append(f"{k}: {v}")
    lines.append("---")
    (root / "docs" / "findings" / name).write_text("\n".join(lines), encoding="utf-8")


@pytest.fixture
def lab_root(tmp_path, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    (tmp_path / "docs" / "exp").mkdir(parents=True)
    (tmp_path / "docs" / "findings").mkdir(parents=True)
    (tmp_path / "analysis").mkdir()

    class _S:
        code_root = tmp_path

    def _fake_settings() -> _S:
        return _S()

    monkeypatch.setattr("lab.core.settings.get_settings", _fake_settings)
    return tmp_path


def test_stale_planned_flagged(lab_root) -> None:  # type: ignore[no-untyped-def]
    old = (dt.date.today() - dt.timedelta(days=40)).isoformat()
    _write_exp(lab_root, "EXP-101-x.md", doc_id="exp-101-x", status="planned", last_updated=old)
    findings = exp_cli._scan_watchdog(21)
    assert any(f[0] == "STALE_PLANNED" and "exp-101" in f[1] for f in findings)


def test_recent_planned_not_flagged(lab_root) -> None:  # type: ignore[no-untyped-def]
    recent = (dt.date.today() - dt.timedelta(days=5)).isoformat()
    _write_exp(lab_root, "EXP-102-x.md", doc_id="exp-102-x", status="planned", last_updated=recent)
    findings = exp_cli._scan_watchdog(21)
    assert not any("exp-102" in f[1] for f in findings)


def test_complete_with_finding_not_flagged(lab_root) -> None:  # type: ignore[no-untyped-def]
    """A lettered EXP whose base number is cited by a finding counts as analyzed."""
    _write_exp(
        lab_root, "EXP-103a-x.md", doc_id="exp-103a-x", status="complete", last_updated="2026-06-01"
    )
    _write_finding(lab_root, "F-050-y.md", doc_id="f-050-y", experiment_slug="EXP-103")
    findings = exp_cli._scan_watchdog(21)
    assert not any(f[0] == "FINISHED_UNANALYZED" and "exp-103" in f[1] for f in findings)


def test_complete_without_analysis_or_finding_flagged(lab_root) -> None:  # type: ignore[no-untyped-def]
    _write_exp(
        lab_root, "EXP-104-x.md", doc_id="exp-104-x", status="complete", last_updated="2026-06-01"
    )
    findings = exp_cli._scan_watchdog(21)
    assert any(f[0] == "FINISHED_UNANALYZED" and "exp-104" in f[1] for f in findings)


def test_watchdog_ack_snoozes(lab_root) -> None:  # type: ignore[no-untyped-def]
    old = (dt.date.today() - dt.timedelta(days=40)).isoformat()
    _write_exp(
        lab_root,
        "EXP-105-x.md",
        doc_id="exp-105-x",
        status="planned",
        last_updated=old,
        watchdog_ack="parked pending GPU budget",
    )
    findings = exp_cli._scan_watchdog(21)
    assert not any("exp-105" in f[1] for f in findings)


def test_past_decision_date_flagged(lab_root) -> None:  # type: ignore[no-untyped-def]
    past = (dt.date.today() - dt.timedelta(days=3)).isoformat()
    _write_exp(
        lab_root,
        "EXP-106-x.md",
        doc_id="exp-106-x",
        status="parked",
        last_updated="2026-06-01",
        decision_due=past,
    )
    findings = exp_cli._scan_watchdog(21)
    assert any(f[0] == "PAST_DECISION_DATE" and "exp-106" in f[1] for f in findings)
