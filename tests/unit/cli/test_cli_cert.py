"""CLI wiring tests for `lab cert` (list / run / status over the cert registry).

The registry + `execute()` internals live in `lab.platform.cert_registry`; here
we pin the CLI surface: the list table, the pass/fail exit code from `run`, and
the read-only `status` scoreboard render (with `--no-write` so no file lands).
`lab.cli.cert._registry` is patched with a fake module so nothing runs a real
certifier or touches disk.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from typer.testing import CliRunner

from lab.cli.cert import cert_app
from lab.platform.cert_registry import CertResult

runner = CliRunner()


def _cert(name: str, *, falsifiable: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        name=name,
        domain="lab-ops",
        cadence="ci",
        summary="proves a load-bearing claim",
        falsifiable=falsifiable,
    )


def _fake_registry(certs: list[Any]) -> SimpleNamespace:
    return SimpleNamespace(
        iter_certs=lambda cadence=None, domain=None: list(certs),
        get_cert=lambda name: next(c for c in certs if c.name == name),
        # status reads per-cert result files under this dir; point it at a path
        # with no files so every verdict resolves to "never".
        CERT_RESULTS_DIR=Path("/nonexistent/lab-cert-results"),
    )


def test_help_lists_subcommands() -> None:
    result = runner.invoke(cert_app, ["--help"])
    assert result.exit_code == 0, result.output
    for sub in ("list", "run", "status"):
        assert sub in result.output


def test_list_renders_registered_certs() -> None:
    reg = _fake_registry([_cert("pg-pool-cert"), _cert("gate-cert", falsifiable=False)])
    with patch("lab.cli.cert._registry", return_value=reg):
        result = runner.invoke(cert_app, ["list"])
    assert result.exit_code == 0, result.output
    assert "pg-pool-cert" in result.output
    assert "unproven" in result.output  # the non-falsifiable one


def test_run_named_pass_exits_0() -> None:
    cert = SimpleNamespace(
        name="pg-pool-cert",
        execute=lambda timeout=1800: CertResult(name="pg-pool-cert", passed=True),
    )
    reg = SimpleNamespace(get_cert=lambda name: cert, iter_certs=lambda **k: [cert])
    with patch("lab.cli.cert._registry", return_value=reg):
        result = runner.invoke(cert_app, ["run", "pg-pool-cert"])
    assert result.exit_code == 0, result.output
    assert "PASS" in result.output


def test_run_named_fail_exits_1() -> None:
    cert = SimpleNamespace(
        name="gate-cert",
        execute=lambda timeout=1800: CertResult(
            name="gate-cert", passed=False, checks={"schema": False}
        ),
    )
    reg = SimpleNamespace(get_cert=lambda name: cert, iter_certs=lambda **k: [cert])
    with patch("lab.cli.cert._registry", return_value=reg):
        result = runner.invoke(cert_app, ["run", "gate-cert"])
    assert result.exit_code == 1
    assert "FAIL" in result.output


def test_run_no_match_exits_0_with_notice() -> None:
    reg = SimpleNamespace(get_cert=lambda name: None, iter_certs=lambda **k: [])
    with patch("lab.cli.cert._registry", return_value=reg):
        result = runner.invoke(cert_app, ["run", "--cadence", "paid"])
    assert result.exit_code == 0, result.output
    assert "no certs matched" in result.output


def test_status_renders_scoreboard_without_writing() -> None:
    reg = _fake_registry([_cert("pg-pool-cert"), _cert("gate-cert", falsifiable=False)])
    # No on-disk result files → every verdict is "never"; --no-write skips the JSON dump.
    with patch("lab.cli.cert._registry", return_value=reg):
        result = runner.invoke(cert_app, ["status", "--no-write"])
    assert result.exit_code == 0, result.output
    assert "never" in result.output
    assert "asserted-not-certified" in result.output  # the unproven cert is flagged
    assert "wrote" not in result.output
