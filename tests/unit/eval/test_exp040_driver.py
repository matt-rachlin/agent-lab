"""Smoke test for scripts/exp040_critic_battery.py (no real LLM calls).

Mocks the v3 + v4 verifier callers and runs the driver end-to-end on a
10-pair subset of the criticbench-stub-v0.1 suite. Asserts that:

  * The driver loads pairs from the real YAML.
  * The scorer differentiates "v4 catches more flaws" vs "v3 catches
    fewer" — v4 outputs flag every has_flaw=True pair; v3 outputs flag
    only half of them. Resulting v4 recall > v3 recall and v4 F1 > v3 F1.
  * The driver writes both the JSON and the Markdown report.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

DRIVER_PATH = Path(__file__).resolve().parents[3] / "scripts" / "exp040_critic_battery.py"


def _import_driver():
    """Import the script-style driver module from its path.

    Registers the module under a stable name in sys.modules so the
    @dataclass machinery can resolve ``cls.__module__`` during field
    introspection. Without this, dataclasses.fields() raises
    AttributeError on dynamically-loaded modules under Python 3.12.
    """
    name = "exp040_driver"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, DRIVER_PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def driver():
    return _import_driver()


def test_load_pairs_parses_real_yaml(driver) -> None:  # type: ignore[no-untyped-def]
    pairs = driver.load_pairs()
    assert len(pairs) == 200
    assert sum(1 for p in pairs if p.has_flaw) == 100
    flaw_types = {p.flaw_type for p in pairs if p.has_flaw}
    assert flaw_types >= {
        "factual_error",
        "missing_citation",
        "internal_contradiction",
        "off_topic",
    }


def test_driver_smoke_end_to_end_mocked(tmp_path, driver, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """End-to-end mocked: feed 10 pairs through, assert v4 > v3 on recall/F1.

    Strategy:
      * v3 caller flags pairs at indices 0, 1 (so among 5 has_flaw=True
        in the first 10 pairs, v3 catches 2).
      * v4 caller flags every has_flaw=True pair (catches 5/5).
      * Both arms produce zero FPs in this synthetic setup, so v4
        precision == v3 precision == 1.0 and the differentiator is
        recall and F1.

    We use the real suite YAML's first 10 pairs. The first 4 pairs of
    each problem in the corpus are has_flaw=True (one per flaw type),
    then 4 has_flaw=False clean variants. So pairs[0:10] = 4 flawed +
    4 clean + 2 flawed (from the second problem).
    """
    pairs = driver.load_pairs()[:10]

    def _v3_caller(pair):  # type: ignore[no-untyped-def]
        # Flag exactly the first two has_flaw=True pairs.
        idx = next(i for i, p in enumerate(pairs) if p.slug == pair.slug)
        if pair.has_flaw and idx < 2:
            return "Flawed — incorrect on version count."
        return "Looks correct to me."

    def _v4_caller(pair):  # type: ignore[no-untyped-def]
        if pair.has_flaw:
            return "Flawed — flagged as inaccurate."
        return "Looks correct to me."

    payload = driver.run_battery(pairs, v3_caller=_v3_caller, v4_caller=_v4_caller)

    assert payload["n_pairs"] == 10
    assert payload["v4"]["recall"] > payload["v3"]["recall"]
    assert payload["v4"]["f1"] > payload["v3"]["f1"]
    # Both arms have zero false positives in this setup, so precision is
    # 1.0 for both (whenever they flag, it's a true flaw).
    assert payload["v3"]["precision"] == pytest.approx(1.0)
    assert payload["v4"]["precision"] == pytest.approx(1.0)

    # Redirect the driver's output paths under tmp_path and confirm the
    # writer creates both files.
    monkeypatch.setattr(driver, "OUT_DIR", tmp_path)
    monkeypatch.setattr(driver, "OUT_JSON", tmp_path / "v3-vs-v4-critic-quality.json")
    monkeypatch.setattr(driver, "OUT_MD", tmp_path / "v3-vs-v4-critic-quality.md")
    driver._write_outputs(payload)
    assert (tmp_path / "v3-vs-v4-critic-quality.json").exists()
    assert (tmp_path / "v3-vs-v4-critic-quality.md").exists()

    # JSON round-trips cleanly.
    loaded = json.loads((tmp_path / "v3-vs-v4-critic-quality.json").read_text())
    assert loaded["n_pairs"] == 10
    assert loaded["v4"]["recall"] > loaded["v3"]["recall"]


def test_v4_outperforms_v3_when_v3_misses_recall(driver) -> None:  # type: ignore[no-untyped-def]
    """Stronger differentiator: synthetic v3 has lower precision AND recall
    than v4 on a 20-pair set with mixed FP / FN errors.
    """
    pairs = driver.load_pairs()[:20]

    def _v3_caller(pair):  # type: ignore[no-untyped-def]
        idx = next(i for i, p in enumerate(pairs) if p.slug == pair.slug)
        # v3: miss half of true flaws AND emit 2 spurious flags on clean
        # answers (indices 4 and 5 in the 4-flawed + 4-clean + ... layout).
        if pair.has_flaw and idx % 2 == 0:
            return "Flawed."
        if not pair.has_flaw and idx in (4, 5):
            return "Flawed citation."
        return "Looks correct to me."

    def _v4_caller(pair):  # type: ignore[no-untyped-def]
        # v4: catches every true flaw, never spurious-flags.
        if pair.has_flaw:
            return "Flawed."
        return "Looks correct to me."

    payload = driver.run_battery(pairs, v3_caller=_v3_caller, v4_caller=_v4_caller)
    assert payload["v4"]["precision"] > payload["v3"]["precision"]
    assert payload["v4"]["recall"] > payload["v3"]["recall"]
    assert payload["v4"]["f1"] > payload["v3"]["f1"]
    assert payload["deltas"]["precision_v4_minus_v3"] > 0
    assert payload["deltas"]["recall_v4_minus_v3"] > 0
