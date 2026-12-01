"""EXP-053 driver poisoned-run fast-bail (EXP-059 lesson).

The record sweep must HALT when a process-wide fault (e.g. the pg pool
starving on a dead NAT flow — the EXP-053f cliff) makes every cell fail with
the same instant error, instead of burning the remaining hundreds of cells on
the identical failure. The detection is the pure ``_update_error_streak``
helper the driver loop calls each cell; the halt fires at
``KILL_REPEAT_ERROR_N`` consecutive identical-prefix errors.

Scripts are imported by module name off ``scripts/`` (the sweep helpers import
each other by bare name), so we prepend that dir to ``sys.path``.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import exp053_research_assistant as drv  # noqa: E402

_POOL_ERR = "PoolTimeout: couldn't get a connection after 10.00 sec"


def test_clean_cell_resets_streak() -> None:
    assert drv._update_error_streak("PoolTimeout", 7, None) == (None, 0)
    assert drv._update_error_streak("PoolTimeout", 7, "") == (None, 0)


def test_identical_prefix_increments() -> None:
    prefix, count = drv._update_error_streak(None, 0, _POOL_ERR)
    assert count == 1
    prefix2, count2 = drv._update_error_streak(prefix, count, _POOL_ERR)
    assert prefix2 == prefix
    assert count2 == 2


def test_prefix_is_length_bounded() -> None:
    # Two errors identical for the first 40 chars but differing after (a
    # trailing wall-time / id) collapse to the SAME streak — the fault is the
    # same even if the tail varies.
    a = "PoolTimeout: couldn't get a connection after 10.00 sec (attempt 1)"
    b = "PoolTimeout: couldn't get a connection after 10.00 sec (attempt 2)"
    prefix, count = drv._update_error_streak(None, 0, a)
    assert count == 1
    _, count2 = drv._update_error_streak(prefix, count, b)
    assert count2 == 2


def test_different_prefix_restarts_at_one() -> None:
    prefix, count = drv._update_error_streak(None, 0, _POOL_ERR)
    assert count == 1
    prefix2, count2 = drv._update_error_streak(
        prefix, count, "RuntimeError: something entirely different happened"
    )
    assert prefix2 != prefix
    assert count2 == 1


def test_streak_reaches_kill_threshold() -> None:
    prefix: str | None = None
    count = 0
    for _ in range(drv.KILL_REPEAT_ERROR_N):
        prefix, count = drv._update_error_streak(prefix, count, _POOL_ERR)
    assert count >= drv.KILL_REPEAT_ERROR_N


def test_one_clean_cell_prevents_kill() -> None:
    # 49 failures, one success, 49 failures: never hits 50 consecutive.
    prefix: str | None = None
    count = 0
    peak = 0
    for i in range(99):
        err = None if i == 49 else _POOL_ERR
        prefix, count = drv._update_error_streak(prefix, count, err)
        peak = max(peak, count)
    assert peak < drv.KILL_REPEAT_ERROR_N
