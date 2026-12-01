"""The legacy diffusion cache-pin import remains source-compatible."""

from __future__ import annotations

from lab.diffusion.hf_env import pin_hf_cache as legacy_pin

from lab.platform.hf_env import pin_hf_cache as shared_pin


def test_diffusion_cache_pin_is_shared_policy() -> None:
    assert legacy_pin is shared_pin
