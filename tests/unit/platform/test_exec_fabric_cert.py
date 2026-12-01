"""EX-E — Execution Fabric certification support tests (EXEC-08 + matrix plumbing).

Pure, offline structural tests for ``lab.platform.exec_fabric_cert`` (the no-skip
engine/tier matrix + gate dispositions + cross-tier equivalence reducer) and for
the driver's plumbing (``scripts/certify_execution_fabric.py`` cell-completion
wiring, exercised with a stubbed ``lab_completion`` so no proxy/model is needed).

No DB, no network, no model — the real matrix run is scheduled for GPU-free time.
"""

from __future__ import annotations

import importlib.util
import textwrap
from pathlib import Path

import pytest

from lab.platform.exec_fabric_cert import (
    EQUIV_REFERENCE,
    build_matrix,
    cell_disposition,
    equivalence_report,
    extract_integer,
    gate_class,
)
from lab.platform.serving_catalog import ServingCatalog, load_serving_catalog

# A synthetic catalog covering EVERY engine/tier cell the matrix must span:
# tier-0 ollama (unconditional), tier-0 llama-swap + sglang (GPU-gated), tier-1
# ollama-cloud (paid-gated), tier-2 frontier (inert).
_CONFIG = """
model_list:
  - model_name: granite4-tiny-h
    litellm_params:
      model: ollama_chat/granite4:tiny-h
      api_base: http://x:11434
  - model_name: big-ollama
    litellm_params:
      model: ollama_chat/qwen3:8b
      api_base: http://x:11434
  - model_name: llamaswap-lane
    litellm_params:
      model: openai/qwen3-30b-a3b-moe
      api_base: http://x:8080/v1
  - model_name: sglang-lane
    litellm_params:
      model: openai/qwen3-4b-awq
      api_base: http://x:8080/v1
    model_info:
      lab_engine: sglang
      lab_certified: false
  - model_name: paid-cloud
    litellm_params:
      model: ollama_chat/paid:cloud
      api_base: http://x:11434
    model_info:
      input_cost_per_token: 0.0000002
      output_cost_per_token: 0.0000008
  - model_name: frontier-enabled
    litellm_params:
      model: openrouter/vendor/frontier
      api_base: http://x
    model_info:
      lab_layer: frontier
      lab_tier: 2
      lab_enabled: true
      input_cost_per_token: 0.000003
      output_cost_per_token: 0.000015
"""


@pytest.fixture
def catalog(tmp_path: Path) -> ServingCatalog:
    p = tmp_path / "litellm-config.yaml"
    p.write_text(textwrap.dedent(_CONFIG), encoding="utf-8")
    return load_serving_catalog(p)


# ---------------------------------------------------------------------------
# Matrix: no engine/tier cell is skipped; smallest ollama picked as rep.
# ---------------------------------------------------------------------------


def test_matrix_covers_every_engine_tier_cell(catalog: ServingCatalog) -> None:
    cells = build_matrix(catalog)
    covered = {(c.engine, c.tier) for c in cells}
    assert covered == {
        ("ollama", 0),
        ("llama-swap", 0),
        ("sglang", 0),
        ("ollama-cloud", 1),
        ("openrouter", 2),
    }
    # Exactly one cell per (engine, tier) group — no duplicates, no skips.
    assert len(cells) == len(covered)


def test_matrix_groups_all_members(catalog: ServingCatalog) -> None:
    ollama = next(c for c in cells_by_key(catalog) if (c.engine, c.tier) == ("ollama", 0))
    assert set(ollama.members) == {"granite4-tiny-h", "big-ollama"}
    # smallest preferred model is the representative that actually gets called.
    assert ollama.representative == "granite4-tiny-h"


def test_matrix_deterministic_order(catalog: ServingCatalog) -> None:
    tiers = [c.tier for c in build_matrix(catalog)]
    assert tiers == sorted(tiers)  # ordered by (tier, engine)


def cells_by_key(catalog: ServingCatalog) -> list:
    return build_matrix(catalog)


# ---------------------------------------------------------------------------
# Gate classification + disposition.
# ---------------------------------------------------------------------------


def test_gate_class_mapping() -> None:
    assert gate_class(engine="ollama", tier=0) == "local_ollama"
    assert gate_class(engine="llama-swap", tier=0) == "gpu_local"
    assert gate_class(engine="sglang", tier=0) == "gpu_local"
    assert gate_class(engine="ollama-cloud", tier=1) == "paid_cloud"
    assert gate_class(engine="openrouter", tier=2) == "frontier"


def test_local_ollama_runs_unconditionally_incl_stub(catalog: ServingCatalog) -> None:
    cell = next(c for c in build_matrix(catalog) if c.gate_class == "local_ollama")
    for stub in (True, False):
        assert cell_disposition(cell, stub=stub, gpu_ok=False, paid_ok=False) == "run"


def test_gpu_local_gated_without_flag_and_in_stub(catalog: ServingCatalog) -> None:
    cell = next(c for c in build_matrix(catalog) if c.engine == "sglang")
    assert cell_disposition(cell, stub=False, gpu_ok=False, paid_ok=False) == "gated_gpu"
    assert cell_disposition(cell, stub=False, gpu_ok=True, paid_ok=False) == "run"
    # stub forces GPU cells gated even when the flag is on — never touches VRAM.
    assert cell_disposition(cell, stub=True, gpu_ok=True, paid_ok=False) == "gated_gpu"


def test_paid_cloud_gated_without_auth_and_in_stub(catalog: ServingCatalog) -> None:
    cell = next(c for c in build_matrix(catalog) if c.gate_class == "paid_cloud")
    assert cell_disposition(cell, stub=False, gpu_ok=True, paid_ok=False) == "gated_paid"
    assert cell_disposition(cell, stub=False, gpu_ok=True, paid_ok=True) == "run"
    assert cell_disposition(cell, stub=True, gpu_ok=True, paid_ok=True) == "gated_paid"


def test_frontier_always_inert(catalog: ServingCatalog) -> None:
    cell = next(c for c in build_matrix(catalog) if c.gate_class == "frontier")
    for stub in (True, False):
        for paid in (True, False):
            assert cell_disposition(cell, stub=stub, gpu_ok=True, paid_ok=paid) == "frontier_inert"


# ---------------------------------------------------------------------------
# Cross-tier equivalence reducer (EXEC-08).
# ---------------------------------------------------------------------------


def test_extract_integer_takes_last_int() -> None:
    assert extract_integer("42") == 42
    assert extract_integer("17 + 25 = 42") == 42
    assert extract_integer("The answer is 42.") == 42
    assert extract_integer("forty-two") is None
    assert extract_integer(None) is None
    assert extract_integer("") is None


def test_equivalence_pass_when_all_tiers_agree() -> None:
    rep = equivalence_report({"a/tier0": 42, "b/tier0": 42, "c/tier1": 42})
    assert rep.equivalent is True
    assert rep.all_present is True
    assert rep.max_abs_dev == 0
    assert rep.n_tiers == 3


def test_equivalence_fail_on_deviation_beyond_tolerance() -> None:
    rep = equivalence_report({"a/tier0": 42, "b/tier1": 41}, tolerance=0)
    assert rep.equivalent is False
    assert rep.max_abs_dev == 1
    assert "deviation" in rep.note


def test_equivalence_within_tolerance() -> None:
    rep = equivalence_report({"a/tier0": 42, "b/tier1": 41}, tolerance=1)
    assert rep.equivalent is True


def test_equivalence_fail_on_unparseable() -> None:
    rep = equivalence_report({"a/tier0": 42, "b/tier1": None})
    assert rep.equivalent is False
    assert rep.all_present is False
    assert "unparseable" in rep.note


def test_single_tier_is_not_a_vacuous_pass() -> None:
    rep = equivalence_report({"only/tier0": 42})
    assert rep.equivalent is False
    assert rep.n_tiers == 1
    assert ">=2" in rep.note


def test_reference_is_42() -> None:
    assert EQUIV_REFERENCE == 42


# ---------------------------------------------------------------------------
# Driver plumbing: cell completion wires route -> lab_completion -> extraction,
# exercised with a stubbed lab_completion (no proxy, no model).
# ---------------------------------------------------------------------------


def _load_driver():
    import sys

    if "certify_execution_fabric" in sys.modules:
        return sys.modules["certify_execution_fabric"]
    path = Path(__file__).resolve().parents[3] / "scripts" / "certify_execution_fabric.py"
    spec = importlib.util.spec_from_file_location("certify_execution_fabric", path)
    assert spec is not None
    assert spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    # Register BEFORE exec so the module's dataclasses can resolve their own
    # __module__ during class creation (dataclasses look up sys.modules).
    sys.modules["certify_execution_fabric"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_cell_completion_plumbing_with_stubbed_dispatch(
    catalog: ServingCatalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver = _load_driver()
    # Route resolution reads the live catalog via get_serving_catalog; point it
    # at our synthetic one for both the driver and the client modules.
    import lab.platform.litellm_client as client
    import lab.platform.route_policy as rp

    monkeypatch.setattr(driver, "get_serving_catalog", lambda: catalog)
    monkeypatch.setattr(rp, "get_serving_catalog", lambda: catalog)

    calls: dict[str, object] = {}

    def fake_completion(*, model, messages, actor, **kw):  # type: ignore[no-untyped-def]
        calls["model"] = model
        calls["actor"] = actor
        return {
            "model": model,
            "choices": [{"message": {"content": "17 + 25 = 42"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 3, "total_tokens": 13},
        }

    monkeypatch.setattr(client, "lab_completion", fake_completion)

    cell = next(c for c in build_matrix(catalog) if c.gate_class == "local_ollama")
    res = driver._run_cell_completion(cell, timeout_sec=5)

    assert res.status == "ran"
    assert res.reached_engine is True
    assert res.answer == 42
    assert res.response_model == "granite4-tiny-h"
    assert res.route_receipt["engine"] == "ollama"
    assert res.route_receipt["tier"] == 0
    assert calls["model"] == "granite4-tiny-h"


def test_cell_completion_records_dispatch_error(
    catalog: ServingCatalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver = _load_driver()
    import lab.platform.litellm_client as client
    import lab.platform.route_policy as rp

    monkeypatch.setattr(driver, "get_serving_catalog", lambda: catalog)
    monkeypatch.setattr(rp, "get_serving_catalog", lambda: catalog)

    def boom(**kw):  # type: ignore[no-untyped-def]
        raise RuntimeError("proxy unreachable")

    monkeypatch.setattr(client, "lab_completion", boom)
    cell = next(c for c in build_matrix(catalog) if c.gate_class == "local_ollama")
    res = driver._run_cell_completion(cell, timeout_sec=5)
    assert res.status == "error"
    assert "proxy unreachable" in res.detail
    assert res.reached_engine is False


def test_enforcement_probes_pass_on_synthetic_catalog(
    catalog: ServingCatalog, monkeypatch: pytest.MonkeyPatch
) -> None:
    driver = _load_driver()
    import lab.platform.route_policy as rp

    monkeypatch.setattr(driver, "get_serving_catalog", lambda: catalog)
    monkeypatch.setattr(rp, "get_serving_catalog", lambda: catalog)
    # frontier admission guard is inert by default (no LAB_FRONTIER_PROVIDER).
    monkeypatch.delenv("LAB_FRONTIER_PROVIDER", raising=False)

    for fn in driver.ENFORCEMENT_PROBES:
        probe = fn()
        assert probe.passed, f"{probe.name} failed: {probe.detail}"
