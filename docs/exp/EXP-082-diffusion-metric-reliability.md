---
doc_id: exp-082-diffusion-metric-reliability
title: 'EXP-082: diffusion metric reliability on-box — between-seed variance vs model-vs-model
  gaps (single-seed comparisons are noise) + CMMD subsample ranking stability where FID
  rank-reverses; the cheap power-analysis run that grounds every later diffusion finding
  (plan EXP-D6)'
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
- metric-reliability
- variance-decomposition
- bootstrap
- cmmd
- power-analysis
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
  target: diffusion-domain-survey-2026-07-15-evaluation
- kind: code
  target: packages/lab-eval/src/lab/eval/scorers/diffusion/cmmd.py
- kind: code
  target: packages/lab-eval/src/lab/eval/scorers/diffusion/suite.py
- kind: code
  target: packages/lab-eval/src/lab/tasks/diffusion.py
- kind: code
  target: scripts/exp082_metric_reliability.py
- kind: code
  target: conf/sweep/exp-082-metric-reliability.yaml
---

# EXP-082: diffusion metric reliability on-box

Date created: 2026-07-15
Status: planned (DISPATCH-GATED — Phase 3 of `plan-diffusion-domain-expansion-2026-07-15`;
blocked on the Phase 2 image-core e2e gate and the eval scorer weights being cached. **Runs
FIRST in the diffusion GPU e2e batch order** — it is deliberately cheap and its output is the
power analysis that tells EXP-080 / EXP-081 / every later diffusion finding which CI-
separations are real and how many seeds a comparison actually needs.)
Pre-registered: this commit.

## Question

Before the lab hangs any finding on a diffusion metric, two reliability questions must be
answered on *this* card with *these* scorers (survey `evaluation.md`, seed-sensitivity +
CMMD-not-FID):

1. **Is a single-seed model comparison just noise?** How large is the between-seed variance
   of per-image `vqascore` / `hpsv2` relative to the mean gap between two real models — i.e.
   at what N do model-vs-model differences become distinguishable from seed jitter?
2. **Is CMMD stable at the sample sizes this box produces**, in the regime where FID-style
   small-sample estimates rank-reverse (Jayasumana et al., "Rethinking FID", CVPR 2024)?

This is the **power-analysis substrate** for the whole diffusion EXP family: it converts the
ADR-004 "N≥8 seeds" floor from a convention into a *measured* requirement, and it validates
the choice of CMMD (the only distributional metric in the package — `cmmd.py` has no FID path
by design) over FID for a small-sample local lab.

## Method

### Tier declaration (ADR-035 — REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | n/a — primary_layer IS local. The metrics under test are computed on-box (Qwen2.5-VL-3B for `vqascore`, CLIP-L/14-336 for `cmmd`) over images generated on the 12 GB card; the reliability question is intrinsically about on-box measurement. No cloud arm. |
| **rationale_for_not_L2** | n/a — primary_layer is not `frontier`/`cloud`. |

### Design — the two models are instruments, not subjects

This EXP does **not** rank models; it measures the *metrics*. Two deliberately-different
generators supply the image distributions:

| model | layer | quant | role |
|---|---|---|---|
| Z-Image-Turbo 6B | local | fp8/GGUF | high-quality generator (one end of the gap) |
| SDXL-base 1.0 | local | fp16 | baseline generator (other end of the gap) |

Two models with a plausibly-real quality gap is exactly what H1 needs: a *known* mean gap to
compare against the seed-jitter noise floor.

### Suite / tasks

- Suite: **`lab-internal-100-v1`** (`INTERNAL_SUITE`, `lab.tasks.diffusion`, 100 prompts) —
  breadth over prompt styles, so the variance decomposition sees real prompt-to-prompt
  structure. Deterministic content-stable prompt ids.
- Resolution 1024×1024 (matches EXP-080 so the variance numbers transfer directly to that
  EXP's CI interpretation).

### Metrics + exact scorers (two-axis + distributional)

Per-image scoring via `TwoAxisSuite` (alignment + preference enforced); distributional via
the standalone CMMD scorer:

| metric | scorer / version | axis | use in this EXP |
|---|---|---|---|
| `vqascore` | `VQAScoreScorer` v`1.0-qwen2.5-vl-3b` | alignment | variance decomposition + CI-vs-N |
| `hpsv2` | `HPSv2Scorer` v`2.1` | preference | variance decomposition + CI-vs-N |
| `cmmd` | `CMMDScorer` v`1.0` (CLIP-L/14-336, σ=10, scale=1000) | distributional | subsample ranking-stability (H2) |

### Matrix

- 2 models × **100 prompts** × **N=16 seeds** = **3,200 images** total (1,600 per model).
  The **16-seed** depth (double the ADR-004 floor) is the whole point — you cannot estimate
  the between-seed variance component or draw a CI-width-vs-N curve out to N=16 without
  generating to N=16.
- Seeds `{0..15}` shared across models. Config: `conf/sweep/exp-082-metric-reliability.yaml`,
  slug `EXP-082-METRIC-RELIABILITY`. Cheap relative to EXP-080/081: no critique loop, no
  best-of-N — one image per (model, prompt, seed), scored once.

### Analysis plan (the deliverable IS the analysis)

1. **Variance decomposition (H1).** For each per-image metric (`vqascore`, `hpsv2`), fit a
   random-effects decomposition of the 3,200 scores into components: **σ²_model** (the signal
   of interest), **σ²_prompt** (prompt difficulty), **σ²_seed** (between-seed jitter within a
   prompt×model cell), and residual. Report each component + the **σ_seed vs the |model mean
   gap|** comparison. The headline noise statistic is: *how often does a single random seed
   flip the Z-Image-vs-SDXL ordering on a given prompt* (the empirical single-seed
   false-ordering rate).
2. **CI-width-vs-N curves.** For each metric, subsample N ∈ {1,2,4,8,16} seeds (bootstrap over
   the seed axis, 1000 resamples), and plot the **95% bootstrap CI width of the model mean gap
   vs N**. This curve is the power-analysis artifact every later diffusion EXP reads to justify
   its N. Report the N at which the model-gap CI excludes 0.
3. **CMMD subsample ranking stability (H2).** Compute `cmmd` for each model against the pinned
   reference distribution, on **B=1000 bootstrap subsamples of n=800 images**. With a 2-model
   comparison the "ranking" is a single pairwise ordering, so Kendall τ reduces to a
   **sign-concordance statistic**: τ = 2·(fraction of subsamples preserving the Z-Image-vs-SDXL
   CMMD ordering) − 1. Report τ + the CMMD-estimate coefficient of variation across subsamples.
   *(This 2-model degeneracy is stated explicitly; a richer per-DiffCategory ranking — the 9
   `DiffCategory` buckets × 2 models = 18 items — is computed as an exploratory multi-item
   Kendall τ, but the gated statistic is the sign-concordance τ.)*
   - **CMMD reference distribution — PINNED:** CMMD compares generated embeddings to a fixed
     real-image reference set. This EXP pins a **2,000-image natural-photo reference set**
     (vendored to `~/.cache/huggingface-diffusion`, checksum-verified) as the common reference
     for both models. If no suitable paired reference can be vendored at dispatch, the
     **declared fallback** is relative CMMD (Z-Image set vs SDXL set as mutual reference),
     which measures estimate *stability* but not realism *ranking* — the gated H2 uses the
     fixed-reference primary; the fallback is reported as a labelled degradation. (Reference
     vendoring is a dispatch dependency below.)
4. **FID contrast (EXPLORATORY, external instrument, NOT a package capability).** To
   demonstrate the rank-reversal H2 alludes to, an **external** FID (`clean-fid` / `pytorch-fid`
   in the dispatch venv, **never** entering `lab.eval.scorers`) is computed at the same n=800
   subsamples. `cmmd.py` deliberately ships no FID path (ADR: never a bare FID <10k); this
   contrast exists only to show FID's instability against CMMD's stability and is labelled
   throughout as a non-shipped comparison instrument.

### Reliability discipline (ADR-004)

- **N = 16 seeds** (> the ADR-004 floor of 8 — required to estimate the seed variance
  component and extend the CI-vs-N curve; this is the written justification for N=16).
- **95% bootstrap CIs** (1000 resamples) on every variance component, the model-gap at each N,
  the sign-concordance τ, and the CMMD CV.
- **pass^k — N/A (written justification).** This EXP has **no binary success metric**: the
  outputs are variance components, CI-width curves, and ranking-stability coefficients. pass^k
  is meaningless for a metric-reliability study; the ADR-004 reliability discipline is
  discharged by the bootstrap CIs on the variance/stability statistics themselves. This is the
  required justification for the absence of pass^k.

## Hypothesis

- **H1 — single-seed model comparisons are noise (HEADLINE).** The between-seed standard
  deviation σ_seed of per-image `vqascore` (and `hpsv2`) **exceeds the |model mean gap|**
  between Z-Image-Turbo and SDXL-base, such that at **N < 8** seeds the model-gap 95% CI
  **includes 0** (the two models are statistically indistinguishable), while at **N = 8** it
  excludes 0.
  **H1 GATE:** (a) σ_seed ≥ |model mean gap| for `vqascore` on the per-image scale; AND (b) the
  model-gap 95% bootstrap CI includes 0 at N ∈ {1,2,4} and excludes 0 at N = 8. Passing H1
  *validates the ADR-004 N≥8 floor as measured, not assumed*; failing it (gap already
  CI-separated at N=1) would mean single-seed comparisons are fine for these metrics — an
  equally publishable, floor-relaxing result.
- **H2 — CMMD is stable at n=800.** The CMMD sign-concordance Kendall τ across B=1000
  bootstrap subsamples of n=800 is **≥ 0.90** (≥95% of subsamples preserve the model ordering),
  AND the CMMD-estimate coefficient of variation across subsamples is **≤ 0.10**.
  **H2 GATE:** sign-concordance τ ≥ 0.90 AND CMMD CV ≤ 0.10 at n=800.
- **H3 — FID is NOT stable at n=800 (EXPLORATORY contrast, external instrument).** The external
  FID's sign-concordance τ at n=800 is materially below CMMD's (target: FID τ < 0.90 while CMMD
  τ ≥ 0.90), demonstrating the rank-reversal that motivates the no-bare-FID rule. Reported as
  supporting evidence; **not gated** (external non-shipped instrument), and null here (FID also
  stable) simply weakens the contrast without touching H2.

2 gated + 1 exploratory — under the >10 threshold, no BH-FDR/multiplicity control owed.

## Contamination posture

**Not FT — contamination probe N/A** (no model is trained here; the 2026-06-17 FT amendment
does not bind — generation-eval only). Additionally, this EXP measures *metric properties*, not
model capability, so benchmark-contamination of the underlying prompt set is irrelevant to its
claims (variance/stability statistics are invariant to whether a prompt was in a pretraining
mix). No perturbed-twin probe owed.

## Success / failure criteria

- **CONFIRMED (the floor is validated):** H1 ∧ H2 pass. The ADR-004 N≥8 floor is measured-
  justified for diffusion metrics, CMMD is validated as the small-sample distributional metric,
  and the CI-vs-N curves become the power-analysis reference for EXP-080/081 and all later
  diffusion findings. This is the intended outcome and the reason it runs first.
- **H1 fails (single-seed already separates):** these perceptual metrics are lower-variance
  than feared; the N≥8 floor is conservative for them — a floor-relaxing finding (still run
  N≥8 for consistency, but note the headroom).
- **H2 fails (CMMD unstable at n=800):** even CMMD needs more than 800 samples on this box → a
  sample-size requirement finding that constrains every distributional claim; distributional
  metrics get an explicit minimum-n before any realism ranking is trusted.

## Kill criteria

- **Scorer weights absent** (Qwen2.5-VL-3B / HPSv2 / CLIP-L-14-336) → halt before GPU time
  (hard dispatch dep).
- **CMMD reference set unavailable AND fallback undesired** → halt and resolve the reference
  decision; do not silently run the relative-CMMD fallback without labelling it.
- **Generator determinism failure** (shared-seed images not reproducible) → the seed-variance
  decomposition is void → halt, fix determinism (Phase-2 gate).
- **Wall-clock > 2× estimate** (card-time ~3–5 h for 3,200 single generations + scoring — the
  cheapest of the three diffusion EXPs; wall-clock still unbounded under contention).

## GPU budget + queueing honesty (ADR-076)

- Card-time ~3–5 h (3,200 generations, one image per cell — no loops, no BoN — plus per-image
  `vqascore`/`hpsv2` and the batched CMMD embedding pass). **The cheapest diffusion EXP**,
  which is why it runs first: it de-risks the expensive ones for a small card cost.
- Yielding tenant, priority tier (3) phase-gate e2e; wall-clock spans windows. `gpu_lease` +
  `wait_for_gpu_free()`; single-model-resident; detached mem-capped `systemd-run`; process-
  per-job; orphan `podman ps` after any kill.

## Trust lifecycle (ADR-008)

Runs enter `raw` → `validity_passed` on clean completion + analysis re-run from the frozen
trace. Trust ceiling `validity_passed` — but note this EXP's *purpose* is to calibrate the
trust of *other* diffusion EXPs: its CI-vs-N curves are what let a later finding claim its
model gap is real. It is meta-reliability, not a model claim, so it does not seek `verified`.

## Scoreboard contribution (ADR-009)

**No model row.** This EXP contributes a **methodology artifact** — the diffusion power-analysis
table (variance components + CI-vs-N curves + CMMD stability) — referenced by every later
diffusion scoreboard row to justify its N and its CI interpretation. It is cited, not scored.

## Persistence + dispatch invariants

- Sweep under `ExpRun` (incremental per-image trace, checkpoint, MLflow run). Driver
  `scripts/exp082_metric_reliability.py` (Phase-3b, NOT authored here), dispatched via
  `systemd-run` under `.venv-diffusion`.
- **No agent tool surface** → ADR-039 containerization N/A (pure inference + scoring).

## Dispatch dependencies (must clear before sweep dispatch)

1. Pre-reg committed + registered (`lab exp register`, slug `EXP-082-METRIC-RELIABILITY`) —
   orchestrator owns it.
2. **Phase 2 image-core e2e GREEN** for Z-Image-Turbo + SDXL-base (deterministic fixed-seed
   generation).
3. **Scorer weights cached**: Qwen2.5-VL-3B (`vqascore`), `xswu/HPSv2` (`hpsv2`), and
   **CLIP-L/14-336** (`cmmd` — flagged needs-download in the scorer inventory, not in either
   on-box cache today).
4. **CMMD reference set vendored**: a 2,000-image natural-photo reference set checksum-verified
   in `~/.cache/huggingface-diffusion` (or the relative-CMMD fallback explicitly chosen +
   labelled).
5. External FID tool (`clean-fid` / `pytorch-fid`) installed in `.venv-diffusion` for the H3
   contrast (isolated from `lab.eval.scorers`).
6. Driver + sweep YAML authored (Phase-3b) and gate-green on CPU (the variance-decomposition +
   bootstrap analysis is unit-testable on synthetic scores) before any GPU submit.
7. **First GPU e2e batch slot** — this EXP precedes EXP-080 and EXP-081.

## Out of scope

- Ranking models (that is EXP-080) — the two models here are variance instruments.
- Video / audio metric reliability (VBench, CLAP/FAD) — Phase-5 territory.
- A production FID path in `lab.eval.scorers` — deliberately never built (the H3 contrast is
  external and non-shipped).
- `verified`-tier promotion (meta-reliability, not a model claim).

## Reproduction

```bash
lab exp register docs/exp/EXP-082-diffusion-metric-reliability.md --slug EXP-082-METRIC-RELIABILITY
# Phase-3b driver (NOT in this commit), detached under .venv-diffusion:
systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect --unit exp082-reliability \
  /data/lab/code/.venv-diffusion/bin/python scripts/exp082_metric_reliability.py \
  --config conf/sweep/exp-082-metric-reliability.yaml
lab analyze report EXP-082-METRIC-RELIABILITY
```

## Followups gated on this result

- H1 pass → the measured CI-vs-N curves are wired into EXP-080/081 analysis as the power
  reference; the ADR-004 N≥8 floor gets a measured citation for diffusion.
- H2 fail → a minimum-n-for-CMMD finding constraining every distributional diffusion claim.
- The power-analysis table is a standing artifact cited by every future diffusion finding's
  reliability section.
