"""Live activation-cache smoke — the rung-2 validation for lab-interp.

ADR-054 milestone 2. Loads ``gpt2`` (TransformerLens' canonical model) on
CPU, runs a real forward pass through :func:`install_activation_cache`,
and asserts real activations come back for exactly the requested hook
points with the right shapes. This is the first *non-mocked* exercise of
the interp read path — it is what lifts ``lab-interp`` from rung 1 (built,
mocked) to rung 2 (validated end-to-end against a live model), opening the
Interpretability track (ADR-053 §5).

Marked ``integration``: downloads gpt2 weights from HuggingFace and needs
the ``interp`` extra (``uv sync --all-packages --all-extras``). Excluded
from the default unit suite; run via ``just test-integration`` or
``pytest -m integration``.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration

# Skip cleanly if the opt-in interp extra is absent.
pytest.importorskip("transformer_lens")


def test_gpt2_live_activation_cache_cpu() -> None:
    import torch
    from lab.interp.hooks import install_activation_cache

    d_model = 768  # gpt2-small residual-stream width
    layers = [0, 6, 11]  # gpt2-small has 12 blocks (0..11)
    expected = [f"blocks.{i}.hook_resid_post" for i in layers]

    # device="cpu" makes this deterministic and GPU-independent: it never
    # competes for the 12 GB budget, so it runs in CI-like conditions.
    with install_activation_cache("gpt2", layers=layers, device="cpu") as handle:
        assert handle.hook_points == expected

        acts = handle.forward("The Eiffel Tower is in the city of")

        # Real activations for exactly the requested hook points.
        assert set(acts) == set(expected)
        for name in expected:
            tensor = acts[name]
            assert isinstance(tensor, torch.Tensor)
            assert tensor.ndim == 3  # [batch, seq, d_model]
            assert tensor.shape[0] == 1
            assert tensor.shape[-1] == d_model
            assert tensor.shape[1] >= 1
            assert torch.isfinite(tensor).all()

    # Post-close the handle must refuse to act (GPU/CPU memory released).
    with pytest.raises(RuntimeError):
        handle.forward("anything")
