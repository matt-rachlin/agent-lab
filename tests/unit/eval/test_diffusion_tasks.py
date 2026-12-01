"""Unit tests for the diffusion prompt task sets — CPU-only, no models."""

from __future__ import annotations

from lab.tasks.diffusion import (
    GENEVAL_SUITE,
    INTERNAL_SUITE,
    DiffCategory,
    derive_prompt_id,
    load_all,
    load_geneval_compositional,
    load_internal_100,
    to_registry_tasks,
)


def test_geneval_suite_loads_and_is_all_machine_checkable() -> None:
    tasks = load_geneval_compositional()
    assert len(tasks) == 48
    assert all(t.suite == GENEVAL_SUITE for t in tasks)
    # GenEval-style prompts are objective: every one carries a checkable expect.
    assert all(t.machine_checkable for t in tasks)
    # All six core skills present.
    cats = {t.category for t in tasks}
    assert {
        DiffCategory.SINGLE_OBJECT,
        DiffCategory.TWO_OBJECT,
        DiffCategory.COUNTING,
        DiffCategory.COLOR_BINDING,
        DiffCategory.SPATIAL_RELATION,
        DiffCategory.TEXT_IN_IMAGE,
    } <= cats


def test_internal_set_is_exactly_100() -> None:
    tasks = load_internal_100()
    assert len(tasks) == 100
    assert all(t.suite == INTERNAL_SUITE for t in tasks)
    # Most (but not all) are machine-checkable; scene/style may be free-form.
    assert sum(t.machine_checkable for t in tasks) >= 80


def test_prompt_ids_unique_within_each_suite() -> None:
    for tasks in load_all().values():
        ids = [t.prompt_id for t in tasks]
        assert len(ids) == len(set(ids))


def test_prompt_ids_are_deterministic_and_content_stable() -> None:
    first = load_geneval_compositional()
    second = load_geneval_compositional()
    assert [t.prompt_id for t in first] == [t.prompt_id for t in second]
    # Ids follow the documented derive scheme (category + sha1(prompt)[:8]).
    for t in first:
        assert t.prompt_id == derive_prompt_id(t.category, t.prompt)


def test_derive_prompt_id_is_pure() -> None:
    a = derive_prompt_id(DiffCategory.COUNTING, "a photo of three apples")
    b = derive_prompt_id(DiffCategory.COUNTING, "a photo of three apples")
    assert a == b == "counting-" + a.split("-", 1)[1]
    assert a != derive_prompt_id(DiffCategory.COUNTING, "a photo of four apples")


def test_counting_expectations_are_structured() -> None:
    counting = [t for t in load_geneval_compositional() if t.category is DiffCategory.COUNTING]
    assert counting
    for t in counting:
        assert t.expect.counts  # object -> count
        assert all(v >= 1 for v in t.expect.counts.values())


def test_to_registry_tasks_maps_prompt_and_expectation() -> None:
    tasks = load_geneval_compositional()[:3]
    rows = to_registry_tasks(tasks)
    assert len(rows) == 3
    for src, row in zip(tasks, rows, strict=True):
        assert row.slug == src.prompt_id
        assert row.input == src.prompt
        assert row.category == src.category.value
        assert row.success_predicate is not None
        assert row.success_predicate["type"] == "diffusion_expectation"
