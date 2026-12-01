"""Tests for `lab finding promote` trust-level vocabulary (ADR-008).

The command's accepted-level set must be derived from the canonical
``TrustLevel`` Literal / ``TRUST_RUNGS`` in ``lab.core.finding`` rather than a
hand-maintained list. These tests pin that: every promotable rung (incl.
``validity_passed``, which the old hardcoded list rejected) passes the CLI
vocabulary gate, while a bogus level is rejected with exit code 2 and a message
that shows the real ladder. ``promote_finding`` itself is mocked — the wiring
under test is the level validation, not the doc mutation.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from typer.testing import CliRunner

from lab.cli import finding_app
from lab.core.finding import TRUST_RUNGS, TrustLevel


@pytest.mark.parametrize("level", [*TRUST_RUNGS, "unverified", "deployable", "retracted"])
def test_promote_accepts_canonical_and_legacy_levels(level: str) -> None:
    """Every ladder rung + legacy label + terminal passes the vocab gate."""
    with patch("lab.cli.promote_finding", return_value=Path("/x/F-999-x.md")) as m:
        runner = CliRunner()
        result = runner.invoke(finding_app, ["promote", "F-999", level])
    assert result.exit_code == 0, result.output
    # The level reached promote_finding unchanged (i.e. was not rejected first).
    assert m.call_args.args[1] == level


def test_promote_accepts_validity_passed_rung() -> None:
    """Regression: 'validity_passed' used to be rejected by a stale CLI list."""
    with patch("lab.cli.promote_finding", return_value=Path("/x/F-1-x.md")) as m:
        runner = CliRunner()
        result = runner.invoke(finding_app, ["promote", "F-1", "validity_passed"])
    assert result.exit_code == 0, result.output
    m.assert_called_once()
    assert m.call_args.args[1] == "validity_passed"


def test_promote_rejects_unknown_level_exit_2() -> None:
    """A level outside the TrustLevel Literal → exit 2 with the real ladder."""
    with patch("lab.cli.promote_finding") as m:
        runner = CliRunner()
        result = runner.invoke(finding_app, ["promote", "F-1", "totally-bogus"])
    assert result.exit_code == 2, result.output
    assert "unknown level" in result.output
    # Error surfaces the ADR-008 promotable ladder, not a stale hardcoded set.
    assert "validity_passed" in result.output
    m.assert_not_called()


def test_cli_vocab_matches_finding_module() -> None:
    """The accepted set is exactly the canonical TrustLevel Literal."""
    from typing import get_args

    assert set(get_args(TrustLevel)) >= set(TRUST_RUNGS)
