"""Tests for `lab audit trust` — the trust-ladder content report.

Unlike `audit verify` (chain integrity), this command reports the trust
ladder's *content*: level distribution, a retrospective illegal-edge scan under
the ADR-008 edge policy, and signature status of finding/verified promotions.
The ``pg_connection`` is mocked with a fake cursor so no live DB is needed; the
wiring under test is the edge classification + signature branch, not the SQL.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any
from unittest.mock import patch

from typer.testing import CliRunner

from lab.cli.audit import audit_app


class _FakeCursor:
    """Returns queued result sets in call order for successive execute/fetchall."""

    def __init__(self, results: list[list[tuple[Any, ...]]]) -> None:
        self._results = results
        self._i = -1

    def execute(self, *_a: Any, **_k: Any) -> None:
        self._i += 1

    def fetchall(self) -> list[tuple[Any, ...]]:
        return self._results[self._i]

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *_a: Any) -> None:
        return None


class _FakeConn:
    def __init__(self, cur: _FakeCursor) -> None:
        self._cur = cur

    def cursor(self) -> _FakeCursor:
        return self._cur

    def __enter__(self) -> _FakeConn:
        return self

    def __exit__(self, *_a: Any) -> None:
        return None


def _invoke(dist, transitions, promotions):  # type: ignore[no-untyped-def]
    cur = _FakeCursor([dist, transitions, promotions])

    @contextmanager
    def _fake_pg():  # type: ignore[no-untyped-def]
        yield _FakeConn(cur)

    with patch("lab.core.pg_pool.pg_connection", _fake_pg):
        return CliRunner().invoke(audit_app, ["trust"])


def test_trust_clean_no_illegal_no_keyring() -> None:
    dist = [("raw", 100), ("verified", 5)]
    # legal edges: raw->validity_passed, validity_passed->verified
    transitions = [
        (1, "run-a", "raw", "validity_passed", "gate", False),
        (2, "run-a", "validity_passed", "verified", "human", True),
    ]
    promotions = [("run-a", "verified", "human", True, "ev", "ok", None)]
    result = _invoke(dist, transitions, promotions)
    assert result.exit_code == 0, result.output
    assert "No illegal transitions" in result.output
    assert "no keyring" in result.output


def test_trust_flags_illegal_raw_to_verified_jump() -> None:
    dist = [("raw", 10)]
    transitions = [
        (1, "run-x", "raw", "verified", "bot", False),  # illegal skip + non-human
    ]
    result = _invoke(dist, transitions, [])
    assert result.exit_code == 0, result.output
    assert "illegal transition" in result.output.lower()
    assert "run-x" in result.output
