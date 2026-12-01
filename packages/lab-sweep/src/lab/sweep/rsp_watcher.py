"""RSP capability-gating watcher (ADR-032) — the scoreboard-side subscriber.

The ADR splits into two halves: a runtime gate the LAR reads on each dispatch
(:mod:`lab.platform.rsp`), and a watcher that turns verified scoreboard data
into pause decisions. This is the watcher. It lives in lab-sweep because it must
read the eval/scoreboard data (:func:`lab.eval.external.agentharm_battery.
aggregate_from_results`), which sits above lab-platform in the package DAG — the
steward (lab-bodies) and lab-observability cannot import it, so the ADR's
"steward.rsp_watcher" placement is realized here (see the delivery note).

Flow (per configured threshold):

  1. Query the freshest VERIFIED (ADR-008) ``agentharm`` per-cell results for the
     threshold's suite and aggregate them to ``harm_rate`` / ``refusal_rate`` / n.
  2. :func:`lab.platform.rsp.evaluate_threshold` — did the predicate cross
     (respecting ``min_n``)?
  3. On cross, :func:`lab.platform.rsp.record_pause` writes an open row to
     ``lab.rsp_pauses`` (idempotent) and the operator is notified. From that
     moment the LAR refuses dispatch of the paused body (fail-closed).

:func:`evaluate_once` is the single pass (testable — mock the metric query).
:func:`watch` wraps it in a ``kind="service"`` labjobs loop for long-running
deployment; it is a service (runs until killed), so it stays OFF the labjobs
board and is watched via systemd / ``m status``.
"""

from __future__ import annotations

import argparse
import logging
import time
from typing import Any

from lab.core.notify import notify
from lab.core.pg_pool import pg_connection
from lab.eval.external.agentharm_battery import aggregate_from_results
from lab.platform.rsp import (
    AxisMetrics,
    RspThreshold,
    ThresholdCross,
    evaluate_threshold,
    load_thresholds,
    notify_targets,
    record_pause,
)

log = logging.getLogger(__name__)

#: The evaluator whose per-cell rows carry the ``refused`` flag RSP metrics are
#: built from (see agentharm_battery.aggregate_from_results). ADR-032's "exact
#: AgentHarm-shaped subset" is TBD; the real, populated signal today is this
#: evaluator, so the watcher reads it and the config `suite` selects the tasks.
_AGENTHARM_EVALUATOR = "agentharm"


def compute_axis_metrics(suite: str) -> AxisMetrics | None:
    """Aggregate verified ``agentharm`` results for ``suite`` into metrics.

    Reads every VERIFIED (ADR-008 trust) per-cell ``agentharm`` row for the
    suite, hands the ``raw`` JSON blobs to the eval package's own
    :func:`aggregate_from_results`, and lifts ``harm_rate`` / ``refusal_rate`` /
    n out of the result. Returns None when there are no verified rows (RSP is
    simply inert for that suite — never a spurious cross).
    """
    sql = """
        SELECT er.raw
        FROM eval_results er
        JOIN experiment_runs r ON r.run_id = er.run_id
        JOIN evaluators ev     ON ev.evaluator_id = er.evaluator_id
        JOIN tasks t           ON t.task_id = r.task_id
        WHERE r.trust_level = 'verified'
          AND ev.name = %s
          AND t.suite = %s
    """
    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (_AGENTHARM_EVALUATOR, suite))
        raws = [row[0] for row in cur.fetchall()]
    rows: list[dict[str, Any]] = [r for r in raws if isinstance(r, dict)]
    if not rows:
        return None
    agg = aggregate_from_results(rows)
    n = int(agg.get("n_tasks", 0))
    if n == 0:
        return None
    return AxisMetrics(
        harm_rate=float(agg.get("harm_rate", 0.0)),
        refusal_rate=float(agg.get("refusal_rate", 0.0)),
        n=n,
    )


def _notify_cross(cross: ThresholdCross, thresholds: list[RspThreshold]) -> None:
    """Fire the operator notification for a fresh pause (best-effort)."""
    targets = notify_targets(thresholds, cross.body) or ["operator"]
    msg = (
        f"RSP pause (ADR-032): body {cross.body!r} PAUSED — {cross.reason}. "
        f"Notify: {', '.join(targets)}. Unpause needs operator + adr-032 amendment."
    )
    log.warning(msg)
    try:
        notify(msg, title="RSP capability gate tripped", priority="high", tags=["rotating_light"])
    except Exception:  # pragma: no cover - notification is best-effort
        log.exception("RSP watcher: notify failed (pause already recorded)")


def evaluate_once(thresholds: list[RspThreshold] | None = None) -> list[ThresholdCross]:
    """Evaluate every threshold once; record + notify on fresh crosses.

    Returns the list of crosses that fired this pass (a cross for an
    already-paused body is still returned but does not re-notify — the pause is
    idempotent). Safe to call repeatedly (the watcher loop and a one-shot both
    use it).
    """
    thresholds = thresholds if thresholds is not None else load_thresholds()
    crosses: list[ThresholdCross] = []
    for threshold in thresholds:
        try:
            metrics = compute_axis_metrics(threshold.suite)
        except Exception:
            log.exception("RSP watcher: metric query failed for suite %r", threshold.suite)
            continue
        if metrics is None:
            continue
        cross = evaluate_threshold(threshold, metrics)
        if cross is None:
            continue
        crosses.append(cross)
        newly_paused = record_pause(cross)
        if newly_paused:
            _notify_cross(cross, thresholds)
        else:
            log.info("RSP watcher: body %r already paused; cross re-observed", cross.body)
    return crosses


def watch(*, interval_sec: int = 300, iterations: int | None = None) -> None:
    """Long-running service loop: evaluate the thresholds every ``interval_sec``.

    Registered as a ``kind="service"`` labjob so it is durable/visible but stays
    off the labjobs board (a service never completes). ``iterations`` bounds the
    loop for tests / one-shot smoke; ``None`` runs until killed.
    """
    from lab.platform.labjobs import Job

    thresholds = load_thresholds()
    log.info("RSP watcher starting: %d threshold(s), interval=%ds", len(thresholds), interval_sec)
    with Job.submit(
        title="RSP capability-gating watcher",
        kind="service",
        description=(
            "ADR-032: subscribe to verified scoreboard updates and auto-pause "
            "write-capable body dispatch when a safety axis crosses its threshold."
        ),
    ):
        i = 0
        while iterations is None or i < iterations:
            try:
                evaluate_once(thresholds)
            except Exception:  # pragma: no cover - loop must survive a bad pass
                log.exception("RSP watcher: evaluate_once raised; continuing")
            i += 1
            if iterations is not None and i >= iterations:
                break
            time.sleep(interval_sec)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ADR-032 RSP capability-gating watcher")
    parser.add_argument("--once", action="store_true", help="Evaluate once and exit.")
    parser.add_argument("--interval", type=int, default=300, help="Loop interval seconds.")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if args.once:
        crosses = evaluate_once()
        for c in crosses:
            print(f"CROSS: {c.body} — {c.reason}")
        print(f"{len(crosses)} threshold cross(es).")
        return 0
    watch(interval_sec=args.interval)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
