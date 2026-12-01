---
doc_id: adr-059-operator-surface-consolidation
title: 'ADR-059: operator-surface consolidation — TUI cap and shared-substrate rule'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-10'
last_updated: '2026-07-14'
tags:
- lab
- adr
- devex
- tui
- governance
- nygard
depends_on:
- kind: doc
  target: lab-roadmap-2026-06
- kind: doc
  target: lab-roadmap-2026-07
---

# ADR-059: operator-surface consolidation — TUI cap and shared-substrate rule

Status: accepted (2026-07-14; drafted 2026-07-10, decision was due 2026-06-22 per roadmap-2026-06 — this ADR closes the lapsed open item). Follow-up: a `just doctor` TUI-cap check enforces the operator-surface cap.

## Context

roadmap-2026-06 posed the operator-surface question (options i/ii/iii: prune to
a core set / cap and consolidate / migrate to a single Streamlit surface) with
a 2026-06-22 deadline. The deadline passed without a recorded decision — a
governance-debt signal flagged by the 2026-07-10 master review (Product Vision
finding 5). Meanwhile the surface grew to 13 Textual TUIs + the eval-dashboard,
each with its own venv and lock, split across two incompatible Textual major
versions (12 apps on 0.89.x, labjobs on 8.x). The 2026-07-10 remediation gave
the fleet real shared constraints (`apps/_common-constraints.txt` wired into
every app), `just apps-sync/apps-smoke/apps-test`, and per-app smoke coverage —
making a cap enforceable rather than aspirational. A solo operator cannot
maintain an unbounded TUI fleet; but the TUIs are genuinely load-bearing
(vram, labjobs, proxy are the 2am debugging surface) and a Streamlit rewrite
(option iii) would spend weeks re-implementing working tools.

## Decision

Adopt option ii — cap and consolidate:

1. **Hard cap: 13 TUI apps.** A new TUI may land only by retiring or merging
   an existing one in the same commit. The cap is checked by `just doctor`
   (count of `apps/*/pyproject.toml`).
2. **Shared-substrate rule.** Any widget/pattern needed by a third app moves
   into a shared vendorable module (`apps/_common/`) instead of a third copy.
3. **Textual version convergence.** New/rewritten apps target the 8.x island;
   the 0.89.x island is frozen (security/bugfix only). Migration happens
   opportunistically when an app is next materially changed, never as a
   big-bang rewrite.
4. **Retirement candidates** (evaluate at next quarterly review): `today`
   (overlaps `m today`), `papers` (overlaps paperq), `models` (overlaps
   `lab models` CLI). No retirement is forced by this ADR.

## Consequences

- The operator surface stops growing; every addition now costs a subtraction.
- Two Textual islands persist medium-term — accepted; the constraints file
  makes the split explicit and lock-enforced rather than accidental.
- `just doctor` gains a cap check (follow-up, S).
- The eval-dashboard (Streamlit) remains the single "big screen" analytical
  surface; no second web surface may be added while this ADR stands.
