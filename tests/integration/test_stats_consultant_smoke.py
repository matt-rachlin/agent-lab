"""End-to-end smoke test: stats_consultant against EXP-029c cap-scan data.

Wave 2A step 5 from the math-reasoning runbook. Pulls the
citation_url_check scores for `minimax-m3-cloud` at cap08 and cap60 on
the BAKEOFF-TIER1-001 sweep (32 paired runs per cap, paired by
``(seed, task)``), hands them to
:func:`lab.bodies.stats_consultant.body.consult`, and asserts the
returned :class:`StatsConsultation` is structurally sound.

The test does NOT assert specific numerical outputs — the cloud
generalist's run-to-run choice between paired-t and Wilcoxon is
stable but the exact p-value / CI shifts with temperature. It asserts
the consultant returned a well-known test name, a populated result
dict, a non-empty interpretation, and a non-zero confidence.

Skipped unless Postgres, LiteLLM, and the cloud-routed `model_id`
constant are reachable. Honors ``LAB_LITELLM_KEY`` from the env.

Captured baseline run (2026-06-17, gpt-oss-120b-cloud, mode=prompt):

  mode: prompt
  test_used: Wilcoxon signed-rank test  (or "paired t-test (two-sided)")
  tool_calls: 1
  confidence: ~0.9
  result: {'statistic': ~17, 'p_value': ~0.024-0.031, 'effect_size': ~0.40}
  interpretation: "cap60 modestly higher than cap08; p ≈ 0.03 crosses
    the 0.05 threshold; effect size small-to-moderate (d/r ≈ 0.40);
    N=32 enough to be credible but limited."

Live result: there IS a statistically significant difference between
cap08 (mean 0.078) and cap60 (mean 0.250) on citation_url_check for
minimax-m3-cloud at the conventional 0.05 threshold, with a moderate
effect size. Action item for EXP-029c downstream analysis.
"""

from __future__ import annotations

import os

import httpx
import pytest

from lab.core.settings import get_settings

pytestmark = pytest.mark.integration

SMOKE_MODEL = os.environ.get("LAB_STATS_SMOKE_MODEL", "gpt-oss-120b-cloud")
WELL_KNOWN_TESTS = (
    "t-test",
    "t test",
    "ttest",
    "wilcoxon",
    "mann-whitney",
    "mann whitney",
    "mannwhitney",
    "sign test",
    "bootstrap",
    "permutation",
)


def _litellm_up() -> bool:
    try:
        r = httpx.get(get_settings().litellm_url.rstrip("/") + "/health/liveliness", timeout=1.5)
        return r.status_code < 500
    except Exception:
        return False


def _postgres_up() -> bool:
    try:
        import psycopg

        with (
            psycopg.connect(get_settings().pg_dsn, connect_timeout=2) as conn,
            conn.cursor() as cur,
        ):
            cur.execute("SELECT 1")
            cur.fetchone()
        return True
    except Exception:
        return False


def _pull_paired_scores() -> tuple[list[float], list[float]]:
    """Pull the cap08 / cap60 citation_url_check scores, paired by (seed, task).

    Returns ``(cap08_scores, cap60_scores)``. Each list has one entry per
    matched pair; the order is the same between the two so they can be
    handed straight to a paired test.
    """
    import psycopg

    query = """
        SELECT e.config->>'name' AS cfg, e.seed, t.slug AS task, er.score::float AS score
        FROM experiment_runs e
        JOIN eval_results er ON er.run_id = e.run_id
        JOIN models m ON m.model_id = e.model_id
        JOIN tasks t ON t.task_id = e.task_id
        WHERE e.experiment_id =
            (SELECT experiment_id FROM experiments WHERE slug='BAKEOFF-TIER1-001')
          AND e.config->>'name' IN
            ('react-researcher-cap08', 'react-researcher-cap60')
          AND m.litellm_id = 'minimax-m3-cloud'
          AND er.evaluator_id =
            (SELECT evaluator_id FROM evaluators WHERE name='citation_url_check')
        ORDER BY e.seed, t.slug, cfg
    """
    by_key: dict[tuple[int, str], dict[str, float]] = {}
    with psycopg.connect(get_settings().pg_dsn) as conn, conn.cursor() as cur:
        cur.execute(query)
        rows = cur.fetchall()
    for cfg, seed, task, score in rows:
        by_key.setdefault((seed, task), {})[cfg] = float(score)
    paired_a: list[float] = []
    paired_b: list[float] = []
    for _key, m in by_key.items():
        if "react-researcher-cap08" in m and "react-researcher-cap60" in m:
            paired_a.append(m["react-researcher-cap08"])
            paired_b.append(m["react-researcher-cap60"])
    return paired_a, paired_b


@pytest.mark.skipif(not _litellm_up(), reason="LiteLLM not reachable on :4000")
@pytest.mark.skipif(not _postgres_up(), reason="Postgres not reachable")
@pytest.mark.skipif(
    not os.environ.get("LAB_LITELLM_KEY"),
    reason="LAB_LITELLM_KEY not set",
)
def test_stats_consultant_capscan_smoke() -> None:
    """Run consult on the cap08 vs cap60 paired data and assert structure."""
    from lab.bodies.stats_consultant.body import consult

    cap08, cap60 = _pull_paired_scores()
    # Sanity-check the data: 32 pairs, plausible means.
    assert len(cap08) == 32, f"expected 32 paired cap08 scores, got {len(cap08)}"
    assert len(cap60) == 32, f"expected 32 paired cap60 scores, got {len(cap60)}"
    mean_08 = sum(cap08) / len(cap08)
    mean_60 = sum(cap60) / len(cap60)
    assert 0.0 < mean_08 < 0.3, f"cap08 mean drifted: {mean_08}"
    assert 0.1 < mean_60 < 0.5, f"cap60 mean drifted: {mean_60}"

    question = (
        "Is the citation_url_check mean_score difference between the "
        "minimax-m3-cloud model at cap08 vs cap60 (react-researcher scaffold, "
        "BAKEOFF-TIER1-001 sweep) statistically significant given "
        f"N={len(cap08)} paired samples per cap? Pairs are by (seed, task). "
        "State the test selected, run it, and interpret."
    )
    res = consult(
        question=question,
        data={"cap08": cap08, "cap60": cap60},
        model=SMOKE_MODEL,
        max_tool_calls=8,
        timeout=180,
        mode="auto",
    )

    # Structural assertions only — run-to-run model variation is OK.
    assert res.mode in ("tool", "prompt"), f"unexpected mode: {res.mode}"
    assert res.test_used, "test_used should not be empty"
    test_lc = res.test_used.lower()
    assert any(token in test_lc for token in WELL_KNOWN_TESTS), (
        f"test_used should name a recognisable statistical test, got {res.test_used!r}"
    )
    assert res.interpretation, "interpretation should not be empty"
    assert len(res.interpretation) > 40, "interpretation should be more than a one-liner"
    # The cloud model emits a clean JSON answer reliably -> confidence > 0.
    assert res.confidence > 0.0, (
        f"confidence should be non-zero (model returned a parseable JSON answer); "
        f"got mode={res.mode}, raw_answer (first 400 chars)={res.raw_answer[:400]!r}"
    )
    # result dict should be populated with at least one of the numerical keys.
    assert isinstance(res.result, dict)
    has_numeric = any(
        isinstance(res.result.get(k), int | float) for k in ("statistic", "p_value", "effect_size")
    )
    assert has_numeric, f"result dict should hold at least one number; got {res.result}"
