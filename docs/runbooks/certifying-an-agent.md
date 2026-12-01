---
doc_id: runbook-certifying-an-agent
title: 'Runbook — certifying an agent (Agent-System Bundle)'
zone: lab
kind: runbook
status: active
owner: m
created: '2026-07-21'
last_updated: '2026-07-21'
tags: [lab, runbook, heddle, agent-system-bundle, certify, deploy, fresh-eval, cloud]
---

# Runbook — certifying an agent

The Agent-System Bundle spine (ADR-079/080) turns "certify this agent and see if it can
deploy" into a **one-command flow**. This is the paved path; follow it before hand-rolling
anything.

## TL;DR

```bash
# 1. declare the agent as a Bundle
heddle bundle build agent.json --out agent.bundle.json     # body + model + container + tools
# 2. certify it against a real eval, then attempt deploy — one command
heddle bundle certify agent.bundle.json --suite bfcl-v3-ast --fresh-eval \
    --tasks 8 --seeds 1 --register --deploy
```

`--fresh-eval` runs a **real** eval of the Bundle's model (`FreshEvalSuiteRunner`,
`lab.heddle.bundle.fresh_eval`), mints a `Certificate` at the model's **earned** trust, and
attempts deploy. Deploy is **honestly gated** — it succeeds only for a genuinely deployable
Bundle and refuses (with the reason named) otherwise. There is no shortcut; the machinery
will not fake a score or a trust level.

## What `--fresh-eval` actually does

1. Runs `bfcl-v3-ast` per-cell against `model` via litellm (the same request + `grade_bfcl_response`
   AST grade the sweep's `bfcl_cell` uses), computing a real pass-rate. Harnessed models
   (`list_harnesses()`) route through `call_via_harness` (native decode-surface knobs, F-037);
   others take the plain path. Infra-errored calls are excluded from the denominator.
2. Derives `tier_status` (pass iff pass-rate ≥ the tier capability floor; `incomplete` if it
   couldn't score).
3. Sets trust to the **honest ceiling** — `validity_passed`, `battery_verdict="inconclusive"` —
   because a fresh, non-pre-registered, cloud run **cannot** earn more (ADR-008). The `verified`
   promotion therefore refuses *purely* (no DB write).
4. `run_report_card` mints the `Certificate`; `--register`/`--deploy` drive the registry.

## Cloud inference (no local GPU)

Use an Ollama-Cloud litellm id as the model to evaluate off-box, e.g. `kimi-k2.6-cloud`,
`deepseek-v4-pro-cloud`, `gpt-oss-120b-cloud` (the `-cloud` suffix; `ollama-cloud` backend in
the `models` table). No GPU, no thermal exposure. Confirmed working end-to-end.

## Worked example (real, 2026-07-21)

`kimi-k2.6-cloud`, 8 tasks × 1 seed → **bfcl-v3-ast pass-rate 0.250** (floor 0.75 → capability
FAIL) → cert `trust=valid, verdict=not-deployable` → **DEPLOY REFUSED**:
`trust_level is 'valid', need 'verified' (ADR-008); no real-application drive link; container
not built; scoreboard row not found on the verified board`. The machinery correctly gated a
real-but-unverified agent on every axis.

## What a *deployable* (`verified`) certificate additionally requires

`--fresh-eval` gets you to **certified at earned trust** — never to `deployed`. To earn `deployed`:

1. **A pre-registered EXP** (ADR-004): N≥8 seeds, pass^k with bootstrap CIs, run through the
   **sweep runner** (which scores + persists cells to `eval_results` → the verified scoreboard),
   with the **ADR-042 promotion battery returning `holds`** (not `inconclusive`).
2. **A signed human authorization** (`--sign` / `is_human`) to clear the `verified` signing gate,
   with contamination + verification dispositions satisfied.
3. **A real-application drive link** (charter §5, EXP-019-class) **and a built container image**
   (`container.image_digest`) — the two remaining manifest deployability blockers.

That is the deployable-agent campaign (`docs/roadmap-deployable-agent-campaign.md`) — a real
experiment, not a command. The gate exists to make sure "deployable" is earned, not asserted.

## Cross-references

ADR-079 (Agent-System Bundle), ADR-080 (heddle→sweep/eval deps), ADR-009 (scoreboard),
ADR-008 (trust ladder), ADR-004 (pre-registration). Code: `lab.heddle.bundle.{fresh_eval,
certify,gate_adapter,gate,report_card,registry}`.
