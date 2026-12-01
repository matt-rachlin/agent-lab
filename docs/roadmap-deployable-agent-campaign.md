# Deployable-agent campaign — the object-level deliverable

_Created 2026-07-13 from the external audit's core strategic finding (DEP-01/02/05/06/07):
the lab is a strong evaluation-and-governance harness with **no deployed agent** and **0/96**
on its one real-software-work eval (EXP-067 SWE-bench). This is the campaign that flips that._

## Why this is the highest-leverage work
Every governance mechanism the lab built (trust ladder, scoreboard, contamination protocol,
containerization, the 12 packages) exists to *certify a deployed agent*. With zero deployed
agents, that apparatus is overhead. Getting **one** body to non-zero real-work performance
behind one real endpoint converts the whole apparatus from cost into the thing that certifies
a real deliverable. Freeze new governance/ADR surface until this ships (DEP-07).

## The four gates between here and "deployed" (audit-grounded)
1. **DEP-06 — wire a verifier stage for a software body.** `coder`/`agentless`/`debugger` etc.
   are `REQUIRED` posture with NO verifier wired (`_verification_registry.py`), so they cannot
   reach `verified` even in principle and emit ungraded claims. The natural verifier for a
   software body is **test-execution grading** (run the repo's tests on the produced patch;
   pass = tests green) — the same shape as the EXP-067 SWE-bench harness + the `integration_pytest`
   scorer already in `lab.inspect_bridge.scorer`. **First step:** add a `verifier_stage` to
   `agentless` that runs the target repo's test command on the produced diff and grades pass/fail.
2. **DEP-05 — bind the FT model that already beat base.** `qwen3-4b-ft-toolcall` beat base +19pp
   BFCL / +22pp held-out (EXP-013) but is wired into NO body. Make it (or a stronger local coder
   like `qwen3-coder-30b`) the default model of the software body so the flywheel's one real gain
   is actually consumed.
3. **DEP-02 — get off 0/96 on SWE-bench.** The gap is scaffold quality, not raw capability
   (EXP-067's own conclusion; public Agentless+~24B lands ~40-50%). Iterate the scaffold on a
   **single SWE-bench-Verified instance** first (the harness at `scripts/exp067_official_harness.py`
   + real Docker is already working — gold patch resolves 1/1), then a 12-instance ×8-seed cell.
   Target: any non-zero resolve-rate, then climb.
4. **DEP-01 — one real serving endpoint.** Today the only invocable bodies are `lab ask`/`lab finding`
   (foreground CLI, internal meta-work). Add ONE persistent endpoint (a small FastAPI/`run_agent`
   service, containerized per ADR-039, on the now-egress-contained internal network) that takes a
   scoped repo task and drives the software body end-to-end. This is the "deployed" milestone.

## Sequencing
DEP-06 (verifier stage) → DEP-05 (bind FT/coder model) → DEP-02 (scaffold to non-zero on one
instance, then the cell) → DEP-01 (serve it). Each stage is a pre-registered EXP under `ExpRun`;
a real `verified` result minted through the (now-working, DATA-2) battery on this line would be
the lab's **first legitimate scoreboard entry** — the empty board (post DEP-03 quarantine) is
now honestly waiting for exactly this.

## Status
**2026-07-13 — audit remediation P1–P9 is complete and merged to main.** The trust ladder,
scoreboard, audit chains, container egress model, and package-layer DAG are now honest and
enforced. The 2026-06-15 audit's remaining open items are the compute-gated ML re-runs
(Phase 8) and the object-level build this campaign describes.

This document records the **scaffold + design** of the campaign. The actual build is the
multi-week next thrust the audit recommends: wire a verifier stage for a software body,
bind the FT coder model, climb from 0/96 to non-zero on SWE-bench-Verified, and expose one
containerized serving endpoint. Each gate is a pre-registered `ExpRun` experiment; the first
real `verified` result on this line will be the lab's first legitimate scoreboard entry.

See `docs/sops/audit-2026-06-15-user-action-queue.md` for remaining user-action / GPU-deferred
items, and `/home/user/outputs/claude/lab-audit/REMEDIATION-STATUS.md` for the full per-finding
tracker.

## Parallel campaign: Generative diffusion track (2026-07-15)

A second, user-directed campaign opened alongside this one: the **Generative diffusion
track** (ADR-072..076; plan `docs/plans/diffusion-domain-expansion-2026-07-15.md`; survey
`docs/research/diffusion-domain-survey-2026-07-15/`). Its GPU work is a **yielding tenant**
(ADR-076) — this campaign's EXP queue keeps priority on the card. Note on DEP-07: the
"freeze new governance/ADR surface" guidance was **explicitly overridden by user direction
for the ADR-072..076 pack** (2026-07-15, "proceed with everything"); the freeze intent
still stands for governance surface unrelated to a user-directed campaign.
