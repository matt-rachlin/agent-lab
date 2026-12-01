---
doc_id: lab-findings-index
title: Findings
zone: lab
kind: finding
status: active
owner: m
created: '2026-05-25'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
tags:
- lab
- finding
- findings
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: f-019-bfcl-perturbed-twin-contamination
---
# Findings

Distilled, dated, durable claims from experiments. A finding is a
**reusable** result: it survives the experiment that produced it and
gets cited from ADRs, future experiments, and the scoreboard. Every
finding traces back to one or more experiment runs in MLflow with a
trust-level entry (ADR-008) so the claim's evidentiary status is
machine-checkable.

The directory is a flat list of `F-NNN-<claim>.md` files plus this
index. The auto-listing from `mkdocs-awesome-pages-plugin` below
renders them newest-first.

## Current state (snapshot 2026-07-10)

**48 finding docs** (newest: F-049 drafter review-gated, F-048 steward —
first certified deployable). By frontmatter status: 45 active, 1 draft,
1 superseded, 1 archived. Live view: `lab finding list`.

Counts are a dated snapshot; the generated source of truth is the
README counters block (`scripts/readme-counters.py`, CI-checked).
*Follow-up:* extend `readme-counters.py` to regenerate these index
snapshots the same way, so they can't drift again.

## Conventions

| Field | Shape | Notes |
|---|---|---|
| `doc_id` | `f-NNN-<slug>` | matches filename |
| `kind` | `finding` | enforced by frontmatter linter |
| `status` | `active` / `draft` / `superseded` / `archived` | `active` is default (doc-meta enum; retractions land as `archived` with the retraction noted in the body) |
| `importance` | 1-10 integer | ≥7 requires ≥1 evidence link per ADR-004. Backfilled across all findings 2026-07-09 (the prior "historical exemption" for F-001–F-037 is retired — every finding now carries a score, and each ≥7 was checked to carry an evidence link). |
| `confidence` | `low` / `medium` / `high` | matches the trust-level rung |
| `experiment_slug` | `EXP-NNN` or `EXP-NNN-*` | back-link to the experiment |
| `run_ids` | list of MLflow run IDs | evidence for the claim |
| `created` / `last_updated` / `last_verified` | YYYY-MM-DD | re-verify when the underlying runs are re-validated |

## How to add a finding

```bash
lab finding new "F-019" "short kebab-claim"
```

The scaffold creates the file with the conventions above filled in,
opens it for editing, and (after the file is saved) syncs the row into
the local DB (`research.findings` in Postgres).

Importance ≥7 findings without an evidence link will be flagged on the
next `m docs scan` run.

## Cross-links

- Charter: [`../charter.md`](../charter.md)
- Roadmap: [`../roadmap-2026-06.md`](../roadmap-2026-06.md)
- Operating manual: [`../../CLAUDE.md`](../../CLAUDE.md) §"Current research state"
- Trust lifecycle: [`../adr/ADR-008-result-trust-lifecycle.md`](../adr/ADR-008-result-trust-lifecycle.md)
- Pre-registration discipline: [`../adr/ADR-004-reliability-discipline.md`](../adr/ADR-004-reliability-discipline.md)
