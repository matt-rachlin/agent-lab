"""CLI wiring tests for `lab messaging doctor` (message-bus preflight, ADR-033).

The health probe lives in `lab.platform.messaging`; here we pin the CLI wiring —
the OK render (exit 0) vs the error render with missing columns (exit 1) — by
patching ``check_messaging_health`` at its resolution name so no DB is touched.
"""

from __future__ import annotations

from unittest.mock import patch

from typer.testing import CliRunner

from lab.cli import app
from lab.cli.messaging import messaging_app
from lab.platform.messaging import MessagingHealth

runner = CliRunner()

# `messaging` has a single command, so Typer collapses it when the sub-app is
# invoked directly (the subcommand name becomes an "unexpected argument"). Real
# invocations go through the assembled root `app` — which also exercises the
# `add_typer(..., name="messaging")` mount — while --help stays on the sub-app.


def test_help_shows_doctor() -> None:
    result = runner.invoke(messaging_app, ["--help"])
    assert result.exit_code == 0, result.output
    assert "doctor" in result.output


def test_doctor_ok_exits_0() -> None:
    health = MessagingHealth(ok=True, table_exists=True, missing_columns=(), reason="")
    with patch("lab.platform.messaging.check_messaging_health", return_value=health):
        result = runner.invoke(app, ["messaging", "doctor"])
    assert result.exit_code == 0, result.output
    assert "OK" in result.output


def test_doctor_missing_columns_exits_1() -> None:
    health = MessagingHealth(
        ok=False,
        table_exists=True,
        missing_columns=("payload", "trace_id"),
        reason="message_trace missing columns",
    )
    with patch("lab.platform.messaging.check_messaging_health", return_value=health):
        result = runner.invoke(app, ["messaging", "doctor"])
    assert result.exit_code == 1
    assert "ERROR" in result.output
    assert "payload" in result.output
    assert "trace_id" in result.output
