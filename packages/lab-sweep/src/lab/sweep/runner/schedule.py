"""Sweep matrix: Cell, CellResult, expansion, DB look-ups, slow-model gate."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import psycopg

from lab.core.settings import get_settings
from lab.sweep.config import RunConfig, SweepConfig, config_hash, run_id
from lab.tasks.registry import get_tasks


@dataclass(frozen=True)
class Cell:
    """One (model, config, task, seed) cell in the sweep matrix."""

    run_id: str
    experiment_id: int | None
    experiment_slug: str
    model_id: int
    model_litellm_id: str
    model_backend: str
    task_id: int
    task_slug: str
    task_payload: dict[str, Any]
    config: RunConfig
    config_hash: str
    seed: int


@dataclass
class CellResult:
    """Outcome of running one cell."""

    run_id: str
    status: str
    tokens_in: int | None
    tokens_out: int | None
    latency_ms: int
    cost_usd: float | None
    error: str | None
    response_text: str | None
    raw_response: dict[str, Any] | None


# ----------------------------------------------------------------------------
# DB helpers
# ----------------------------------------------------------------------------


def _ensure_experiment(spec: SweepConfig) -> int | None:
    """Find or create the experiment row referenced by the sweep."""
    if spec.experiment.create_if_missing is False:
        return None
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT experiment_id FROM experiments WHERE slug = %s",
            (spec.experiment.slug,),
        )
        row = cur.fetchone()
        if row:
            return int(row[0])
        cur.execute(
            """
            INSERT INTO experiments (slug, title, hypothesis, status, plan_path, created_at)
            VALUES (%s, %s, %s, 'planned', %s, NOW())
            RETURNING experiment_id
            """,
            (
                spec.experiment.slug,
                spec.experiment.title or spec.experiment.slug,
                spec.experiment.hypothesis,
                spec.experiment.plan_path or f"docs/exp/{spec.experiment.slug}.md",
            ),
        )
        new_row = cur.fetchone()
        return int(new_row[0]) if new_row else None


def _models_lookup(litellm_ids: list[str]) -> dict[str, tuple[int, str]]:
    """{litellm_id: (model_id, backend)} for the requested models."""
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT model_id, litellm_id, backend FROM models WHERE litellm_id = ANY(%s)",
            (litellm_ids,),
        )
        return {row[1]: (int(row[0]), row[2]) for row in cur.fetchall()}


# ----------------------------------------------------------------------------
# Phase 19e — slow-model gate
# ----------------------------------------------------------------------------

# Models registered with this capability tag in lab.models are "offline-only"
# class — quality-ceiling references that run 6-10 tok/s and would melt the
# wall-clock budget of a normal sweep. `lab sweep run` refuses to dispatch
# them unless `--allow-slow-models` is passed explicitly. This is the
# infrastructure-side guard; individual cells can still hit these models via
# `lab agent run --allow-slow-models` for one-off smokes (see CLI).
SLOW_MODEL_CAPABILITY = "slow_mode"


def _slow_models_in(litellm_ids: list[str]) -> list[str]:
    """Return the subset of `litellm_ids` whose `capabilities` contain `slow_mode`.

    Phase 19e: gating helper for the sweep runner. A model is considered
    "slow" if its `models.capabilities` array includes 'slow_mode' — set
    by 19e on the llama-3.3-70b-q4 row. We pass them through the DB
    rather than hard-code names so future ceiling-mode models inherit
    the gate by registration alone.
    """

    if not litellm_ids:
        return []
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT litellm_id
            FROM models
            WHERE litellm_id = ANY(%s)
              AND capabilities @> ARRAY[%s]::text[]
            ORDER BY litellm_id
            """,
            (litellm_ids, SLOW_MODEL_CAPABILITY),
        )
        return [row[0] for row in cur.fetchall()]


class SlowModelGateError(RuntimeError):
    """Raised when a sweep references a slow_mode model without --allow-slow-models.

    Phase 19e infrastructure gate. The exception message lists the
    offending models by litellm_id so the operator can either drop them
    from the sweep matrix or re-run with the explicit override.
    """


def _done_run_ids(experiment_id: int | None) -> set[str]:
    """Run IDs already in the runs table for this experiment (any non-error status)."""
    if experiment_id is None:
        return set()
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT run_id FROM experiment_runs WHERE experiment_id = %s AND status = 'done'",
            (experiment_id,),
        )
        return {row[0] for row in cur.fetchall()}


# ----------------------------------------------------------------------------
# Matrix expansion
# ----------------------------------------------------------------------------

#: Synthetic backend tag for judge-panel cells. Not a registered model backend:
#: it is deliberately absent from ``_LOCAL_BACKENDS`` / the resident-batch /
#: cloud-concurrent sets so panel cells take the serial dispatch loop. The
#: intra-cell parallelism (one thread per judge in the panel) is what gives the
#: panel path its concurrency; a sweep-level pool on top would multiply the
#: cloud request fan-out past the Ollama Cloud Pro rate limit.
JUDGE_PANEL_BACKEND = "judge-panel"


def _expand_judge_panel_config(
    *,
    cfg: RunConfig,
    chash: str,
    spec: SweepConfig,
    experiment_id: int | None,
    models: dict[str, tuple[int, str]],
    rows: list[dict[str, Any]],
) -> list[Cell]:
    """Expand one ``judge_panel`` config over (panel, task, seed).

    The sweep unit is the *panel*, not the individual judge model:
    ``config.extra["panels"]`` maps ``panel_name -> [judge_litellm_id, ...]``
    and each cell grades a fixed candidate with one whole panel (EXP-032). The
    cell's ``model_litellm_id`` is set to the panel name (so ``run_id`` is unique
    per panel and the panel roster is recoverable via ``extra.panels``); its
    ``model_id`` points at the roster's first judge (a valid ``models`` FK) and
    its backend is :data:`JUDGE_PANEL_BACKEND`.

    Every judge named in every panel must appear in ``spec.models`` (the union
    of judges), so the tier / registration preflight still covers each judge
    that will actually be called.
    """
    # Local import avoids a schedule <- judge_panel_cell import cycle
    # (judge_panel_cell imports Cell/CellResult from this module).
    from lab.sweep.runner.judge_panel_cell import panels_from_config

    panels = panels_from_config(cfg)
    cells: list[Cell] = []
    for panel_name, roster in panels.items():
        for judge_id in roster:
            if judge_id not in models:
                raise ValueError(
                    f"judge_panel: panel {panel_name!r} judge {judge_id!r} is not in "
                    "spec.models (the union of judges) / not registered in lab.models"
                )
        rep_mid, _rep_backend = models[roster[0]]
        for task in rows:
            for seed in spec.seeds:
                rid = run_id(spec.experiment.slug, panel_name, task["slug"], chash, seed)
                cells.append(
                    Cell(
                        run_id=rid,
                        experiment_id=experiment_id,
                        experiment_slug=spec.experiment.slug,
                        model_id=rep_mid,
                        model_litellm_id=panel_name,
                        model_backend=JUDGE_PANEL_BACKEND,
                        task_id=int(task["task_id"]),
                        task_slug=task["slug"],
                        task_payload=task["payload"],
                        config=cfg,
                        config_hash=chash,
                        seed=seed,
                    )
                )
    return cells


def expand_matrix(
    spec: SweepConfig,
    experiment_id: int | None,
    models: dict[str, tuple[int, str]],
) -> list[Cell]:
    """Cartesian product of the sweep matrix.

    A ``single_turn`` / ``react`` / ``composition_pipeline`` config expands over
    ``spec.models``; a ``judge_panel`` config expands over the panels declared in
    ``config.extra["panels"]`` instead (see :func:`_expand_judge_panel_config`).
    """
    rows = get_tasks(spec.tasks.suite, spec.tasks.slugs)
    if not rows:
        raise ValueError(f"no tasks found in suite={spec.tasks.suite!r}")
    cells: list[Cell] = []
    for cfg in spec.configs:
        chash = config_hash(cfg)
        if cfg.scaffold == "judge_panel":
            cells.extend(
                _expand_judge_panel_config(
                    cfg=cfg,
                    chash=chash,
                    spec=spec,
                    experiment_id=experiment_id,
                    models=models,
                    rows=rows,
                )
            )
            continue
        for model_name in spec.models:
            if model_name not in models:
                raise ValueError(f"model {model_name!r} not registered in lab.models")
            mid, backend = models[model_name]
            for task in rows:
                for seed in spec.seeds:
                    rid = run_id(
                        spec.experiment.slug,
                        model_name,
                        task["slug"],
                        chash,
                        seed,
                    )
                    cells.append(
                        Cell(
                            run_id=rid,
                            experiment_id=experiment_id,
                            experiment_slug=spec.experiment.slug,
                            model_id=mid,
                            model_litellm_id=model_name,
                            model_backend=backend,
                            task_id=int(task["task_id"]),
                            task_slug=task["slug"],
                            task_payload=task["payload"],
                            config=cfg,
                            config_hash=chash,
                            seed=seed,
                        )
                    )
    return cells
