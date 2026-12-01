"""CI-tier falsifiability + smoke proofs for the fail-soft chaos cert.

These need only ``redis-py`` (for its exception types) and a DOWN endpoint (a
bound-then-released ephemeral port) — no running server. They prove:

1. the bounded checker really discriminates a raising op from a graceful one
   (so the cert's ``graceful`` assertion is not vacuous);
2. the exact regression the cert guards is real — a *raw* redis op against the
   DOWN endpoint raises within the watchdog (``probe_raw_down_raises`` -> True);
3. the real ``labjobs._live.Live`` client against the SAME DOWN endpoint does NOT
   raise and degrades to disabled with empty reads (fail-soft holds).
"""

from __future__ import annotations

import importlib.util
import socket
import sys
from pathlib import Path
from types import ModuleType

import pytest

pytest.importorskip("redis")

_DRIVER = Path(__file__).resolve().parents[3] / "scripts" / "certify_failsoft.py"


def _load_driver() -> ModuleType:
    spec = importlib.util.spec_from_file_location("certify_failsoft", _DRIVER)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # so the driver's @dataclass can resolve its module
    spec.loader.exec_module(mod)
    return mod


def _down_url() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = int(s.getsockname()[1])
    return f"redis://127.0.0.1:{port}/0"


def test_bounded_flags_a_raising_op() -> None:
    """The falsifiability core: ``graceful`` is False for a raising op and for a
    hang, True for a clean return — so the cert's assertion is discriminating."""
    d = _load_driver()

    def _raises() -> None:
        raise RuntimeError("boom")

    bad = d.run_bounded(_raises, timeout=2.0)
    assert bad.completed
    assert bad.raised
    assert not bad.graceful

    good = d.run_bounded(lambda: 42, timeout=2.0)
    assert good.graceful
    assert good.value == 42

    def _hang() -> None:
        import time

        time.sleep(5)

    hung = d.run_bounded(_hang, timeout=0.3)
    assert not hung.completed  # a hang is a FAIL, bounded — never an infinite wait
    assert not hung.graceful


def test_raw_down_path_raises_but_live_does_not() -> None:
    """The guarded regression is real (raw op raises) yet the lab client fails
    soft (no raise, disabled, empty reads) against the identical DOWN endpoint."""
    d = _load_driver()
    down = _down_url()

    fals = d.probe_raw_down_raises(down)
    assert fals["raw_down_path_raises"] is True

    ljd = d.probe_labjobs_down(down)
    assert ljd["graceful_no_raise_no_hang"] is True
    assert ljd["degraded_disabled"] is True
    assert ljd["reads_empty_default"] is True
