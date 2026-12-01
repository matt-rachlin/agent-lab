---
doc_id: exp-071-nemotron-toolcall-battery
title: 'EXP-071: Nemotron local tool-calling + agentic battery — do NVIDIA Nemotron
  Nano models (9B-v2 Q4/Q6, 3-Nano-4B) match the incumbent local tool-callers on
  BFCL v3 AST at N=8, does the Ollama lane actually fix the parallel-call ceiling,
  and does any Nemotron earn a place in the deployable-agent stack?'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-07-08'
last_updated: '2026-07-08'
last_verified: '2026-07-08'
tags:
- lab
- exp
- tool-calling
- bfcl
- nemotron
- hybrid-mamba
- agent-harness
- pbs-agent-hard
- contamination-probe
- dispatch-gated
- pre-registered
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-041-context-recipe-protocol
- kind: doc
  target: exp-005
- kind: doc
  target: exp-009
- kind: doc
  target: exp-d5-rebaseline-2026-06
- kind: doc
  target: f-009-qwen3-30b-moe-refuted-h1-invalid
- kind: doc
  target: f-011-bfcl-v3-external-benchmark
- kind: doc
  target: f-016-multiseed-hard-suite
- kind: doc
  target: f-019-bfcl-perturbed-twin-contamination
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: code
  target: conf/serving/litellm-config.yaml
- kind: code
  target: conf/sweep/exp-071-nemotron-toolcall-battery.yaml
- kind: code
  target: conf/sweep/exp-071-nemotron-agent-hard.yaml
- kind: code
  target: scripts/bfcl_perturbed_twin.py
- kind: code
  target: packages/lab-sweep/src/lab/sweep/samplers.py
---

# EXP-071: Nemotron local tool-calling + agentic battery

Date created: 2026-07-08
Status: planned (DISPATCH-GATED — see "Dispatch dependencies")
Pre-registered: 4247d2fed38757af1088e224b51291f9c31c2f55

## Question

NVIDIA's Nemotron Nano line (hybrid Mamba-Transformer 9B-v2, published
BFCL v3 66.9; agentic-trained 3-Nano-4B, no published BFCL) is now fully
pulled and laned on the lab's Ollama path. Do any of these models match
or beat the incumbent local tool-callers (`qwen3-14b-q4` at 0.910
overall BFCL v3 AST per F-011; `gemma4-12b` at 0.875 per
D5-REBASELINE-GEMMA-CAP-001; `qwen3-4b-ft-toolcall-q4-latest` at
0.839-0.844 per FT-EVAL-BFCL-001-N8 / D5-REBASELINE-BFCL-001) — at N=8
seeds with per-category resolution — and does the Ollama renderer lane
actually fix the parallel-tool-call ceiling that capped the llama-server
`--jinja` lane at 0.000 on parallel categories
(AB-NEMOTRON-NANO2-BFCL-001, 2026-06-13)? Secondarily: does the best
Nemotron hold up in a tool-use-in-a-loop setting (`pbs-agent-hard-v0.1`,
react scaffold, EXP-009/F-016 lineage)? The decision this informs:
whether any Nemotron earns a candidate slot in the deployable local
agent stack, and which serving lane it is pinned to.

Prior single-seed lab signal this battery hardens (both slugs `done` in
the lab DB, 80 cells each, seed=1, n=10/category):

| run | model | simple | multiple | parallel | parallel_multiple |
|---|---|---|---|---|---|
| AB-NEMOTRON-NANO2-BFCL-001 (llama-server lane) | nemotron-nano-9b-v2 | 0.900 | 0.900 | **0.000** | **0.000** |
| SANITY-NEMOTRON-OLLAMA (Ollama lane) | nemotron-nano-9b-v2-ollama | 0.900 | 0.900 | **0.778** | **0.900** |
| SANITY-NEMOTRON-OLLAMA (Ollama lane) | nemotron-3-nano-4b (old tag) | 0.900 | 0.900 | 0.300 | 0.200 |

## Method — setup + matrix

### KB / corpora (if any)

| field | value |
|---|---|
| name | n/a (BFCL v3 AST is pure function-calling; pbs-agent-hard-v0.1 is tool-loop, no retrieval) |

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) — entire cohort is 12GB-fitting local models on the Ollama / llama-swap lanes |
| **rationale_for_not_L1** | n/a — primary_layer IS local |
| **rationale_for_not_L2** | n/a — no cloud arm; the cloud anchors already exist (F-011: glm-5.1-cloud 0.925) and are cited, not re-run |

### Models

All lanes verified present in `conf/serving/litellm-config.yaml` and all
four Nemotron pulls confirmed in the Ollama registry on 2026-07-08
(including `hf.co/bartowski/nvidia_NVIDIA-Nemotron-Nano-9B-v2-GGUF:Q6_K`
at 9.1 GB — fits the 12 GB card).

| litellm_id | layer | role | decoding surface (ADR-041/F-037 — pinned per model) |
|---|---|---|---|
| `nemotron-nano-9b-v2-ollama` | local | subject (9B-v2, Ollama lane — the BFCL lane) | reasoning ON (model default; required for native tool calls per lane comment); Ollama renderer parses reasoning + parallel tool calls |
| `nemotron-nano-9b-v2-q6-ollama` | local | subject (9B-v2 Q6_K bartowski, pulled 2026-07-08) | same as above |
| `nemotron-3-nano-4b-official` | local | subject (official NVIDIA 4B GGUF, agentic-trained; this EXP produces its first BFCL number) | model default (NVIDIA's own embedded template) |
| `nemotron-nano-9b-v2` | local | lane-control for H2 (llama-swap/llama-server `--jinja` path) | reasoning ON at server (lane requirement) |
| `qwen3-14b-q4` | local | incumbent anchor (0.910 EXP-005/F-011; 0.906 CAND-BFCL-QWEN3-14B-001) | `think: false` (F-009/F-011 measured surface) |
| `gemma4-12b` | local | incumbent anchor (0.875 D5-REBASELINE-GEMMA-CAP-001) + agent-arm anchor (0.914 pass@1 hard suite, F-016) | n/a — no thinking channel |
| `qwen3-4b-ft-toolcall-q4-latest` | local | incumbent FT anchor (0.839 FT-EVAL-BFCL-001-N8; 0.844 D5-REBASELINE-BFCL-001) | `think: false` (D5 config lineage) |
| `deepseek-r1-7b` | local | CONDITIONAL incumbent arm — see note | trained CoT always-on; **known risk**: its Ollama template does not accept a tools schema (litellm-config comment: the mathstral/qwen2-math/deepseek-r1 lanes 500 with "does not support tools") |

No judge model — `bfcl_ast_match` is deterministic (AST equality,
Phase 17.5 vendored grader) and `pbs-agent-hard-v0.1` grades
programmatically. No LLM-judged metric anywhere in this EXP, so no
verifier-tool mapping applies (ADR-029/036/037/038 N/A).

**deepseek-r1-7b note.** The task framing listed it as "already in the
DB with known BFCL" — the lab DB has **zero** runs for `deepseek-r1-7b`
on any suite (checked 2026-07-08; its only prior appearance is the
still-dispatch-gated EXP-058 plan). It is included as a conditional arm:
if the pre-dispatch smoke 500s on the tools schema, the arm is dropped
and recorded in the finding as "not runnable on the lab-native BFCL
path"; the battery proceeds with 7 models. Its absence does not affect
H1-H4 (it anchors nothing).

### Matrix

**Arm A — BFCL v3 AST (primary; `conf/sweep/exp-071-nemotron-toolcall-battery.yaml`):**

- models: 8 (7 if deepseek-r1-7b drops at smoke)
- tasks: 100 = `stratified_per_category(per_category=25, seed=71)` over
  the live bfcl-v3-ast registry (25 each: simple / multiple / parallel /
  parallel_multiple; sampler per audit P7.12, same discipline as
  D5-REBASELINE). Slug list is the verbatim sampler output, frozen in
  the sweep YAML.
- config: greedy-1024 / single_turn (EXP-005 / SANITY comparability:
  temperature=0.0, top_p=1.0, max_tokens=1024)
- seeds: [1, 2, 3, 4, 5, 6, 7, 8] (ADR-004 N=8)
- total cells: 8 × 100 × 8 = **6,400** (7 models → 5,600)

**Arm B — agent harness (secondary, staged; `conf/sweep/exp-071-nemotron-agent-hard.yaml`):**

- models: 4 — `nemotron-nano-9b-v2-q6-ollama`,
  `nemotron-3-nano-4b-official`, `gemma4-12b` (anchor, F-016 0.914),
  `qwen3-14b-q4` (lab tool-use default)
- suite: `pbs-agent-hard-v0.1` (32 tasks, 4 categories — EXP-009 lineage)
- config: react-4096 (scaffold=react, temperature=0.0, top_p=1.0,
  max_tokens=4096), same as HARD-BENCH-003
- seeds: [1, 2, 3, 4, 5, 6, 7, 8]
- total cells: 4 × 32 × 8 = **1,024**
- **Staging rule**: Arm B dispatches only after Arm A's readout, and
  only with the best-by-Arm-A Nemotron 9B lane (if the Q6 lane loses to
  the Q4 Ollama lane on Arm A, swap the model list before dispatch and
  note the swap in the finding — the swap is pre-authorized here and is
  not a deviation).

**Contamination probe (not sweep cells):** 2 models × 100 paired
orig/perturbed × 2 arms ≈ 400 calls via `scripts/bfcl_perturbed_twin.py`
(see Contamination section).

### Tasks

- Arm A suite: `bfcl-v3-ast`, slug filter = the 100-task stratified
  sample (frozen in the sweep YAML; regenerate with
  `stratified_per_category(per_category=25, seed=71)` to verify).
- Arm B suite: `pbs-agent-hard-v0.1`, no slug filter (all 32).

### Estimated cost

- **Arm A**: local Ollama, single-GPU sequential (max_concurrency=1,
  outer-loop-by-model so each model loads once). F-011 measured
  qwen3-14b-q4 at ~1-3 s/call; Nemotron reasoning-ON arms budget
  3-10 s/call. 6,400 cells × ~5 s ≈ 9 h; **budget 8-16 h wall** + model
  swap overhead (8 loads).
- **Arm B**: react loop, multi-turn; HARD-BENCH-003 precedent with
  1800 s/cell timeout. 1,024 cells × ~30-90 s ≈ **budget 12-20 h wall**.
- **Contamination probe**: ~400 short calls, **< 1 h**.
- Cloud calls: 0. GPU: 3080 Ti only; coordinate via
  `lab.platform.gpu_lease` (no concurrent sweep).

## Hypothesis (ADR-004 reliability discipline)

These hypotheses are independent; each is judged on its own evidence.
Headline reliability metric per ADR-004: pass@1 mean across N=8 seeds
with 95% bootstrap CI (10,000 resamples, resampling task×seed cells),
plus **pass^8** (task passes all 8 seeds) reported per model per the
F-016 convention.

- **H1 — Nemotron parity with the best incumbent (headline).** The best
  Nemotron arm (expected: a 9B-v2 Ollama lane) matches or beats
  `qwen3-14b-q4` on overall `bfcl_ast_match` pass@1.
  - GATE: H1 **passes** iff (a) best-Nemotron overall pass@1 ≥ **0.85**
    (absolute floor, guards against a both-arms-collapse "tie"), AND
    (b) the paired-by-(task, seed) delta (best_nemotron −
    qwen3-14b-q4) has 95% bootstrap CI upper bound ≥ 0.
  - **Refuted** iff the delta CI lies entirely below **−0.05**.
    Otherwise inconclusive.
- **H2 — the parallel-lane fix is real.** On the pooled parallel +
  parallel_multiple categories (50 tasks × 8 seeds), the 9B-v2 Ollama
  lane clears the parallel ceiling that the llama-server lane cannot.
  - GATE: H2 **passes** iff for `nemotron-nano-9b-v2-ollama`:
    (a) pooled parallel-categories pass@1 ≥ **0.60** with 95% CI lower
    bound ≥ **0.40**, AND (b) the lane delta
    (`nemotron-nano-9b-v2-ollama` − `nemotron-nano-9b-v2`) on the same
    pooled categories is ≥ **+0.30** with 95% CI lower bound > 0.
  - Prior single-seed signal: 0.778/0.900 (Ollama) vs 0.000/0.000
    (llama-server). H2 hardens that to N=8 with CIs.
- **H3 — hybrid-Mamba efficiency (EXPLORATORY — no scoreboard weight).**
  The 9B-v2 Q6 lane is not slower than the incumbent at matched task
  set: median per-cell `latency_ms` for `nemotron-nano-9b-v2-q6-ollama`
  ≤ 1.2× the `qwen3-14b-q4` median on the same (task, seed) cells, and
  per-output-token latency (latency_ms / tokens_out) is lower.
  - Conditional: evaluated only if `latency_ms` and `tokens_out` are
    populated on ≥ 95% of both models' cells (the harness records both
    in `experiment_runs`). BFCL is short-context, so this only weakly
    probes the long-trace KV-cache claim — declared exploratory;
    long-context efficiency is out of scope (followup candidate).
- **H4 — tool-use-in-a-loop (Arm B).** The best Nemotron holds up on
  the hard agentic suite against the F-016 champion.
  - GATE: H4 **passes** iff best-Nemotron pass@1 on
    `pbs-agent-hard-v0.1` ≥ (gemma4-12b's in-sweep pass@1 − **0.10**)
    AND best-Nemotron pass@1 95% CI lower bound ≥ **0.60**.
  - gemma4-12b is re-measured in-sweep (anchor F-016: 0.914
    [0.820, 0.988], pass^8 0.875) — the comparison uses the in-sweep
    number, the F-016 number is a consistency check on the harness.

### Seeds justification (ADR-004)

N=8 seeds declared for both arms — meets the ADR-004 floor, no
justification needed. Prior Nemotron numbers were seed=1 sanity runs;
hardening them is half the point of this battery.

## Contamination probe (2026-06-17 amendment — DECLARED)

This is not a lab-FT EXP, but the amendment's spirit applies with
force: the Nemotron line is **trained on agentic tool-calling data**
(NVIDIA discloses `nvidia/Nemotron-RL-Agentic-Conversational-Tool-Use`
plus calendar-scheduling RL data in the Nemotron-3-Nano training mix;
9B-v2's post-training mix is function-calling-heavy). BFCL has been
public since 2024 — **overlap between the Nemotron training mix and
BFCL v3 AST is a live risk**, and this EXP may ground a finding above
importance 5 (a deployable-stack decision). Therefore:

- **Probe declared**: paired orig/perturbed BFCL check at **n=100
  stratified by category** (25/category — meets the n≥100 amendment
  floor, raised from F-019's n=20 pilot), via
  `scripts/bfcl_perturbed_twin.py --n 100 --stratify` for each of
  `nemotron-nano-9b-v2-q6-ollama` and `nemotron-3-nano-4b-official`
  (the two lanes a deployment decision would pin). Runs after Arm A,
  before the finding is drafted.
- **GATE**: a model's BFCL headline is flagged **distribution-
  contaminated** iff its orig→perturbed drop is > **10pp** with a 95%
  bootstrap CI excluding zero. A flagged model's numbers remain
  reportable but any finding grounded on them **caps at importance 5**,
  and an H1 pass achieved via a flagged model is recorded as
  "contaminated-pass" (does not by itself earn the deployable-stack
  slot).
- The incumbents' contamination posture is already on record (F-019:
  base Qwen3-4B distribution-overlaps BFCL; FT narrows, not deepens,
  the gap) and is cited, not re-run.

## Kill criteria

- **Smoke gate (pre-dispatch)**: 32-cell smoke (8 models × 4 categories
  × 1 task, seed=1) must complete in < 15 min wall and emit a non-empty
  tool-call parse on ≥ 80% of cells per model. A model that 500s on the
  tools schema (expected risk: `deepseek-r1-7b`) is dropped, not fixed
  mid-flight; if > 2 arms drop, halt and re-scope.
- **Tool-call emission collapse** (F-037 confound): any model emitting
  zero tool calls on > 30% of cells in any category during the sweep →
  halt, recalibrate that model's decoding surface per ADR-041, re-smoke
  before resuming. Do not let the sweep finish under collapse.
- **Parallel-lane regression**: if `nemotron-nano-9b-v2-q6-ollama`
  scores 0.0 on parallel categories in the smoke (i.e. the fresh Q6
  GGUF's template regressed to llama-server behavior), halt the Q6 arm
  and diagnose the renderer before burning 800 cells.
- **Latency blowup**: median per-cell wall > 60 s on any Arm A model →
  halt and investigate the lane (proxy or parser broken).
- **Wall-clock**: > 2× the arm's budget (Arm A: 32 h; Arm B: 40 h) →
  halt; ExpRun checkpoints make the partial matrix analyzable.

## Confounders to control

- **Serving-lane != model**: H2 exists precisely because lane
  (Ollama renderer vs llama-server `--jinja`) dominates parallel-call
  parsing. Every model row pins its lane in the Models table; no
  mid-sweep lane changes.
- **Decoding surface per model** (ADR-041, F-037, memory note
  "reasoning-prompt-surface confound"): surfaces are pinned per model
  in the Models table — Nemotron arms run reasoning-ON (their trained
  surface; required for native tool calls), Qwen arms run
  `think: false` (their measured F-009/F-011 surface). No cross-model
  surface uniformity is imposed; the comparison is each-model-at-its-
  calibrated-surface, which is the deployment-relevant comparison.
- **max_tokens=1024** matches EXP-005/SANITY. Nemotron reasoning-ON
  scored 0.9/0.9/0.778/0.900 at 1024 in the sanity run, so the budget
  does not truncate its surface. Recorded as a comparability constraint:
  Arm A numbers are comparable to EXP-005 (0.910) and the sanity runs,
  not to D5 (max_tokens=4096).
- **Task-sample bias**: stratified sampler (P7.12) with a fresh seed
  (71), not the D5 seed (7), so FT-incumbent numbers are not
  re-measured on their own rebaseline sample; the frozen slug list is
  in the sweep YAML.
- **GPU contention / model-swap ordering**: outer-loop-by-model,
  smallest first (4B → 9B arms → 12-14B incumbents); `keep_alive: 5m`
  lanes; no concurrent GPU job (gpu_lease).
- **Ollama version**: the Q6 lane exists because ollama 0.30.7 (post
  llama.cpp #20268/#20270) fixed the quant; record `ollama --version`
  in the run manifest — a mid-sweep ollama upgrade invalidates the run.
- **Incumbent anchors from different samples**: F-011's 0.910 is
  full-1000; this EXP's 100-task numbers will differ by sampling.
  All H-gates use **in-sweep paired comparisons only**; historical
  numbers are consistency checks, never gate inputs.

## Trust lifecycle (ADR-008)

Runs enter at `raw`; validity gate (non-empty completion, parseable
tool-call attempt, no transport error) promotes to `validity_passed`;
verification battery (spot re-run of ≥ 3 cells per model matching
recorded scores) promotes to `verified`. Only `verified` runs are
citable in the finding. The two prior Nemotron sanity slugs stay at
their current trust level and are cited as background only.

## Success / failure criteria (ADR-009 scoreboard contribution)

- **Success**: H1 AND H2 read out with clean verdicts (pass or refute
  both count as success — the battery exists to decide, not to
  flatter), the contamination probe runs at n=100 for both headline
  Nemotron arms, and Arm B produces an H4 verdict. Verdict → outcome
  mapping:
  - H1 pass + H4 pass + contamination clean → the winning Nemotron arm
    enters the scoreboard column `bfcl_ast_match` (local tool-call
    tier) as a **candidate deployable local tool-caller**; target
    finding importance 7 (evidence: this EXP slug + MLflow run ids).
  - H1 pass but contamination flagged → "contaminated-pass"; finding
    caps at importance 5; deployable decision falls to Arm B + the
    named non-BFCL followup.
  - H1 refuted → incumbents hold; finding records the first
    N=8 per-category Nemotron numbers (incl. the first-ever
    nemotron-3-nano-4b-official BFCL number) + the H2 lane verdict;
    importance 5-6.
  - H2 refuted → the Ollama-lane parallel fix does not replicate at
    N=8; the litellm-config lane comment gets amended and the
    nemotron BFCL lane recommendation is withdrawn.
- **Failure** (experiment failure, not hypothesis refutation): smoke
  gate never passes for ≥ 2 Nemotron arms, or a kill criterion fires
  and root-cause lands on harness/lane wiring — postmortem instead of
  finding.
- H3 contributes nothing to the scoreboard (exploratory).
- Promotion beyond candidate follows the standard ADR-008/ADR-009
  path, not this EXP.

## Reproduction

```bash
# 1. Commit this file (commit = pre-registration), then register:
lab exp register docs/exp/EXP-071-nemotron-toolcall-battery.md

# 2. Smoke (32 cells, seed=1) — gates deepseek arm + Q6 template:
#    (smoke config = the Arm A YAML with seeds [1] and 4 slugs; drive via
#     lab sweep run with --limit or a one-off smoke YAML, per house style)

# 3. Arm A (DISPATCH-GATED — only after smoke passes):
lab sweep run conf/sweep/exp-071-nemotron-toolcall-battery.yaml --enforce-pre-registration

# 4. Contamination probe (before drafting the finding):
uv run python scripts/bfcl_perturbed_twin.py --model nemotron-nano-9b-v2-q6-ollama --n 100 --stratify \
  --out analysis/contamination/bfcl-twin-nemotron-9b-q6-n100.json
uv run python scripts/bfcl_perturbed_twin.py --model nemotron-3-nano-4b-official --n 100 --stratify \
  --out analysis/contamination/bfcl-twin-nemotron-4b-official-n100.json

# 5. Arm B (staged on Arm A readout; swap 9B lane if Q4-ollama beat Q6):
lab sweep run conf/sweep/exp-071-nemotron-agent-hard.yaml --enforce-pre-registration

# 6. Analyze (paired bootstrap deltas, per-category tables, pass^8) +
#    write F-NNN with the H1-H4 verdicts + contamination flags.
```

## Pre-mortem

- **Risk**: deepseek-r1-7b 500s on tools ("does not support tools" per
  the litellm-config lane comment). Mitigation: conditional arm, smoke
  gate, pre-authorized drop.
- **Risk**: the Q6 GGUF's embedded template differs from the ollama
  `nemotron-nano-9b-v2` blob's renderer and parallel calls regress.
  Mitigation: dedicated smoke kill-criterion; the Q4 Ollama lane is in
  the matrix as the known-good fallback.
- **Risk**: Nemotron reasoning-ON burns the 1024-token budget on long
  traces for parallel_multiple and truncates. Mitigation: sanity run
  showed 0.900 at 1024; the smoke re-checks; if truncation appears,
  re-scope max_tokens for ALL arms (comparability preserved) and note
  the deviation before dispatch.
- **Risk**: contamination probe flags a Nemotron (NVIDIA's agentic RL
  mix overlaps BFCL). Not a failure — that IS a result; the finding
  caps at importance 5 and the deployable decision falls back to the
  agent-harness (Arm B) + a followup on a non-BFCL tool suite.
- **Risk**: Arm B react scaffold underuses Nemotron's native tool
  syntax (scaffold prompts in ReAct style rather than the NVIDIA
  template's tool-call channel). Mitigation: this is the
  deployment-relevant harness (the lab's agents run this scaffold);
  a scaffold-fit followup is named, not folded in.

## Out of scope

- Cloud / frontier comparisons (F-011 anchors cited instead).
- BFCL Live / multi-turn categories via the upstream harness — that is
  EXP-058's still-dispatch-gated scope; this EXP uses the lab-native
  Phase 17.5 `bfcl-v3-ast` path that EXP-005/D5/SANITY already run.
- Long-context hybrid-Mamba efficiency measurement (H3 is a weak
  short-context proxy; a real long-trace latency/KV EXP is a followup).
- Fine-tuning any Nemotron (GRPO/DoRA lineage — separate EXP if the
  base earns a slot).

## Dispatch dependencies

1. **Pre-reg commit + `lab exp register`** — this file committed; the
   register row carries the SHA (ADR-004: commit = pre-registration).
2. **Suites vendored** — `bfcl-v3-ast` (1,000 tasks) and
   `pbs-agent-hard-v0.1` (32 tasks) both live in the lab DB `tasks`
   table (verified 2026-07-08). No vendoring needed.
3. **Lanes live** — all 8 litellm_ids present in
   `conf/serving/litellm-config.yaml`; all 4 Nemotron blobs present in
   the Ollama registry (verified 2026-07-08, incl. Q6_K 9.1 GB).
4. **Smoke gate passes** (see Kill criteria) — gates the deepseek arm
   and the Q6 template.
5. **Container spec (ADR-039)** — Arm A is single_turn text-only
   (dispatch under `conf/agents/text-only-litellm.yaml` profile); Arm B
   gives the model tools via the react scaffold and MUST dispatch with
   `# CONTAINER_SPEC: conf/agents/text-only-litellm-with-lab.yaml`.
6. **ExpRun invariant** — both arms drive through `lab sweep run`
   (platform path); any custom driver script must wrap its cell loop in
   `lab.platform.exp_persistence.ExpRun` + labjobs, and dispatch via
   `~/scripts/lab-dispatch` (never raw `pueue add`).
7. **GPU free** — coordinate via `gpu_lease.wait_for_gpu_free()`; no
   concurrent sweep on the 3080 Ti.

## Followups (named, none committed)

- Long-context hybrid-Mamba efficiency EXP (real KV/latency claim).
- Nemotron-native scaffold fit on the agent harness (NVIDIA template
  tool-channel vs ReAct).
- If a Nemotron earns the candidate slot: full-1000 BFCL confirmation
  run + scoreboard promotion battery.
- If the contamination probe flags: non-BFCL tool-call suite eval
  (e.g. the lab's own tool schemas) to re-ground the headline.
