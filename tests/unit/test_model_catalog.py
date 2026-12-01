"""Single-source-of-truth tests for lab.observability.model_catalog.

Binds the four historically-duplicated copies of the classification tables to
the canonical catalog so they can't silently drift again:

- ``lab.platform.model_tier`` (tier suffix rules + overrides)
- ``lab.observability.quota`` (cost weights)
- ``lab.platform.litellm_client`` (LOCAL_MODEL_HINTS — read-only guard)
- ``apps/eval-dashboard/pages/3_Leaderboard.py`` (its own copy, extracted by AST)
"""

from __future__ import annotations

import ast
from pathlib import Path

from lab.observability import model_catalog as cat
from lab.observability import quota
from lab.observability.cost import MODEL_PRICES


# --------------------------------------------------------------------------
# tier classification wiring
# --------------------------------------------------------------------------
def test_model_tier_uses_catalog_tables() -> None:
    from lab.platform import model_tier

    # TIER_OVERRIDES is the same object shared from the catalog.
    assert model_tier.TIER_OVERRIDES is cat.TIER_OVERRIDES
    assert model_tier.classify_tier("deepseek-v4-pro-cloud") == 1
    assert model_tier.classify_tier("qwen3-14b-q4") == 0
    assert model_tier.classify_tier("placeholder-frontier") == 2


# --------------------------------------------------------------------------
# quota weights wiring + drift fix
# --------------------------------------------------------------------------
def test_quota_weights_are_catalog_weights() -> None:
    assert quota._MODEL_WEIGHTS is cat.MODEL_WEIGHTS


def test_drifted_quota_keys_fixed() -> None:
    """The stale keys are replaced by the canonical current names."""
    assert "deepseek-v4-pro-cloud" in cat.MODEL_WEIGHTS
    assert "kimi-k2.6-cloud" in cat.MODEL_WEIGHTS
    # The dead route's key is gone (no ollama manifest backed it).
    assert "kimi-k2-thinking-cloud" not in cat.MODEL_WEIGHTS


def test_weight_keys_match_cost_table_for_canonical_cloud_names() -> None:
    """Every canonical (non-legacy) cloud weight key must be a known cost id,
    so quota + cost never disagree about which models exist."""
    legacy = {"deepseek-v31-671b-cloud"}  # still-routed legacy alias, kept for history
    for key in cat.MODEL_WEIGHTS:
        if key in legacy:
            continue
        assert key in MODEL_PRICES, f"weight key {key!r} absent from cost.MODEL_PRICES"


# --------------------------------------------------------------------------
# LOCAL_MODEL_HINTS: guard the litellm_client copy (read-only)
# --------------------------------------------------------------------------
def test_litellm_client_local_hints_match_catalog() -> None:
    from lab.platform.litellm_client import LOCAL_MODEL_HINTS

    assert LOCAL_MODEL_HINTS == cat.LOCAL_MODEL_HINTS


# --------------------------------------------------------------------------
# dashboard drift: bind its private copy to the canonical tables + classifier
# --------------------------------------------------------------------------
_DASHBOARD = (
    Path(__file__).resolve().parents[2] / "apps" / "eval-dashboard" / "pages" / "3_Leaderboard.py"
)


def _extract_dashboard(name: str) -> object:
    """Pull a module-level literal / function out of the dashboard file by AST
    without executing it (it imports streamlit, absent from the root venv)."""
    tree = ast.parse(_DASHBOARD.read_text())
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if isinstance(tgt, ast.Name) and tgt.id == name:
                    return ast.literal_eval(node.value)
        if isinstance(node, ast.FunctionDef) and node.name == name:
            # Compile the function alone with the two hint tuples in scope.
            local_hints = _extract_dashboard("_LOCAL_HINTS")
            frontier_hints = _extract_dashboard("_FRONTIER_HINTS")
            g: dict[str, object] = {"_LOCAL_HINTS": local_hints, "_FRONTIER_HINTS": frontier_hints}
            mod = ast.Module(body=[node], type_ignores=[])
            exec(compile(mod, str(_DASHBOARD), "exec"), g)
            return g[name]
    raise AssertionError(f"{name} not found in {_DASHBOARD}")


def test_dashboard_local_hints_match_catalog() -> None:
    local_hints = _extract_dashboard("_LOCAL_HINTS")
    assert tuple(local_hints) == cat.LOCAL_MODEL_HINTS  # type: ignore[arg-type]


def test_dashboard_classifier_agrees_with_canonical_layer() -> None:
    from lab.platform.litellm_client import classify_layer

    dash_classify = _extract_dashboard("_classify_tier")
    # Ids where the dashboard string-hint rules and the canonical classifier
    # must agree (local / cloud / frontier).
    for model_id in (
        "qwen3-14b-q4",
        "gemma4-12b",
        "gpt-oss-20b-cloud",
        "deepseek-v4-pro-cloud",
        "claude-opus-4-7",
        "qwen3-coder-480b-cloud",
    ):
        assert dash_classify(model_id) == classify_layer(model_id), model_id  # type: ignore[operator]
