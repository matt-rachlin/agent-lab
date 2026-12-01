"""Drafter body tools (EXP-025).

All read-only: filesystem read of the pre-reg markdown, in-process
``lab.analyze.report.make_report`` (with an on-disk SUMMARY.md fallback),
SQL SELECT against the lab DB, REST GET against MLflow, filesystem read of
the lab's canonical finding template. No write tool is registered, so H1
(read-only authority) holds by construction.
"""

from __future__ import annotations

import os
import re
import tempfile
import threading
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import psycopg

from lab.bodies._common import code_root, frontmatter_title, mlflow_base_urls, tailnet_host
from lab.core.settings import get_settings
from lab.platform.agent_runtime import Tool

_CODE_ROOT = code_root()

#: Serializes the process-global ``HOME`` swap in ``analyze_report`` so
#: concurrent (ThreadPoolExecutor) calls cannot clobber each other's override.
_DUCKDB_HOME_LOCK = threading.Lock()

#: m-box tailnet IP (see steward.tools) — the only address that reaches the
#: host's MLflow from a rootless-podman container. Host/dev falls back to
#: loopback.
_LAB_TAILNET_HOST = tailnet_host()


def _mlflow_base_urls() -> list[str]:
    """MLflow REST base URLs to try, tailnet-first (mirrors steward.tools).

    The EXP-025 INVALID container/harness run failed here: the old hardcoded
    ``127.0.0.1:5050`` is refused in-container. An explicit
    ``MLFLOW_TRACKING_URI``/``LAB_MLFLOW_URL`` wins; else tailnet then loopback.
    """
    return mlflow_base_urls(_LAB_TAILNET_HOST)


#: A 'one-line claim' style EXP slug looks like "FT-EVAL-BFCL-001-N8" — uppercase
#: alnum plus dashes / underscores. Anything fancier and we refuse rather than
#: shell-inject.
_SLUG_RE = re.compile(r"^[A-Z0-9][A-Z0-9_\-]*$")


def _validate_slug(slug: str) -> tuple[bool, str]:
    if not isinstance(slug, str) or not slug:
        return False, "slug required"
    if not _SLUG_RE.match(slug):
        return False, "slug must match [A-Z0-9][A-Z0-9_\\-]* (case-sensitive)"
    return True, ""


# ---------------------------------------------------------------------------
# 1. read_pre_reg
# ---------------------------------------------------------------------------


def read_pre_reg(slug: str = "") -> dict[str, Any]:
    """Read the EXP-NNN pre-reg markdown file matching `slug`.

    Resolution order:
      1. `experiments.plan_path` (authoritative — the pre-reg commit that
         created the experiment row pinned this path).
      2. Fallback: scan `docs/exp/*.md` for a body line ``slug: <slug>``.
      3. Final fallback: substring match against filenames.
    """
    ok, msg = _validate_slug(slug)
    if not ok:
        return {"ok": False, "error": msg}
    exp_dir = _CODE_ROOT / "docs" / "exp"
    if not exp_dir.exists():
        return {"ok": False, "error": f"exp dir not found: {exp_dir}"}

    candidate: Path | None = None
    try:
        with (
            psycopg.connect(get_settings().pg_dsn) as conn,
            conn.cursor() as cur,
        ):
            cur.execute("SELECT plan_path FROM experiments WHERE slug = %s", (slug,))
            row = cur.fetchone()
            if row and row[0]:
                p = _CODE_ROOT / row[0]
                if p.exists():
                    candidate = p
    except Exception as exc:
        # DB may be off / missing in deployments — fall through to fs search.
        candidate = None
        _ = exc

    if candidate is None:
        needle = f"slug: {slug}"
        for p in sorted(exp_dir.glob("EXP-*.md")):
            try:
                text = p.read_text(encoding="utf-8")
            except OSError:
                continue
            if needle in text:
                candidate = p
                break

    if candidate is None:
        for p in sorted(exp_dir.glob("EXP-*.md")):
            if slug.lower() in p.stem.lower():
                candidate = p
                break

    if candidate is None:
        return {"ok": False, "error": f"no EXP-NNN pre-reg found for slug={slug!r}"}
    body = candidate.read_text(encoding="utf-8")
    title = frontmatter_title(body, frontmatter_only=False, heading_fallback=False, default="")
    return {
        "ok": True,
        "path": str(candidate.relative_to(_CODE_ROOT)),
        "title": title,
        "markdown": body[:8000],
    }


# ---------------------------------------------------------------------------
# 2. analyze_report
# ---------------------------------------------------------------------------


#: A ``make_report`` output with only headers + empty tables is this short.
#: Below the threshold there are no data rows (the DB has no runs under the
#: slug) and we fall back to the on-disk analysis artifact.
_EMPTY_REPORT_LEN = 400


#: On-disk analysis-summary layouts, in resolution order. Completed sweeps
#: store a curated summary in one of two directory layouts, with either
#: capitalisation of the filename:
#:   * ``analysis/<slug>/SUMMARY.md`` — bench-slug findings (e.g. EXP-009 /
#:     EXP-011, whose DB runs live under a bench slug so make_report is empty).
#:   * ``analysis/constraint/<slug>/summary.md`` — the CONSTRAINT-GATE sweeps
#:     (F-020 / F-021). The EXP-025 record run's dominant analyze_report failure
#:     was these: the fallback only searched ``analysis/<slug>/`` so it missed
#:     the ``analysis/constraint/<slug>/`` artifacts entirely.
_SUMMARY_LAYOUTS: tuple[tuple[str, ...], ...] = (
    ("analysis", "{slug}", "SUMMARY.md"),
    ("analysis", "{slug}", "summary.md"),
    ("analysis", "constraint", "{slug}", "SUMMARY.md"),
    ("analysis", "constraint", "{slug}", "summary.md"),
)


def _analysis_summary_on_disk(slug: str) -> str | None:
    """The pre-computed analysis summary for ``slug`` across both on-disk layouts.

    Returns the first existing/readable of the ``_SUMMARY_LAYOUTS`` candidates
    so the drafter is fed real pass-rate tables + verdicts even when in-container
    make_report cannot reach DuckDB/Postgres.
    """
    for parts in _SUMMARY_LAYOUTS:
        p = _CODE_ROOT.joinpath(*(seg.format(slug=slug) for seg in parts))
        if p.is_file():
            try:
                return p.read_text(encoding="utf-8")
            except OSError:
                continue
    return None


def _duckdb_home_override() -> str | None:
    """A writable dir to host DuckDB's ``.duckdb`` extension folder, or ``None``
    when the current ``HOME`` already works.

    ROOT CAUSE of the EXP-025 record run's in-container analyze_report failure
    (``IOException: Failed to create directory "/home/agent/.duckdb": Operation
    not supported``): ``make_report`` -> ``lab.analyze.queries.open_db`` runs
    ``INSTALL postgres; LOAD postgres;``, which DuckDB writes under
    ``$HOME/.duckdb``. In-container ``HOME=/home/agent`` is not writable, so
    make_report raises before returning any data. DuckDB derives its extension
    home from the ``HOME`` env var, so pointing ``HOME`` at a writable dir for
    the duration of the call lets INSTALL/LOAD succeed. On host (writable HOME)
    this returns ``None`` and ``HOME`` is left untouched.
    """
    home = os.environ.get("HOME")
    if home:
        try:
            (Path(home) / ".duckdb").mkdir(parents=True, exist_ok=True)
            return None  # default HOME is writable; no override needed
        except OSError:
            pass
    for cand in (os.environ.get("XDG_CACHE_HOME"), "/workspace", tempfile.gettempdir()):
        if not cand:
            continue
        try:
            base = Path(cand) / "lab-duckdb-home"
            (base / ".duckdb").mkdir(parents=True, exist_ok=True)
            return str(base)
        except OSError:
            continue
    return None


def analyze_report(slug: str = "") -> dict[str, Any]:
    """Return the canonical sweep analyze report markdown for ``slug``.

    In-process: calls :func:`lab.analyze.report.make_report` directly instead of
    shelling out to ``uv run lab analyze report`` — the EXP-025 INVALID run
    failed here with ``[Errno 2] No such file or directory: 'uv'`` because ``uv``
    is not on the container PATH (and ``uv run`` would try to sync a read-only
    bind-mounted repo). The lab packages are on ``PYTHONPATH`` in-container, so
    the import path is the robust one.

    Robustness: (1) DuckDB's extension home is redirected to a writable dir when
    ``HOME`` is not writable (the in-container root cause above); (2) on ANY
    make_report failure — exception OR header-only/empty — fall back to the
    pre-computed on-disk analysis summary across both layouts
    (:func:`_analysis_summary_on_disk`).
    """
    ok, msg = _validate_slug(slug)
    if not ok:
        return {"ok": False, "error": msg}

    def _run_make_report() -> str:
        from lab.analyze.report import make_report

        override = _duckdb_home_override()
        if override is None:
            return make_report(slug)
        # ``make_report`` -> ``open_db`` opens an in-process DuckDB connection
        # (created inside lab.analyze.queries, which this body does not own), so
        # the only lever on DuckDB's extension dir is the process-global ``HOME``
        # env var. Under a ThreadPoolExecutor two concurrent analyze_report calls
        # would race on ``os.environ["HOME"]`` — one thread's restore clobbers
        # the other's override. Serialize the swap+call under a process-global
        # lock so the mutation window is never interleaved. (An env-free fix
        # would require passing ``extension_directory`` into the DuckDB connect
        # in ``open_db`` — out of scope for this body.)
        with _DUCKDB_HOME_LOCK:
            old_home = os.environ.get("HOME")
            os.environ["HOME"] = override
            try:
                return make_report(slug)
            finally:
                if old_home is None:
                    os.environ.pop("HOME", None)
                else:
                    os.environ["HOME"] = old_home

    try:
        markdown = _run_make_report()
    except Exception as exc:
        # ANY make_report failure (DB/DuckDB down, import error, in-container
        # extension-dir failure) -> try the on-disk artifact before giving up.
        on_disk = _analysis_summary_on_disk(slug)
        if on_disk:
            return {"ok": True, "markdown": on_disk[:12000], "source": "analysis_summary_md"}
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
    if len(markdown) < _EMPTY_REPORT_LEN:
        on_disk = _analysis_summary_on_disk(slug)
        if on_disk:
            return {"ok": True, "markdown": on_disk[:12000], "source": "analysis_summary_md"}
    return {"ok": True, "markdown": markdown[:12000], "source": "make_report"}


# ---------------------------------------------------------------------------
# 3. experiment_db
# ---------------------------------------------------------------------------


def experiment_db(slug: str = "") -> dict[str, Any]:
    """Row from `experiments` table matching `slug`. Returns
    {status, title, pre_registered_at, started_at, completed_at, n_runs}.
    """
    ok, msg = _validate_slug(slug)
    if not ok:
        return {"ok": False, "error": msg}
    try:
        with (
            psycopg.connect(get_settings().pg_dsn) as conn,
            conn.cursor() as cur,
        ):
            cur.execute(
                """
                SELECT e.experiment_id, e.title, e.status, e.pre_registered_at,
                       e.started_at, e.completed_at,
                       (SELECT COUNT(*) FROM experiment_runs r WHERE r.experiment_id = e.experiment_id) AS n_runs
                FROM experiments e
                WHERE e.slug = %s
                """,
                (slug,),
            )
            row = cur.fetchone()
    except psycopg.Error as exc:
        return {"ok": False, "error": str(exc)}
    if row is None:
        return {"ok": False, "error": f"no experiments row for slug={slug!r}"}
    return {
        "ok": True,
        "experiment_id": row[0],
        "title": row[1] or "",
        "status": row[2],
        "pre_registered_at": row[3].isoformat() if row[3] else None,
        "started_at": row[4].isoformat() if row[4] else None,
        "completed_at": row[5].isoformat() if row[5] else None,
        "n_runs": row[6],
    }


# ---------------------------------------------------------------------------
# 4. mlflow_experiment
# ---------------------------------------------------------------------------


def mlflow_experiment(slug: str = "") -> dict[str, Any]:
    """MLflow experiment metadata + scoreboard tier tags for `slug`.

    Hits the search-experiments REST endpoint with a filter-string and picks
    the row whose `name` equals `slug`.
    """
    ok, msg = _validate_slug(slug)
    if not ok:
        return {"ok": False, "error": msg}
    body: dict[str, Any] | None = None
    last_err: str = "no mlflow endpoint tried"
    for base in _mlflow_base_urls():
        try:
            r = httpx.post(
                f"{base}/api/2.0/mlflow/experiments/search",
                json={"max_results": 200, "filter": f"name = '{slug}'"},
                timeout=10.0,
            )
            r.raise_for_status()
            body = r.json()
            break
        except (httpx.HTTPError, ValueError) as exc:
            last_err = f"{base}: {exc}"
            continue
    if body is None:
        return {"ok": False, "error": last_err}
    experiments = body.get("experiments") or []
    if not experiments:
        return {"ok": False, "error": f"no MLflow experiment named {slug!r}"}
    e = experiments[0]
    tags = {t["key"]: t["value"] for t in (e.get("tags") or [])}
    return {
        "ok": True,
        "experiment_id": e.get("experiment_id"),
        "name": e.get("name"),
        "tier0_status": tags.get("scoreboard.tier-0-measured.status"),
        "tier1_status": tags.get("scoreboard.tier-1-deployable.status"),
        "last_update_time": e.get("last_update_time"),
    }


# ---------------------------------------------------------------------------
# 5. recent_evidence — top evaluators + top failures
# ---------------------------------------------------------------------------


def recent_evidence(slug: str = "") -> dict[str, Any]:
    """Top per-evaluator pass rates + the 5 most recent error runs."""
    ok, msg = _validate_slug(slug)
    if not ok:
        return {"ok": False, "error": msg}
    try:
        with (
            psycopg.connect(get_settings().pg_dsn) as conn,
            conn.cursor() as cur,
        ):
            cur.execute(
                """
                SELECT ev.name,
                       COUNT(*) AS n,
                       SUM(CASE WHEN er.passed THEN 1 ELSE 0 END)::float / COUNT(*) AS pass_rate
                FROM eval_results er
                JOIN evaluators ev ON ev.evaluator_id = er.evaluator_id
                JOIN experiment_runs r ON r.run_id = er.run_id
                JOIN experiments e ON e.experiment_id = r.experiment_id
                WHERE e.slug = %s
                GROUP BY ev.name
                ORDER BY n DESC
                """,
                (slug,),
            )
            evaluator_rows = cur.fetchall()
            cur.execute(
                """
                SELECT r.run_id, r.error, r.latency_ms
                FROM experiment_runs r
                JOIN experiments e ON e.experiment_id = r.experiment_id
                WHERE e.slug = %s
                  AND r.status = 'error'
                ORDER BY r.completed_at DESC NULLS LAST
                LIMIT 5
                """,
                (slug,),
            )
            error_rows = cur.fetchall()
    except psycopg.Error as exc:
        return {"ok": False, "error": str(exc)}
    return {
        "ok": True,
        "evaluator_pass_rates": [
            {"name": r[0], "n": r[1], "pass_rate": float(r[2]) if r[2] is not None else None}
            for r in evaluator_rows
        ],
        "recent_errors": [
            {"run_id": r[0], "error": (r[1] or "")[:200], "latency_ms": r[2]} for r in error_rows
        ],
    }


# ---------------------------------------------------------------------------
# 6. finding_template
# ---------------------------------------------------------------------------


def finding_template() -> dict[str, Any]:
    """The lab's canonical F-NNN markdown template + frontmatter.

    Read from `lab.core.finding._TEMPLATE`. Returned as a string the model
    can fill in. We also return a richer "v2 frontmatter" template that
    matches the recent F-021 / F-022 style (with doc_id / depends_on /
    trust_level under the body).
    """
    try:
        from lab.core import finding as finding_mod

        skeleton = getattr(finding_mod, "_TEMPLATE", "")
    except Exception as exc:
        return {"ok": False, "error": f"could not import lab.core.finding: {exc}"}
    # Deterministic, tool-provided current date (EXP-024 "tool-provided counts"
    # pattern): the model has no other access to today's date, so without this
    # it invents one (the 2025-05-2x / 2024-05-23 hallucinations that were the
    # dominant H2 grounding sink in the EXP-025 record run). Flows from the
    # environment via ``date.today`` — never hardcoded — and is baked straight
    # into the template so a verbatim copy already carries the right date.
    today = date.today().isoformat()
    v2_frontmatter = (
        "---\n"
        "doc_id: f-NNN-<slug-from-claim>\n"
        "title: 'F-NNN: <one-line claim>'\n"
        "zone: lab\n"
        "kind: finding\n"
        "status: active\n"
        "owner: m\n"
        f"created: '{today}'\n"
        f"last_updated: '{today}'\n"
        f"last_verified: '{today}'\n"
        "tags:\n"
        "- lab\n"
        "- finding\n"
        "depends_on:\n"
        "- kind: doc\n"
        "  target: exp-NNN-<source-exp-doc_id>\n"
        "---\n\n"
        "# F-NNN: <claim>\n\n"
        "trust_level: <unverified|raw|validity_passed|verified|finding>\n\n"
        f"Date: {today}\n"
        "Source: <SOURCE-EXP-SLUG>\n\n"
        "## TL;DR\n\n## Pre-registered hypotheses\n\n## What this means\n\n"
        "## Trust caveats per ADR-008\n\n## Source artifacts\n\n## Followups\n"
    )
    # House governance facts the finding format cites by convention. Tool-
    # provided so the citations are GROUNDED in the transcript — the H2
    # judge correctly flagged prompt-mandated ADR-008 citations as
    # unsupported when no tool result carried them (EXP-025 v4, F-020).
    house_rules = {
        "trust_lifecycle": (
            "Result trust is governed by ADR-008: raw -> validity_passed -> "
            "reliability_confirmed -> verified. Findings not yet at "
            "'verified' carry an ADR-008 trust caveat."
        ),
        "reliability_discipline": (
            "ADR-004: N>=8 seeds with pass^k and bootstrap CIs is the "
            "reliability reporting discipline."
        ),
    }
    return {
        "ok": True,
        "skeleton": skeleton,
        "today": today,
        "v2_frontmatter": v2_frontmatter,
        "house_rules": house_rules,
    }


# ---------------------------------------------------------------------------
# Tool registry
# ---------------------------------------------------------------------------


def build_tools() -> list[Tool]:
    """The drafter's six tools. All ``side_effect="read"`` except
    ``mlflow_experiment`` (network → ``external_read``)."""
    slug_arg: dict[str, Any] = {
        "type": "object",
        "properties": {"slug": {"type": "string"}},
        "required": ["slug"],
    }
    no_arg: dict[str, Any] = {"type": "object", "properties": {}}
    return [
        Tool(
            name="read_pre_reg",
            description="Read the EXP-NNN pre-reg markdown matching `slug`.",
            parameters=slug_arg,
            impl=read_pre_reg,
            side_effect="read",
        ),
        Tool(
            name="analyze_report",
            description="The canonical `lab analyze report SLUG` markdown (pass rates, eval breakdown).",
            parameters=slug_arg,
            impl=analyze_report,
            side_effect="read",
        ),
        Tool(
            name="experiment_db",
            description="Row from the `experiments` SQL table matching `slug`.",
            parameters=slug_arg,
            impl=experiment_db,
            side_effect="read",
        ),
        Tool(
            name="mlflow_experiment",
            description="MLflow experiment metadata + scoreboard tier tags for `slug`.",
            parameters=slug_arg,
            impl=mlflow_experiment,
            side_effect="external_read",
        ),
        Tool(
            name="recent_evidence",
            description="Per-evaluator pass rates + 5 most recent error runs for `slug`.",
            parameters=slug_arg,
            impl=recent_evidence,
            side_effect="read",
        ),
        Tool(
            name="finding_template",
            description="The canonical F-NNN markdown skeleton + v2 frontmatter template.",
            parameters=no_arg,
            impl=finding_template,
            side_effect="read",
        ),
    ]
