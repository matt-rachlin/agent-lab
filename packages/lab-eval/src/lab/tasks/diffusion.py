"""Diffusion prompt task sets — GenEval-style compositional + lab-internal 100.

Two bundled suites (plan §2.2 "Task sets under ``lab.tasks.diffusion``"):

- **``geneval-compositional-v1``** — a GenEval-style compositional battery across
  the six standard skills (single object, two-object, counting, color binding,
  spatial relation, text-in-image), every prompt carrying a *machine-checkable*
  expectation (objects / counts / colors / relation / text) an object detector or
  OCR pass can grade objectively.
- **``lab-internal-100-v1``** — a lab-authored 100-prompt internal set spanning the
  same skills plus attribute binding, scenes, and style, with machine-checkable
  expectations where the prompt admits them.

Prompt ids are **deterministic and content-stable**: ``"{category}-{sha1(prompt)[:8]}"``
by default (an explicit ``id`` in the data file wins). The same prompt always gets
the same id across loads and machines — the property the sweep driver keys seeds
and ``gen_scores`` rows on.

Data lives in YAML under ``lab/tasks/diffusion_data/`` and loads via
``importlib.resources`` so it ships with the wheel. Pure stdlib+pydantic+yaml —
no torch, importable in the gate venv.
"""

from __future__ import annotations

import enum
import hashlib
from collections.abc import Iterable
from importlib.resources import files
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field

from lab.tasks.registry import Task, TaskRubric

_DATA_PACKAGE = "lab.tasks"
_DATA_SUBDIR = "diffusion_data"

GENEVAL_SUITE = "geneval-compositional-v1"
INTERNAL_SUITE = "lab-internal-100-v1"


class DiffCategory(enum.StrEnum):
    """Compositional skill a prompt exercises (GenEval taxonomy + lab extras)."""

    SINGLE_OBJECT = "single_object"
    TWO_OBJECT = "two_object"
    COUNTING = "counting"
    COLOR_BINDING = "color_binding"
    SPATIAL_RELATION = "spatial_relation"
    TEXT_IN_IMAGE = "text_in_image"
    # lab-internal extras (still gradable where an expectation is set)
    ATTRIBUTE_BINDING = "attribute_binding"
    SCENE = "scene"
    STYLE = "style"


class Expectation(BaseModel):
    """The machine-checkable expected content of a prompt (all fields optional).

    A downstream grader (GenEval detector / OCR / VQAScore) reads whichever fields
    are populated. When *all* are empty the prompt is not machine-checkable and is
    graded by a learned metric only.
    """

    model_config = ConfigDict(extra="forbid")

    #: Objects that must appear (detector-checkable).
    objects: list[str] = Field(default_factory=list)
    #: Object → required instance count.
    counts: dict[str, int] = Field(default_factory=dict)
    #: Object → required color.
    colors: dict[str, str] = Field(default_factory=dict)
    #: Object → non-color attribute (material/shape/state).
    attributes: dict[str, str] = Field(default_factory=dict)
    #: Spatial relation keyword (``left_of``/``right_of``/``above``/``below``).
    relation: str | None = None
    #: ``[subject, reference]`` for the relation.
    relation_args: list[str] = Field(default_factory=list)
    #: Exact text the image should render (OCR-checkable).
    text: str | None = None

    @property
    def machine_checkable(self) -> bool:
        return bool(
            self.objects
            or self.counts
            or self.colors
            or self.attributes
            or self.relation
            or self.text
        )


class DiffusionPromptTask(BaseModel):
    """One diffusion prompt with its category, deterministic id, and expectation."""

    model_config = ConfigDict(extra="forbid")

    suite: str
    prompt_id: str
    category: DiffCategory
    prompt: str
    expect: Expectation = Field(default_factory=Expectation)

    @property
    def machine_checkable(self) -> bool:
        return self.expect.machine_checkable


def derive_prompt_id(category: DiffCategory, prompt: str) -> str:
    """Deterministic content-stable id: ``"{category}-{sha1(prompt)[:8]}"``."""
    digest = hashlib.sha1(prompt.strip().encode("utf-8"), usedforsecurity=False).hexdigest()[:8]
    return f"{category.value}-{digest}"


def _parse_suite(raw: Any, source: str) -> list[DiffusionPromptTask]:
    """Validate a loaded suite dict into typed tasks (shared by both loaders)."""
    if not isinstance(raw, dict) or "tasks" not in raw or "suite" not in raw:
        raise ValueError(f"{source}: expected a dict with `suite` and `tasks` keys")
    suite = str(raw["suite"])
    tasks: list[DiffusionPromptTask] = []
    seen: set[str] = set()
    for entry in raw["tasks"]:
        if not isinstance(entry, dict):
            raise ValueError(f"{source}: each task must be a mapping, got {type(entry)!r}")
        category = DiffCategory(entry["category"])
        prompt = str(entry["prompt"])
        prompt_id = str(entry.get("id") or derive_prompt_id(category, prompt))
        if prompt_id in seen:
            raise ValueError(f"{source}: duplicate prompt id {prompt_id!r}")
        seen.add(prompt_id)
        expect = Expectation.model_validate(entry.get("expect") or {})
        tasks.append(
            DiffusionPromptTask(
                suite=suite,
                prompt_id=prompt_id,
                category=category,
                prompt=prompt,
                expect=expect,
            )
        )
    return tasks


def load_suite(path: Path) -> list[DiffusionPromptTask]:
    """Load a diffusion prompt suite from a YAML file.

    Format: top-level ``suite`` + ``tasks`` list. Each task carries ``category``,
    ``prompt``, an optional explicit ``id`` (else derived), and an optional
    ``expect`` block. Duplicate ids within a suite are rejected.
    """
    return _parse_suite(yaml.safe_load(path.read_text(encoding="utf-8")), str(path))


def _load_bundled(filename: str) -> list[DiffusionPromptTask]:
    resource = files(_DATA_PACKAGE).joinpath(_DATA_SUBDIR, filename)
    return _parse_suite(yaml.safe_load(resource.read_text(encoding="utf-8")), filename)


def load_geneval_compositional() -> list[DiffusionPromptTask]:
    """The GenEval-style compositional battery (all machine-checkable)."""
    return _load_bundled("geneval_compositional.yaml")


def load_internal_100() -> list[DiffusionPromptTask]:
    """The lab-authored 100-prompt internal set."""
    return _load_bundled("internal_100.yaml")


def load_all() -> dict[str, list[DiffusionPromptTask]]:
    """Both bundled suites keyed by suite name."""
    return {
        GENEVAL_SUITE: load_geneval_compositional(),
        INTERNAL_SUITE: load_internal_100(),
    }


def to_registry_tasks(tasks: Iterable[DiffusionPromptTask]) -> list[Task]:
    """Map diffusion prompt tasks onto the ``lab.tasks`` DB schema.

    The prompt becomes the task ``input``; the structured expectation rides in
    ``success_predicate`` (type ``diffusion_expectation``) so a driver can pull it
    back without importing this module, and a ``custom`` rubric marks it as
    detector/OCR-graded rather than exact-match.
    """
    rows: list[Task] = []
    for t in tasks:
        expect = t.expect.model_dump(exclude_defaults=True)
        rows.append(
            Task(
                suite=t.suite,
                slug=t.prompt_id,
                category=t.category.value,
                input=t.prompt,
                success_predicate={"type": "diffusion_expectation", **expect} if expect else None,
                rubric=TaskRubric(type="custom"),
            )
        )
    return rows


__all__ = [
    "GENEVAL_SUITE",
    "INTERNAL_SUITE",
    "DiffCategory",
    "DiffusionPromptTask",
    "Expectation",
    "derive_prompt_id",
    "load_all",
    "load_geneval_compositional",
    "load_internal_100",
    "load_suite",
    "to_registry_tasks",
]
