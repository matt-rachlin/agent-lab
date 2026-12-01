---
doc_id: campaign-ship-summary-2026-07-14
title: 'Ship summary: audit-remediation + red-to-gold campaign (2026-07-14/15)'
zone: lab
kind: report
status: active
owner: m
created: '2026-07-15'
tags: [lab, campaign, ship-summary, scoreboard, router, trust]
---

# Ship summary — audit-remediation + red-to-gold campaign

Executed 2026-07-14 → 07-15. Full plan + ledger: `docs/plans/plan-audit-remediation-campaign-2026-07-14.md`, `analysis/campaign-2026-07-14/campaign.jsonl`.

## The two one-pager red items — both resolved

- **E · single-vs-multi-agent router → BUILT (gold, unproven).** ADR-070 + frozen
  contracts + implementation at the `lab.bodies.router` seam; **provably-single
  across 36 adversarial signal combos** (KILL branch, since EXP-072 killed
  multi-agent at −33pp equal-compute). EXP-079 e2e pre-reg registered; the e2e
  dispatch is the one remaining "unproven" leg (queue item; not run — see skips).
- **G · multi-axis safety-veto scoreboard → BOARD POPULATED.** Was "code built,
  board empty." Now renders a **genuinely verified row**: qwen3-8b, 800 runs at
  `trust_level=verified` via the real ladder (validity_passed → verification_attempted
  → verified; battery verdict `holds`; actor `system:verifier:battery:exp076`).
  Board verdict: **tier-0-measured FAIL** (capability verified-PASS; reliability
  FAIL 0.29; safety incomplete on the verified-only board). Honest = *capable but
  not deployable*.

## Findings (the honest scientific record)

| F | result | trust |
|---|---|---|
| F-060 | lab coder body 7/8 vs Pi 1/8 (audit direction-correction) | raw |
| F-061 | EXP-076 BFCL capability CONFIRMED (0.859) → **now verified** | verified |
| F-062 | EXP-077 safety VETO — constraint (8) + injection (17/160) | validity_passed |
| F-063 | EXP-078 forgetting VOID (decode-surface artifact, not forgetting) | raw |
| F-064 | EXP-072 orchestrator KILL (multi 0.083 vs single 0.417) | raw |

Net: qwen3-8b is **capable (BFCL verified) but not deployable** — vetoed on two
independent safety axes. Multi-agent orchestration **killed** at equal compute
(3rd such loss; reinforces single-agent-default). One measurement artifact
(forgetting) **caught and voided**, not shipped.

## Infrastructure fixed along the way

- Campaign-1 foundation: red gate, litellm `:14000` canonicalization (canary +
  steward recovered — G1 green), stub-monitoring lint, pre-reg numeric validator,
  doc-truth pass, DR drill, injection_violations crash (+ closed a false-clean
  safety hole).
- **Crew liveness rebuilt** (308be19b): resource-existence anchors + bidirectional
  reaper — the TUI no longer false-reaps live sessions.
- Two shared-verifier latent bugs surfaced: `verify_candidate` single-hop
  ladder-skip (worked around in the EXP-076 driver; disposition note filed);
  BFCL cand-battery driver hardwired to wrong subjects (new EXP-076 driver).

## Codex (gpt-5.6-sol) as primary coder — 6/6 delivered

Battery driver, diff_reviewer fixes, telemetry, BFCL adapter, stub-lint, BFCL
promotion driver — all behind frozen contracts; kill-switch never fired. Validated
the plan's core bet.

## Did NOT run end-to-end (named, not buried)

1. **Router e2e EXP (EXP-079)** — pre-registered, not dispatched. Router is
   "built, unproven"; the e2e both-branches run is the proving leg.
2. **EXP-078 forgetting re-run** — void (decode-surface); needs reasoning_content-
   aware extraction + lane-1d calibration wired.
3. **EXP-077 fault suite** — degenerate (qwen3-8b no-fire kill); inject/fault have
   no battery drivers so cap at validity_passed (deferred C3).
4. **Published-BFCL baseline (ADR-048)** — materializer built; needs a real BFCL
   v3 snapshot (`--source`); AC4 gpt-oss/kimi re-probe pending.
5. **EXP-076 gemma4-12b arm** — skipped (pre-reg optional).
6. **Campaign-3 build-out** — tau2, episodic+MemoryBench, EXP-050b, training track
   (L-1 gated), OLMoE, EXP-051 chain, verifier_stage batches B/C — all deferred to
   the successor campaign per the plan's 3-campaign gating.

## Human-owed actions

1. **Demote 616 EXP-078 cells** validity_passed→raw (void; ADR-008 forbids a
   non-human backward transition) — exact command in F-063; the cells are
   isolated (scoreboard is verified-only, they can't leak) but flagged DO-NOT-CITE.
2. **Push cadence / origin** — kept current throughout; confirm.
3. **Decisions** (analysis/campaign-2026-07-14/decisions.md): L-1 flywheel,
   EXP-053f spend, EXP-050b 80-130 GPU-h sign-off.

## Self-inflicted issues (recorded honestly)

- Removed a codex worktree before confirming its commit landed → lost + regenerated
  the BFCL driver (validated spec, clean regen). Fixed the practice (confirm commit
  before removal).
