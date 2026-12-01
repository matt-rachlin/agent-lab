"""Unit tests for `lab.platform.model_tier` (ADR-026 control 2)."""

from __future__ import annotations

import pytest

from lab.platform import model_tier
from lab.platform.model_tier import TIER_OVERRIDES, classify_tier


def test_local_models_classify_as_tier_0() -> None:
    for m in (
        "qwen3-14b-q4",
        "qwen3-4b-ft-toolcall-q4-latest",
        "gemma4-12b",
        "gpt-oss-20b-local",
        "llama-3.3-70b-q4",
        "phi-4-reasoning-14b",
    ):
        assert classify_tier(m) == 0, m


def test_cloud_suffix_classifies_as_tier_1() -> None:
    for m in (
        "glm-5.1-cloud",
        "kimi-k2.6-cloud",
        "deepseek-v4-pro-cloud",
        "minimax-m3-cloud",
        "qwen3.6-27b-cloud",
        "gpt-oss-120b-cloud",
        "qwen3-coder-480b-cloud",
    ):
        assert classify_tier(m) == 1, m


def test_frontier_suffix_classifies_as_tier_2() -> None:
    for m in ("placeholder-frontier", "claude-opus-frontier", "gpt-5-frontier"):
        assert classify_tier(m) == 2, m


def test_case_insensitive() -> None:
    assert classify_tier("GLM-5.1-CLOUD") == 1
    assert classify_tier("Placeholder-Frontier") == 2


def test_empty_string_is_tier_0() -> None:
    assert classify_tier("") == 0


def test_override_takes_precedence(monkeypatch: pytest.MonkeyPatch) -> None:
    """A model name that doesn't end -cloud but IS cloud can be overridden."""
    monkeypatch.setattr(model_tier, "TIER_OVERRIDES", {"weird-name-no-suffix": 1})
    assert classify_tier("weird-name-no-suffix") == 1
    # Default rules still apply to everything else.
    assert classify_tier("qwen3-14b-q4") == 0


def test_default_overrides_is_empty() -> None:
    """The module-level dict should not be populated by default. If a future
    cloud model needs an override the operator adds it deliberately."""
    assert TIER_OVERRIDES == {}
