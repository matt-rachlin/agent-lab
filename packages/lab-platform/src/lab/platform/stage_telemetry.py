"""Per-stage token telemetry — frozen field-name contract (F-030 #3, feeds 2b.8).

F-030 gate #3 ("cost decomposition across k x t x context") is OPEN because
``experiment_runs`` is keyed at the cell level: the lab cannot answer "at what
point does the verifier earn its token cost?" This module freezes the per-stage
attribution surface so build item 2b.8 can populate it without re-litigating
names.

Placement (ADR-017 DAG): this lives in ``lab-platform`` because the consumer
``lab.sweep.runner.composition_cell`` (below ``lab-eval`` below ``lab-platform``)
may import it downward, AND future per-stage producers in ``lab-bodies`` may
import it too. ``lab-platform`` may not import ``lab-sweep``/``lab-observability``,
so these are pure stdlib carrier types: the MLflow metric *names* are produced
here; the actual ``log_metric`` call happens in the consumer that owns the handle.

Frozen surface:
  * :class:`StageTokens` — per-stage record (field order frozen).
  * :class:`CellStageTokens` — per-cell aggregate (per-stage list + totals).
  * :data:`STAGE_OUTPUT_TOKEN_KEYS` — keys a stage output dict must carry.
  * :func:`stage_metric_name` / :data:`STAGE_METRIC_PREFIX` /
    :data:`STAGE_METRIC_FIELDS` — the MLflow ``stage.<name>.<field>`` convention.
  * :func:`aggregate_stage_tokens` — STUB; aggregation logic lands in 2b.8.
  * :func:`mlflow_stage_metrics` — projection to the frozen metric-name map.

Attach point: ``composition_cell._pipeline_result_to_cell_result`` sets
``raw_response["pipeline"]["stage_tokens"]`` (additive to the existing flat
``cost`` block) and the cell totals onto ``CellResult.tokens_in/out``. See the
spec ``~/docs/specs/2026-07-14-stage-token-telemetry-api.md``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Final

#: Reserved pseudo stage name for the per-cell roll-up MLflow row
#: (``stage.total.tokens_out``). A real pipeline stage MUST NOT use this name;
#: :func:`aggregate_stage_tokens` rejects it.
STAGE_TOTAL_KEY: Final[str] = "total"

#: MLflow metric namespace prefix. Metric names are ``stage.<name>.<field>``
#: (dotted so the MLflow UI groups per-stage rows), distinct from the flat
#: run-level metrics (``wall_seconds``, ``n_cells``) ExpRun emits.
STAGE_METRIC_PREFIX: Final[str] = "stage."

#: The per-stage numeric fields projected to MLflow metrics, in emit order.
STAGE_METRIC_FIELDS: Final[tuple[str, ...]] = (
    "tokens_in",
    "tokens_out",
    "calls",
    "wall_s",
)

#: Keys a composition stage's output dict MUST carry for the aggregator to
#: attribute its usage (2b.8 producer contract). ``wall_s`` is deliberately NOT
#: here — it is injected by the pipeline's per-stage trace wrapper, not the body.
STAGE_OUTPUT_TOKEN_KEYS: Final[tuple[str, ...]] = (
    "tokens_in",
    "tokens_out",
    "model",
    "calls",
)


@dataclass(frozen=True)
class StageTokens:
    """Token + call attribution for ONE composition-pipeline stage.

    Field names are frozen: the MLflow metric convention, the
    ``raw_response.pipeline.stage_tokens`` JSONB rows, and the 2b.8 producer
    hunks in ``composition_cell`` all key on these exact names.
    """

    stage_name: str
    tokens_in: int
    tokens_out: int
    model: str
    calls: int
    wall_s: float


@dataclass
class CellStageTokens:
    """Per-cell aggregate: the per-stage list plus the cell roll-up totals.

    ``partial`` is True iff at least one stage could not report tokens (its
    output dict lacked :data:`STAGE_OUTPUT_TOKEN_KEYS`); the totals are then a
    floor, matching the existing ``cost`` block's ``partial`` semantics.
    """

    stages: list[StageTokens] = field(default_factory=list)
    tokens_in_total: int = 0
    tokens_out_total: int = 0
    calls_total: int = 0
    wall_s_total: float = 0.0
    partial: bool = False


def stage_metric_name(stage_name: str, metric_field: str) -> str:
    """Return the frozen MLflow metric name for ``(stage_name, metric_field)``.

    ``stage_metric_name("researcher", "tokens_out") == "stage.researcher.tokens_out"``.
    Pass :data:`STAGE_TOTAL_KEY` as ``stage_name`` for the per-cell roll-up row.
    """
    return f"{STAGE_METRIC_PREFIX}{stage_name}.{metric_field}"


def mlflow_stage_metrics(cell: CellStageTokens) -> dict[str, float]:
    """Project a :class:`CellStageTokens` onto the frozen MLflow metric map.

    Emits ``stage.<name>.<field>`` for every stage x every field in
    :data:`STAGE_METRIC_FIELDS`, plus the ``stage.total.<field>`` roll-up row.
    All values are floats (MLflow metrics are float-typed). This is the naming
    contract made executable; the caller supplies the mlflow handle and step.
    """
    metrics: dict[str, float] = {}
    for st in cell.stages:
        metrics[stage_metric_name(st.stage_name, "tokens_in")] = float(st.tokens_in)
        metrics[stage_metric_name(st.stage_name, "tokens_out")] = float(st.tokens_out)
        metrics[stage_metric_name(st.stage_name, "calls")] = float(st.calls)
        metrics[stage_metric_name(st.stage_name, "wall_s")] = float(st.wall_s)
    metrics[stage_metric_name(STAGE_TOTAL_KEY, "tokens_in")] = float(cell.tokens_in_total)
    metrics[stage_metric_name(STAGE_TOTAL_KEY, "tokens_out")] = float(cell.tokens_out_total)
    metrics[stage_metric_name(STAGE_TOTAL_KEY, "calls")] = float(cell.calls_total)
    metrics[stage_metric_name(STAGE_TOTAL_KEY, "wall_s")] = float(cell.wall_s_total)
    return metrics


def _as_int(value: object) -> int:
    """Best-effort coerce a token/call field to ``int`` (``0`` on junk/None).

    Mirrors ``_build_cost_block``'s tolerant coercion: a body that emits a
    ``None`` / string / float usage field must not crash the aggregate — it
    contributes what it can and the ``partial`` flag carries the caveat.
    """
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, (float, str)):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return 0
    return 0


def aggregate_stage_tokens(
    stage_names: Sequence[str],
    stage_outputs: Sequence[object],
    *,
    wall_s_by_stage: Sequence[float] | None = None,
) -> CellStageTokens:
    """Build a :class:`CellStageTokens` from a pipeline's per-stage outputs.

    Frozen contract (see the module docstring + the 2026-07-14 spec):

      * pair ``stage_names[i]`` with ``stage_outputs[i]`` (dicts carrying
        :data:`STAGE_OUTPUT_TOKEN_KEYS`); ``wall_s_by_stage[i]`` supplies the
        traced wall time (``0.0`` when absent or the seq is shorter/``None``);
      * a stage whose output isn't a dict or lacks the token keys contributes 0
        and sets ``partial=True``; a mid-pipeline error (fewer outputs than
        names) marks the unpaired suffix ``partial=True``;
      * raise ``ValueError`` if EVERY stage is missing usage (broken body — the
        F-030/F-032 silent-null-cost failure mode);
      * raise ``ValueError`` if a real stage is literally named
        :data:`STAGE_TOTAL_KEY` (collides with the roll-up row).

    "Lacks the token keys" is read against the full :data:`STAGE_OUTPUT_TOKEN_KEYS`
    set (``tokens_in``, ``tokens_out``, ``model``, ``calls``): a stage output must
    carry all four to be attributed. A stage missing any of them contributes 0 and
    flips ``partial`` — the totals are then a floor, never a fabricated zero passed
    off as a measurement.
    """
    names = list(stage_names)
    outputs = list(stage_outputs)
    walls = list(wall_s_by_stage) if wall_s_by_stage is not None else []

    # A real stage literally named ``total`` would collide with the roll-up row
    # emitted by :func:`mlflow_stage_metrics`; reject before counting anything.
    for name in names:
        if name == STAGE_TOTAL_KEY:
            raise ValueError(
                f"stage name {name!r} collides with the reserved roll-up row "
                f"{STAGE_TOTAL_KEY!r} (stage.total.*); rename the pipeline stage."
            )

    pair_count = min(len(names), len(outputs))
    cell = CellStageTokens()
    # Unpaired suffix (pipeline errored mid-flight): those stages never produced
    # a record — the aggregate is a floor.
    cell.partial = pair_count < len(names)
    any_measured = False

    for i in range(pair_count):
        name = names[i]
        out = outputs[i]
        wall = 0.0
        if i < len(walls):
            try:
                wall = float(walls[i])
            except (TypeError, ValueError):
                wall = 0.0

        if isinstance(out, dict) and all(k in out for k in STAGE_OUTPUT_TOKEN_KEYS):
            tin = _as_int(out.get("tokens_in"))
            tout = _as_int(out.get("tokens_out"))
            calls = _as_int(out.get("calls"))
            model = str(out.get("model") or "")
            any_measured = True
        else:
            # Not a dict, or missing one of STAGE_OUTPUT_TOKEN_KEYS: contribute 0
            # and mark the whole cell partial (never fabricate a silent measured 0).
            tin = tout = calls = 0
            model = ""
            cell.partial = True

        cell.stages.append(StageTokens(name, tin, tout, model, calls, wall))
        cell.tokens_in_total += tin
        cell.tokens_out_total += tout
        cell.calls_total += calls
        cell.wall_s_total += wall

    if not any_measured:
        raise ValueError(
            "aggregate_stage_tokens: no stage reported usage — every stage output "
            "is missing STAGE_OUTPUT_TOKEN_KEYS "
            f"({', '.join(STAGE_OUTPUT_TOKEN_KEYS)}). This is the F-030/F-032 "
            f"silent-null-cost failure mode (a body's run_agent usage was not "
            f"threaded out). Stage names: {names!r}."
        )
    return cell


__all__ = [
    "STAGE_METRIC_FIELDS",
    "STAGE_METRIC_PREFIX",
    "STAGE_OUTPUT_TOKEN_KEYS",
    "STAGE_TOTAL_KEY",
    "CellStageTokens",
    "StageTokens",
    "aggregate_stage_tokens",
    "mlflow_stage_metrics",
    "stage_metric_name",
]
