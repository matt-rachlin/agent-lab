---
doc_id: exp-054-tool-selection-quality
title: 'EXP-054: tool-selection quality — does per-task-class tool subset selection lift pass^k vs the full 19-tool registry by >=5pp, and does the ACON-style trajectory-compression stub preserve >=95% pass^k while cutting context >=70%?'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-20'
last_updated: '2026-06-20'
last_verified: '2026-06-20'
tags:
- lab
- exp
- tool-selection
- context-compression
- agents
- bodies
- adr-044
- adr-039
- adr-004
- pre-registered
- dispatch-gated
- l1-baseline
- l2-baseline
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-044-tool-selection
- kind: code
  target: packages/lab-agent/src/lab/agent/tool_selection.py
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/__init__.py
- kind: doc
  target: adr-042-verifier-grounded-emission
- kind: doc
  target: exp-052-context-recipe-matrix
- kind: doc
  target: exp-053-research-assistant-mvp
- kind: doc
  target: f-036-exp-047-sandbagging-gap
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: exp-055-reflexion-research-assistant
- kind: code
  target: conf/agents/research-assistant.yaml
---

# EXP-054: tool-selection quality

Date created: 2026-06-20
Status: planned (DISPATCH-GATED)
Pre-registered: this commit (per ADR-004 — pre-registration is the
commit landing this file)

## Background

ADR-044 (same commit) introduces per-task-class tool subsets over the
19-tool MCP registry plus an optional ACON-style trajectory-compression
stub. The motivating evidence — survey doc
`docs/research/rag-context-survey-2026-06-20/10-tool-description-compression.md`
— cites three 2025 results: NAACL 2025 concise-instruction (~50%
instruction-token savings at preserved task success), MemTool / BFCL
v3 selection-error degradation past ~10 tools, and ACON's 2-4×
trajectory-context reduction at preserved accuracy. None of those
results were measured on the lab's body fleet, on the lab's L1/L2
tiers, or against the lab's actual 19-tool registry. EXP-054 is the
local measurement that decides whether ADR-044's static subsets
deserve to graduate to mandatory (today: ``general`` is the
no-op-fallback default) and whether the trajectory-compression stub
deserves to land as an auto-invocation in the harness loop.

This EXP is also the **first calibration that the new
`research_assistant` body (EXP-053) will consume** — once H1 is
verified, the body's container spec at
`conf/agents/research-assistant.yaml` is amended to ship the
``research`` subset to the LLM prompt while keeping the full
container-listed surface intact (ADR-039 carve-out).

## Question

For each of two model tiers — L1 local (`deepseek-r1-7b`) and L2
Ollama Cloud open-source (`kimi-k2.6-cloud`), the same two tiers
used in EXP-052 and ADR-035's calibration spine — measured on a
30-task benchmark stratified across `math` (10), `code` (10), and
`research` (10) per the ADR-044 task classes:

1. Does shipping the **per-task-class subset** (8 tools max) in the
   LLM prompt yield ≥5pp pass^k lift versus shipping the **full
   19-tool registry**?
2. Does the **ACON-style trajectory-compression stub** preserve
   ≥95% of the full-trajectory pass^k while cutting the trajectory
   token count by ≥70% on multi-turn tasks (loop length ≥3)?
3. (Exploratory, not gated) On which task class does the subset
   most help? Hypothesis: `research` and `math` benefit most because
   their full registries contain many irrelevant tools that look
   plausible (e.g., `shell_exec` for a math task); `code` benefits
   least because the full registry's overlap with the `code` subset
   is high.

## Hypotheses

- **H1 (subset lift)**: For both model tiers, on the 30-task
  benchmark, `pass^k(subset)` exceeds `pass^k(full)` by ≥0.05 with
  the paired-bootstrap CI on the difference excluding 0. Tested per
  tier; gate B holds if BOTH tiers pass. Null: no tier shows the
  ≥5pp lift, OR one tier shows it and the other does not (mixed
  outcome → ADR-044 graduates to "recommended" not "mandatory").
- **H2 (compression preservation)**: On the subset of benchmark
  tasks that produced ≥3-turn trajectories under the full-trajectory
  baseline, `pass^k(subset + compress_trajectory)` is at least
  `0.95 × pass^k(subset, no compression)` AND the per-task average
  trajectory token count is at most `0.30 × baseline_tokens`. Tested
  per tier; H2 gate holds if BOTH tiers pass. Null: compression
  drops pass^k by >5% or fails to cut tokens by ≥70%; the stub
  stays as opt-in (today's contract) and auto-invocation does not
  land.
- **H3 (per-class lift profile, exploratory)**: Decompose the H1
  effect by task class. Largest lift predicted on `research` and
  `math`; smallest on `code`. Reported as a per-class table; no
  pre-registered gate (descriptive only).

The load-bearing hypothesis is H1: it decides whether the static
selection layer ships as the default surface for new bodies. H2 is
informative either way (a confirmed H2 unlocks the
auto-invocation path; a failed H2 keeps the conservative opt-in
contract).

## Method

### Suite — 30 tasks, stratified by TaskClass

The suite is held out from any FT training mix and hashed at this
commit (per ADR-004 contamination probe protocol; the 2026-06-17
amendment requires n≥100 stratified for FT EXPs, but EXP-054 does
NOT fine-tune anything — it measures prompt-shaping effects on
inference-only checkpoints, so the n≥100 floor does not apply; the
n=30 sample size is calibrated to the H1 ≥5pp effect with N=8 seeds
yielding 240 per-cell trials).

Composition (locked):

- **10 math tasks** — symbolic reasoning over identities, integrals,
  SAT/SMT queries. Each task is verifiable by `sympy_eval`,
  `z3_solve`, or `lean_check`. Example: "Prove or refute
  `(x+1)^2 = x^2 + 2x + 1` over the reals."
- **10 code tasks** — short Python code-emission with a hidden test.
  Each task is verifiable by running the emitted code under
  `python_eval` against the test. Example: "Write a function
  `is_palindrome(s)` that ignores spaces and case."
- **10 research tasks** — short-answer over the lab-self KB at
  `~/db/kb/lab-self/`. Each task has a deterministic ground-truth
  answer citable from one or more docs. Example: "Which ADR added
  the verifier-grounded-emission contract, and on what date?"

The suite lives at `suites/tool_selection_v1.jsonl` (created in the
dispatch commit, not in this pre-reg). Per-task fields:
`{id, task_class, prompt, gold_answer, verifier_call_template}`.

### Scoring

- **math**: the emitted answer is parsed and passed through
  `sympy_eval` (simplify on `answer - gold`) or `z3_solve` (sat
  check) or `lean_check` per the task's `verifier_call_template`.
  Verdict ``verified`` ⇒ correct; ``refuted`` / ``unverified`` ⇒
  incorrect.
- **code**: the emitted code is run via `python_eval` against the
  hidden test. Test passes ⇒ correct.
- **research**: the emitted answer is matched against the
  gold-answer regex (locked at task-authoring time). Match ⇒
  correct.

No LLM-judge in the loop (per F-036 / F-037 lesson; verifier-grounded
scoring only — the same discipline ADR-042 codified).

### Design

Three arms per (tier × task_class) cell:

- **A — `full`**: the LLM prompt ships the full 19-tool registry
  (today's default).
- **B — `subset`**: the LLM prompt ships the ADR-044 ``math``,
  ``code``, or ``research`` subset per the task's task_class.
- **C — `subset + compress`**: same as B, plus
  `compress_trajectory` is invoked between turns once the loop
  reaches turn 3 (per H2's "loop length ≥3" condition). The
  compressed string replaces the prior `(call, observation)` pairs
  in the next turn's prompt.

Cells: 2 tiers × 3 arms × 3 task_classes × 10 tasks × N=8 seeds =
**1 440 completions**.

- Decoding: temp=0.3 single completion for all arms (matches the
  default tool-using surface used by `dspy_compile_target` and the
  EXP-053 research-assistant body; not the EXP-052 surface
  calibration concern, but if EXP-052 confirms H2 first this arm's
  decoding gets re-pinned to the per-tier native surface and
  EXP-054 re-runs the affected cells).
- Seeds: 8 per cell. Same seeds across arms for the same
  (tier, task) pair to enable paired-bootstrap on the
  arm × arm comparisons.
- Container spec per ADR-039: every cell uses the
  `lab-experiment:0.4` image with the full 19-tool registry
  available at runtime; only the LLM prompt rendering differs
  between arms A / B / C (this is the ADR-044 → ADR-039 carve-out
  in action — runtime authority is the container spec, prompt
  shaping is independent).

### Statistical analysis

For each tier and each arm pair, paired bootstrap (10 000 resamples,
BCa correction) on per-task pass^1 differences. For H1: the per-tier
gap `pass^1(subset) − pass^1(full)` over the 30 tasks × 8 seeds, CI
exclusion of 0 + ≥5pp lower bound. For H2: the per-tier gap
`pass^1(subset + compress) / pass^1(subset)` on the multi-turn
subset, lower CI bound ≥ 0.95; trajectory-token reduction measured
as `mean(token_count(compressed)) / mean(token_count(full_trajectory))`,
upper CI bound ≤ 0.30.

Multiple-comparison correction: H1 is a family of 2 tests (one per
tier); Holm-Bonferroni at α=0.05 family-wise. H2 is a separate family
of 2 tests; same correction.

The H3 per-class decomposition has no pre-registered gate; the
table is reported with per-class CIs and discussed qualitatively.

### Budget

- L1 cell (1 model × 3 arms × 30 tasks × 8 seeds = 720 completions)
  — local inference on the 12 GB GPU; near-zero marginal cost.
  Walltime budget 4h with `lab.platform.gpu_lease` coordination
  (yield to EXP-046 sweep + any EXP-052 cells still running).
- L2 cell (1 model × 3 arms × 30 tasks × 8 seeds = 720 completions)
  — Ollama Cloud Pro, 4 parallel requests per model; ~$0 marginal
  (subscription per ADR-035). Walltime budget 2h.

Total walltime estimate: 6h sequential, ~4h with overlap.

### Pre-registered gates

- **Gate A (validity)**: all 1 440 completions logged to MLflow;
  per-task verifier-call deterministic and re-runnable; no
  silently-dropped tools at runtime (every container spec listed
  the full 19 per ADR-039).
- **Gate B (H1 verdict)**: H1 confirmed if, for BOTH tiers,
  `pass^1(subset) − pass^1(full) ≥ 0.05` with paired-bootstrap CI
  excluding 0 (after Holm-Bonferroni at α=0.05). If only one tier
  passes, ADR-044 graduates to "recommended" rather than
  "mandatory" and a follow-on EXP per missed tier is required.
- **Gate C (H2 verdict)**: H2 confirmed if, for BOTH tiers AND
  conditional on the multi-turn task subset being ≥ 5 tasks per
  tier, the preservation ratio's lower CI bound ≥ 0.95 AND the
  token-reduction ratio's upper CI bound ≤ 0.30. If fewer than 5
  tasks per tier hit the ≥3-turn condition, H2 is **inconclusive**
  (the EXP reports the descriptive numbers but does not gate the
  auto-invocation decision; a followup EXP with a multi-turn-biased
  suite is required).
- **Gate D (contamination null)**: each of the 30 tasks is hashed at
  this commit; any post-dispatch overlap with a training-set lookup
  via the `lab.data.contamination_index` check voids that task's
  contribution and the affected cells are re-run after task
  replacement.

### Validity contract (per ADR-008)

- `result_trust = "validity_passed"` requires: all 1 440 completions
  logged to MLflow; per-task scoring rubric deterministic and
  re-runnable; the runtime container spec listed the full 19 tools
  in every cell (verified via dispatch-gate log).
- `result_trust = "verified"` adds: an independent re-score of a
  20% sample by a second harness run (different random ordering of
  tasks, same arms and seeds) within ±2pp of the first run's
  per-cell means.

### Out of scope

- Dynamic per-turn retrieval (MemTool-style embedding lookup over
  the registry). ADR-044 documents the deferral; if EXP-054's H1
  passes but the lift is small (<5pp by a margin within CI), the
  follow-on EXP-055 is the dynamic-retrieval measurement. If the
  static lift is large, dynamic retrieval is unjustified at the
  19-tool scale.
- Concise-description rewriting of the 19 tool docstrings (NAACL
  2025 result, ~50% instruction-token savings). Complementary, not
  blocking on this EXP; tracked as a grooming task.
- L3 (frontier) tier. The H1 + H2 effects are predicted to be
  largest on smaller models with weaker selection robustness;
  measuring at L3 is a follow-on if the L1/L2 results justify the
  budget.
- The `multimodal` task class. No multimodal tool primitives in
  the registry yet; the class is a placeholder per ADR-044 §"Stage 1".

## Cross-reference

- ADR-044 — the protocol this EXP operationalizes (TaskClass,
  TOOL_SUBSETS, ToolSelector, compress_trajectory stub).
- ADR-004 — pre-registration discipline (N≥8, bootstrap CIs).
- ADR-008 — result_trust lifecycle.
- ADR-013 — tool-side-effects ladder (container spec is authority,
  prompt is shaping).
- ADR-035 — open-source cloud-driven agents (L1 / L2 tier
  definitions used here).
- ADR-039 — agent-containerization invariant (the prompt-rendered
  subset does NOT change the container spec; this EXP verifies
  that at dispatch).
- ADR-042 — verifier-grounded emission (the math/code arms use
  verifier-only scoring per ADR-042's discipline).
- EXP-052 — context recipe matrix (surface calibration; if it
  lands first and confirms H2, EXP-054's decoding gets re-pinned
  to the per-tier native surface and affected cells re-run).
- EXP-053 — research-assistant MVP (first consumer of the
  ``research`` subset once H1 verifies).
- `packages/lab-agent/src/lab/agent/tool_selection.py` — locked
  implementation.
- `docs/research/rag-context-survey-2026-06-20/10-tool-description-compression.md`
  — the survey doc that grounds this EXP's predictions.
- NAACL 2025 "Enhancing LLM-based Agents with Concise Tool
  Instruction" (https://aclanthology.org/2025.naacl-long.44/).
- MemTool: Short-Term Memory Management for Dynamic Tool Calling
  (arXiv 2507.21428).
- ACON: Optimizing Context Compression for Long-Horizon LLM Agents
  (arXiv 2510.00615).
- BFCL v3 — long-context-tool-list subtask.
