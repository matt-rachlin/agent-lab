---
doc_id: spend-exporter
title: 'Spend-ledger Prometheus exporter'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-10'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
tags:
- lab
- report
- observability
- spend
- prometheus
depends_on:
- kind: code
  target: packages/lab-platform/src/lab/platform/spend_exporter.py
- kind: code
  target: packages/lab-platform/src/lab/platform/spend.py
  mode: reference
- kind: doc
  target: adr-017-workspace-package-boundaries
  mode: reference
---

# Spend-ledger Prometheus exporter

The exporter is implemented as `lab.platform.spend_exporter`, not under
`lab.observability`. The spend ledger and cap semantics are owned by
`lab.platform.spend`; `lab-platform` depends on `lab-observability`, so putting
an import of platform in observability would violate the ADR-017 package DAG.

It is a long-running stdlib HTTP service on `100.64.0.10:9401` (tailnet-bound, matching the exporter fleet). No timer is
appropriate: Prometheus scrapes the process on demand. Each scrape reads the
current UTC day's `actor_spend` rows and `actor_spend_caps` through the shared
PostgreSQL pool.

Metrics:

- `lab_spend_usd{actor,tier}`: spend for the current UTC day.
- `lab_spend_cap_usd{actor,tier}`: actor-specific cap, or the `*` fallback.
- `lab_spend_headroom_usd{actor,tier}`: cap minus spend; it may be negative.

SQL NULL means unlimited. Unlimited series expose spend but deliberately omit
cap and headroom. The `actor="*"` series exposes configured defaults and has
zero spend unless the ledger itself contains that actor.

Install the user unit:

```bash
cp /data/lab/code/scripts/systemd/lab-spend-exporter.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now lab-spend-exporter.service
```

The adjacent `spend-exporter-alerts.yml` is an operator-wired Prometheus rule
fragment. Add the exporter as a scrape target and include or merge that rule
fragment in the Prometheus configuration; this change intentionally does not
edit the live `/data/lab/services` configuration.
