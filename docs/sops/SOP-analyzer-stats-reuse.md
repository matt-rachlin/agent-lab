---
doc_id: sop-analyzer-stats-reuse
title: SOP — Analyzer stats reuse
kind: sop
status: active
authored: 2026-06-15
last_verified: 2026-06-15
zone: lab
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
depends_on:
- kind: doc
  target: sops-index
---

# SOP — Analyzer stats reuse

- New per-experiment analyzers MUST import `bootstrap_ci` / `pass_caret_k`
  from `lab.analyze.stats` rather than re-implementing them. Stat helpers
  are versioned with the package; bit-for-bit equality across analyzers
  is a precondition for cross-experiment comparison.
- Existing analyzers in `scripts/` and `scripts/_archive/` are FROZEN —
  do not modify, do not refactor — to preserve bit-for-bit reproducibility
  of historical findings. If an analyzer needs a fix, fork it into a new
  file under the experiment's slug and leave the original intact.
- The canonical "real" analyzer path for new experiments is
  `lab analyze report <slug>`. Standalone one-off scripts are tolerated
  only for spike work; promote them into `lab.analyze` once the experiment
  is registered.
