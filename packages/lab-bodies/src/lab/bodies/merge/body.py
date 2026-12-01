"""Merge body — mergekit wrapper for weight-space model merging.

Five supported methods, all delegated to mergekit's YAML config schema:

* ``dare_ties`` (Yu et al. 2024 + Yadav et al. 2023, default) — drop +
  rescale + sign-elect.
* ``ties`` (Yadav et al. 2023) — trim + sign-elect + disjoint merge.
* ``linear`` (Wortsman et al. 2022) — model-soup style weighted average.
* ``slerp`` — spherical linear interpolation between two checkpoints.
* ``task_arithmetic`` (Ilharco et al. 2022) — base plus weighted sum of
  per-model (modelᵢ minus base) task vectors.

Soft-degrade contract: if mergekit isn't importable in the active venv,
:func:`merge_models` returns ``MergeResult(status="mergekit_unavailable")``
with a pointer to ``uv sync -E merge``. Callers that probed the body
in a lean venv (e.g. a controller scheduling an EXP-039 dispatch from
a lab-platform shell that didn't install the merge extra) get a
structured signal instead of an ``ImportError`` at import time.

Dry-run contract: ``dry_run=True`` skips the actual mergekit
invocation, returns the would-be mergekit YAML config as the result's
``reason`` field, and reports ``status="success"`` with
``runtime_sec=0.0``. Useful for unit tests and for previewing what a
dispatch will run before burning GPU time.

The body intentionally does NOT convert merged outputs to GGUF —
that's a downstream step EXP-039 handles via the existing GGUF
conversion script. The body's contract is: produce a HF-format merged
checkpoint on disk at ``config.output_path`` and report what was
merged.
"""

from __future__ import annotations

import time
from importlib.util import find_spec
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

#: Supported merge methods. The literal type is repeated on
#: :class:`MergeConfig.method` so callers get IDE completion + pydantic
#: validation; the runtime tuple is exposed for runtime membership tests.
MergeMethod = Literal["dare_ties", "linear", "slerp", "ties", "task_arithmetic"]
MERGE_METHODS: tuple[str, ...] = (
    "dare_ties",
    "linear",
    "slerp",
    "ties",
    "task_arithmetic",
)

#: mergekit's dtype names. Lab convention is ``bf16`` / ``fp16`` / ``fp32``;
#: mergekit's YAML wants ``bfloat16`` / ``float16`` / ``float32``. The
#: body normalizes one to the other so the API surface stays terse.
_DTYPE_MAP: dict[str, str] = {
    "bf16": "bfloat16",
    "fp16": "float16",
    "fp32": "float32",
}


def _mergekit_available() -> bool:
    """True iff the ``mergekit`` package can be imported in this venv.

    Uses :func:`importlib.util.find_spec` to avoid the side-effect cost
    (and import-time torch load) of an actual ``import mergekit``.
    """
    return find_spec("mergekit") is not None


# ---------------------------------------------------------------------------
# Public pydantic models
# ---------------------------------------------------------------------------


class ModelEntry(BaseModel):
    """One model to be merged.

    ``weight`` is required by every method except SLERP (which uses a
    single interpolation parameter on the second model). ``density`` is
    a per-model override for DARE-style drop-rate; when ``None`` the
    config-level density applies.
    """

    model_config = ConfigDict(frozen=True)

    model: str  # HF id or local path
    weight: float = 1.0
    density: float | None = None  # per-model override of MergeConfig.density


class MergeConfig(BaseModel):
    """Specification for one merge run."""

    model_config = ConfigDict(frozen=True)

    method: MergeMethod = "dare_ties"
    base_model: str  # HF id or local path
    models: list[ModelEntry]
    output_path: str
    dtype: Literal["bf16", "fp16", "fp32"] = "bf16"
    density: float = Field(default=0.5, ge=0.0, le=1.0)  # DARE drop rate
    weight_normalize: bool = True


class MergeResult(BaseModel):
    """Outcome of one :func:`merge_models` call.

    ``status`` is the success signal callers branch on:

    * ``success`` — mergekit ran (or dry-run completed); artifact at
      ``output_path`` (real run only).
    * ``mergekit_unavailable`` — soft-degrade; install via
      ``uv sync -E merge``. ``reason`` carries the install pointer.
    * ``error`` — mergekit raised; ``reason`` carries the exception
      summary.
    """

    model_config = ConfigDict(frozen=True)

    output_path: str
    method: str
    models_merged: list[str]
    total_params: int | None = None
    runtime_sec: float
    status: Literal["success", "mergekit_unavailable", "error"]
    reason: str | None = None


# ---------------------------------------------------------------------------
# Config translation
# ---------------------------------------------------------------------------


def _build_mergekit_yaml(config: MergeConfig) -> dict[str, Any]:
    """Translate a :class:`MergeConfig` to mergekit's YAML-config dict.

    Pure-logic — no IO, no mergekit import. Exposed at module scope so
    the unit tests can assert the translation independently of any
    mergekit invocation.

    Key shape differences between the lab API and mergekit's schema:

    * ``method`` → ``merge_method``.
    * Lab ``dtype: bf16`` → mergekit ``dtype: bfloat16`` via
      :data:`_DTYPE_MAP`.
    * Lab ``weight_normalize`` → mergekit ``parameters.normalize``.
    * Lab ``density`` is the config-level DARE/TIES drop rate; per-model
      overrides ride on each ``ModelEntry.density``.
    """
    models_block: list[dict[str, Any]] = []
    needs_density = config.method in ("dare_ties", "ties")
    for entry in config.models:
        params: dict[str, Any] = {"weight": entry.weight}
        if needs_density:
            params["density"] = entry.density if entry.density is not None else config.density
        models_block.append({"model": entry.model, "parameters": params})

    out: dict[str, Any] = {
        "merge_method": config.method,
        "base_model": config.base_model,
        "models": models_block,
        "dtype": _DTYPE_MAP[config.dtype],
        "parameters": {"normalize": config.weight_normalize},
    }
    return out


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------


def merge_models(*, config: MergeConfig, dry_run: bool = False) -> MergeResult:
    """Run a mergekit merge per ``config`` and return the outcome.

    Args:
        config: the merge specification.
        dry_run: if True, build + return the mergekit YAML without
            actually invoking mergekit. Useful for tests + dispatch
            previews.

    Returns:
        :class:`MergeResult` — branch on ``.status``.

    Side effects:
        On a real (non-dry-run) success, writes a HF-format merged
        checkpoint to ``config.output_path``. On dry-run, no IO.
    """
    models_merged = [m.model for m in config.models]
    yaml_cfg = _build_mergekit_yaml(config)

    if dry_run:
        return MergeResult(
            output_path=config.output_path,
            method=config.method,
            models_merged=models_merged,
            total_params=None,
            runtime_sec=0.0,
            status="success",
            reason=yaml.safe_dump(yaml_cfg, sort_keys=False),
        )

    if not _mergekit_available():
        return MergeResult(
            output_path=config.output_path,
            method=config.method,
            models_merged=models_merged,
            total_params=None,
            runtime_sec=0.0,
            status="mergekit_unavailable",
            reason=(
                "mergekit is not installed in the active venv. "
                "Install via `uv sync -E merge` (adds the optional "
                "extra defined in pyproject.toml)."
            ),
        )

    start = time.monotonic()
    try:
        from mergekit.config import (  # pyright: ignore[reportMissingImports]  # optional heavy dep, not in the lean gate env
            MergeConfiguration,
        )
        from mergekit.merge import (  # pyright: ignore[reportMissingImports]  # optional heavy dep, not in the lean gate env
            MergeOptions,
            run_merge,
        )

        merge_cfg = MergeConfiguration.model_validate(yaml_cfg)
        out_dir = Path(config.output_path)
        out_dir.mkdir(parents=True, exist_ok=True)
        run_merge(merge_cfg, str(out_dir), options=MergeOptions())
    except Exception as exc:
        return MergeResult(
            output_path=config.output_path,
            method=config.method,
            models_merged=models_merged,
            total_params=None,
            runtime_sec=time.monotonic() - start,
            status="error",
            reason=f"{type(exc).__name__}: {exc}",
        )

    return MergeResult(
        output_path=config.output_path,
        method=config.method,
        models_merged=models_merged,
        total_params=None,
        runtime_sec=time.monotonic() - start,
        status="success",
        reason=None,
    )


__all__ = [
    "MERGE_METHODS",
    "MergeConfig",
    "MergeMethod",
    "MergeResult",
    "ModelEntry",
    "_build_mergekit_yaml",
    "_mergekit_available",
    "merge_models",
]
