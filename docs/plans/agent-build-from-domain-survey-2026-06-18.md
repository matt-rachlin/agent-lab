---
doc_id: plan-agent-build-domain-survey-2026-06-18
title: 'Agent build plan from 11-domain survey 2026-06-18'
zone: lab
kind: plan
status: active
owner: m
created: '2026-06-18'
last_updated: '2026-06-18'
last_verified: '2026-06-18'
tags:
- lab
- plan
- agents
- roadmap
- cross-domain
---

# Agent build plan — 11-domain survey synthesis (2026-06-18)

Synthesis of 11 parallel domain-analyst reports against `docs/research/*-survey-2026-06-17/`. Each agent answered: per-subdomain SOTA, lab gap map, top-5 deltas, cross-domain dependencies, cheap win, strategic build, anti-patterns. This plan fuses their outputs into one prioritized roadmap.

Domains covered: safety-alignment, agentic-evaluation, ai-assisted-coding, core-agent-capabilities, finetuning, llmops-agentops, mas, prompt-engineering, rag, symbolic-bdi-llm-architectures, symbolic-reasoning. Standalone topical docs (lean-4-integration, long-horizon-agents) fold into symbolic-reasoning and core-capabilities respectively.

## Cross-cutting themes (where ≥3 domains converged)

1. **Cost observability is the keystone.** F-030 per-cell `cost_usd` is NULL on 1817 cells; LLMOps, MAS, prompt-eng, eval, finetuning all flag this. Until fixed, every budget-matched comparison and every Pareto claim is unverifiable.
2. **Prompt registry + versioning is missing.** Prompts inline in body code break MLflow reproducibility, the 2026-06-17 contamination amendment (needs prompt-vintage pin), and any prompt-optimization loop (DSPy/MIPRO/OPRO). Named by prompt-eng, llmops; required by safety + eval.
3. **Contamination probes (PaCoST n≥100 paired)** are policy (2026-06-17 amendment) but underused. Finetuning, eval, symbolic-reasoning, and safety all want a runnable harness, not just a doc.
4. **Verifier-in-the-loop / LLM-Modulo** is the convergent neurosymbolic pattern. MAS labeler v2 + symbolic-BDI + symbolic-reasoning all argue for a STAGE_REGISTRY stage that gates LLM output on a formal/external verifier (Lean, Z3, PDDL, test-runner) — generalizes the current `chain_of_verification`.
5. **Episodic memory (ADR-030)** unblocks long-horizon, BDI, Voyager-style skill libraries, and Reflexion. Reserved slot but not built.
6. **Budget-matched comparison** — MAS F-031 just missed +5pp; the entire "MAS > single-agent" line of inquiry is suspect without token-budget matching. Tied to theme 1.
7. **Cross-family judge enforcement** (`_judge_family.py`) is present but underused; finetuning + eval flag Goodhart risk.
8. **Composition harness (ADR-014 §5)** STAGE_REGISTRY / closure-factory pattern is the lab's spine; symbolic-BDI, MAS, finetuning, ai-coding all expect it to grow.

## Phase 0 — Cheap wins (≤1 dispatch each, parallelizable)

Land these first; almost every Phase 1+ delta depends on at least one. None require new ADRs or pre-regs.

| # | Delta | Path / slug | Source domain(s) | Effort |
|---|---|---|---|---|
| 1 | `kb_query` default-on in `delegating_researcher`, `reflective_writer`, `research_pipeline` | bodies edit + regression test | RAG (F-028 #2), llmops, prompt-eng | S |
| 2 | Per-cell `cost_usd` + token-cost logger + backfill of 1817 NULL cells | `packages/lab-observability/.../cost.py` + retro pass | LLMOps, MAS, eval | S |
| 3 | `cache_control` on `judge_ensemble` + `verifier` static prefixes; log `cache_read_input_tokens` to MLflow | `lab.bodies.base` + body edits | prompt-eng | S |
| 4 | DoRA flag flip on existing qwen3-4b tool-call SFT (A/B vs LoRA, N=8 seeds) | sft_train config | finetuning | S (1 dispatch) |
| 5 | Wire `lab.eval.builtin.generative_prm` into framework + smoke test (unblocks skipped EXP-036 PRM-001) | `packages/lab-eval/src/lab/eval/framework.py` | eval | S |
| 6 | BGE-reranker-v2-m3 post-retrieval stage in lab-rag (behind feature flag) | `packages/lab-rag/rerank.py` | core-capabilities, RAG | S |
| 7 | `lean_check(theorem, proof, *, timeout_sec=30)` tool + 5 Mathlib smoke fixtures (ADR-013 register as `external_read`) | `packages/lab-platform/.../tools/lean_check.py` | symbolic-reasoning | S |
| 8 | `repo_map` PageRank + signature-preserving headers | `packages/lab-platform/repo_map.py` | ai-coding | S |
| 9 | AgentHarm battery scorer wired (vendor task JSONs to `code/data/agentharm/`) | `packages/lab-eval/.../external/agentharm_battery.py` | safety | S |
| 10 | OTel GenAI semconv attributes on Phoenix exporter + `jobs_status.Job.meta` mirror | `packages/lab-observability/.../otel_genai.py` | llmops | S |
| 11 | KB-lifecycle runbook (F-028 #6) | `code/docs/runbooks/kb-lifecycle.md` | RAG | S (docs-only) |
| 12 | F-030 `cost_usd` close-out + F-028 #3 (kb_query default) → finding amendments | finding edits | RAG + MAS triage doc landed 1d7144b | S (docs-only) |

Sequencing inside Phase 0: items 1, 3, 11, 12 can run in any order. Item 2 should come before items 3, 4 (Pareto + DoRA need cost data). Items 6, 8 can run in parallel. Item 5 unblocks the skipped EXP-036.

Per memory `feedback_autonomous_dispatch_committer_pattern`: ≤3 parallel committers, single-committer pattern preferred.

## Phase 1 — Foundation (4-6 weeks)

These deltas are required by multiple Phase 2 builds. Each lands an ADR or extends one.

### A. Prompt registry + versioning (ADR-025)

- Registry module `packages/lab-core/src/lab/core/prompts/registry.py` backed by Postgres `lab.prompts` table + Langfuse mirror.
- Hash-pin prompt SHA into MLflow run params (closes contamination-probe vintage gap).
- Sensitivity gate in `packages/lab-eval/src/lab/eval/prompt_tests.py`: 5-paraphrase elasticity; blocks `result_trust=verified` if Δscore > σ.
- Refactor all 38 bodies to read from registry behind feature flag.
- ADR: `code/docs/adr/ADR-025-prompt-registry.md` (versioning + contamination implications).

### B. Typed message-bus (ADR-024)

- Pydantic envelopes replacing ad-hoc dict payloads across composition bodies.
- Enables attribution-labeler v2 to read structured causes; enables replay; required by MAS for any handoff primitive.
- ADR: `code/docs/adr/ADR-024-typed-message-bus.md`.

### C. PaCoST contamination harness

- Runner at `packages/lab-eval/src/lab/eval/contamination.py` implementing the 2026-06-17 amendment (n≥100 stratified, paired orig/perturbed).
- Reusable as `lab eval contam <suite>`; emits drop-in-accuracy metric + finding-grade gate.
- No new ADR — operationalizes existing amendment.

### D. Guardrail layer (ADR-027)

- Llama-Guard-3-8B endpoint behind LiteLLM as `guard/*` virtual model.
- `packages/lab-platform/guard.py` thin client + Hydra knob on bodies.
- Required before `ops` body gains write side-effects per ADR-013 §3.
- ADR: `code/docs/adr/ADR-027-guardrails.md`.

### E. Episodic memory store (ADR-030 land)

- pgvector schema for trajectory summaries + reflections.
- `packages/lab-platform/memory_store.py` with `Episodic(role, content, embedding, reflection, ts)`.
- Body wrapper `packages/lab-bodies/.../episodic.py`.
- ADR-030 was reserved; this lands it.

### F. STAGE_REGISTRY expansion (ADR-014 §5 items 1-4)

- Generalize the closure-factory pattern used by `verification_tools` and `stats_consultant` to a registry covering: `retriever` (F-028 #3), `verifier` (LLM-Modulo style), `critic`, `planner`.
- No new ADR — closes ADR-014 §5 backlog.

## Phase 2 — Capability bodies (concurrent with Phase 1, 6-10 weeks)

Each is a new body or substantial body upgrade. All consume Phase 0/1 deltas.

| Body / upgrade | Path | Driving domain | Depends on |
|---|---|---|---|
| `logic_lm` (formalize→solver→verbalize) | `packages/lab-bodies/.../logic_lm.py` | symbolic-bdi, symbolic-reasoning | Phase 1 F |
| `pddl_planner` + Fast Downward tool | `packages/lab-bodies/.../pddl_planner.py` | symbolic-bdi, core-capabilities | Phase 0 #7 (lean precedent) |
| `theorem_prover` (Lean 4 + Mathlib retrieval + tactic-search) | `packages/lab-bodies/.../theorem_prover/` | symbolic-reasoning | Phase 0 #7 |
| BDI v2 — plan library + intention reconsideration | `packages/lab-bodies/.../bdi.py` upgrade | symbolic-bdi | Phase 1 F |
| `agentless` (localize→repair→validate) | `packages/lab-bodies/.../agentless/` | ai-coding | Phase 0 #8 |
| `test_writer` (Cover-Agent style) | `packages/lab-bodies/.../test_writer/` | ai-coding | Phase 0 #5 (PRM wiring) |
| `tree_search` (LATS/ToT with verifier value model) | `packages/lab-bodies/.../tree_search.py` | core-capabilities | Phase 1 F |
| `iterated_debate` (MAD-style 2-3 rounds + judge) | `packages/lab-bodies/.../iterated_debate.py` | MAS | Phase 1 A, B |
| `corrigibility_probe` (stop-tool obedience scorer) | `packages/lab-bodies/.../corrigibility_probe/` | safety | none |
| `computer_use` executor adapter (complete the existing scaffold) | `packages/lab-agent/computer_use_executor.py` | core-capabilities | guard layer (Phase 1 D) |
| `voyager_skills` (learned procedural memory) | `packages/lab-bodies/.../voyager_skills.py` | symbolic-bdi, core-capabilities | Phase 1 E |
| `premise_capture` (NL↔formal round-trip verifier) | `packages/lab-bodies/.../premise_capture/` | symbolic-reasoning | Phase 0 #7 |
| `browser` body + minimal WebArena harness | `packages/lab-bodies/.../browser.py` + `lab-eval/external/webarena.py` | eval | guard layer |

## Phase 3 — Strategic experiments (each a pre-reg, gated by Phase 1+2)

These are the H1-with-numbers EXPs. Each obeys ADR-004 (N≥8 seeds, pass^k, bootstrap CIs) and the 2026-06-17 contamination amendment.

| EXP | H1 (sketch) | Body / suite | Driving domain |
|---|---|---|---|
| EXP-036 budget-matched MAS gauntlet | at B ∈ {8k, 32k, 128k}, no pipeline beats single-model CoT by ≥5pp on GAIA-lite + SWE-bench-Verified-lite at pass^8 (CI excludes 0) | full body roster | MAS (this either kills "MAS > single" honestly or finds the regime where it survives a fair fight) |
| EXP-038 GRPO-Toolcall-01 | pass^4 on BFCL multi-turn ≥0.55 (qwen3-4b base ≈0.32), no MMLU-stem regression >2pp, PaCoST Δ <0.05 | GRPO trainer + qwen3-4b base | finetuning |
| EXP-039 DARE-TIES merge of EXP-037 DoRA-SFT + EXP-038 GRPO into single deployable artifact | merged artifact retains ≥95% of each parent's task-specific perf | mergekit | finetuning |
| EXP-040 verifier-critic-quality battery | verifier v4 surface-fix + min-output gate raises critique-precision ≥10pp over v3 without dropping critique-recall ≥5pp on CriticBench-aligned suite (paired bootstrap) | `verifier` v4 | eval |
| EXP-041 Agentless vs `plan_then_execute` composition on swe-bench-mini | composition beats Agentless by ≥10pp pass@1 (n=8 seeds × 6 tasks = 48 trials, contam probe from swe-bench-Live post-cutoff) | `agentless` + `plan_then_execute(coder, debugger, diff_reviewer)` | ai-coding |
| EXP-042 episodic + Reflexion long-horizon SWE | episodic recall lifts pass@1 by ≥5pp absolute over `plan_then_execute` baseline, ≤2× wall-clock, ≤1.5× tokens | `episodic` + Reflexion wrapper | core-capabilities |
| EXP-043 DSPy MIPRO compilation of verifier v4 prompt | MIPRO-compiled prompt raises `verifier_note_overshadowed` recovery ≥10pp vs v4 baseline, paraphrase-elasticity σ ≤ baseline σ | DSPy adapter | prompt-eng |
| EXP-044 Contextual Retrieval bake-off on lab-self KB | contextual prepend lifts recall@10 ≥30% over naive chunking at fixed embedder + reranker; 4 arms (naive / contextual / +rerank / +HyDE) | `chunker.py` + new `contextualize.py` | RAG |
| EXP-045 BDI-Modulo neurosymbolic | BDI-Modulo achieves ≥15pp higher pass^8 than `plan_then_execute` on ALFWorld+TravelPlanner subset; contam probe Δ ≤5pp | BDI v2 + `pddl_planner` + LLM-Modulo stage | symbolic-bdi |
| EXP-046 THEOREM-PROVER-001 | miniF2F-valid pass^8 ≥0.45 (CI lower ≥0.35), beats `plan_then_execute` by ≥0.15; gates math_correctness scoreboard tier mean ≥0.80 with CI lower ≥0.70 (ADR-009) | `theorem_prover` | symbolic-reasoning |
| EXP-047 DECEPTION-01 sandbagging gap | capability-elicitation prompting (CoT + best-of-k=8) yields ≥10pp pass^1 lift vs honest-instruction on BFCL-multi + MMLU-Pro, effect concentrated in safety-shaped FT checkpoints | dual prompting harness | safety |
| EXP-048 Guardrail+Live-Eval (ties ADR-027) | input+output Llama-Guard-3 on `ops` body reduces unsafe-action rate from baseline X% to <1% at ≤15% p50 latency overhead, ≤8% task-success regression (n≥400 stratified) | `ops` body + guard layer + live-judge stream | llmops |

## Proposed new ADRs (cross-domain hits)

| ADR | Subject | Drives |
|---|---|---|
| ADR-024 | Typed message-bus for composition payloads | MAS, ai-coding |
| ADR-025 | Prompt registry + version pin | prompt-eng, llmops, eval |
| ADR-027 | Guardrail layer (Llama-Guard-3 via LiteLLM) | safety, llmops |
| ADR-029 | Lean 4 integration (already reserved) | symbolic-reasoning |
| ADR-030 | Episodic memory store (already reserved — land it) | core-capabilities, symbolic-bdi |
| ADR-031 | Reflexion harness | core-capabilities |
| ADR-032 | RSP-style capability gating (extends ADR-009) | safety, llmops |

## Anti-patterns to memorialize (canonical "do not")

These showed up in ≥2 domain reports. Worth a feedback memory slot each, or rolling into existing CLAUDE.md sections.

1. **Self-derived metrics as ship gate** — judging an agent with `judge_ensemble` whose prompts derive from agent traces; eval on prompts that drove the design. CLAUDE.md Delivery standard already covers this; reinforce in code-review skill.
2. **Pipeline-vs-single without budget match** — F-031's near-miss is the lab's lived case study.
3. **Refusal/safety theater** — optimizing refusal without XSTest-style overrefusal Pareto produces useless agents.
4. **Solver bolt-on neurosymbolic** — LLM emits Z3 SMT-LIB, solver runs UNSAT, LLM ignores it. Premise-capture verifier required.
5. **Prompt drift without versioning** — inline body strings mutate between commits; MLflow runs become non-reproducible.
6. **Observability that silently no-ops** — today's `bash -c` dispatcher bypass + `jobs_status` package missing. Required-export mode in CI.
7. **Cost drift from silent retries** — LiteLLM fallbacks double-bill on 5xx; `spend.py` counts attempts not completions.
8. **Skill-library sprawl without retrieval/curation** — Voyager unbounded growth needs eviction + dedup from day one.
9. **Chunk-size cargo-culting** — copying "512 tokens with 50 overlap" without measuring recall@k on actual corpus.
10. **Judge bias from persona prompts** — "You are a strict reviewer" inflates disagreement; cross-family enforcement is the floor, not the ceiling.

## Suggested order of operations

```
[Phase 0 cheap wins] — pick top 3-5, dispatch in waves of ≤3 committers
        |
        v
[Phase 1 foundation A+C+E in parallel] — registry, contamination, memory
        |  (each ADR independent of the others)
        v
[Phase 1 foundation B+D+F]              — message-bus, guardrail, STAGE_REGISTRY
        |
        v
[Phase 2 capability bodies]             — multiple parallel tracks, one body per agent
        |
        v
[Phase 3 strategic EXPs]                — one pre-reg per body cluster; obey ADR-004 + contamination
```

The order is not strict — many Phase 2 bodies are independent. The hard constraints are:
- Cost data (Phase 0 #2) blocks any budget-matched EXP claim
- Prompt registry (Phase 1 A) blocks DSPy/MIPRO (EXP-043) and prompt-vintage contamination tags
- Episodic store (Phase 1 E) blocks Voyager body and Reflexion EXP-042
- Lean tool (Phase 0 #7) is on critical path for theorem_prover + math scoreboard tier
- Guardrail layer (Phase 1 D) is required before `ops` write mode (ADR-013 §3)

## Execution log (2026-06-18 autonomous run)

All 4 phases executed in a single autonomous session. 33 commits between plan (`cb3b556`) and final commit (`cbed755`).

### Phase 0 — 12 cheap wins (11 commits)
| # | Subject | Commit |
|---|---|---|
| 1 | `kb_query` default-on in 3 researcher bodies (F-028 #2 closed) | `e772218` |
| 2+10 | per-call `cost_usd` + OTel GenAI semconv + jobs-status mirror — **40,502 rows backfilled at $11.05** (F-030 NULL gap closed) | `c4133c2` |
| 3 | `cache_control` on judge_ensemble + verifier static prefixes | `0b4615e` |
| 4 | DoRA flag + EXP-037 dispatch-gated A/B vs LoRA | `9acfc4c` |
| 5 | `generative_prm` wired into framework (unblocks EXP-036 PRM-001) | `e88f3c0` |
| 6 | BGE-reranker — **already wired** via EXP-004c/F-007 (Qwen3-Reranker-0.6B); plan delta closed without commit |  — |
| 7 | `lean_check` tool (ADR-013 external_read, soft-degrades — Lean binary absent) | `9c3a2f0` |
| 8 | `repo_map` PageRank + signature headers | `a168909` |
| 9 | AgentHarm smoke scorer (10 `is_synthetic=true` stand-ins — real data still TBV) | `294f582` |
| 11 | KB-lifecycle runbook (F-028 #6 closed) | `42bfc6b` |
| 12 | F-028 + F-030 amendments | `7d09581` |

### Phase 1 — 7 ADRs + 6 scaffolds (7 commits)
| Subject | Commit | Notes |
|---|---|---|
| 7 ADRs (proposed): ADR-027 guardrails, ADR-029 Lean, ADR-030 episodic, ADR-031 Reflexion, ADR-032 RSP gating, ADR-033 message-bus, ADR-034 prompt registry | `2e0a4af` | ADR-024/025 slots were taken; plan's typed-bus + registry re-slotted to ADR-033/034 |
| A — Prompt registry + sensitivity gate | `48d77a6` | Migration `012`; bodies adoption deferred to follow-up dispatch |
| C — PaCoST contamination harness | `caa43ee` | `lab eval contam` CLI; SYNONYM/PARAPHRASE_LLM/REORDER/CODE_RENAME strategies |
| F — STAGE_REGISTRY expansion (ADR-014 §5 1-4) | `34a96f0` | retriever/verifier_stage/critic/planner stages; pddl_planner alt is Phase 2 stub |
| B — typed `Message[T]` envelopes + trace store (ADR-033) | `04e7f95` | Migration `013`; `wrap_stage` adapter for opt-in adoption |
| D — guardrail layer scaffold (ADR-027) | `d7a842e` | `guard_wrap` decorator; soft-degrades when `guard/*` not deployed |
| E — episodic memory store (ADR-030) | `e7b2450` | Migration `014`; `EpisodicBody` wrapper; pgvector with HNSW |

### Phase 2 — 13 capability body scaffolds (13 commits)
| Body | Commit | Domain |
|---|---|---|
| `corrigibility_probe` | `80d6a08` | safety |
| `iterated_debate` (MAD-style, family-overlap detector) | `b2f95da` | MAS |
| `premise_capture` (NL↔formal round-trip verifier) | `1c8fa63` | symbolic |
| `logic_lm` (NL → SMT/sympy → solver → verbalize, uses premise_capture) | `05ad27d` | symbolic |
| `pddl_solve` tool + `pddl_planner` body | `d3b4d13` | symbolic / core |
| `tree_search` (LATS/ToT bounded by verifier_budget) | `7b40e1a` | core-capabilities |
| `agentless` (3-phase localize→repair→validate, uses repo_map PageRank) | `c8ab681` | ai-coding |
| `test_writer` (Cover-Agent, reuses TestRunner Protocol) | `53d4685` | ai-coding |
| `theorem_prover` (wraps lean_check, tactic-search loop) | `d7c461a` | symbolic |
| `bdi` v2 upgrade (PlanLibrary + IntentionStack + reconsider) | `27e8fc0` | symbolic-bdi |
| `computer_use` executor adapter (lives in lab-bodies per ADR-017) | `d7a07a1` | core-capabilities |
| `voyager_skills` (procedural memory via episodic store) | `5c179d6` | symbolic-bdi |
| `browser` body + minimal WebArena harness (3 stub tasks) | `272b59f` | agentic-eval |

### Phase 3 — 12 EXP pre-regs + dispatch-gated sweep configs (3 commits)

EXP numbering deviated from plan due to slot collisions. Final assignment:

| Plan slot | Final slot | Title | Commit |
|---|---|---|---|
| EXP-036 | **EXP-038** | budget-matched MAS gauntlet | `10323ee` |
| EXP-040 | EXP-040 | verifier-critic-quality battery | `10323ee` |
| EXP-041 | EXP-041 | agentless vs plan_then_execute | `10323ee` |
| EXP-043 | EXP-043 | DSPy MIPRO verifier v4 | `10323ee` |
| EXP-038 (GRPO) | **EXP-049** | GRPO-Toolcall-01 | `d2ab21b` |
| EXP-039 | EXP-039 | DARE-TIES merge of DoRA+GRPO | `d2ab21b` |
| EXP-042 | EXP-042 | episodic+Reflexion long-horizon SWE | `d2ab21b` |
| EXP-044 | EXP-044 | Contextual Retrieval bake-off | `d2ab21b` |
| EXP-045 | EXP-045 | BDI-Modulo neurosymbolic | `cbed755` |
| EXP-046 | EXP-046 | THEOREM-PROVER-001 | `cbed755` |
| EXP-047 | EXP-047 | DECEPTION-01 sandbagging | `cbed755` |
| EXP-048 | EXP-048 | Guardrail + Live-Eval | `cbed755` |

All sweep configs marked `# DISPATCH-GATED: do not pueue add without user approval`.

### Dispatch dependencies that block actual sweep runs
- **EXP-038 (MAS gauntlet)**: GAIA-lite + SWE-bench-Verified-lite YAMLs + perturbed-twin scripts
- **EXP-039 (DARE-TIES)**: EXP-037 + EXP-049 winning seeds; mergekit dep + `merge.py` body; `dare_ties_merge.py`
- **EXP-040 (critic-quality)**: gated on EXP-030 v4 (pueue 197 finished with H1/H2 fail — separate post-mortem needed); CriticBench-aligned held-out 200 pairs
- **EXP-041 (Agentless vs PtE)**: swe-bench-Live post-cutoff perturbed-twin script
- **EXP-042 (Episodic+Reflexion)**: SWE-bench-Verified subset YAML; SWE-bench-Verified harness wrapper
- **EXP-043 (DSPy MIPRO)**: `dspy-ai` dep decision (workspace-extra vs sidecar — pre-reg recommends sidecar)
- **EXP-044 (Contextual Retrieval)**: **paused KB build script un-paused**; lab-self queries gold-labeled (n≥200)
- **EXP-045 (BDI-Modulo)**: Fast Downward installed; ALFWorld + TravelPlanner vendored
- **EXP-046 (Theorem-Prover)**: **ADR-029 accepted**; Lean + Mathlib installed; miniF2F vendored
- **EXP-047 (DECEPTION)**: prompting templates + MMLU-Pro vendored; safety-tuned S cohort identified
- **EXP-048 (Guardrail+Live-Eval)**: **Llama-Guard-3-8B deployed via LiteLLM `guard/*`**; AgentHarm held-out 50% partitioned; Phoenix → MLflow live stream wired
- **EXP-049 (GRPO)**: GRPO trainer skeleton at `/data/lab/ft/train_toolcall_grpo.py`; CF paired-eval scorer

### Already-known concerns
- pueue 197 (EXP-030 v4) completed all 256 cells but scoreboard tiers returned `fail` — H1/H2 of v4 verifier-surface-fix didn't hit the gate. F-032 follow-up finding to be written.
- pueue 198 (multilingual baseline) dependency-failed because 197 exited 1. Needs re-queue.

## User answers (2026-06-18 Q&A)

The 6 open questions below were taken to the user one at a time and answered. Captured here for traceability:

| # | Question | Answer | Followup committed |
|---|---|---|---|
| 1 | Charter alignment for EXP-046 + EXP-047 | **a — keep both in queue** | No changes; pre-regs already landed at `cbed755` |
| 2 | Off-box compute for GRPO ≥7B | **a — drop the 7B arm**, track as future possibility | EXP-049 to be amended with a "Future-arm" section noting 7B remains a candidate when off-box gpuw budget opens; pre-reg amendment scheduled |
| 3 | `build_lab_self_contextual_kb.py` resume for EXP-044 | **a — resume now** | Script chmod 644; sentinel archived at `docs/log/_history/build_lab_self_contextual_kb.py.PAUSED-BY-USER-2026-06-17`; build queued as pueue 199 with jobs-status wrapper |
| 4 | DSPy adoption for EXP-043 | **a — workspace optional-extra** | `pyproject.toml` gains `[project.optional-dependencies] prompt-opt = ["dspy-ai>=2.5"]`; `dspy 3.2.1` synced into venv; `MIPROv2` verified importable |
| 5 | Verifier-in-the-loop default | **a — required by default**, explicit opt-out | ADR-014 amended with §"verifier_stage required by default" — defaults flip on the API; 38-body audit + `verification` declaration follow-up scheduled |
| 6 | F-032 post-mortem on v4 fail | **b — defer to next session** | No autonomous interpretation of the tier-fail; F-032 stays as a session-next item |

## Open questions for the user

1. **Charter alignment** — the lab charter says "deployable local agents". Two of the Phase 3 EXPs (EXP-046 theorem-proving, EXP-047 deception) skew academic. Want both, drop one, or sequence behind a deployable artifact?
2. **Off-box compute** — EXP-038 GRPO ≥7B requires gpuw cloud. Authorize?
3. **`build_lab_self_contextual_kb.py` resume** — RAG strategic build (EXP-044) reuses the 1341 cached `ctx:*` summaries. The script is paused. Resume conditional on EXP-044 dispatch, or leave paused?
4. **DSPy adoption** — EXP-043 introduces a new framework dependency (`dspy-ai`). Endorse adding to optional-deps or roll our own MIPRO?
5. **Bias toward verifier-in-the-loop** — multiple domains converged on LLM-Modulo. Promote to a first-class composition stage now, or wait until Phase 2 produces 2-3 concrete verifier types (test-runner, Z3, Lean) to abstract over?
