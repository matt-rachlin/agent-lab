"""Minimal Prometheus HTTP exporter for the ADR-026 spend ledger.

This module intentionally lives in ``lab-platform`` rather than
``lab-observability``.  The ledger is owned by :mod:`lab.platform.spend`, and
the package DAG permits platform -> observability but not the reverse.

The exporter reads PostgreSQL only when Prometheus scrapes ``/metrics``.  It
uses the shared lazy pool, has no Prometheus client dependency, and follows the
stdlib HTTP pattern used by ``lab.observability.gpu_exporter``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from lab.core.pg_pool import pg_connection

_MICROS_PER_USD = 1_000_000


@dataclass(frozen=True, slots=True)
class SpendSample:
    """One actor/tier daily total with its effective cap, in integer micros."""

    actor: str
    tier: int
    spent_micros: int
    cap_micros: int | None


def _today_utc() -> date:
    return datetime.now(UTC).date()


def read_samples(*, day: date | None = None) -> list[SpendSample]:
    """Read daily spend and resolve actor caps, including the ``*`` fallback.

    The union of spend rows and configured cap rows is exported.  Consequently
    an explicitly capped actor remains visible before spending anything, and
    ``actor="*"`` exposes each configured default.  Unlimited caps (SQL NULL)
    have spend metrics but no cap/headroom metrics.

    Keeping the database access in this small function provides the fake-DB
    seam used by unit tests and keeps HTTP rendering independent of psycopg.
    """
    selected_day = day or _today_utc()
    with pg_connection() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT actor, tier, usd_spent_micros
            FROM actor_spend
            WHERE day = %s
            ORDER BY actor, tier
            """,
            (selected_day,),
        )
        spend_rows = cur.fetchall()
        cur.execute(
            """
            SELECT actor, tier, cap_micros_per_day
            FROM actor_spend_caps
            ORDER BY actor, tier
            """
        )
        cap_rows = cur.fetchall()

    spent = {(str(actor), int(tier)): int(value) for actor, tier, value in spend_rows}
    caps = {
        (str(actor), int(tier)): None if value is None else int(value)
        for actor, tier, value in cap_rows
    }
    keys = sorted(spent.keys() | caps.keys())
    samples: list[SpendSample] = []
    for actor, tier in keys:
        cap = caps.get((actor, tier))
        if (actor, tier) not in caps:
            cap = caps.get(("*", tier))
        samples.append(
            SpendSample(
                actor=actor,
                tier=tier,
                spent_micros=spent.get((actor, tier), 0),
                cap_micros=cap,
            )
        )
    return samples


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _metric(name: str, help_text: str, values: list[tuple[SpendSample, int]]) -> str:
    lines = [f"# HELP {name} {help_text}", f"# TYPE {name} gauge"]
    for sample, micros in values:
        labels = f'actor="{_escape_label(sample.actor)}",tier="{sample.tier}"'
        lines.append(f"{name}{{{labels}}} {micros / _MICROS_PER_USD:g}")
    return "\n".join(lines) + "\n"


def render_metrics(*, day: date | None = None) -> str:
    """Render the current UTC day's ledger in Prometheus text format."""
    samples = read_samples(day=day)
    spent = [(sample, sample.spent_micros) for sample in samples]
    capped = [(sample, sample.cap_micros) for sample in samples if sample.cap_micros is not None]
    headroom = [
        (sample, sample.cap_micros - sample.spent_micros)
        for sample in samples
        if sample.cap_micros is not None
    ]
    return "".join(
        (
            _metric("lab_spend_usd", "UTC-day spend in US dollars.", spent),
            _metric("lab_spend_cap_usd", "Effective UTC-day spend cap in US dollars.", capped),
            _metric(
                "lab_spend_headroom_usd",
                "Effective UTC-day spend cap minus spend in US dollars.",
                headroom,
            ),
        )
    )


class Handler(BaseHTTPRequestHandler):
    """Serve spend metrics and make database failures visible as scrape errors."""

    def do_GET(self) -> None:
        if self.path != "/metrics":
            self.send_response(404)
            self.end_headers()
            return
        try:
            body = render_metrics().encode()
        except Exception as exc:  # exporter boundary: report DB failures to Prometheus
            body = f"spend ledger scrape failed: {exc}\n".encode()
            self.send_response(503)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        return


def main() -> None:
    """Run the long-lived HTTP exporter."""
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9401)
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"lab spend_exporter listening on http://{args.host}:{args.port}/metrics")
    server.serve_forever()


if __name__ == "__main__":
    main()
