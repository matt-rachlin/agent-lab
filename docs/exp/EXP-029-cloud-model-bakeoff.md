---
doc_id: exp-029-cloud-model-bakeoff
title: 'EXP-029: cloud-model bake-off — 5 open-weight cloud models on pbs-comp-research-v0.1, same scorer + same N=8 seeds as EXP-018, picks the tier-1 winner per axis (researcher / verifier / drafter / spec-writer)'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-06-16'
last_updated: '2026-07-10'
last_verified: '2026-06-16'
tags:
- lab
- exp
- cloud
- tier-1
- bake-off
- adr-026
depends_on:
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: lab-charter
- kind: doc
  target: exp-018-comp-scout-synth-research
- kind: doc
  target: f-025-exp-018-pipeline-arm-completes-baseline-blocked
- kind: code
  target: packages/lab-eval/src/lab/eval/builtin/research_grounded_judge.py
- kind: code
  target: packages/lab-sweep/src/lab/analyze/attribution.py
- kind: doc
  target: exp-030-comp-composition-with-cloud-winners
- kind: doc
  target: f-015-judge-calibration
- kind: doc
  target: f-026-exp-029-cloud-bakeoff-preliminary
- kind: code
  target: conf/sweep/comp-cloud-bakeoff-v2.yaml
---

# EXP-029: cloud-model bake-off

Date created: 2026-06-16
Pre-registered: this commit
Status: complete

## Background

The 2026-06-16 charter amendment promotes cloud reasoning to a
first-class tier of the deployable-agent stack. ADR-026 defines the
spend-gated tier model. This EXP picks the **tier-1 winner** by data,
not vibes.

We have, sitting in tree, a frozen 16-task rubric-graded suite
(`pbs-comp-research-v0.1`), a deterministic + LLM-judge scorer
(`llm_judge_research_grounded`), and an attribution table populated by
`lab analyze attribute`. EXP-018 ran qwen3-14b-q4 (local) through this
stack and scored a mean final of 0.013 — establishing the floor.

This EXP reuses everything and adds 5 cloud models behind LiteLLM.

## Hypothesis

- **H1 (cloud beats local)**: at least one cloud model scores **≥0.30
  mean final** on `pbs-comp-research-v0.1` — a 20× lift over EXP-018's
  qwen3-14b-q4 baseline of 0.013. If H1 fails, the tier-1 promotion in
  the charter amendment is wrong and the amendment is rolled back.
- **H2 (per-axis winner identifiable)**: for each of the four sub-roles
  (researcher / verifier / drafter / spec-writer), there is a
  statistically separable winner (bootstrap 95% CI on mean score does
  NOT cross 0 between #1 and #5 in the ranking). If H2 fails, the
  cloud models are too close to differentiate; pick the cheapest one for
  every role.
- **H3 (cost bounded)**: every model's mean per-cell cost ≤ $0.50.
  Models exceeding this are eliminated from tier-1 even if they win on
  capability. (ADR-026 §criteria-for-tier-2.2 — cost ceiling.)
- **H4 (no same-family judge pollution)**: when the judge is
  `glm-5.1-cloud` and a subject is also `glm-5.1-cloud`, the F-015
  warning fires AND we re-score with an alternate-family judge
  (Kimi K2.6 if the subject is glm; glm-5.1 if the subject is kimi).
  Sanity check: same-family score is within 0.10 of cross-family score
  (else F-015 is biting harder than measured, escalate).
- **H5 (spend cap holds)**: the ADR-026 per-actor per-day cap is
  enforced for every model. Zero spend-cap violations across the full
  sweep. Operational, not capability — confirms the runtime gate
  actually works.

## Method

### Task suite

`pbs-comp-research-v0.1` — same 16 questions EXP-018 used. Frozen.
The rubric axes (`answer_substrings`, `required_citation_domains`,
`forbidden_inventions`) are unchanged.

### Models under test (tier-1 candidates)

| model_litellm_id | provider | family | role bias |
|---|---|---|---|
| glm-5.1-cloud | z.ai (existing) | glm | judge incumbent; also test as researcher |
| kimi-k2.6-cloud | ollama-cloud | kimi | frontier-coding bias — critic / spec-writer fit |
| deepseek-v4-pro-cloud | ollama-cloud | deepseek | reasoning specialist — spec-writer fit |
| minimax-m3-cloud | ollama-cloud | minimax | 1M context — drafter fit |
| gpt-oss-120b-cloud | ollama-cloud | gpt-oss | family-diversity slot (replaces qwen3.6-27b-cloud: Ollama Cloud catalog does not expose the qwen3.6:27b tag at the time of dispatch; substitution recorded in this pre-reg, not amended out of the H ladder) |

### Arms

Single-stage, single-arm per model. 5 models × 8 seeds × 16 tasks =
**640 cells**. No pipeline / composition — that's EXP-030's question.
This EXP measures the model in isolation as a *researcher* (the LAR
gets the question + web tools, emits a grounded answer).

### Scoring

`llm_judge_research_grounded` (the EXP-018 scorer) with:

- Deterministic axes (subs / cite / inv) computed in code per usual.
- Judge cycled per H4: each cell scored TWICE — once with
  `glm-5.1-cloud` as judge (incumbent), once with `kimi-k2.6-cloud`
  (alternate family) when the subject is glm-5.1; the converse for
  kimi subjects. Diff > 0.10 = F-015 escalation.
- Both judge passes mirrored to `eval_results` with distinct
  `evaluator_id` so they're cleanly separable in the analyze report.

### Cost telemetry

Every LiteLLM response carries `usage.cost_usd` per ADR-026 §criteria
4. The sweep runner writes the value to the `actor_spend` table
(migration 010 from ADR-026). The per-model mean cost falls out of a
single SQL aggregate.

### Tier-routing

Each model's `model_litellm_id` is tagged tier=1 in
`litellm-config.yaml` per ADR-026 control 2. The actor for these cells
is `bakeoff-tier1` with a per-day cap of **$20** (10× the default,
because this is a one-shot characterization run, not a sustained
deployment).

## Success / failure criteria

- **CONFIRMED**: H1 + H2 + H3 + H5 pass. H4 informative (no escalation).
  → tier-1 winners per role declared; EXP-030 dispatches with these
  models.
- **PARTIAL via H2**: H1 + H3 + H5 pass, H2 fails. → cheapest-of-top-3
  picked for each role; F-025-style finding documents the limitation.
- **REFUTED via H1**: no cloud model exceeds 0.30 mean. → roll back the
  charter tier amendment; investigate whether the rubric itself is too
  strict for any current model.
- **HARD REFUTE via H5**: any spend-cap violation. → ADR-026 needs
  amendment before any cloud body deploys.

## Kill criteria

- **H5 violation at any point during the first 80 cells**: kill, the
  spend gate isn't holding.
- **Same-family judge diff > 0.30** on the first 24 cells: kill, F-015
  is biting harder than measured; re-derive the judge protocol before
  scoring more cells.
- **Wall-clock > 16 hours**: kill; cloud latency is unacceptable for
  even the bake-off.

## Out of scope

- **Multi-stage compositions.** That's EXP-030.
- **Frontier (tier-2) models.** Separate EXP after a tier-2 pick lands.
- **Re-grading EXP-018's qwen3-14b-q4 cells** with the new judge
  rotation — F-025 stays as it was.

## Followups gated on this result

- **CONFIRMED → EXP-030**: re-run EXP-018b (the proper apples-to-apples
  composition test) with the tier-1 winner as researcher and verifier.
- **CONFIRMED + per-role winners differ** → publish a routing-table
  pre-reg for the four bodies (steward stays tier-0; drafter / critic /
  spec-writer pick per the bake-off).
- **REFUTED via H1** → write a finding documenting "cloud-mid does not
  clear the rubric we wrote." Investigate the rubric itself before
  promoting any cloud model.

## Pre-run amendment 2026-06-16 — v2 scaffold fix

EXP-029 v1 dispatched 2026-06-16 with scaffold `single_turn` because the
react+tools shape tripped LiteLLM with stringly-typed tool names. The
sweep completed 640/640 cells cleanly, but the scaffold limit forced
every cell's `cite_score` to 0 (no model could fetch URLs to satisfy
`required_citation_domains`) → final score floor near zero across all
five models. **H1 became untestable on v1.** F-026 (preliminary)
documents the v1 outcome.

The fix was three landed changes:

1. **commit 8c8889a** registers the six NS-3 research tools
   (`web_search`, `arxiv_search`, `github_search`, `fetch_url`,
   `quote`, `link_check`) as FastMCP stdio servers under
   `lab.agent.tools.TOOL_SERVERS`. The react scaffold's
   `discover_tool_schemas()` now picks them up — previously it
   silently dropped them.
2. **commit f5daa0d** rebuilds the sandbox image
   (lab-agent-sandbox:0.1 → image hash `ba844623`) so the new tool
   modules are reachable inside the gVisor container, plus fixes the
   Containerfile's COPY paths which had been stale since the Phase
   15.1 workspace split.
3. **commit 85a5b94** adds `input_cost_per_token` /
   `output_cost_per_token` rows to `conf/serving/litellm-config.yaml`
   for the five candidate models. Proxy rates (not authoritative
   Ollama Cloud pricing) but enough for ADR-026's spend cap to arm.

**v2 amendment to the dispatch matrix:** same slug
(`BAKEOFF-TIER1-001`), same 5 candidates × 8 seeds × 16 tasks = 640
cells, same task suite (`pbs-comp-research-v0.1`). Scaffold changes
from `single_turn` to `react` with `extra.tools` listing all six NS-3
tools. The hypotheses H1-H5 are NOT amended; the pre-reg's success
criteria still apply unchanged. `config_hash` distinguishes the v2
react cells from the v1 single_turn cells within the same experiment
slug so analyze can compare both.

YAML: `conf/sweep/comp-cloud-bakeoff-v2.yaml` (commit cc53fea).

Dispatch sequence (operator action when ready):

1. Wait for v1's `lab eval apply` background to finish landing the
   remaining `llm_judge_research_grounded` cells (~440 cells in
   flight at amendment time).
2. Restart the LiteLLM proxy so the new `model_info` pricing rows
   take effect:
   ```
   systemctl --user restart litellm  # or however the proxy is supervised
   ```
3. Re-arm bakeoff-tier1's $20/day spend cap if it has rolled over
   since v1 dispatch:
   ```sql
   INSERT INTO actor_spend_caps (actor, tier, cap_micros_per_day)
   VALUES ('bakeoff-tier1', 1, 20000000)
   ON CONFLICT (actor, tier) DO UPDATE
   SET cap_micros_per_day = EXCLUDED.cap_micros_per_day;
   ```
4. Dispatch:
   ```
   pueue add -g gpu -l EXP-029b-BAKEOFF-TIER1-001-v2 \
       "cd /data/lab/code && /data/lab/code/.venv/bin/lab sweep run \
        /data/lab/code/conf/sweep/comp-cloud-bakeoff-v2.yaml \
        --key-file /data/lab/services/litellm-master-key"
   ```

Expected wall-clock for v2: longer than v1's 4h08m (each cell may
make multiple tool calls + a final synthesis); rough estimate 6-10h
depending on how aggressively the models fetch.

Status flip 2026-07-08: results recorded in F-026 (see findings index).
