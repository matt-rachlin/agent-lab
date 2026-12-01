"""Pins the D5 stratified sampler discipline per 2026-06-15 audit P7.12."""

from __future__ import annotations

from lab.sweep.samplers import stratified_per_category


def _fixture() -> dict[str, list[str]]:
    return {
        "simple": [f"simple_{i}" for i in range(20)],
        "multiple": [f"multiple_{i}" for i in range(20)],
        "parallel": [f"parallel_{i}" for i in range(20)],
        "parallel_multiple": [f"parallel_multiple_{i}" for i in range(20)],
    }


def test_per_category_count() -> None:
    by_cat = _fixture()
    out = stratified_per_category(by_cat, per_category=8, seed=7)
    # Exactly per_category per category present
    for cat in by_cat:
        count = sum(1 for slug in out if slug.startswith(cat))
        # parallel/parallel_multiple share a prefix; do precise check
        if cat == "parallel":
            count = sum(
                1
                for slug in out
                if slug.startswith("parallel_") and not slug.startswith("parallel_multiple_")
            )
        assert count == 8, f"category {cat!r} contributed {count}, expected 8"
    assert len(out) == 8 * len(by_cat)


def test_deterministic_same_seed() -> None:
    by_cat = _fixture()
    out_a = stratified_per_category(by_cat, per_category=8, seed=7)
    out_b = stratified_per_category(by_cat, per_category=8, seed=7)
    assert out_a == out_b


def test_different_seeds_different_orders() -> None:
    by_cat = _fixture()
    out_7 = stratified_per_category(by_cat, per_category=8, seed=7)
    out_8 = stratified_per_category(by_cat, per_category=8, seed=8)
    assert out_7 != out_8, "different seeds must produce different orderings"
