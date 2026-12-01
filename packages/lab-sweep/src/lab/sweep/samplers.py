"""Stratified samplers per 2026-06-15 audit (A2 §F9).

D5 BFCL baselines used to enumerate the first N task ids per category — that's
easy-item-biased (BFCL task ids are difficulty-correlated within category).
This module replaces that with deterministic stratified sampling.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence


def stratified_per_category(
    slugs_by_category: dict[str, Sequence[str]],
    per_category: int,
    seed: int = 7,
) -> list[str]:
    """Return ``per_category`` slugs from each category, deterministically shuffled by ``seed``.

    Matches the ``scripts/bfcl_perturbed_twin.py`` round-robin discipline:
    sort categories alphabetically, then within each category sort slugs
    by ``sha256(seed||category||slug)`` and take the first ``per_category``.
    """
    out: list[str] = []
    for category, slugs in sorted(slugs_by_category.items()):
        # Deterministic shuffle: sort by sha256(seed||category||slug)
        keyed = sorted(
            slugs,
            key=lambda s: hashlib.sha256(f"{seed}||{category}||{s}".encode()).hexdigest(),
        )
        out.extend(keyed[:per_category])
    return out


__all__ = ["stratified_per_category"]
