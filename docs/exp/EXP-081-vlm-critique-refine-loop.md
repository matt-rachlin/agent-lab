---
doc_id: exp-081-vlm-critique-refine-loop
title: 'EXP-081: does the VLM-critique refinement loop pay? — generate→critique→regenerate
  (≤3 iters, local Qwen2.5-VL critic) vs compute-matched best-of-N on SDXL-base over
  geneval-compositional-v1; a local replication of the survey''s +12–17% compositional win
  (plan EXP-D2)'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- exp
- diffusion
- refine-loop
- vlm-critic
- compositional
- geneval
- reward-hacking-guard
- two-axis
- adr-004
- adr-035
- l1-local
- dispatch-gated
- campaign-diffusion-2026-07-15
depends_on:
- kind: doc
  target: plan-diffusion-domain-expansion-2026-07-15
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: doc
  target: adr-072-diffusion-domain-charter
- kind: doc
  target: adr-073-diffusion-execution-backbone
- kind: doc
  target: adr-076-diffusion-gpu-sharing-placement
- kind: doc
  target: diffusion-domain-survey-2026-07-15-agentic-workflows
- kind: doc
  target: diffusion-domain-survey-2026-07-15-evaluation
- kind: code
  target: packages/lab-diffusion/src/lab/diffusion/refine.py
- kind: code
  target: packages/lab-eval/src/lab/eval/scorers/diffusion/suite.py
- kind: code
  target: packages/lab-eval/src/lab/tasks/diffusion.py
- kind: code
  target: scripts/exp081_refine_loop.py
- kind: code
  target: conf/sweep/exp-081-refine-loop.yaml
---

# EXP-081: does the VLM-critique refinement loop pay?

Date created: 2026-07-15
Status: planned (DISPATCH-GATED — Phase 3 of `plan-diffusion-domain-expansion-2026-07-15`;
blocked on the Phase 2 image-core e2e gate, on `lab.diffusion.refine` wired to a live
generator, and on the on-box Qwen2.5-VL critic being reachable through the LiteLLM proxy
under a `-local` alias. Runs after EXP-080 fixes the SDXL-base baseline and after EXP-082
grounds the CI interpretation.)
Pre-registered: this commit.

## Question

The survey names the LLM-drives-diffusion loop — generate → VLM-critique → regenerate — as
the highest-ROI, model-agnostic capability in the whole domain: a measured **+12–17%
compositional all-correct** over compute-matched best-of-N (survey `agentic-workflows.md`
§3; arXiv 2601.15286). **Does that win reproduce locally**, on this 12 GB card, with a
weak-ish local generator (SDXL-base) and a small local critic (Qwen2.5-VL), against the
honest control that spends the *same* number of image generations — or is the reported gain
an artifact of a strong closed generator/critic the survey used? This is the lab's **first
pre-registered generative capability**: the loop is the "agents driving real workflows"
thesis made concrete.

## Method

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | n/a — primary_layer IS local. Both the generator (SDXL-base via `diffusers_local`) and the critic (Qwen2.5-VL via the on-box Ollama→LiteLLM lane) run on the 12 GB card; the point is precisely whether the loop pays *locally*. A cloud generator/critic replication is explicitly out of scope. |
| **rationale_for_not_L2** | n/a — primary_layer is not `frontier`/`cloud`. |

### The two arms (compute-matched)

Both arms use the **same generator (SDXL-base, fp16, DPM++ 2M Karras ~25 steps, the EXP-080
frozen config)** and the **same total image-generation budget per (prompt, seed)** — that
equal-generations definition is the "compute-matched" control, so any difference is
attributable to *how* the compute is spent, not *how much*.

| arm | mechanism | budget | selection |
|---|---|---|---|
| **refine-loop** | `lab.diffusion.refine.refine(...)`: generate → VLM-critique → regenerate steering on the critic's `revised_prompt`; stop on gate-met or budget | `budget = 3` generations | best step by the gate `score_fn` (VQAScore verifier), `best_index` |
| **best-of-N (matched)** | draw N independent SDXL samples of the *original* prompt (no critique, no prompt rewrite) | `N = 3` generations | best of the 3 by the **same** gate (VQAScore verifier) |

**Compute matching = equal total image generations per prompt per seed (3 vs 3).** The
refine loop may early-stop (<3 generations) when the gate is met; actual mean generations
consumed is reported per arm, and if refine early-stops it does *less* compute than BoN —
which only makes the comparison conservative in refine's favour. The gate/selector is
identical across arms (feedback vs gate separation per `refine.py`: the critic *steers*, the
VQAScore verifier *gates*), so the only difference is the critique+rewrite mechanism.

### Critic model — PINNED (ADR-004 judge-pinning)

| field | value |
|---|---|
| **critic family** | Qwen2.5-VL (vision-language) |
| **on-box weight** | Ollama model `qwen2.5vl:7b` (family `qwen25vl`, Qwen2.5-VL-7B-Instruct) — **the only on-box Qwen2.5-VL** (verified via `curl localhost:11434/api/tags` 2026-07-15; there is **no** Qwen2.5-VL-3B served locally) |
| **proxy route** | LiteLLM proxy (host `:14000` socat forward), alias **`qwen2.5-vl-7b-local`** → `ollama_chat/qwen2.5vl:7b` — the `-local` suffix is the proxy alias convention (bare names 404). **This alias does not exist in `conf/serving/litellm-config.yaml` yet → registering it is a hard dispatch dependency (below).** |
| **refine.py default override** | `refine.py` ships `DEFAULT_CRITIC_MODEL = "qwen2.5-vl-3b-local"`, which is **not served on this box**. The driver MUST pass `LitellmVLMCritic(model="qwen2.5-vl-7b-local")` (or set `settings.diffusion_critic_model`) — using the module default would 404. This deviation-from-default is pinned here so it is not a silent substitution. |
| **decode** | temperature 0.0 (deterministic critiques), `max_tokens = 1024`, `timeout_sec = 120` (the `LitellmVLMCritic` defaults) |
| **critic prompt** | FROZEN in `refine.py`: `_CRITIC_SYSTEM` (strict per-element visual critic, JSON-only) + `_CRITIC_INSTRUCTION` (score + per-element pass/fail + `revised_prompt`). Parsed by `parse_critique` into a structured `Critique`. Any prompt edit is a pre-reg amendment. |

The critic is a **VLM in the loop** and its per-element judgements are declared
**`LLM-judged`** for trust-ladder purposes — but note the **stop GATE is the learned
`vqascore` verifier**, not the critic's self-score (feedback/gate separation), and the
**headline all-correct metric is graded by `vqascore` per-element gating**, not by the
critic. So the pass/fail axis does not rest on free-text LLM judgement. No ADR-029/036/037/038
math/logic/code verifier applies — the graded claims are perceptual (image-text alignment),
not symbolic.

### Suite / tasks

- Suite: **`geneval-compositional-v1`** (`GENEVAL_SUITE`, `lab.tasks.diffusion`) — the
  **48-prompt** GenEval-style compositional battery across the six standard skills (single
  object, two-object, counting, color binding, spatial relation, text-in-image), **every
  prompt carrying a machine-checkable `Expectation`** (objects / counts / colors / relation
  / text). Compositional prompts are exactly where the refine loop is theorised to help and
  where an all-correct metric is objectively gradable.

### Metrics + exact scorers (two-axis, ADR-enforced)

Suite built via `TwoAxisSuite` (alignment + preference enforced by construction):

| metric | scorer / version | axis | role |
|---|---|---|---|
| **geneval-style all-correct** | derived: `vqascore` per-element gate over the prompt's `Expectation` elements | alignment (binary) | **HEADLINE** — all-correct iff **every** required element passes `vqascore(element-caption) ≥ τ` |
| `vqascore` (mean) | `VQAScoreScorer` v`1.0-qwen2.5-vl-3b` | alignment (continuous) | secondary alignment readout |
| `hpsv2` | `HPSv2Scorer` v`2.1` | **preference** | **reward-hacking GUARD** (see below) |

**Per-element gate threshold τ is PINNED at 0.5** (VQAScore's neutral yes/no midpoint) and
frozen at dispatch; sensitivity of the headline to τ ∈ {0.4, 0.6} is reported as a robustness
check but the gate is τ=0.5.

**Reward-hacking guard (pre-registered, per two-axis rule).** Optimising the alignment
metric (all-correct) can degrade the preference metric — the classic single-scalar
reward-hack. **Guard:** if the refine-loop arm's all-correct improves over BoN **AND** its
mean `hpsv2` drops by **> 1 pooled SD** relative to the BoN arm, the result is flagged with a
**reward-hacking signature** and the "win" is downgraded to "alignment-only, at a preference
cost" in the finding — a headline all-correct gain that trashes human-preference is not the
capability we want. This guard is declared *before* the run so it cannot be dropped post-hoc.

### Matrix

- 2 arms × **48 prompts** × **N=8 seeds** = **768 loop-runs**. Each loop-run consumes up to
  3 SDXL generations → up to **2,304 generations** (refine may early-stop; BoN always spends
  3). Seeds `{0..7}` are shared across arms so the same initial noise is compared.
- Config: `conf/sweep/exp-081-refine-loop.yaml` (both arms, one generator, shared
  `experiment.slug: EXP-081-REFINE-LOOP`). Single-model-resident SDXL + the critic served
  out-of-process on Ollama (the critic does not co-load into the diffusion VRAM residency —
  it is a proxy call; but its ~7 GB Ollama residency competes for the same 12 GB, so the
  loop is **serialised**: SDXL generates → SDXL unloads → critic scores, or the critic runs
  on the already-resident Ollama lane between generations. The scheduler policy is pinned at
  dispatch and is itself a load-bearing GPU-coexistence detail, verified in the smoke).

### Reliability discipline (ADR-004)

- **N = 8 seeds** per (arm, prompt) cell — the ADR-004 floor.
- **pass^k (k = 1, 4, 8)** on the binary **all-correct** headline, per arm — the natural
  statistic here because all-correct IS binary (this is where pass^k applies cleanly, unlike
  EXP-080's continuous axes).
- **95% bootstrap CI** (1000 resamples over the 48-prompt cluster) on: each arm's all-correct
  rate, the **paired all-correct delta (refine − BoN)**, each arm's mean `vqascore`, and each
  arm's mean `hpsv2`. The headline is the **delta CI**, since the H is about the improvement,
  not the absolute rate.

## Hypothesis

- **H1 — the loop pays (HEADLINE).** The refine-loop arm's compositional all-correct rate
  exceeds the compute-matched best-of-N arm's by **≥ 10 percentage points**, replicating the
  survey's +12–17% locally.
  **H1 GATE:** paired all-correct delta (refine − BoN) point estimate ≥ **0.10** AND the 95%
  bootstrap CI lower bound on the delta ≥ **0** (the improvement is real, i.e. CI excludes 0,
  and the point estimate clears the 10-point bar).
- **H2 — no reward-hacking (GUARD must hold for H1 to count as a clean win).** The refine-loop
  arm's mean `hpsv2` is **not** more than **1 pooled SD** below the BoN arm's mean `hpsv2`.
  **H2 GATE:** `hpsv2(refine) − hpsv2(BoN) > −1 SD`. If H1 passes but H2 fails, the finding
  files "alignment win at a preference cost — reward-hacking signature" (not a clean pass).
- **H3 — compute is genuinely matched.** The refine-loop arm's mean generations consumed is
  ≤ the BoN arm's (3.0), so the comparison is not covertly buying the win with extra compute.
  Reported as a validity check; if refine consumes *fewer* generations and still wins, the
  win is strengthened. **H3 GATE:** mean(refine generations) ≤ 3.0 + 0.05 tolerance.
- **H4 — where the gain lives (EXPLORATORY, not gated).** Per-skill all-correct deltas are
  reported (counting / spatial / color-binding are the theorised beneficiaries). No gate;
  names which compositional skills the loop actually helps.

3 gated + 1 exploratory — under the >10 threshold, no BH-FDR/multiplicity control owed.

## Contamination posture

**Not FT — contamination probe N/A** (no model is trained here; the 2026-06-17 FT amendment
does not bind — generation-eval only). Named caveat: `geneval-compositional-v1` prompts are
GenEval-style and the GenEval prompt distribution is public, so absolute all-correct rates
carry the standard public-benchmark caveat — but the EXP's claim is a **within-run paired
delta** between two arms sharing the same generator, prompts, and seeds, which is
contamination-invariant (both arms see identical prompt exposure). No perturbed-twin probe
is owed for a paired-delta capability claim.

## Success / failure criteria

- **CONFIRMED (the loop pays, cleanly):** H1 ∧ H2 ∧ H3 pass. The VLM-critique loop is a
  validated local capability; it becomes the default agentic quality lever for compositional
  prompts (plan §6.1/§6.3 pipelines) and the `lab.diffusion.refine` module is promoted from
  "built" to "measured-effective".
- **ALIGNMENT-ONLY (H1 ∧ H3, H2 fails):** the loop raises all-correct but at an `hpsv2` cost —
  reward-hacking signature; the finding recommends the loop only where compositional
  correctness dominates preference, and flags the single-scalar hazard.
- **NULL (H1 fails):** the +12–17% does **not** reproduce with a weak local generator/critic
  → a genuinely important negative finding: the survey's gain was generator/critic-strength-
  dependent, and the local loop needs a stronger critic (qwen3-vl:8b) or generator before it
  pays. Names the gap; does not bury it.
- **H3 fails (compute not matched):** the comparison is invalid; re-instrument the budget
  accounting before drawing any conclusion.

## Kill criteria

- **Critic 404 / proxy alias missing:** the first critique call returns "Invalid model name"
  or 404 → the `qwen2.5-vl-7b-local` alias is not registered / the socat forward is down
  (litellm host-port-dead-after-restart class) → halt; this is a serving fault, not a
  capability signal. (Dispatch dep 3 exists to prevent this.)
- **Critic JSON collapse:** > 20% of the first 40 critiques parse to a zero-score empty
  `Critique` (`parse_critique` recovered no JSON) → the critic is not honouring the JSON
  contract on this backend → halt and diagnose the critic decode surface before burning the
  matrix (the loop degrades to blind best-of-N if the critic emits nothing usable).
- **Generator determinism failure:** shared-seed SDXL generations not reproducible in-run →
  the paired-seed comparison is void → halt, fix determinism (the Phase-2 gate).
- **Wall-clock > 2× estimate** (card-time estimate ~6–12 h for up to 2,304 generations + up
  to 768 critique calls + scoring; wall-clock unbounded under contention) → diagnose the
  generate↔critic serialisation, not a blind re-run.

## GPU budget + queueing honesty (ADR-076)

- Card-time estimate ~6–12 h (up to 2,304 SDXL generations, up to 768 Qwen2.5-VL-7B critique
  calls, VQAScore + HPSv2 scoring). **Card-time, not wall-clock.**
- Yielding tenant, priority tier (3) phase-gate e2e — yields to any incumbent EXP; wall-clock
  spans multiple windows. `gpu_lease` + `wait_for_gpu_free()` on the SDXL load path;
  single-model-resident SDXL; the ~7 GB Ollama critic residency competes for the same card,
  so the generate/critique steps are **serialised** (a pinned coexistence policy, verified in
  the smoke — this is the load-bearing scheduling detail). Detached, mem-capped, process-per-
  job; orphan `podman ps` after any kill.

## Trust lifecycle (ADR-008)

Runs enter `raw` → `validity_passed` on clean completion + analysis re-run from the frozen
trace. Trust ceiling `validity_passed` (no diffusion capability battery exists). The critic
being `LLM-judged` further caps confidence: any finding hung on this above importance 5 needs
the guard (H2) clean AND corroboration (e.g. a human spot-check of a random all-correct
sample, since the all-correct gate is itself VLM-derived — a named residual circularity: the
critic and the VQAScore grader share the Qwen-VL lineage, so a stronger independent grader is
the corroboration path).

## Scoreboard contribution (ADR-009)

One `local`-tier capability row: SDXL-base + Qwen2.5-VL-7B refine-loop compositional
all-correct with the paired delta vs BoN and its CI, PENDING the run; labelled
`validity_passed` and `LLM-judged`. Complements EXP-080's per-model baseline rows.

## Persistence + dispatch invariants

- Sweep under `ExpRun` (incremental per-loop-run trace with **full lineage** — every
  intermediate image + its `Critique` via the `on_step` hook writing `gen_lineage` /
  `gen_scores`, exactly what `refine.py` is built to emit; checkpoint; MLflow run). Driver
  `scripts/exp081_refine_loop.py` (Phase-3b, NOT authored here), dispatched via `systemd-run`
  under `.venv-diffusion`.
- **No agent tool surface** in the cells (the refine loop is orchestrated by the driver, not
  by a model calling tools) → ADR-039 containerization N/A. NB: the Phase-4 `media_generator`
  *body* that later exposes this loop as agent tools DOES bind ADR-039 — that is a separate
  EXP, not this one.

## Dispatch dependencies (must clear before sweep dispatch)

1. Pre-reg committed + registered (`lab exp register`, slug `EXP-081-REFINE-LOOP`) —
   orchestrator owns it.
2. **Phase 2 image-core e2e GREEN** for SDXL-base (deterministic fixed-seed generation via
   `diffusers_local`).
3. **Critic proxy alias registered + live**: add `qwen2.5-vl-7b-local` →
   `ollama_chat/qwen2.5vl:7b` to `conf/serving/litellm-config.yaml`, reload LiteLLM, and a
   1-image critique smoke returns a well-formed `Critique` (JSON parsed, ≥1 element) — the
   critic-404 kill criterion's preflight.
4. **`lab.diffusion.refine` wired to a live generator** (a `GenerateFn` adapter over
   `diffusers_local` returning `GeneratedImage` with `sha`) + the VQAScore `score_fn` gate
   wired.
5. Driver + sweep YAML authored (Phase-3b) and gate-green on CPU (mocked generator + mocked
   critic) before any GPU submit (ADR-076 CPU-first gate).
6. Scorer weights cached (Qwen2.5-VL-3B for `vqascore`, `xswu/HPSv2` for `hpsv2`).
7. GPU e2e batch-window slot behind EXP-082 and EXP-080.

## Out of scope

- Stronger critics (qwen3-vl:8b) or stronger generators (Z-Image, FLUX) in the loop — a
  followup iff the local NULL result (H1 fail) points there; this EXP pins the SDXL+Qwen2.5-VL
  configuration to answer the specific replication question.
- The Phase-4 agent-tool `media_generator` body (ADR-039-bound) — separate EXP.
- Editing/ControlNet-conditioned refinement — unconditioned compositional t2i only.
- `verified`-tier promotion (no diffusion battery).

## Reproduction

```bash
lab exp register docs/exp/EXP-081-vlm-critique-refine-loop.md --slug EXP-081-REFINE-LOOP
# Phase-3b driver (NOT in this commit), detached under .venv-diffusion:
systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect --unit exp081-refine \
  /data/lab/code/.venv-diffusion/bin/python scripts/exp081_refine_loop.py \
  --config conf/sweep/exp-081-refine-loop.yaml
lab analyze report EXP-081-REFINE-LOOP
```

## Followups gated on this result

- H1 ∧ H2 pass → refine loop becomes the default compositional quality lever; wire into the
  brand-kit / illustrated-doc pipelines (plan §6) and expose via the Phase-4 `media_generator`
  body (its own ADR-039-bound EXP).
- NULL (H1 fail) → a critic/generator-strength sweep EXP (qwen3-vl:8b critic; Z-Image
  generator) to find where the win begins locally.
- Reward-hacking signature (H2 fail) → an EXP pairing the loop with an explicit preference
  guard-rail in the stop gate (multi-objective gate).
