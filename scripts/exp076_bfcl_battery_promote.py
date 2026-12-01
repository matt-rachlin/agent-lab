"""Run EXP-076's finding-specific ADR-008 BFCL refutation battery.

The subject is the confirmed qwen3-8b capability arm from
EXP-076-BFCL-AST-LOCAL.  A ``holds`` verdict is the only path to ``verified``;
every other verdict is honestly recorded as ``verification_attempted``.

The EXP-076 runs sit at ``validity_passed``.  ADR-008's ladder
(trust._ALLOWED_EDGES) FORBIDS ``validity_passed`` -> ``verified`` in a single
edge — the legal path is TWO hops:
``validity_passed -> verification_attempted -> verified``.  This driver records
that two-hop path itself (never via verifier.verify_candidate, whose single
terminal edge is illegal from validity_passed — see the disposition note in
``promote``), for the FULL capability run set (not one representative), so the
scoreboard's pass^k aggregation over ``verified`` runs sees every cell.

Usage: exp076_bfcl_battery_promote.py [--dry-run]
  --dry-run: resolve the candidate run SET and validate/print the complete
             two-hop battery plan without making any model calls or trust
             transitions (rolls back).
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import asdict

import psycopg

from lab.core.settings import get_settings
from lab.eval.bfcl_battery import run_bfcl_battery
from lab.platform.trust import record_transition
from lab.platform.verifier import BatteryConfig, BatteryResult, Verdict, verdict

# LAB_GATES: exempt=labjobs,persistence reason=finding-specific promotion driver, not a sweep; the reusable BFCL battery owns model calls and returns one atomic verdict

EXPERIMENT_SLUG = "EXP-076-BFCL-AST-LOCAL"
SUBJECT = "qwen3-8b"
SUBJECT_TOOL_CHOICE = "auto"
ACTOR = "system:verifier:battery:exp076"

# Each name is a registered local Ollama LiteLLM route.  In particular,
# qwen3-14b-q4 replaces cand_battery_promote.py's circular qwen3-8b anchor.
ANCHORS_BY_CLASS: dict[str, list[str]] = {
    "tool_tuned": ["qwen3-4b-ft-toolcall-q4-latest", "gemma4-12b"],
    "general": ["llama3.1-8b-q4", "qwen3-14b-q4"],
}

N_TASKS = 30
N_SEEDS = 16
N_PROMPT_VARIANTS = 5
N_REGRADE_PATHS = 2  # run_bfcl_battery's AST + independent name-match graders


def run_ids(conn: psycopg.Connection, slug: str, model: str) -> list[str]:
    """Return completed, not-yet-verified runs for one experiment/model arm."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT r.run_id FROM experiment_runs r "
            "JOIN experiments e ON e.experiment_id=r.experiment_id "
            "JOIN models m ON m.model_id=r.model_id "
            "WHERE e.slug=%s AND m.litellm_id=%s AND r.status='done' "
            "AND r.trust_level <> 'verified' ORDER BY r.run_id",
            (slug, model),
        )
        return [row[0] for row in cur.fetchall()]


def resolve_run_set(conn: psycopg.Connection) -> list[str]:
    """Resolve the FULL EXP-076 capability run set for the subject arm.

    The scoreboard (scoreboard.query_verified_rows) aggregates pass^k over ALL
    runs at trust_level=verified, so a capability row needs the entire arm
    promoted — not a single representative cell.
    """
    candidates = run_ids(conn, EXPERIMENT_SLUG, SUBJECT)
    if not candidates:
        raise RuntimeError(
            f"no completed, non-verified run found for {EXPERIMENT_SLUG} / {SUBJECT}"
        )
    return candidates


def resolve_run_id(conn: psycopg.Connection) -> str:
    """Deterministic representative run (first of the set) — for the one-time
    battery execution, which is per-arm, not per-cell."""
    return resolve_run_set(conn)[0]


def assert_battery_floor(cfg: BatteryConfig) -> None:
    """Assert both ADR-008 coverage and the subject/anchor independence rule."""
    anchors = [model for models in ANCHORS_BY_CLASS.values() for model in models]
    assert SUBJECT not in anchors, f"subject {SUBJECT!r} must not be used as an anchor"
    assert len(anchors) == len(set(anchors)), "anchor models must be unique across classes"
    assert cfg.min_seeds <= N_SEEDS
    assert cfg.min_prompt_variants <= N_PROMPT_VARIANTS
    assert cfg.min_regrade_paths <= N_REGRADE_PATHS
    assert len(ANCHORS_BY_CLASS) >= cfg.min_classes
    assert all(len(models) >= cfg.min_anchors_per_class for models in ANCHORS_BY_CLASS.values())


def _battery_runner(_run_id: str, cfg: BatteryConfig) -> BatteryResult:
    assert_battery_floor(cfg)
    return run_bfcl_battery(
        subject=SUBJECT,
        subject_tool_choice=SUBJECT_TOOL_CHOICE,
        anchors_by_class=ANCHORS_BY_CLASS,
        n_tasks=N_TASKS,
        seeds=N_SEEDS,
        variants=N_PROMPT_VARIANTS,
    )


def recorded_transition(v: Verdict) -> str:
    """The terminal trust level for a verdict (verified on holds, else the
    honest verification_attempted resting rung)."""
    return "verified" if v.outcome == "holds" else "verification_attempted"


def promote(
    cap_runs: list[str],
    cfg: BatteryConfig | None = None,
    *,
    conn: psycopg.Connection,
    representative: str | None = None,
) -> Verdict:
    """Run the battery ONCE for the capability arm, then record the ADR-008
    ladder-correct transition path for EVERY run in ``cap_runs``, atomically on
    ``conn`` (the caller owns commit/rollback).

    The EXP-076 runs start at ``validity_passed``.  The only legal path to
    ``verified`` is TWO hops
    (``validity_passed -> verification_attempted -> verified``); a direct
    ``validity_passed -> verified`` edge is rejected by trust._ALLOWED_EDGES
    ("illegal trust transition ... for a non-human writer").  So per run we:

      1. record ``verification_attempted`` (legal from validity_passed — the
         battery was attempted), then
      2. on a ``holds`` verdict ONLY, record ``verified``
         (verification_attempted -> verified is now legal).

    DISPOSITION NOTE (future shared fix): verifier.verify_candidate() records
    only the single terminal edge (``verified`` on holds, else
    ``verification_attempted``).  That is fine when the run already sits at
    ``verification_attempted``/``reliability_confirmed`` (e.g. cand_battery's
    subjects) but is the SAME latent single-hop bug for a ``validity_passed``
    start: it would raise the illegal-transition error.  verify_candidate is in
    the frozen/shared lab-platform verifier, so we do NOT patch it here; this
    driver bypasses it and records the two-hop path directly.  A future shared
    fix should make verify_candidate emit the two-hop path when the source rung
    is below ``verification_attempted``.
    """
    cfg = cfg or BatteryConfig()
    assert_battery_floor(cfg)
    rep = representative or cap_runs[0]
    br = _battery_runner(rep, cfg)
    v = verdict(br, cfg)
    evidence = {"verdict": v.outcome, "reasons": v.reasons, "battery": asdict(br)}
    for rid in cap_runs:
        # Hop 1 — legal from validity_passed: the battery was attempted.
        record_transition(rid, "verification_attempted", actor=ACTOR, evidence=evidence, conn=conn)
        # Hop 2 — only on holds: verification_attempted -> verified is now legal.
        if v.outcome == "holds":
            record_transition(rid, "verified", actor=ACTOR, evidence=evidence, conn=conn)
    return v


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="resolve the run SET and print the two-hop plan without model calls or DB writes",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    cfg = BatteryConfig()
    assert_battery_floor(cfg)

    settings = get_settings()
    with psycopg.connect(settings.pg_dsn) as conn:
        cap_runs = resolve_run_set(conn)
        rep = cap_runs[0]

        print(f"experiment_slug={EXPERIMENT_SLUG} subject={SUBJECT}")
        print(f"resolved_run_count={len(cap_runs)}")
        print(f"representative_run_id={rep}")
        print(f"subject_tool_choice={SUBJECT_TOOL_CHOICE}")
        print(f"anchors_by_class={ANCHORS_BY_CLASS}")
        print(
            "battery="
            f"n_tasks={N_TASKS} seeds={N_SEEDS} variants={N_PROMPT_VARIANTS} "
            f"regrade_paths={N_REGRADE_PATHS}"
        )
        print(f"floor={asdict(cfg)} floor_assertion=PASS subject_excluded_from_anchors=True")
        print(
            "plan=per-run two-hop ladder: "
            "validity_passed -> verification_attempted -> verified (verified only on holds)"
        )

        if args.dry_run:
            conn.rollback()
            print(
                "dry_run=True gpu_battery=SKIPPED transition_recorded=NONE "
                f"runs_in_scope={len(cap_runs)}"
            )
            return 0

        result = promote(cap_runs, cfg, conn=conn, representative=rep)
        conn.commit()
        terminal = recorded_transition(result)
        print(
            f"verdict={result.outcome} reasons={result.reasons} "
            f"runs_promoted={len(cap_runs)} terminal_level={terminal}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
