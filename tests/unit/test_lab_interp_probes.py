"""Unit tests for lab.interp.probes.

Scope:
    - ``import lab.interp.probes`` is clean without torch/transformer_lens;
    - ``attach_linear_probe`` returns an untrained probe that refuses to
      evaluate before ``fit``;
    - ``LinearProbe`` actually learns a linearly-separable feature from
      (mocked) activations — accuracy 1.0 on a trivial two-class set.

The model is mocked (``handle.forward`` returns crafted activation tensors),
so no real HookedTransformer / network is needed. torch itself is real and
guarded via ``importorskip`` — present in the gate env via the reranker
extra, skipped on a lean box.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from lab.interp.probes import LinearProbe, attach_linear_probe

HOOK = "blocks.0.hook_resid_post"


def test_module_and_attach_do_not_require_torch() -> None:
    """attach returns an untrained probe; evaluate before fit raises."""
    handle = MagicMock(name="ActivationCacheHandle")
    probe = attach_linear_probe(handle, HOOK, output_dim=2)
    assert isinstance(probe, LinearProbe)
    assert probe.hook_point == HOOK
    with pytest.raises(RuntimeError):
        probe.evaluate(["p"], [0])


def _mock_handle_with(features: dict[str, list[float]]) -> Any:
    """Handle whose forward(prompt) yields a [1, 1, d] tensor per prompt."""
    torch = pytest.importorskip("torch")
    handle = MagicMock(name="ActivationCacheHandle")

    def _forward(prompt: str) -> dict[str, Any]:
        vec = torch.tensor(features[prompt], dtype=torch.float32)
        return {HOOK: vec.reshape(1, 1, -1)}  # [batch, seq, d]

    handle.forward.side_effect = _forward
    return handle


def test_probe_learns_linearly_separable_feature() -> None:
    """A probe fit on separable activations reaches accuracy 1.0."""
    pytest.importorskip("torch")

    # Class 0 lives on axis 0, class 1 on axis 1 — trivially separable.
    features = {
        "a": [3.0, 0.0, 0.0, 0.0],
        "b": [0.0, 3.0, 0.0, 0.0],
        "c": [2.5, 0.2, 0.1, 0.0],
        "d": [0.1, 2.7, 0.0, 0.2],
    }
    prompts = ["a", "b", "c", "d"]
    labels = [0, 1, 0, 1]
    handle = _mock_handle_with(features)

    probe = attach_linear_probe(handle, HOOK, output_dim=2)
    probe.fit(prompts, labels, epochs=300, lr=5e-2)

    result = probe.evaluate(prompts, labels)
    assert result["accuracy"] == 1.0
    assert result["predictions"] == labels
    assert probe._in_dim == 4


def test_probe_infers_in_dim_at_fit_time() -> None:
    """in_dim is read from the activation width, not supplied up front."""
    pytest.importorskip("torch")
    features = {"x": [1.0, 0.0, 0.0], "y": [0.0, 1.0, 0.0]}
    handle = _mock_handle_with(features)
    probe = attach_linear_probe(handle, HOOK, output_dim=2)
    probe.fit(["x", "y"], [0, 1], epochs=50)
    assert probe._in_dim == 3
