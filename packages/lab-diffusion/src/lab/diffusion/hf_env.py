"""Compatibility import for the shared Hugging Face cache policy.

Cache routing is lab-wide policy and now lives below both perception and
generation in :mod:`lab.platform.hf_env`. Keep this module for existing callers.
"""

from __future__ import annotations

from lab.platform.hf_env import diffusion_cache_root, pin_hf_cache

__all__ = ["diffusion_cache_root", "pin_hf_cache"]
