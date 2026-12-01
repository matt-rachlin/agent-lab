"""Markdown report formatting."""

from __future__ import annotations

from collections import defaultdict
from math import comb
from typing import Any

from lab.analyze.queries import (
    per_cell_results,
    summary_bfcl_emission,
    summary_by_model_config,
    summary_by_model_simple,
    summary_eval_by_model,
    summary_trust_levels,
)
from lab.analyze.stats import (
    MULTIPLICITY_THRESHOLD,
    MultiplicityReport,
    cluster_bootstrap_ci,
    per_cell_stats,
    per_model_reliability,
    report_with_multiplicity,
)


def _pick_primary_evaluator(by_eval: list[dict[str, Any]]) -> str:
    """The MOST-APPLIED evaluator = highest total application count across
    models (audit correctness #17). Ties break alphabetically. Rows are the
    per-(model, evaluator) summary; each carries an ``n`` application count.
    """
    applied: dict[str, int] = {}
    for r in by_eval:
        name = str(r["evaluator"])
        applied[name] = applied.get(name, 0) + int(r.get("n") or 0)
    # max count, then alphabetical name (negate count so name sorts ascending).
    return min(applied, key=lambda name: (-applied[name], name))


def _md_table(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "_(no rows)_\n"
    keys = list(rows[0].keys())
    header = "| " + " | ".join(keys) + " |"
    sep = "| " + " | ".join(["---"] * len(keys)) + " |"
    body = []
    for r in rows:
        body.append(
            "| " + " | ".join("" if r.get(k) is None else str(r.get(k)) for k in keys) + " |"
        )
    return "\n".join([header, sep, *body]) + "\n"


def _pass_rates_from_mlflow(experiment_slug: str) -> list[dict[str, Any]]:
    """Per-model pass rate from the MLflow `score` metric. Used for agent-path
    experiments, whose scores live in the trajectory footer -> MLflow rather
    than in eval_results. Best-effort: returns [] on any failure."""
    from collections import defaultdict

    try:
        import mlflow
        from mlflow.tracking import MlflowClient

        from lab.core.settings import get_settings

        mlflow.set_tracking_uri(get_settings().mlflow_url)
        exp = mlflow.get_experiment_by_name(experiment_slug)
        if exp is None:
            return []
        runs = MlflowClient().search_runs([exp.experiment_id], max_results=5000)
        agg: dict[str, list[float]] = defaultdict(list)
        for run in runs:
            sc = run.data.metrics.get("score")
            if sc is None:
                continue
            agg[run.data.tags.get("lab.model", "?")].append(float(sc))
        return [
            {
                "model": model,
                "evaluator": "score (MLflow)",
                "n": len(scores),
                "pass_rate": round(sum(scores) / len(scores), 3),
            }
            for model, scores in sorted(agg.items())
        ]
    except Exception:
        return []


def _eval_pass_rate_table(experiment_slug: str, by_eval: list[dict[str, object]]) -> str:
    if by_eval:
        return _md_table(by_eval)
    rows = _pass_rates_from_mlflow(experiment_slug)
    if rows:
        return (
            "_No `eval_results` for this experiment (agent-path scores live in "
            "MLflow). Pass rates from the MLflow `score` metric:_\n\n" + _md_table(rows)
        )
    return "_(no eval_results — run `lab eval apply` first)_\n"


_TRUST_ORDER = [
    "raw",
    "validity_passed",
    "reliability_confirmed",
    "verification_attempted",
    "verified",
    "finding",
]


def _trust_banner(trust_rows: list[dict[str, Any]]) -> str:
    """ADR-008 trust posture; flags when results are sub-finding-grade."""
    if not trust_rows:
        return "_No runs._"
    present = {str(r["trust_level"]) for r in trust_rows}
    top = next((lvl for lvl in reversed(_TRUST_ORDER) if lvl in present), "raw")
    total = sum(int(r["n"]) for r in trust_rows)
    lines = [f"Top trust level present: **`{top}`** across {total} run(s)."]
    if top not in ("verified", "finding"):
        lines += [
            "",
            "> **\u26a0 Sub-finding.** No result here is finding-grade; the numbers "
            "below are NOT confirmed and must not be cited as findings (ADR-008).",
        ]
    lines += [
        "",
        _md_table(
            [
                {"trust_level": str(r["trust_level"]), "n": r["n"], "legacy": r["legacy_n"]}
                for r in trust_rows
            ]
        ),
    ]
    return "\n".join(lines)


def per_model_clustered_ci(
    cells: list[dict[str, Any]], *, seed: int | None = 0
) -> list[dict[str, Any]]:
    """Per-model mean pass rate with a TASK-clustered bootstrap CI (RM-1).

    Multi-seed cells are correlated *within* a task: 8 near-identical seeds of
    one task are not 8 independent draws, so the plain i.i.d. ``bootstrap_ci``
    (used by ``per_cell_stats``) understates CI width at the model level. This
    resamples whole TASKS via ``cluster_bootstrap_ci`` (cluster unit = task), so
    the reported interval reflects the number of independent tasks, not seeds.
    ``effective_n_tasks`` is the distinct-task count — the honest N (ADR-004).

    A fixed ``seed=0`` keeps the report table stable across regenerations; pass
    ``seed=None`` for a fresh RNG stream.
    """
    by_model: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for r in cells:
        by_model[str(r["model"])].append((1.0 if bool(r["passed"]) else 0.0, str(r["task"])))
    out: list[dict[str, Any]] = []
    for model in sorted(by_model):
        vals = [v for v, _ in by_model[model]]
        tasks = [t for _, t in by_model[model]]
        res = cluster_bootstrap_ci(vals, tasks, seed=seed)
        out.append(
            {
                "model": model,
                "pass_rate": round(res.mean, 3),
                "ci_95_clustered": f"[{res.ci_lo:.2f}, {res.ci_hi:.2f}]",
                "effective_n_tasks": res.effective_n,
                "n_obs": res.n_obs,
            }
        )
    return out


def _binom_two_sided_p(m: int, n: int, null_rate: float = 0.5) -> float:
    """Exact two-sided binomial p-value (minlike method), no SciPy dependency.

    Tests whether ``m`` passes out of ``n`` seeds is distinguishable from a
    ``null_rate`` chance null. The two-sided p-value sums the probability of
    every outcome no more likely than the observed one. ``n == 0`` -> 1.0.
    """
    if n <= 0:
        return 1.0
    p0 = min(max(null_rate, 0.0), 1.0)

    def pmf(k: int) -> float:
        return comb(n, k) * (p0**k) * ((1.0 - p0) ** (n - k))

    obs = pmf(m)
    total = sum(pmf(k) for k in range(n + 1) if pmf(k) <= obs + 1e-12)
    return min(1.0, total)


def cell_multiplicity_report(
    cells: list[dict[str, Any]],
    *,
    null_rate: float = 0.5,
    alpha: float = 0.05,
) -> MultiplicityReport:
    """BH-FDR multiplicity report over per-(model, task) cells (RM-1 / ADR-004).

    A K-model x T-task sweep produces many per-cell significance tests; reading
    "significant" off the raw p-values without correction is the exact
    malpractice the ADR-004 2026-06-17 amendment forbids. This computes a
    two-sided binomial p-value per (model, task) cell (vs a ``null_rate`` chance
    null) and hands the whole family to ``report_with_multiplicity``, which
    attaches BH-adjusted q-values once more than ``MULTIPLICITY_THRESHOLD``
    comparisons are in play. Labels are ``"model / task"`` so the caller can
    render a table.
    """
    grouped: dict[tuple[str, str], list[bool]] = defaultdict(list)
    for r in cells:
        grouped[(str(r["model"]), str(r["task"]))].append(bool(r["passed"]))
    labels: list[str] = []
    pvals: list[float] = []
    for (model, task), passes in sorted(grouped.items()):
        n = len(passes)
        m = sum(1 for p in passes if p)
        labels.append(f"{model} / {task}")
        pvals.append(_binom_two_sided_p(m, n, null_rate))
    return report_with_multiplicity(pvals, labels=labels, alpha=alpha)


def make_report(experiment_slug: str) -> str:
    by_model = summary_by_model_simple(experiment_slug)
    by_model_cfg = summary_by_model_config(experiment_slug)
    by_eval = summary_eval_by_model(experiment_slug)
    bfcl_emit = summary_bfcl_emission(experiment_slug)
    trust = summary_trust_levels(experiment_slug)

    out: list[str] = [
        f"# Sweep report: `{experiment_slug}`",
        "",
        "_Generated by `lab analyze report`._",
        "",
        "## Trust posture (ADR-008)",
        "",
        _trust_banner(trust),
        "",
        "## Per-model summary",
        "",
        _md_table(by_model),
        "## Per-(model, config) summary",
        "",
        _md_table(by_model_cfg),
        "## Evaluator pass rates",
        "",
        _eval_pass_rate_table(experiment_slug, by_eval),
    ]

    if bfcl_emit:
        out.extend(
            [
                "## BFCL function-calling decomposition",
                "",
                "_BFCL measures **function-calling**, not task-completion. A model that "
                "answers in prose emits no tool call and is a **non-emission**, not a wrong "
                "answer. `emit_rate_pct` = runs that emitted any tool call; "
                "`acc_given_emit_pct` = pass rate among those. A low `pass_rate_pct` driven "
                "by a low `emit_rate_pct` is a decode/format failure (e.g. a reasoning model "
                "under permissive `tool_choice`), **not** a capability gap \u2014 compare "
                "models on `acc_given_emit_pct`._",
                "",
                _md_table(bfcl_emit),
            ]
        )

    # If evaluators have been applied, include reliability summary for the
    # most-applied evaluator. "Most-applied" = the evaluator with the highest
    # total application COUNT across models (audit correctness #17: the prior
    # `sorted(...)[0]` picked alphabetically, so a rarely-run evaluator whose
    # name sorted first hijacked the reliability panel). Ties break alphabetically.
    if by_eval:
        primary = _pick_primary_evaluator(by_eval)
        cells = per_cell_results(experiment_slug, primary)
        cell_stats = per_cell_stats(cells)
        reliability = per_model_reliability(cells)
        # Audit P7.12 (A2 §F10): render None as "n/a (capability floor unmet)".
        for row in reliability:
            if row.get("reliability_ratio") is None:
                row["reliability_ratio"] = "n/a (capability floor unmet)"
        out.extend(
            [
                f"## Reliability (evaluator = `{primary}`)",
                "",
                "Per-model reliability summary (averaged across tasks):",
                "",
                _md_table(reliability),
                "Per-(model, task) pass^k:",
                "",
                _md_table(
                    [
                        {
                            "model": c.model,
                            "task": c.task,
                            "n": c.n,
                            "pass@1": round(c.pass_at_1, 3),
                            # None => too few seeds for that k; render "n/a"
                            # rather than a misleading 0.0.
                            "pass^4": (
                                "n/a" if c.pass_caret_4 is None else round(c.pass_caret_4, 3)
                            ),
                            "pass^8": (
                                "n/a" if c.pass_caret_8 is None else round(c.pass_caret_8, 3)
                            ),
                            "ci_95": f"[{c.ci_lo:.2f}, {c.ci_hi:.2f}]",
                        }
                        for c in cell_stats
                    ]
                ),
            ]
        )

        # RM-1: model-level aggregates use a TASK-clustered bootstrap CI, not
        # the i.i.d. per-cell CI above — correlated multi-seed cells otherwise
        # understate the interval width (ADR-004 honest CI).
        clustered = per_model_clustered_ci(cells)
        if clustered:
            out.extend(
                [
                    "Per-model pass rate with TASK-clustered 95% CI "
                    "(resamples whole tasks, not seeds — honest N = distinct tasks):",
                    "",
                    _md_table(clustered),
                ]
            )

        # RM-1: BH-FDR multiplicity correction (ADR-004 2026-06-17 amendment).
        # A K-model x T-task sweep is a family of per-cell significance tests;
        # above MULTIPLICITY_THRESHOLD comparisons the report must show BH-
        # adjusted q-values, never an uncorrected significant count.
        mult = cell_multiplicity_report(cells)
        if mult.corrected and mult.adjusted_p is not None:
            mult_rows = [
                {
                    "comparison": (mult.labels[i] if mult.labels else str(i)),
                    "raw_p": round(mult.raw_p[i], 4),
                    "bh_q": round(mult.adjusted_p[i], 4),
                    "sig_raw": mult.raw_p[i] < mult.alpha,
                    "sig_bh": mult.adjusted_p[i] < mult.alpha,
                }
                for i in range(mult.n_comparisons)
            ]
            out.extend(
                [
                    "## Multiple-comparison correction (ADR-004)",
                    "",
                    f"_{mult.n_comparisons} (model x task) comparisons > "
                    f"{MULTIPLICITY_THRESHOLD} → Benjamini-Hochberg FDR applied. "
                    f"Raw significant: **{mult.n_significant_raw}**; "
                    f"BH-adjusted significant: **{mult.n_significant_adjusted}** "
                    f"(alpha={mult.alpha}). Each p-value is a two-sided binomial "
                    "test of the cell's pass count vs a 0.5 chance null._",
                    "",
                    _md_table(mult_rows),
                ]
            )
        elif mult.n_comparisons:
            out.extend(
                [
                    "## Multiple-comparison correction (ADR-004)",
                    "",
                    f"_{mult.n_comparisons} (model x task) comparison(s) "
                    f"≤ {MULTIPLICITY_THRESHOLD} → no BH correction required; "
                    f"raw significant (two-sided binomial vs 0.5, alpha={mult.alpha}): "
                    f"**{mult.n_significant_raw}**._",
                ]
            )

    return "\n".join(out)
