"""Pytest fixtures for the lab-platform unit suite.

Test-debris isolation (2026-07-14 audit, platform-ops): a handful of dispatch
tests (``test_dispatch_*``) intentionally call ``dispatch``/``dispatch_bash``
*past* the gates, which shells out to the real ``pueue add`` on a box where
pueue is running. Those fixture tasks fail by design (trivial or missing
scripts) and used to land in pueue's **default** group, inflating the failure
counts the sentinel + nightly canary read.

The autouse fixture below routes every dispatch from this suite into an
isolated ``test`` pueue group via ``LAB_DISPATCH_PUEUE_GROUP`` (honored by
``lab.platform.dispatch``), creating the group if pueue is reachable and
cleaning finished test tasks out of it on teardown. Everything degrades to a
no-op when pueue is absent (CI), so the tests behave exactly as before there.
"""

from __future__ import annotations

import contextlib
import subprocess
from collections.abc import Iterator

import pytest

from lab.platform.dispatch import _LABJOBS_SUPPRESS_ENV, _PUEUE_GROUP_ENV

_TEST_GROUP = "test"


def _pueue(*args: str) -> None:
    """Best-effort ``pueue`` call; silently ignore an absent/unreachable daemon."""
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        subprocess.run(
            ["pueue", *args],
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )


@pytest.fixture(autouse=True)
def _isolate_pueue_dispatch(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Route this suite's dispatches into an isolated ``test`` pueue group.

    Also suppresses labjobs v2 registration so fixture dispatches (which shell to
    the real pueue on this box) never write rows into the real ``labjob`` table;
    the registration path itself is covered explicitly by tests that clear the
    switch and mock the store.
    """
    _pueue("group", "add", _TEST_GROUP)
    monkeypatch.setenv(_PUEUE_GROUP_ENV, _TEST_GROUP)
    monkeypatch.setenv(_LABJOBS_SUPPRESS_ENV, "1")
    yield
    # Remove finished test-fixture tasks so the isolated group doesn't grow.
    _pueue("clean", "--group", _TEST_GROUP)
