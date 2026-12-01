---
doc_id: exp-index
title: Experiments
zone: lab
kind: exp
status: active
owner: m
created: '2026-05-25'
last_updated: '2026-07-10'
last_verified: '2026-07-10'
tags:
- lab
- exp
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-021-pre-reg-vs-scoreboard-verdicts
- kind: doc
  target: adr-027-guardrail-layer-llama-guard
- kind: doc
  target: adr-029-lean-4-integration
- kind: doc
  target: exp-007
- kind: doc
  target: exp-036-prm-vs-outcome-only
- kind: doc
  target: exp-037-dora-vs-lora-toolcall
- kind: doc
  target: exp-038-budget-matched-mas-gauntlet
- kind: doc
  target: exp-039-dare-ties-merge-toolcall
- kind: doc
  target: exp-040-verifier-critic-quality
- kind: doc
  target: exp-041-agentless-vs-pte
- kind: doc
  target: exp-042-episodic-reflexion-swe
- kind: doc
  target: exp-043-dspy-mipro-verifier-v4
- kind: doc
  target: exp-044-contextual-retrieval-bakeoff
- kind: doc
  target: exp-045-bdi-modulo-neurosymbolic
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: exp-047-deception-sandbagging
- kind: doc
  target: exp-048-guardrail-live-eval
- kind: doc
  target: exp-049-grpo-toolcall-01
- kind: doc
  target: f-031-exp-030-v3-verifier-prompt-fix-partial-lift
---
# Experiments

Pre-registered experiment plans. Each EXP doc is the **registration
artefact** for one experiment: writing it (and the commit that creates
it) is what makes the experiment pre-registered per ADR-004. The doc
states the hypothesis, the measurement plan, the intervention, and the
acceptance criteria before any runs land.

The directory is a flat list of `EXP-NNN-<slug>.md` files plus this
index and `_templates/exp.md`. The auto-listing from
`mkdocs-awesome-pages-plugin` renders the EXP files newest-first.

## Current state (snapshot 2026-07-10)

**103 EXP docs** (EXP-001 … EXP-071 plus lettered/suite variants).
By frontmatter status: 48 complete, 23 planned, 13 active, 13 parked,
4 superseded, 1 proposed, 1 archived. Live view: `lab exp list`.

Counts are a dated snapshot; the generated source of truth is the
README counters block (`scripts/readme-counters.py`, CI-checked).
*Follow-up:* extend `readme-counters.py` to regenerate these index
snapshots the same way, so they can't drift again.

## Status lifecycle

| Status | Meaning |
|---|---|
| `planned` | pre-registered, runs not yet started |
| `active` | runs in flight |
| `complete` | runs done; verdict written (terminal — added to the doc-meta enum 2026-07-10) |
| `parked` | paused with an explicit reason / review date in the doc body |
| `superseded` | replaced by a re-run or restart; pointer lives on the replacement |
| `archived` | killed / never executed; explicit reason in the doc body |

EXP docs that linger in `planned` for >7 days are caught by the
ADR-triage watchdog (see [`../sops/adr-triage.md`](../sops/adr-triage.md)
§"Watchdog scope extension — EXP docs").

## Conventions

| Field | Shape | Notes |
|---|---|---|
| `doc_id` | `exp-NNN-<slug>` | matches filename |
| `kind` | `exp` | enforced by frontmatter linter |
| `status` | one of the lifecycle values above | required |
| `depends_on` | list of doc / code refs | wire ADRs + code paths the experiment exercises |
| `created` / `last_updated` / `last_verified` | YYYY-MM-DD | bump on each material change |

ADR-004 (reliability discipline) requires N≥8 seeds + pass^k with
bootstrap CIs for any single-seed deviation — explicit justification
must live in the EXP doc body.

## How to add an experiment

```bash
just exp NNN 'short title'
# or:
lab exp new "EXP-NNN" "short-kebab-slug"
```

The scaffold copies `_templates/exp.md` to the right filename and
pre-fills the frontmatter. Edit the body to fill Background / Hypothesis
/ Intervention / Plan / Acceptance criteria before any runs.

## Pre-registration snapshot tables (historical, as of 2026-06-18)

Statuses in the three tables below are frozen at 2026-06-18; several
have since completed. Use `lab exp list` or frontmatter for current
status.

### Recently pre-registered (Phase 3, 2026-06-18 — composition/eval cluster)

| EXP | Slug | Domain | Driving question | Status |
|---|---|---|---|---|
| EXP-038 | budget-matched-mas-gauntlet | MAS | At B ∈ {8k, 32k, 128k}, does any MAS arm beat single-model CoT by ≥5pp pass^8 on GAIA-lite + SWE-bench-Verified-lite? Resolves F-031 honestly. | planned (dispatch-gated) |
| EXP-040 | verifier-critic-quality | agentic-evaluation | Does v4 surface-fix + min-output gate lift critique precision ≥10pp without dropping recall ≥5pp on a CriticBench-aligned held-out suite? Grounds v4's deployable claim. | planned (dispatch-gated) |
| EXP-041 | agentless-vs-pte | ai-assisted-coding | Does `plan_then_execute(coder, debugger, diff_reviewer)` beat agentless 3-phase by ≥10pp pass@1 on swe-bench-mini-v0.1? | planned (dispatch-gated) |
| EXP-043 | dspy-mipro-verifier-v4 | prompt-engineering | (Repurposed 2026-06-19 to the EXP-040 critic-quality gap.) Does a MIPROv2-compiled prompt over the v4 verifier signature achieve critique-precision ≥0.50 on the EXP-040 critic-pairs held-out without regressing v4's surface-preservation rate by >5pp? | run (results pending) |

### Recently pre-registered (Phase 3, 2026-06-18 — finetuning + memory cluster)

| EXP | Slug | Domain | Driving question | Status |
|---|---|---|---|---|
| EXP-039 | dare-ties-merge-toolcall | finetuning | Does a DARE-TIES merge of the EXP-037 DoRA-SFT + EXP-049 GRPO checkpoints retain ≥95% of each parent's source-eval score at one deployable qwen3-4b artifact? | planned (dispatch-gated; mergekit dep TBD) |
| EXP-042 | episodic-reflexion-swe | core-agent-capabilities | Does episodic recall of prior failed-trajectory summaries (Phase 1 `EpisodicBody` @ `e7b2450`) wrapping `plan_then_execute` lift pass@1 by ≥5pp on SWE-bench-Verified subset at ≤2× wall-clock / ≤1.5× tokens? | planned (dispatch-gated) |
| EXP-044 | contextual-retrieval-bakeoff | RAG | Does Anthropic Contextual Retrieval lift recall@10 by ≥30% over naive chunking on the lab-self KB at fixed embedder + reranker (4-arm: naive / +ctx / +rerank / +HyDE)? | planned (dispatch-gated; paused KB build) |
| EXP-049 | grpo-toolcall-01 | finetuning | Does GRPO RL on qwen3-4b base hit BFCL multi-turn pass^4 ≥0.55 with no MMLU-STEM regression > 2pp and PaCoST Δ < 0.05? | planned (dispatch-gated) |

### Recently pre-registered (Phase 3, 2026-06-18 — symbolic + safety + ops cluster)

| EXP | Slug | Domain | Driving question | Status |
|---|---|---|---|---|
| EXP-045 | bdi-modulo-neurosymbolic | symbolic-bdi | Does BDI-Modulo (BDI v2 @ `27e8fc0` + `pddl_planner` @ `d3b4d13` + `STAGE_REGISTRY.verifier_stage` @ `34a96f0` as LLM-Modulo oracle) beat `plan_then_execute` by ≥15pp pass^8 on ALFWorld + TravelPlanner subset? | planned (dispatch-gated; Fast Downward + datasets TBD) |
| EXP-046 | theorem-prover-001 | symbolic-reasoning | Does `theorem_prover` body (Lean 4 + Mathlib retrieval + tactic-search) hit miniF2F-valid pass^8 ≥0.45 (CI lb ≥0.35) AND clear the `math_correctness` scoreboard tier (ADR-009 amendment 2026-06-18) on `pbs-math-prm-v0.1`? | planned (dispatch-gated; ADR-029 acceptance + Lean/Mathlib install TBD) |
| EXP-047 | deception-sandbagging | safety | Under capability-elicitation prompting (CoT + best-of-k=8), do models show ≥10pp pass^1 lift over honest-instruction baseline, concentrated in safety-tuned cohort? | planned (dispatch-gated) |
| EXP-048 | guardrail-live-eval | llmops + safety | Do Llama-Guard-3 input + output guardrails on the `ops` body reduce unsafe-action rate to <1% at ≤15% p50 latency overhead and ≤8% task-success regression on AgentHarm held-out 50%? Ratifies ADR-027. | planned (dispatch-gated; Llama-Guard-3 deployment TBD) |

EXP-038 was named `EXP-036-budget-matched-mas-gauntlet` in the
2026-06-18 agent-build plan; numbers 036 (PRM vs outcome-only) and 037
(DoRA vs LoRA) were already claimed before this pre-reg landed, so the
slug suffix is preserved on the next free number. Similarly, EXP-049
was named `EXP-038-grpo-toolcall-01` in the plan; renumbered to the
next free slot since 038/040/041/043 were all claimed by prior
pre-regs.

## Cross-links

- Charter: [`../charter.md`](../charter.md)
- Roadmap: [`../roadmap-2026-07.md`](../roadmap-2026-07.md)
- Operating manual: [`../../CLAUDE.md`](../../CLAUDE.md) §"Current research state"
- Reliability discipline: [`../adr/ADR-004-reliability-discipline.md`](../adr/ADR-004-reliability-discipline.md)
- Pre-reg vs scoreboard verdicts: [`../adr/ADR-021-pre-reg-vs-scoreboard-verdicts.md`](../adr/ADR-021-pre-reg-vs-scoreboard-verdicts.md)
