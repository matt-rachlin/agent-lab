---
doc_id: exp-074-toolcall-ft-mech-diff
title: 'EXP-074: Mechanistic diff of the tool-calling SFT — per-layer (and per-component) cross-model activation patching of base qwen3-4b vs the tool-call fine-tune (qwen3-4b-ft-toolcall). Is the FT behavioral change localized to a compact set of layers, or diffuse across depth?'
zone: lab
kind: exp
status: parked
owner: m
created: '2026-07-11'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
tags:
- lab
- exp
- interpretability
- mechanistic
- activation-patching
- model-diffing
- fine-tuning
- tool-calling
- qwen3
- adr-004
- adr-008
- adr-009
- adr-035
- adr-054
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
  target: adr-053-scope-expansion-ai-ml-research-lab
- kind: doc
  target: adr-054-interpretability-track-mechanistic-method
- kind: doc
  target: exp-037-dora-vs-lora-toolcall
- kind: doc
  target: lab-domains-map
- kind: doc
  target: lab-roadmap-2026-07
- kind: code
  target: packages/lab-interp/src/lab/interp/hooks.py
- kind: code
  target: packages/lab-interp/src/lab/interp/probes.py
- kind: code
  target: scripts/exp074_toolcall_ft_mech_diff.py
---
# EXP-074: Mechanistic diff of the tool-calling SFT

Date created: 2026-07-11
Status: planned
Pre-registered: 4a52231b06b7193266e5c92eca370f8f5df75086

Pre-registered: this commit. Predictions below are committed **before** the
run; results land in `analysis/EXP-074/` and a follow-up interpretability
finding. Roadmap-approved work (`lab-roadmap-2026-07`, audit item **X-9**:
"interp EXP #2 — mechanistic diff of the toolcall SFT"). This is the second
interpretability-track EXP after the IOI cluster (EXP-064/064b/069 → F-042/F-044);
it moves the track from a fixed reference model (gpt2-small) to a
**deployment-relevant local model** the lab actually fine-tuned — the rung
F-042's Scope section named as future work.

## Question

The lab fine-tuned qwen3-4b for tool-calling (QLoRA on the FT-TOOLCALL-001
tool-calling mix; see EXP-037's Setup for the recipe). On a tool-requiring
prompt the fine-tune emits a structured tool call where the base model
answers in natural language. **Where in the network did that behavioral
change get installed?** Concretely: does supervised fine-tuning produce a
*localized* mechanistic change — a compact band of layers (and a dominant
component, attention vs MLP) that carries almost all of the base→FT
behavioral shift — or a *diffuse* one spread across depth? The decision this
informs: (a) whether tool-call FT edits are targetable (which layers a future
merge / graft / ablation study would touch), and (b) a track-level
methodology data point — does the frozen/patched-activation instrument that
worked on gpt2-small IOI transfer to a 36-layer instruction-tuned model on a
behavior the lab installed itself.

**This is a diagnostic mechanistic result, not a deployable claim and not a
`verified` claim.** Trust ceiling is `validity_passed` at most (ADR-008 /
ADR-054 §2), the same ceiling F-042/F-044 reached.

## Setup

### Subject models (both required as HF safetensors — GGUF cannot be patched)

Activation patching runs through TransformerLens' `HookedTransformer`, which
needs **HF-safetensors** weights, not the ollama GGUF. Both are present on
the box:

| model | path | format | TL load path |
|---|---|---|---|
| **base** qwen3-4b | `/data/lab/models/hf/qwen3-4b/` | bf16 safetensors (3 shards) | `HookedTransformer.from_pretrained("Qwen/Qwen3-4B", ...)` — `Qwen/Qwen3-4B` is in this venv's `OFFICIAL_MODEL_NAMES` |
| **FT** qwen3-4b-ft-toolcall | `/data/lab/ft/out/merged_fp16/` | fp16 merged safetensors (2 shards, 8.1 GB) | `HookedTransformer.from_pretrained("Qwen/Qwen3-4B", hf_model=<AutoModelForCausalLM.from_pretrained(merged_fp16)>)` — reuse the qwen3-4b config/processing, inject the FT weights (same architecture: `model_type=qwen3`, 36 layers, `d_model=2560`, 32 heads) |

The ollama artifact `qwen3-4b-ft-toolcall-q4` and `/data/lab/ft/out/*.gguf`
are **unusable** here (GGUF is not loadable into `HookedTransformer`); the
merged fp16 safetensors under `ft/out/merged_fp16/` is the load-bearing
dependency (see Dispatch dependencies §2). The LoRA adapter also lives at
`/data/lab/ft/out/lora/` (fallback: merge-on-load if the merged dir is ever
found to be a stale build).

### The behavioral contrast + headline metric

- **Prompt form.** A tool-requiring prompt = a Qwen3 chat-template
  conversation with one or more tools declared in the system prompt and a
  user query answerable *only* by calling a tool (e.g. a `get_weather` tool +
  "What's the temperature in Paris right now?"). Correct post-FT behavior:
  the assistant's first generated token opens a tool call.
- **Metric — tool-call logit difference.** At the **first assistant
  generation position**, `logit_diff = logit[t_tc] − logit[t_nl]`, where
  `t_tc` is the token id that opens a tool call under the Qwen3 chat template
  and `t_nl` is a fixed natural-language-answer opener token id. Both `t_tc`
  and `t_nl` are **build-time constants** resolved once against the tokenizer
  + template (Dispatch dep §4) and recorded in the driver, so the metric does
  not drift per prompt. Rationale for logit diff (vs a generation-level
  tool-call-rate): it is a smooth, per-prompt, paired-bootstrappable scalar
  measured at a single position — exactly the quantity the IOI cluster
  validated the patching instrument on (EXP-064/069), and it is defined
  identically for base and FT so the cross-model gap is meaningful.
- **The gap under test.** `gap = logit_diff_FT − logit_diff_base` on a
  tool-requiring prompt — the total behavioral shift the FT installed. Base is
  expected low/negative (answers in NL), FT high/positive (calls the tool). If
  the pilot shows no reliable positive `gap`, there is nothing to localize —
  see Kill criteria (sanity floor).

### Paired prompts (n = 96, stratified) + specificity control

- **96 paired prompts** = 96 `(tool_requiring, matched_non_tool)` pairs.
  - **tool_requiring** member drives the main measurement (above).
  - **matched_non_tool** member = the same topic/surface but *no tool
    declared* (or a query answerable directly from parametric knowledge), so
    both base and FT correctly answer in NL and `gap ≈ 0`. This is the
    **within-EXP specificity control** (§H4): the localized layers must be
    specific to the tool-calling contrast, not a generic base-vs-FT model
    diff that any prompt would surface.
- **Stratification: 8 tool categories × 12 pairs = 96**, balanced. Categories
  (finalized at build): weather, calculator/math, web-search, calendar,
  file-ops, code-exec, database-query, unit-conversion. Each pair is tagged
  with its category so `record_cell` carries the stratum and the localization
  statistic can be reported per-category.
- **Held-out from the FT training mix (control).** The 96 prompts (and the
  larger bank they are drawn from, §Seeds) are **held-out templates not
  present verbatim in `/data/lab/ft/data/train_mix.jsonl`** — so the measured
  behavior reflects an installed *mechanism*, not memorized training strings.
  Overlap check is a dispatch dep (§5).

### Seeds (N = 8) — realized as prompt-bank resampling

The forward pass is **deterministic** (greedy, no sampling), so a seed over
model stochasticity would be a no-op — the same failure mode ADR-054 §6 and
EXP-069's Statistics describe. Per ADR-004's requirement that any deviation
from N≥8 model seeds carry a written justification, the seed axis here is
**realized as the prompt draw**: the driver builds a bank of **≥ 256** paired
templates (≥ 32 per category) and each seed `s ∈ {1..8}` draws an independent
stratified **96-pair subsample** (`random.Random(20260711 + s)`). The
localization statistics (below) are then computed per seed, giving **8 genuine
replicates**, and reported as mean over seeds with a seed-level 95% CI — this
is the axis of variance that actually matters for a localization *claim*
(robustness to which tool prompts you happened to pick), which a bootstrap over
a single fixed 96-set cannot capture. Within each seed we additionally report
the paired bootstrap over that seed's 96 pairs (B = 5000). N = 8 is thus
honored literally and meaningfully.

### Memory budget (12 GB / RTX 3080 Ti — one model resident at a time)

qwen3-4b in bf16/fp16 is ~8 GB; **both models cannot be GPU-resident at
once**. Cross-model patching is therefore staged so only one model is loaded
at a time, using cached source activations (a per-layer residual is
`[seq, 2560]` — cheap to hold on CPU):

1. **Cache FT.** Load FT → forward all prompts, cache `hook_resid_post`,
   `hook_attn_out`, `hook_mlp_out` for every layer + record `logit_diff_FT` →
   unload, `torch.cuda.empty_cache()`.
2. **Sufficiency (FT→base).** Load base → record `logit_diff_base`; for each
   layer L and component c, `patch_activation("blocks.{L}.hook_{c}", ft_cache)`
   into base's forward and read the patched `logit_diff` → unload.
3. **Necessity (base→FT).** Reuse base (already loaded in step 2) to cache the
   base activations; then load FT → patch base activations into FT's forward
   per layer/component → unload.

GPU coordination via `lab.platform.gpu_lease.wait_for_gpu_free()` (memory:
the 12 GB box can't co-host a steward + a model). CPU-only fallback is
possible (deterministic, as the IOI EXPs did) but too slow at 4B for the full
matrix, so GPU with sequential load + cached-source patching is the plan.

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | N/A — the cohort *is* L1. Both subjects are local qwen3-4b checkpoints on the 3080 Ti; this is a mechanistic diff of a model the lab fine-tuned locally, not a capability sweep, so there is no cloud/frontier alternative to justify against. |
| **rationale_for_not_L2** | N/A |

### Models

| litellm_id | layer | role |
|---|---|---|
| qwen3-4b (base, `/data/lab/models/hf/qwen3-4b`, TL `Qwen/Qwen3-4B`) | local | subject under test — pre-FT computation |
| qwen3-4b-ft-toolcall (merged fp16, `/data/lab/ft/out/merged_fp16`) | local | subject under test — post-FT computation |

No judge model (the metric is a numeric logit-difference delta, not an
LLM-judged rubric — see Method).

### Matrix

- models: {base, FT} (loaded sequentially, never co-resident)
- layers: L ∈ [0, 35] — all 36 qwen3-4b layers
- components: c ∈ {`hook_resid_post` (primary), `hook_attn_out`, `hook_mlp_out`}
- patch directions: {sufficiency FT→base, necessity base→FT}
- pairs: 96 per seed (tool_requiring measured; matched_non_tool as control)
- seeds: [1, 2, 3, 4, 5, 6, 7, 8] (independent stratified 96-pair draws)
- Patched forward passes ≈ 36 layers × 3 components × 2 directions × 96 pairs
  × 8 seeds ≈ 166k + baselines.

### Estimated cost

- GPU-hours: ~3–6 (short prompts; sequential single-model load; two cache
  passes + the patch grid).
- Cloud calls: 0.
- Wall time: several hours on the 3080 Ti with GPU-lease coordination; author
  time (driver + prompt bank) is the real schedule item — minutes-to-hours of
  authoring, not the compute.

## Hypothesis (H1-H4, committed predictions)

All CIs are 95%. Seed-level statistics are the mean of the per-seed value
over the 8 seeds with a 95% CI (bootstrap over seeds); per-seed values also
carry a paired bootstrap over that seed's 96 pairs (B = 5000). These
hypotheses are independent; each is judged on its own evidence.

Define, for the **sufficiency (FT→base) resid_post** curve, the per-layer
single-site recovery
`r_L = (logit_diff(base ⊕ ft_resid@L) − logit_diff_base) / gap`,
clipped at 0 below (a site that hurts recovers 0). Total mass
`M = Σ_L max(r_L, 0)`.

- **H1 — localization (headline).** The FT behavioral change is carried by a
  **compact band of layers**. Operationalized on the concentration of
  recovery mass: `loc_frac = (Σ over the top-⌈36/4⌉ = 9 layers of r_L⁺) / M`.
  **H1 PASSES iff `mean(loc_frac) ≥ 0.80` AND `CI_lower(loc_frac) ≥ 0.60`**
  (top 25% of layers carry ≥ 60–80% of the recoverable effect). The competing
  outcome — **diffuse** — is `loc_frac` near `9/36 = 0.25` (mass spread
  uniformly). Reported alongside: the smallest contiguous layer band capturing
  ≥ 80% of `M` (`band_width_80`) as a human-readable localization descriptor.

- **H2 — component attribution (attn vs MLP).** Within the localized band,
  which component carries the effect. Define `mlp_share = M_mlp / (M_mlp +
  M_attn)` from the component-level sufficiency curves. **Pre-registered
  directional prediction: `mean(mlp_share) ≥ 0.55`** (SFT tool-call behavior
  is carried more by MLP — feature/lookup edits — than by attention routing).
  Scored **CONFIRMED / NULL / CONTRADICTED** against `mean(mlp_share) ≥ 0.55`
  with its CI; this is a **descriptive** result (informs which component a
  future graft would target), **not a PASS gate** — a NULL/CONTRADICTED here
  does not fail the EXP.

- **H3 — sufficiency/necessity consistency (artifact guard).** The layers that
  *install* FT behavior (sufficiency FT→base, `r_L^{suf}`) are the same layers
  whose *removal* destroys it (necessity base→FT, `r_L^{nec}`, defined as the
  fraction of `gap` closed when base activations are injected into FT).
  **H3 PASSES iff Spearman `ρ(r^{suf}, r^{nec}) ≥ 0.5` AND `CI_lower(ρ) > 0`**
  (per-seed rank correlation over the 36 layers, aggregated across seeds). A
  fail means the two directions disagree — the localization is direction-
  dependent and likely an artifact, not a mechanism.

- **H4 — specificity (control).** On the **matched_non_tool** members, the
  base↔FT `gap` is null and cross-model patching recovers ~nothing:
  **H4 PASSES iff `CI(gap_nontool)` brackets 0** (practical equivalence
  margin δ = 0.10 logits, TOST-style: the whole CI within [−0.10, +0.10], the
  LN-floor convention F-044 established) **AND** `loc_frac` is *not*
  computable/meaningful there (M ≈ 0). Confirms the localized layers are
  specific to the tool-calling contrast, not a generic model diff.

**Verdict gate — PASS iff H1 ∧ H3 ∧ H4.** H2 is reported (component
attribution) but does not gate. A PASS meets the ADR-054 §2 causal-validation
bar (a targeted, predicted intervention moves behavior, with a within-EXP
control and a direction-consistency guard) and grounds an interpretability
finding: *the tool-call SFT installs a [localized|diffuse] change carried by
layers [band], predominantly [attn|MLP]*.

## Method

Per-track causal-validation via cross-model activation patching on the shared
96-pair set (paired per-prompt, per-seed). The instrument composes
`lab.interp.hooks` primitives: `install_activation_cache` (load + cache
`hook_resid_post`/`hook_attn_out`/`hook_mlp_out`), `patch_activation(hook_point,
cached_source)` for the cross-model injection, and `run_with_intervention` to
read the patched logits. No new primitive is strictly required — cross-model
layer/component patching is `patch_activation` at the corresponding hook point
with a cached tensor from the *other* model; the driver supplies the
cache-alignment orchestration (same tokenization, same positions) and the
sequential single-model load (Dispatch dep §6).

**Verifier mapping (ADR-029/036/037/038 — N/A).** The headline metric is a
numeric causal effect (a logit-difference delta under a mechanistic
intervention), graded by the pre-registered CI gates above. It is **not** an
"agent's claim is correct" metric, so the math/logic/algebra/code verifier
stack does not apply; it is **not** LLM-judged either (declared so the trust
ladder treats it as a numeric causal measurement, per EXP-069's precedent).

**Contamination probe — N/A (not an eval-overlap claim).** This is mechanistic
analysis of two fixed local checkpoints, not a fine-tuning eval whose suite
may overlap the training mix and inflate a pass-rate. The ADR-004 2026-06-17
contamination amendment (paired orig/perturbed n≥100) targets *scored
benchmark* overlap; here the deliverable is a per-layer causal-effect curve,
not a benchmark score. Noted explicitly so future readers don't ask.
*Distinct, and handled separately:* the **held-out-from-train_mix** control
(§Setup, Dispatch dep §5) guards a different failure — that the measured
behavior is a memorized training string rather than an installed mechanism.

### Statistics

Two-level: (1) **seed level** — each of the 8 seeds yields one value of every
statistic (`loc_frac`, `band_width_80`, `mlp_share`, `ρ`, `gap`); report the
mean over seeds and a 95% CI over the 8 replicates. (2) **within-seed** —
paired bootstrap over that seed's 96 pairs, B = 5000, `random.Random(20260711
+ s)`, 95% CIs from 2.5/97.5 percentiles. The per-hypothesis gate is evaluated
on the seed-level statistic (the axis a localization claim generalizes over);
the within-seed bootstrap is reported for transparency and to confirm the
per-seed estimates are themselves well-resolved.

## Success / failure criteria

- **PASS** (meets ADR-009 § per-track causal-validation bar + ADR-054 §2) iff
  **H1 ∧ H3 ∧ H4**:
  - **H1**: `mean(loc_frac) ≥ 0.80` AND `CI_lower(loc_frac) ≥ 0.60`.
  - **H3**: `mean(ρ(r^{suf}, r^{nec})) ≥ 0.5` AND `CI_lower(ρ) > 0`.
  - **H4**: `CI(gap_nontool)` within [−0.10, +0.10] (control null).
- **H2 reported, not gated** — the component-attribution deliverable.
- **NULL / diffuse result** (a legitimate outcome, not a failure of the EXP):
  H3 ∧ H4 hold (instrument + control are sound) but H1 fails —
  `loc_frac ≈ 0.25` / no ≥80% band narrower than most of the stack → the FT
  change is **diffuse**. This is a publishable finding (SFT edits qwen3-4b
  tool-calling broadly, not in a graftable band) and is written up as such,
  distinct from an instrument failure.
- **FAIL / inconclusive (instrument)**: H3 fails (sufficiency/necessity
  disagree) or the pilot gap is absent (sanity floor) → the measurement is not
  trustworthy; debug the driver before writing any finding. Do **not** report a
  localization number off a mis-implemented instrument.

> **AUDIT RELABEL (2026-07-13, external audit ML-3).** This EXP's committed run
> used `seeds:[0]` / `n_pairs:8` against a pre-registered N=8-seed × 96-pair
> design, so every non-H4 CI is degenerate (`ci_lo == ci_hi`) and the H1–H4
> verdicts are statistically meaningless as run. Status flipped `planned →
> smoke-inconclusive`. The single-seed CIs must NOT be cited; a real result
> requires executing the pre-registered N=8×96 design (GPU window). No finding
> currently cites EXP-074 (verified clean), so nothing over-claims.
> Frontmatter status synced 2026-07-14 (doc-truth audit): the doc-meta spec's
> status vocabulary has no `smoke-inconclusive`, so frontmatter carries
> `parked` (stalled on a compute window); THIS relabel note is the status of
> record — the EXP is smoke-inconclusive, not merely deferred.

## Result — seed-0 pilot (2026-07-12, INCONCLUSIVE; N=8 pending)

First end-to-end run (`run_id ba8f4fcaa74c`, n_pairs=8, **seed 0 only**, CPU
fp32, 4.1 h; `analysis/EXP-074/mech-diff-result.json` + trace). This is a
**single-seed pilot** — every CI is degenerate (`ci_lo == ci_hi`), so it gates
nothing; it validates the instrument and gives point estimates. The pre-reg
N=8-seed grid is required for real CIs (~32 h on CPU → needs a GPU window or the
laptop gpuw worker; the fp16 GPU path is at the 12 GB razor's edge, see the
EXP-074 memory-safety fix).

| Metric | seed-0 point | pre-reg bar | read |
|---|---|---|---|
| H1 `loc_frac` | **0.482** | PASS ≥0.80 / diffuse ≈0.25 | **intermediate** — neither a graftable band nor cleanly diffuse |
| H2 `mlp_share` | **0.633** | reported | effect is **MLP-dominated**, not attention |
| H3 `ρ(suf,nec)` | **0.986** | ≥0.5, CI_lo>0 | sufficiency/necessity agree strongly — **instrument sound**; FT preserves base layer-ordering |
| H4 `gap_nontool` | **[4.88, 13.16]** | within ±0.10 | **control null violated** — the FT shifts non-tool-token logits too |

**Interpretation (provisional, do NOT cite as a finding):** the toolcall SFT
looks **MLP-dominated and diffuse** (loc_frac 0.48, no ≥80% band) with the
base→FT layer-importance ordering nearly intact (ρ=0.99). The one thing to
resolve before *any* writeup is **H4**: a large non-tool gap means either (a) a
real broad SFT effect that shifts general next-token logits (a legitimate,
interesting result), or (b) a control-token / metric mis-specification. Per
§"FAIL/inconclusive (instrument)", a localization number is not reportable until
H4 is understood at full N. Next: run the N=8 grid in a GPU window, then triage
H4 before deciding finding-vs-null.

## Kill criteria

- **Early-abort — no behavioral gap (sanity floor).** Pilot on the first ~8
  tool-requiring prompts: if `gap = logit_diff_FT − logit_diff_base` is not
  reliably positive (FT does not prefer the tool-call token over base), either
  the metric tokens `t_tc`/`t_nl` are wrong or the FT load is wrong (stale
  merge / adapter not applied). **Abort and fix the load/metric — there is
  nothing to localize without a gap.** Diagnostic: does FT actually *generate*
  a tool call on these prompts via a normal `.generate`? If yes but
  `logit_diff` is flat, the target-token resolution (§Dispatch dep 4) is off.
- **Load-path failure.** If `HookedTransformer.from_pretrained("Qwen/Qwen3-4B",
  hf_model=<merged_fp16>)` does not load or does not reproduce the FT's
  generation behavior (folded LayerNorm / weight-processing mismatch for the
  qwen3 arch), stop and resolve the FT-into-TL path before any grid run
  (§Dispatch dep 3) — a silently-mis-loaded FT invalidates the whole diff.
- **OOM / co-residence.** If the staged single-model load regresses to trying
  to hold both models, kill and fix the cache/unload sequencing — never let the
  grid run degrade to CPU-fallback silently at 4B (it will not finish).
- **Scope creep.** This EXP is qwen3-4b base-vs-toolcall-FT, resid/attn/mlp
  layer-level patching only. Head-level attribution, MLP-neuron-level diffing,
  or a general model-diff framework are separate later rungs — do not expand
  the grid mid-run.

## Trust lifecycle (ADR-008)

On PASS (or on a clean diffuse NULL with H3∧H4 sound): expected
`trust_level: validity_passed` — pre-registered, deterministic forward pass,
within-EXP specificity control (H4), sufficiency/necessity consistency guard
(H3), non-overlapping bootstrap CIs, N=8 prompt-resample replicates. The same
ceiling F-042/F-044 reached. **Not** `verified`: the ADR-008 verifier battery
is agent-suite machinery not yet defined for interpretability EXPs (a
track-specific verifier remains future work, as F-042 notes).

## Scoreboard contribution (ADR-009)

A PASS (or a clean diffuse result) is the interpretability track's **third**
causal-validation result and its **first on a deployment-relevant model the
lab fine-tuned itself** — the rung F-042's Scope named ("same harness on a
model where the answer is unknown"). It does not move an agent-deployability
scoreboard cell; it advances `lab-interp` track maturity (`lab-domains-map`)
and, if localized, hands a future FT-graft/ablation study a concrete layer
band + component target.

## Invariants

- **ExpRun (INVARIANT).** The driver wraps its per-(seed, pair, layer,
  component) cell loop in `lab.platform.exp_persistence.ExpRun` for incremental
  trace + atomic checkpoint + MLflow run — a multi-hour GPU grid must survive a
  kill/OOM. Enforced by the `exp-persistence-usage` pre-commit hook.
- **labjobs.** The driver registers a `Job(...)` with a `bar.update(...)` in
  the grid loop (>2 s). Enforced by `lint_labjobs_usage.py`.
- **No `CONTAINER_SPEC` (ADR-039 N/A).** This is a mechanistic interp probe
  with **no agent tools** (no `run_agent`/`shell_exec`/`python_eval`/
  `fs_write`) — the ADR-039 containerization invariant does not apply (ADR-053
  §3 / ADR-054 §5).
- **Runtime: `.venv-interp/bin/python`, NOT lab-dispatch.** Interp EXPs run via
  the separate `.venv-interp` (TransformerLens + torch 2.10+cu128), created by
  `just interp-setup`. **lab-dispatch hardcodes `.venv`, which lacks
  transformer_lens** (recorded box gotcha) — so this EXP is launched directly
  with `.venv-interp/bin/python scripts/exp074_toolcall_ft_mech_diff.py`, and
  the labjobs + ExpRun lints are enforced **at commit time** (pre-commit hooks)
  rather than by the dispatcher. GPU coordination via `gpu_lease` still applies.

## Dispatch dependencies (must clear before the grid runs)

1. **Base HF safetensors — CLEARED.** `/data/lab/models/hf/qwen3-4b/`
   present (bf16, `model_type=qwen3`, 36 layers); `Qwen/Qwen3-4B` is in this
   `.venv-interp`'s `OFFICIAL_MODEL_NAMES` (verified) → loads directly.
2. **FT HF safetensors — CLEARED (present), load-path UNVERIFIED.**
   `/data/lab/ft/out/merged_fp16/` present (fp16 merged, 8.1 GB, 2 shards).
   Perms are `750`/`640` owned by `m`, readable by the `.venv-interp` process
   (runs as `m`). **The GGUF/ollama artifact is NOT usable** — this merged dir
   (or the `lora/` adapter merged on load) is the only patchable source.
3. **FT-into-TransformerLens load smoke — BLOCKS.** Confirm
   `HookedTransformer.from_pretrained("Qwen/Qwen3-4B", hf_model=…merged_fp16)`
   loads and *reproduces the FT's tool-calling generation* on a ~8-prompt
   pilot (guards the qwen3 weight-processing / folded-LN path and a stale
   merge). If it fails, resolve before any grid run (see Kill criteria).
4. **Metric target-token resolution — BLOCKS.** Resolve `t_tc` (tool-call
   opener under the Qwen3 chat template + tokenizer) and `t_nl` (NL-answer
   opener) as fixed build constants; record in the driver. The metric is
   undefined without them.
5. **Prompt bank built + held-out check — BLOCKS.** Build ≥256 paired
   (tool_requiring / matched_non_tool) templates, ≥32 per each of the 8
   categories; verify **none appear verbatim in
   `/data/lab/ft/data/train_mix.jsonl`** (the memorization control).
6. **Driver written — BLOCKS (this is the build step).**
   `scripts/exp074_toolcall_ft_mech_diff.py` does not yet exist. It composes
   `hooks.py` primitives into: staged single-model load + activation cache,
   cross-model `patch_activation` per layer/component/direction, the two-level
   statistics, ExpRun + labjobs wrapping. `hooks.py` gap to note: it has no
   built-in *cross-model cache-alignment* helper (its `patch_activation` takes
   any replacement tensor, so the driver aligns tokenization/positions and
   feeds the other model's cached tensor) and no sequential-load orchestration
   — both live in the driver. Sequenced as a deliberate later build step.
7. **Interp venv — CLEARED.** `.venv-interp` present with TransformerLens
   (verified: `Qwen/Qwen3-4B` supported) + torch cu128; qwen3-4b weights
   available locally (no HF download needed).
8. **GPU lease — runtime.** `gpu_lease.wait_for_gpu_free()` before each model
   load; the 12 GB budget holds exactly one 4B model resident at a time.

## Out of scope

- Head-level and MLP-neuron-level attribution within the localized band (a
  later rung once the layer/component picture is in hand).
- The other tool-call FT variants (DoRA arm of EXP-037, GRPO of EXP-049) — this
  is the SFT merged checkpoint only.
- Any general cross-model "model-diffing" framework beyond this single
  base-vs-FT measurement.
- A deployable or `verified` claim — this is an interp diagnostic
  (`validity_passed` ceiling).

## Followups (none committed yet)

- On **localized** PASS → first interpretability finding on a lab-fine-tuned
  model (F-NNN): the tool-call SFT installs a compact [band]/[component]
  change; hands a future FT-graft/ablation EXP a concrete target. Consider a
  head/neuron-level follow-up EXP within the band.
- On **diffuse** NULL (H3∧H4 sound, H1 fails) → a finding that qwen3-4b
  tool-call SFT edits are distributed, not graftable at layer granularity — a
  methodology data point for the merge/graft track.
- Method transfer note for `lab-domains-map`: whether the frozen/patched
  instrument that worked on gpt2-small IOI (F-042/F-044) transfers cleanly to a
  36-layer instruction-tuned model.

## Relationship

- **EXP-037** — the FT recipe context (FT-TOOLCALL-001 tool-calling mix; DoRA
  vs LoRA arms). This EXP diffs the *merged SFT* checkpoint that recipe
  produced.
- **EXP-064 / EXP-064b / EXP-069 → F-042 / F-044** — the IOI interpretability
  cluster that validated the activation-patching instrument (`lab.interp.hooks`)
  on gpt2-small; EXP-074 is the first application of that instrument to a
  deployment-relevant, lab-fine-tuned model and to a behavior the lab installed.
- **ADR-054 §2 / ADR-009 § per-track bars** — a PASS (or clean diffuse result)
  is the track's third causal-validation result and its first on a model the
  lab trained.

## Amendment 2026-07-14 — scale-matched logits + behavioral H4 control gate (lane 2b.10 diagnosis; pre-result)

Registered content above untouched. Basis: the lane-2b.10 H4-control
diagnosis, `analysis/EXP-074/h4-diagnosis-2026-07-14/verdict.md`
(authoritative; CPU repro `repro_h4.py` / `probe2.py` in the same dir). Its
verdict: **H4 as pre-registered is a metric DESIGN flaw** — the raw
cross-model `logit_diff` differencing reads a per-model logit-scale artifact,
not behavior. The base checkpoint runs a **~1.4× hotter** logit distribution
than the FT (vocab logit std ≈3.2–3.5 base vs ≈2.1–2.6 FT); a tool-irrelevant
placebo pair (`logit["The"] − logit["Also"]`) reproduces the "violation"
gap almost exactly, and the control is behaviorally null for both models
(p(<tool_call>) ≤ ~1e-10, `<tool_call>` ranked ~24k–98k/151k). The original
±0.10 TOST on raw cross-model logits is unsatisfiable in principle. Per ADR-021
this is a pre-result amendment: the only executed cells are the seed-0 pilot
already relabelled smoke-inconclusive (AUDIT RELABEL above); no gated result
exists.

### 1. All cross-model logit differences are computed on SCALE-MATCHED logits

Everywhere a cross-model difference is taken — the **headline**
`gap = logit_diff_FT − logit_diff_base` (H1/H2 normaliser `M`, recovery
`r_L`) and the H4 control statistic — each model's last-position logits are
first standardized by **that model's own per-position vocab logit std**
(per-model logit-std normalization; equivalently a per-model fitted
temperature match). This removes the diagnosed ~1.4× temperature confound
from both `gap` and `gap_nontool`. The H1/H4 numeric margins are re-derived
in standardized units (H1's `loc_frac`/`M` construction is unchanged — it
was already a within-quantity ratio; only its ingredients become
scale-matched). **H3's rank-based Spearman ρ survives unchanged** (rank
statistics are invariant to per-model monotone rescaling — exactly why H3
read 0.99 while H4 blew up).

### 2. H4 control gate becomes BEHAVIORAL

The H4 statistic on control (matched_non_tool) prompts is replaced by the
tool-call **probability** delta at the first-generation position:

    Δp = p_FT(<tool_call>) − p_base(<tool_call>)

**H4 PASSES iff |Δp| ≤ 1e-6 on the control set** (TOST-style against that
probability margin; the pilot measures ≤ ~1e-10 for both models, so the band
is ~4 orders of magnitude of headroom while still asserting behavioral
nullity). Note, per the diagnosis: **log-prob differencing does NOT fix the
original metric** — the logsumexp cancels, leaving
`logp[a] − logp[b] ≡ logit[a] − logit[b]`; only genuine per-model
temperature/scale normalization (item 1) or the probability-form statistic
(this item) removes the artifact. The scale-matched `gap_nontool` from item 1
is additionally REPORTED (not gated) for continuity with the original design.

### 3. Status: the N=8×96 grid is a GO

With items 1–2 adopted, the diagnosis's NO-GO ("as pre-registered") converts
to **GO**: the pre-registered N=8-seed × 96-pair grid is meaningful and is
the next dispatch for this EXP (GPU window / gpuw worker, per the pilot's
cost note). The seed-0 pilot's H1–H3 point estimates remain non-citable
(degenerate CIs, and now additionally scale-confounded per the blast-radius
note in the verdict); the grid re-measures everything under the amended
metric.
