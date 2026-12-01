"""Tests for `lab audit verify` epoch-aware exit behavior.

The command must exit 0 when the only damage is historical (pre-serialization
forks/breaks) and exit 1 only when a genuine post-epoch break/fork is found. The
``verify_chain`` calls are mocked with :class:`ChainVerification` fixtures; the
wiring under test is the classification + exit gate, not the DB walk.
"""

from __future__ import annotations

from unittest.mock import patch

from typer.testing import CliRunner

from lab.cli.audit import audit_app
from lab.platform.control import ChainVerification


def _clean() -> ChainVerification:
    return ChainVerification(ok=True, rows_checked=10, break_id=None, detail="", fork_count=0)


def _historical(forks: int, break_id: int | None = None) -> ChainVerification:
    return ChainVerification(
        ok=False,
        rows_checked=100,
        break_id=break_id,
        detail="historical fork" if break_id is None else f"break at {break_id}",
        fork_count=forks,
        historical_fork_count=forks,
        post_epoch_fork_count=0,
        break_is_historical=None if break_id is None else True,
    )


def _post_epoch(break_id: int = 500) -> ChainVerification:
    return ChainVerification(
        ok=False,
        rows_checked=600,
        break_id=break_id,
        detail=f"post-epoch break at {break_id}",
        fork_count=1,
        historical_fork_count=0,
        post_epoch_fork_count=1,
        break_is_historical=False,
    )


def _invoke(action: ChainVerification, trust: ChainVerification):  # type: ignore[no-untyped-def]
    with (
        patch("lab.platform.control.verify_chain", return_value=action),
        patch("lab.platform.trust.verify_chain", return_value=trust),
    ):
        return CliRunner().invoke(audit_app, [])


def test_verify_exit0_when_both_clean() -> None:
    result = _invoke(_clean(), _clean())
    assert result.exit_code == 0, result.output


def test_verify_exit0_on_historical_forks() -> None:
    """66 + 218 historical fork groups (the live shape) must exit 0."""
    result = _invoke(_historical(66, break_id=42), _historical(218, break_id=7))
    assert result.exit_code == 0, result.output
    assert "historical" in result.output.lower()
    # both historical fork counts surfaced
    assert "66" in result.output
    assert "218" in result.output


def test_verify_exit1_on_post_epoch_break() -> None:
    result = _invoke(_clean(), _post_epoch(break_id=500))
    assert result.exit_code == 1, result.output
    assert "FAIL" in result.output


def test_verify_exit1_when_action_chain_post_epoch() -> None:
    result = _invoke(_post_epoch(break_id=900), _historical(218, break_id=7))
    assert result.exit_code == 1, result.output
