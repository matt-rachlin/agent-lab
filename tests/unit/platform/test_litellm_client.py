"""Unit tests for `lab.platform.litellm_client.classify_layer`.

Per ADR-035, classification routes models to L1 (local) / L2 (Ollama
Cloud open-source) / L3 (frontier proprietary or expensive OS).
Order matters: frontier > cloud > local (precedence).
"""

from __future__ import annotations

import pytest

from lab.platform.litellm_client import classify_layer

# ---------- L1 — local ----------


@pytest.mark.parametrize(
    "model_id",
    [
        "qwen3-14b-q4",
        "qwen3-8b",
        "gemma4-12b",
        "deepseek-r1-7b",
        "deepseek-r1-14b",
        "llama-3.3-8b",
        "phi-3-mini-local",
    ],
)
def test_local_models(model_id: str) -> None:
    assert classify_layer(model_id) == "local"


@pytest.mark.parametrize(
    "model_id",
    [
        "mistral-7b-q4_k_m",
        "qwen3-coder-7b-q5",
        "model-q8-quantized",
    ],
)
def test_quantized_local_suffix_models(model_id: str) -> None:
    """Models with q4/q5/q8 suffixes route to L1."""
    assert classify_layer(model_id) == "local"


# ---------- L2 — cloud open-source ----------


@pytest.mark.parametrize(
    "model_id",
    [
        "kimi-k2.6-cloud",
        "minimax-m3-cloud",
        "gpt-oss-20b-cloud",
        "gpt-oss-120b-cloud",
        "glm-5.1-cloud",
        "deepseek-v4-pro-cloud",
    ],
)
def test_l2_cloud_models(model_id: str) -> None:
    assert classify_layer(model_id) == "cloud"


# ---------- L3 — frontier ----------


@pytest.mark.parametrize(
    "model_id",
    [
        "claude-opus-4-7",
        "claude-sonnet-4-6",
        "claude-haiku-4-5-20251001",
        "claude-fable-5",
        "gpt-5-turbo",
        "gpt-5",
        "gemini-2.5-pro",
        "gemini-3-flash",
        "o1-preview",
        "o3-mini",
        "qwen3-coder-480b-cloud",
        "deepseek-r1-671b",
    ],
)
def test_l3_frontier_models(model_id: str) -> None:
    assert classify_layer(model_id) == "frontier"


# ---------- Precedence ----------


def test_frontier_beats_cloud_for_qwen_coder_480b() -> None:
    """qwen3-coder-480b-cloud has -cloud suffix but is L3 (precedence: frontier > cloud)."""
    assert classify_layer("qwen3-coder-480b-cloud") == "frontier"


def test_cloud_beats_local_for_qwen3_cloud() -> None:
    """A cloud variant of an otherwise-local-named model is L2."""
    # If we ever introduce qwen3-14b-cloud, it's L2 not L1 even though
    # "qwen3-" is in the local-hints list.
    assert classify_layer("qwen3-30b-a3b-cloud") == "cloud"


# ---------- Fallback ----------


def test_unknown_model_defaults_to_cloud() -> None:
    """Conservative: unknown model IDs route to L2 (the agent-drive default)."""
    assert classify_layer("acme-model-2026") == "cloud"
    assert classify_layer("some-new-thing") == "cloud"
