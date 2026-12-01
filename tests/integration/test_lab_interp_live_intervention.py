"""Live causal-intervention smoke for lab-interp (ADR-054 M3).

Loads gpt2 on CPU and exercises the *causal* path, not just observation:
a targeted forward-pass intervention must change the model's next-token
logits — the behavioral delta the ADR-054 §2 validation bar is defined
over. Also trains a linear probe on real gpt2 activations end-to-end.

Marked ``integration``: downloads gpt2 weights and needs the ``interp``
extra (``uv sync --all-packages --all-extras``). Excluded from the default
unit suite; run via ``just test-integration`` or ``pytest -m integration``.
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration

pytest.importorskip("transformer_lens")


def test_gpt2_zero_ablation_changes_next_token_logits() -> None:
    """Zero-ablating a mid-layer residual stream must move the logits."""
    import torch
    from lab.interp.hooks import install_activation_cache, zero_ablation

    prompt = "The Eiffel Tower is in the city of"
    with install_activation_cache("gpt2", device="cpu") as handle:
        clean = handle.logits(prompt)  # [1, seq, vocab]
        ablated = handle.run_with_intervention(prompt, [zero_ablation("blocks.6.hook_resid_post")])

        assert clean.shape == ablated.shape
        clean_last = clean[0, -1, :]
        ablated_last = ablated[0, -1, :]

        # A whole-residual ablation is a large causal perturbation: the
        # next-token distribution must change well beyond numerical noise.
        assert not torch.allclose(clean_last, ablated_last, atol=1e-3)
        assert (clean_last - ablated_last).abs().max().item() > 1.0


def test_gpt2_patch_is_a_noop_when_replacing_with_own_activation() -> None:
    """Sanity: patching a hook with its own cached value changes nothing.

    Guards against a broken intervention path that silently perturbs the
    run — a self-patch is the identity, so logits must match the clean run.
    """
    import torch
    from lab.interp.hooks import install_activation_cache, patch_activation

    prompt = "Paris is the capital of"
    hook = "blocks.6.hook_resid_post"
    with install_activation_cache("gpt2", hook_points=[hook], device="cpu") as handle:
        clean = handle.logits(prompt)
        cached = handle.forward(prompt)[hook]
        patched = handle.run_with_intervention(prompt, [patch_activation(hook, cached)])
        assert torch.allclose(clean[0, -1, :], patched[0, -1, :], atol=1e-4)


def test_gpt2_probe_fits_on_real_activations() -> None:
    """A probe trains on real gpt2 activations to separate two topics."""
    from lab.interp.hooks import install_activation_cache
    from lab.interp.probes import attach_linear_probe

    hook = "blocks.6.hook_resid_post"
    # Two clearly-different topics — separable in mid-layer residual space.
    countries = ["France is a country", "Japan is a country", "Brazil is a country"]
    animals = ["A cat is an animal", "A dog is an animal", "A horse is an animal"]
    prompts = countries + animals
    labels = [0, 0, 0, 1, 1, 1]

    with install_activation_cache("gpt2", hook_points=[hook], device="cpu") as handle:
        probe = attach_linear_probe(handle, hook, output_dim=2)
        probe.fit(prompts, labels, epochs=300, lr=1e-2)
        result = probe.evaluate(prompts, labels)

    # Trivially-separable topics ⇒ the probe should fit the training set.
    assert result["accuracy"] >= 0.83  # ≥ 5/6
