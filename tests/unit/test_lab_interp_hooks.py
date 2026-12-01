"""Unit tests for lab.interp.hooks.

Scope:
    - module imports clean with ``transformer_lens`` absent;
    - ``install_activation_cache`` raises ``RuntimeError`` on a missing
      ``transformer_lens`` dep, with the documented install hint;
    - ``ActivationCacheHandle`` works as a context manager and
      delegates ``forward`` to the wrapped model's ``run_with_cache``,
      including the hook-point name filter and post-close errors.
"""

from __future__ import annotations

import builtins
import importlib
import sys
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import lab.interp.hooks as hooks_mod
import pytest
from lab.interp.hooks import ActivationCacheHandle, install_activation_cache


def test_module_imports_without_transformer_lens(monkeypatch: pytest.MonkeyPatch) -> None:
    """Importing the module must not require ``transformer_lens``.

    We force the dep to be unimportable, drop the cached module, and
    re-import — the module-level code must still load cleanly.
    """
    monkeypatch.setitem(sys.modules, "transformer_lens", None)
    monkeypatch.delitem(sys.modules, "lab.interp.hooks", raising=False)

    real_import = builtins.__import__

    def _blocked_import(
        name: str,
        globals: Any = None,
        locals: Any = None,
        fromlist: Any = (),
        level: int = 0,
    ) -> Any:
        if name == "transformer_lens":
            raise ImportError("blocked for test")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _blocked_import)

    reimported = importlib.import_module("lab.interp.hooks")
    assert hasattr(reimported, "install_activation_cache")
    assert hasattr(reimported, "ActivationCacheHandle")


def test_install_activation_cache_raises_when_transformer_lens_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``install_activation_cache`` must raise a clear RuntimeError."""

    def _missing(_name: str) -> ModuleType:
        raise ImportError("no transformer_lens")

    monkeypatch.setattr(hooks_mod, "importlib", SimpleNamespace(import_module=_missing))

    with pytest.raises(RuntimeError) as excinfo:
        install_activation_cache("qwen2.5-7b")

    msg = str(excinfo.value)
    assert "transformer_lens not installed" in msg
    assert "pip install transformer-lens" in msg


def test_install_activation_cache_calls_from_pretrained_and_builds_handle(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Happy path: a fake ``transformer_lens`` module is wired in.

    Verifies ``layers`` expand to ``blocks.{i}.hook_resid_post`` and are
    deduped against explicit ``hook_points``.
    """
    fake_model = MagicMock(name="HookedTransformer-instance")
    fake_cls = MagicMock(name="HookedTransformer-class")
    fake_cls.from_pretrained.return_value = fake_model
    fake_tl = SimpleNamespace(HookedTransformer=fake_cls)

    monkeypatch.setattr(
        hooks_mod,
        "importlib",
        SimpleNamespace(import_module=lambda _name: fake_tl),
    )

    handle = install_activation_cache(
        "qwen2.5-7b",
        layers=[12, 13],
        hook_points=["blocks.12.hook_resid_post", "blocks.0.hook_mlp_out"],
    )

    fake_cls.from_pretrained.assert_called_once_with("qwen2.5-7b")
    assert isinstance(handle, ActivationCacheHandle)
    # Dedup must collapse blocks.12.hook_resid_post (appears in both lists).
    assert handle.hook_points == [
        "blocks.12.hook_resid_post",
        "blocks.0.hook_mlp_out",
        "blocks.13.hook_resid_post",
    ]


def test_activation_cache_handle_context_manager_smoke() -> None:
    """Context manager + forward() smoke test with a fake model."""
    fake_cache = {"blocks.12.hook_resid_post": "tensor-stub"}
    fake_model = MagicMock(name="HookedTransformer")
    fake_model.run_with_cache.return_value = ("logits-stub", fake_cache)

    with ActivationCacheHandle(fake_model, hook_points=["blocks.12.hook_resid_post"]) as handle:
        out = handle.forward("hello world")

    fake_model.run_with_cache.assert_called_once_with(
        "hello world", names_filter=["blocks.12.hook_resid_post"]
    )
    assert out == {"blocks.12.hook_resid_post": "tensor-stub"}

    # Post-close: both .model and .forward must refuse to act.
    with pytest.raises(RuntimeError):
        _ = handle.model
    with pytest.raises(RuntimeError):
        handle.forward("anything")


def test_activation_cache_handle_default_names_filter_is_none() -> None:
    """Empty hook_points ⇒ TransformerLens default cache (names_filter=None)."""
    fake_model = MagicMock()
    fake_model.run_with_cache.return_value = ("logits", {})

    handle = ActivationCacheHandle(fake_model, hook_points=[])
    handle.forward("prompt")
    fake_model.run_with_cache.assert_called_once_with("prompt", names_filter=None)


def test_logits_delegates_to_model_call() -> None:
    """``logits`` calls the model directly (returns output logits)."""
    fake_model = MagicMock(name="HookedTransformer")
    fake_model.return_value = "logits-stub"

    handle = ActivationCacheHandle(fake_model)
    assert handle.logits("prompt") == "logits-stub"
    fake_model.assert_called_once_with("prompt")

    handle.close()
    with pytest.raises(RuntimeError):
        handle.logits("x")


def test_run_with_intervention_passes_fwd_hooks() -> None:
    """``run_with_intervention`` forwards ``interventions`` as ``fwd_hooks``."""
    fake_model = MagicMock(name="HookedTransformer")
    fake_model.run_with_hooks.return_value = "intervened-logits"

    def _fn(activation: Any, hook: Any) -> Any:
        return activation

    interventions = [("blocks.0.hook_resid_post", _fn)]
    handle = ActivationCacheHandle(fake_model)
    out = handle.run_with_intervention("prompt", interventions)

    assert out == "intervened-logits"
    fake_model.run_with_hooks.assert_called_once_with("prompt", fwd_hooks=interventions)

    handle.close()
    with pytest.raises(RuntimeError):
        handle.run_with_intervention("x", interventions)


def test_intervention_builders_return_named_callables() -> None:
    """Every builder returns a ``(hook_point, callable)`` pair (torch-free)."""
    from lab.interp.hooks import (
        add_direction,
        mean_ablation,
        patch_activation,
        zero_ablation,
    )

    cases = [
        zero_ablation("h"),
        mean_ablation("h", MagicMock()),
        patch_activation("h", MagicMock()),
        add_direction("h", MagicMock()),
    ]
    for name, fn in cases:
        assert name == "h"
        assert callable(fn)


def test_intervention_builders_behavior() -> None:
    """Builder callables transform a real tensor as documented."""
    torch = pytest.importorskip("torch")
    from lab.interp.hooks import (
        add_direction,
        mean_ablation,
        patch_activation,
        zero_ablation,
    )

    act = torch.ones(2, 3)

    _, zero_fn = zero_ablation("h")
    assert torch.equal(zero_fn(act, None), torch.zeros(2, 3))

    direction = torch.tensor([1.0, 2.0, 3.0])
    _, add_fn = add_direction("h", direction, coeff=2.0)
    assert torch.equal(add_fn(act, None), act + 2.0 * direction)

    replacement = torch.full((2, 3), 5.0)
    _, patch_fn = patch_activation("h", replacement)
    assert torch.equal(patch_fn(act, None), replacement)

    mean = torch.full((2, 3), 7.0)
    _, mean_fn = mean_ablation("h", mean)
    assert torch.equal(mean_fn(act, None), mean.to(act.dtype))


def test_head_ablation_zeros_only_target_heads() -> None:
    """head_ablation zeros the named heads' z-slice, leaves others intact."""
    torch = pytest.importorskip("torch")
    from lab.interp.hooks import head_ablation

    # [batch=1, seq=2, n_heads=4, d_head=3], all ones.
    act = torch.ones(1, 2, 4, 3)
    hook_point, fn = head_ablation(9, [1, 3])
    assert hook_point == "blocks.9.attn.hook_z"

    out = fn(act, None)
    assert torch.equal(out[:, :, 1, :], torch.zeros(1, 2, 3))
    assert torch.equal(out[:, :, 3, :], torch.zeros(1, 2, 3))
    # Non-target heads are untouched.
    assert torch.equal(out[:, :, 0, :], torch.ones(1, 2, 3))
    assert torch.equal(out[:, :, 2, :], torch.ones(1, 2, 3))
