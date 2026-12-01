"""CLI wiring tests for `lab quota` (status / backfill-cost / check).

The estimators (`usage_window` / `alert_if_high` / spend `backfill`) hit the DB
and are covered in `lab.observability`; here we pin the CLI wiring — the table
fields it renders and the pct_consumed line — by patching the estimators at
their resolution names (`lab.cli.quota.*`).
"""

from __future__ import annotations

from unittest.mock import patch

from typer.testing import CliRunner

from lab.cli.quota import quota_app
from lab.observability.quota import TierUsage
from lab.observability.spend import BackfillReport

runner = CliRunner()


def test_help_lists_subcommands() -> None:
    result = runner.invoke(quota_app, ["--help"])
    assert result.exit_code == 0, result.output
    for sub in ("status", "backfill-cost", "check"):
        assert sub in result.output


def test_status_renders_usage_table() -> None:
    usage = TierUsage(
        tier="pro",
        window_hours=168,
        runs=42,
        tokens_in=1_000_000,
        tokens_out=500_000,
        weighted_units=12.5,
        budget=100.0,
        pct_consumed=12.5,
    )
    with patch("lab.cli.quota.quota_window", return_value=usage) as w:
        result = runner.invoke(quota_app, ["status", "--tier", "pro"])
    assert result.exit_code == 0, result.output
    w.assert_called_once()
    assert "pro" in result.output
    assert "12.5%" in result.output
    assert "1,000,000" in result.output  # tokens_in is thousands-grouped


def test_backfill_cost_renders_report() -> None:
    report = BackfillReport(
        runs_examined=10, spends_found=8, runs_updated=8, total_cost_usd=0.123456
    )
    with patch("lab.cli.quota.spend_backfill", return_value=report) as b:
        result = runner.invoke(quota_app, ["backfill-cost", "--limit", "10"])
    assert result.exit_code == 0, result.output
    b.assert_called_once()
    assert "$0.123456" in result.output
    assert "runs_updated" in result.output


def test_check_prints_pct_and_threshold() -> None:
    usage = TierUsage(
        tier="pro",
        window_hours=168,
        runs=1,
        tokens_in=0,
        tokens_out=0,
        weighted_units=90.0,
        budget=100.0,
        pct_consumed=90.0,
    )
    with patch("lab.cli.quota.quota_alert", return_value=usage) as a:
        result = runner.invoke(quota_app, ["check", "--threshold", "80"])
    assert result.exit_code == 0, result.output
    a.assert_called_once()
    assert "90.0%" in result.output
    assert "threshold 80%" in result.output
