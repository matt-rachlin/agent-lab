"""lab.bodies.merge — mergekit wrapper for model-weight merging.

Phase-3 dispatch dependency for EXP-039 (DARE-TIES merge of EXP-037
DoRA-SFT + EXP-049 GRPO checkpoints into a single deployable
qwen3-4b tool-call artifact).

Supports five mergekit methods: ``dare_ties`` (default), ``ties``,
``linear``, ``slerp``, ``task_arithmetic``. The body emits a MERGED
model artifact (an on-disk directory of safetensors + config, or a
GGUF conversion downstream), not an inference call — so verification
classification per ADR-014 is ``NONE`` (no claim emitted; the
artifact's behavioral claims are EXP-039's job to verify on BFCL).

mergekit ships heavy transitive deps (torch). It is therefore an
**optional extra** in the repo pyproject (`uv sync -E merge`); the
body soft-degrades when mergekit isn't importable, returning
``status="mergekit_unavailable"`` with an install pointer so callers
that probed the body in a lean venv see a structured signal instead
of an ImportError at import time.
"""

from lab.bodies.merge.body import (
    MERGE_METHODS,
    MergeConfig,
    MergeMethod,
    MergeResult,
    ModelEntry,
    merge_models,
)

__all__ = [
    "MERGE_METHODS",
    "MergeConfig",
    "MergeMethod",
    "MergeResult",
    "ModelEntry",
    "merge_models",
]
