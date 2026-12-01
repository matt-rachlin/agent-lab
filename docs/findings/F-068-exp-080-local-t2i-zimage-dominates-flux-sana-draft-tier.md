---
doc_id: f-068-exp-080-local-t2i-zimage-dominates-flux-sana-draft-tier
title: >-
  F-068: EXP-080 (local text-to-image baseline, on-box L1, 4 models x 100
  prompts x 8 seeds @ 1024^2) — over the FULL 3,191/3,200-cell merged design the
  measured quality x latency x VRAM Pareto frontier is {sana-sprint-1.6b,
  z-image-turbo}. z-image-turbo is the alignment LEADER (aligned_pass@1 0.971,
  vqascore 0.925 [0.901,0.945]) and Pareto-DOMINATES flux1-dev-gguf-q5 on all
  three axes (better alignment, ~2.5x faster, 3.4 GB less VRAM); sana-sprint
  MATCHES flux on alignment (vqascore CI-overlapping) at ~12x less compute
  (4.7 vs 59.6 s/image) and half the VRAM (6.1 vs 11.5 GB), so it is the
  sub-5s draft tier. flux1-dev-gguf-q5 and sdxl-base are both DOMINATED. FLUX
  arm is GGUF-Q5, NOT the pre-registered nunchaku INT4 (unloadable, no sm_86
  wheel) — no like-for-like FLUX-INT4 datapoint exists. Numbers from
  summary-merged.json (3,191 cells), NOT the 1,633-cell resume-tail summary.json.
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-21'
last_updated: '2026-07-21'
last_verified: '2026-07-21'
trust_level: raw
importance: 7
confidence: medium
experiment_slug: EXP-080-LOCAL-T2I-BASELINE
run_ids:
- exprun-a261c735b426
- exprun-da59de58327b
- exprun-cdd6237146db
- exprun-e49f0c68bc24
- exprun-66c566f0a732
tags:
- lab
- finding
- diffusion
- t2i
- baseline
- pareto
- vram
- latency
- two-axis
- aligned-pass-k
- vqascore
- hpsv2
- zimage-turbo
- sana-sprint
- flux-gguf-q5
- sdxl-base
- flux-dominated
- sana-draft-tier
- flux-arm-substituted
- resume-merge
- l1-local
- adr-004
- adr-008
- adr-035
- deviation-2026-07-15
- campaign-diffusion-2026-07-15
- exp-080
depends_on:
- kind: doc
  target: exp-080-local-t2i-baseline
- kind: doc
  target: f-067-exp-082-diffusion-metric-noise-floor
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
  target: adr-076-diffusion-gpu-sharing-placement
- kind: code
  target: scripts/exp080_t2i_baseline.py
- kind: code
  target: scripts/remerge_summary.py
- kind: code
  target: conf/sweep/exp-080-t2i-baseline.yaml
- kind: code
  target: packages/lab-eval/src/lab/eval/scorers/diffusion/suite.py
- kind: code
  target: packages/lab-eval/src/lab/tasks/diffusion.py
- kind: artifact
  target: analysis/exp-080/summary-merged.json
---

# F-068: EXP-080 local text-to-image baseline (full-design, merged)

> The authoritative numbers throughout come from
> `analysis/exp-080/summary-merged.json` (full 3,191/3,200-cell design, produced by
> `scripts/remerge_summary.py --exp exp-080`), **not** the driver's auto
> `analysis/exp-080/summary.json`, which covers only the **1,633-cell final resume
> tail** and shows z-image-turbo as `n/a` (its cells were already complete before
> the last invocation and skipped on resume). Reading the partial would wrongly
> crown FLUX-GGUF-Q5 as the alignment leader — the same partial-summary trap that
> reversed F-067. The merged design shows z-image-turbo is the alignment leader.

Date: 2026-07-21
Source: EXP-080 (`docs/exp/EXP-080-local-t2i-baseline.md`), pre-registered at commit
(ADR-004: commit = pre-registration). The run completed via **RESUME across multiple
`systemd-run` invocations** (Jul 15 -> Jul 21) under `.venv-diffusion`; the
authoritative verdict is the **re-merge** over the full deduped ExpRun trace set
(`scripts/remerge_summary.py --exp exp-080`), giving `n_scored=3191, n_failed=9`
over the 4x100x8 = 3,200-cell design. This finding cites
`analysis/exp-080/summary-merged.json`.

## TL;DR — z-image-turbo dominates FLUX; sana-sprint is the sub-5s draft tier

Over the full 3,191/3,200-cell merged design, the measured quality (aligned_pass@k /
vqascore) x latency (s/image) x VRAM Pareto frontier at 1024^2 on the 3080 Ti is
**{sana-sprint-1.6b, z-image-turbo}** — and **flux1-dev-gguf-q5 and sdxl-base are
both dominated**. z-image-turbo is the **alignment leader** (aligned_pass@1 0.971,
vqascore 0.925 [0.901, 0.945]) and Pareto-**dominates** flux1-dev-gguf-q5 on **all
three axes**: higher alignment (CI-separated above FLUX's 0.848 [0.808, 0.881]),
~2.5x faster (23.4 vs 59.6 s/image), and 3.4 GB less peak VRAM (8.1 vs 11.5 GB, the
latter near the 12 GB wall). Separately, **sana-sprint matches FLUX on alignment**
(vqascore 0.816 [0.776, 0.854], CI-overlapping FLUX's 0.848; aligned_pass@1 0.87 vs
0.888) at **~12x less compute** (4.70 vs 59.57 s/image) and **half the VRAM** (6.1
vs 11.5 GB) — so the "hero" model buys nothing over a sub-5s draft model here. For
agent-in-the-loop generation on this box the deployable economy is a two-tier stack:
**sana-sprint as the fast default draft tier + z-image-turbo as the best-quality
escalation tier**; **flux1-dev-gguf-q5 is not worth its near-VRAM-wall cost** and
should not be the escalation tier. Note the FLUX arm is GGUF-Q5, **not** the
pre-registered nunchaku INT4 (unloadable on this card) — see §Deviation.

## Headline numbers (full merged design: 3,191/3,200 scored, 9 failed)

From `analysis/exp-080/summary-merged.json`. `s/image` is **batched** (block
wall-clock / seeds-in-block, one model load amortized over the 8-seed block;
`gen-only` excludes the load) — not comparable to one-image-per-process figures.
VQAScore/HPSv2 points carry 95% bootstrap CIs (prompt-clustered).

| model | aligned_pass@1 | @4 | @8 | vqascore (95% CI) | hpsv2 | s/image (batched) | peak VRAM max / mean (MB) | scored |
|---|---|---|---|---|---|---|---|---|
| **z-image-turbo** | **0.971** | 0.929 | 0.890 | **0.925 [0.901, 0.945]** | 0.303 | 23.36 [23.35, 23.38] | 8135 / 8120 | 799 |
| **flux1-dev-gguf-q5** | 0.888 | 0.772 | 0.727 | 0.848 [0.808, 0.881] | 0.304 | **59.57 [59.09, 60.13]** | **11504 / 10353** | 792 |
| **sana-sprint-1.6b** | 0.870 | 0.728 | 0.650 | 0.816 [0.776, 0.854] | 0.302 | **4.70 [4.69, 4.70]** | **6064 / 6061** | 800 |
| **sdxl-base** | 0.784 | 0.565 | 0.480 | 0.740 [0.693, 0.786] | 0.285 | 10.69 [10.47, 10.92] | 11256 / 6325 | 800 |

Secondary preference readouts (not gating axes): pickscore z 23.22 / flux 23.33 /
sana 23.12 / sdxl 22.70; aesthetic_v2.5 all in 5.94–6.19 (sdxl 6.17, flux 6.19,
sana 6.15, z-image 5.94). On the fixed **hpsv2** preference axis z-image, FLUX, and
sana are effectively tied (0.302–0.304); only sdxl-base is CI-separated below.

## Ranking on each axis

- **Alignment (aligned_pass@1 / vqascore, higher better):**
  z-image-turbo (0.971 / 0.925) > flux1-dev-gguf-q5 (0.888 / 0.848) > sana-sprint
  (0.870 / 0.816) > sdxl-base (0.784 / 0.740). z-image's vqascore CI [0.901, 0.945]
  is **CI-separated above** all three rivals; sana and FLUX are **CI-overlapping**
  on vqascore (sana [0.776, 0.854] vs FLUX [0.808, 0.881]).
- **Latency (s/image, lower better):** sana-sprint (4.70) < sdxl-base (10.69) <
  z-image-turbo (23.36) < flux1-dev-gguf-q5 (59.57). All four CI-separated. Note
  z-image is **slower than sdxl** — it is a mid-latency quality tier, not a fast tier.
- **Peak VRAM (max, lower better):** sana-sprint (6064) < z-image-turbo (8135) <
  sdxl-base (11256) < flux1-dev-gguf-q5 (11504). FLUX and SDXL both spike within
  ~1 GB of the 12,288 MB wall; sana and z-image sit with comfortable headroom.

### Pareto frontier = {sana-sprint, z-image-turbo}

- **z-image-turbo** — best alignment; nothing beats it on the alignment axis → on frontier.
- **sana-sprint** — fastest and lowest VRAM; nothing beats it on speed or VRAM → on frontier.
- **flux1-dev-gguf-q5** — **DOMINATED**: z-image-turbo beats it on alignment
  (CI-separated), speed (CI-separated, ~2.5x), and VRAM (3.4 GB lower). The hero
  arm loses on every axis to z-image.
- **sdxl-base** — **DOMINATED**: sana-sprint beats it on speed (CI-separated, ~2.3x)
  and VRAM (5 GB lower), and is not worse on alignment (higher point, CIs marginally
  overlap at 0.776–0.786). sdxl's near-wall 11.3 GB VRAM spike buys nothing.

## Hypotheses & verdicts (pre-registered), recomputed over the full merged design

| H | Gate | Result (full design) | Verdict |
|---|---|---|---|
| **H1** — Z-Image Pareto-dominates EACH rival on >=2/3 axes (non-overlapping CIs), loses 0 axes | vs FLUX: wins all 3 (dominates). vs SDXL: wins alignment, **loses speed** (23.4 > 10.7, CI-sep). vs sana: wins alignment, **loses speed AND VRAM** | **PARTIAL / FAILS as written** — z-image dominates FLUX but NOT the faster sana/sdxl (it trades latency+VRAM for alignment). This is the pre-reg's named PARTIAL branch: daily-driver pick is **workload-conditional**, not universal. |
| **H2** — quality floor: vqascore mean >=0.60, CI-lo >=0.55, hpsv2 not CI-below sdxl | vqascore 0.925, CI-lo 0.901; hpsv2 0.303 > sdxl 0.285 | **PASS** — z-image clears the floor by a wide margin and is in fact the alignment leader; no preference collapse. |
| **H3** — latency tiering sana < z-image < {sdxl, flux}, CIs separated | measured order sana(4.7) < **sdxl(10.7) < z-image(23.4)** < flux(59.6) | **FAILS** — z-image is **slower than sdxl**, not faster. The predicted "fast daily tier" for z-image is wrong; the fast tiers are sana + sdxl, z-image is mid-latency. |
| **H4** — every model peak_vram_mb < 12,288 (measured VRAM table) | all four fit (max 11,504 FLUX-GGUF); INT4 arm never ran | **PARTIAL** — measured VRAM table delivered, all arms fit. **FLUX-INT4 fit UNRESOLVED** (GGUF substituted; §Deviation), not falsified. |

Net: the pre-registered CONFIRMED branch (H1 ^ H2 -> "Z-Image is the universal daily
driver") **does not hold**; the **PARTIAL** branch does — Z-Image is the quality
anchor, sana the speed tier, and the pick is workload-conditional. The surprises vs
the pre-reg priors: (a) z-image is the *alignment* leader (not just the knee), and
(b) z-image is *slower than sdxl*, contradicting the extrapolated 3090/4090 latency
priors this EXP existed to replace.

## What this means for the diffusion track (load-bearing)

1. **z-image-turbo Pareto-dominates flux1-dev-gguf-q5 on all three axes.** Better
   alignment (vqascore 0.925 [0.901,0.945] CI-separated above FLUX's 0.848
   [0.808,0.881]; aligned_pass@1 0.971 vs 0.888), ~2.5x faster (23.4 vs 59.6
   s/image), 3.4 GB less peak VRAM (8.1 vs 11.5 GB). The "hero-image quality anchor"
   FLUX-GGUF-Q5 is worse than z-image on every measured axis on this box.
2. **sana-sprint matches FLUX-GGUF-Q5 on alignment at ~12x less compute and half
   the VRAM.** sana vqascore 0.816 [0.776,0.854] CI-overlaps FLUX's 0.848
   [0.808,0.881]; aligned_pass@1 0.87 vs 0.888. sana runs at 4.70 vs 59.57 s/image
   (12.7x) and 6.1 vs 11.5 GB peak. For agent-in-the-loop generation the sub-5s draft
   model gives you FLUX-class alignment for ~1/12th the wall-clock and half the VRAM.
3. **The deployable T2I economy on this box is a two-tier stack:** sana-sprint (fast
   default draft, 4.7 s / 6 GB) + z-image-turbo (best-quality escalation, 23 s /
   8 GB). **flux1-dev-gguf-q5 is dominated — drop it as the escalation tier**; its
   near-12-GB VRAM spike and 60 s/image buy *worse* alignment than z-image. sdxl-base
   is likewise dominated and not the default.
4. **Any FLUX-INT4 claim remains UNTESTED** (§Deviation). The measured FLUX numbers
   here are for GGUF-Q5_K_S, a different quantization; they must never be reported as,
   or compared to literature for, FLUX-nunchaku-INT4.

## Deviation 2026-07-15 — FLUX arm is GGUF-Q5_K_S, not the pre-registered nunchaku INT4

Pre-registered hero arm was **FLUX.1-dev nunchaku svdq-int4**. nunchaku publishes **no
wheel installable on this box** (checked 2026-07-15 across PyPI and both nunchaku
GitHub orgs — no sm_86 / py3.12 / torch 2.9 asset), so the INT4 weights have no
runtime and the arm is **unloadable**. Substituted with **`flux1-dev-gguf-q5`**
(FLUX.1-dev 12B as GGUF Q5_K_S, `city96/FLUX.1-dev-gguf` `3c60ac65`) — the fallback
the pre-registration itself named (plan §7 / H4-fail branch). Landed in commit
`890f08c5`. Consequences carried into this finding:

- **GGUF-Q5 != INT4-SVDQuant** — different quant algorithm, bit width, and kernels.
  It is a **different datapoint**, not a like-for-like FLUX substitute.
- **Wherever a hypothesis said "FLUX.1-dev-INT4", read "FLUX.1-dev-GGUF-Q5_K_S".**
- **H4's INT4 fit verification never happened and cannot happen here** — it is
  **unresolved for INT4**, not falsified. The honest INT4 negative is a
  packaging/availability result: *nunchaku INT4 is not deployable on this box for
  lack of a wheel* — not the VRAM-fit finding H4 was written to produce.

## Tier (ADR-035)

`tier=local` (L1). All four subjects are local `diffusers_local` pipelines on the
RTX 3080 Ti at 1024^2; vqascore (Qwen2.5-VL-3B) and hpsv2 score on-box. No cloud
arm — a cloud T2I comparison is out of scope (plan §2.3). This finding grounds L1
local deployability only; it makes no claim about cloud/frontier T2I.

## Trust (ADR-008) — `raw`

Enters at **`raw`**, not `validity_passed`, on the merits:

- **Reproducible-in-principle, not yet independently re-derived.**
  `summary-merged.json` is regenerable GPU-free from the frozen `trace-*.jsonl` via
  the committed `scripts/remerge_summary.py --exp exp-080` — a strong validity signal
  — **but** that utility recomputes through the *driver's own aggregator*. No
  independent, from-scratch re-derivation of the pass@k / vqascore CIs from the raw
  traces (the concrete `raw -> validity_passed` step F-067 used) has been done in this
  pass. That is the blocker to promotion.
- **This finding reverses a stated framing** (FLUX was expected to be the alignment
  leader; the merged data shows z-image-turbo is, and FLUX is dominated). A framing
  reversal is exactly the case to hold at `raw` until an independent re-run confirms.
- **Pre-reg trust ceiling is `validity_passed`** anyway (no diffusion perceptual
  battery exists → never `verified`), and EXP-080's own §Trust says its numbers
  "cannot alone ground a finding above importance 5 without corroboration." The
  corroboration exists: **F-067 (EXP-082 metric power analysis)** establishes that
  suite-mean aggregate gaps of this size are CI-separable and that single per-image
  comparisons flip ~16% — the CI-separations cited here are aggregate suite-mean gaps
  over 100 prompts x 8 seeds, the regime F-067 certifies as detectable. That lifts the
  importance cap; it does not by itself lift trust to `validity_passed`.
- **No MLflow run / no scoreboard row.** ExpRun logged `mlflow not importable (No
  module named 'mlflow')` under `.venv-diffusion`, so there is no MLflow run id — only
  on-disk ExpRun artifacts (checkpoints + frozen `trace-*.jsonl`) and the merged
  summary. Per ADR-008 the validity bar is analysis reproducibility, not scoreboard
  presence.

**Blocker to `validity_passed`:** an independent from-scratch re-derivation of
aligned_pass@k + vqascore/hpsv2 CIs + the s/image and peak-VRAM aggregates directly
from the raw `analysis/exp-080/trace-*.jsonl` (deduped by (model, prompt, seed),
scoped to the 8-seed design), NOT importing the driver's aggregator — the F-067
precedent.

## Contamination check

**Not required / N/A.** EXP-080 trains no model — it measures image-generation
capability of four pretrained pipelines; there is no train/eval overlap surface. The
2026-06-17 FT contamination amendment binds FT EXPs only. `lab-internal-100-v1` is
lab-authored and unpublished, so prompt-set leakage into any pretraining is LOW by
construction, and the cross-model comparison (same prompts, seeds, scorers across all
four) is contamination-comparable to first order regardless.
`contamination_check: not-required`.

## Scoreboard (ADR-009)

Four `local`-tier T2I rows (one per model) keyed on
`(vqascore, hpsv2, s/image, peak_vram_mb)` with 95% CIs — the board's **first
perceptual-generation axis** — PENDING, at the honest `raw` trust label (no MLflow
run exists to auto-populate them; entry is manual/deferred). Does not enter any
verified-only view.

## Limitations

1. **FLUX arm is GGUF-Q5, not the pre-registered INT4** (§Deviation) — no
   like-for-like FLUX-INT4 datapoint; INT4 fit unresolved.
2. **`raw` trust** — reproducible via the re-merge utility but not independently
   re-derived from raw traces yet (§Trust).
3. **No MLflow / no scoreboard row** — file-based ExpRun evidence only.
4. **9 failed cells of 3,200** (FLUX 8, z-image 1) — 3,191 scored; per-model n
   (792–800) is uneven but each arm is well above the ADR-004 N>=8-seed x 100-prompt
   floor. FLUX's 792 (8 lost cells) slightly widens its CIs.
5. **s/image is batched (load amortized over the 8-seed block)** — the deployable
   single-image latency for a cold model load is higher; the batched figure reflects
   the intended agent-loop usage (generate a seed-block per prompt), not one image
   per process.
6. **Frozen decode surface** — each model runs one scheduler+step-count (z-image 8
   steps, sdxl 25, flux-gguf 24, sana 2). Step/quality trade-offs are EXP-D5's
   surface; these rankings hold at the frozen configs only.
7. **Perceptual metrics, single suite** — vqascore/hpsv2 on `lab-internal-100-v1`
   only; the compositional stress set (`geneval-compositional-v1`) is EXP-081's
   surface and may reorder the alignment leaders on harder binding cases.

## Recommendations

1. **Default the interactive/agent T2I loop to sana-sprint-1.6b** (fast draft tier,
   4.7 s / 6 GB, FLUX-class alignment) and **escalate to z-image-turbo** for
   best-quality finals (23 s / 8 GB, alignment leader). Wire z-image-turbo, not FLUX,
   as the quality tier.
2. **Retire flux1-dev-gguf-q5 as the escalation tier** on this box — it is dominated
   by z-image-turbo on all three axes and runs at the VRAM wall.
3. **Update plan §3 + the survey t2i-models/acceleration confidence labels** from
   "extrapolated / medium" to "measured" — and correct the extrapolated latency prior
   that put z-image faster than sdxl (measured: z-image is slower).
4. **Feed EXP-081** (compositional stress, fixes sdxl-base as generator) and **EXP-D5**
   (distillation tax) the frozen per-model baseline numbers here.
5. **Promote to `validity_passed`** via an independent from-scratch re-derivation from
   the raw traces (§Trust blocker).
6. **If FLUX-INT4 is ever wanted**, it needs a runtime that loads nunchaku svdq-int4
   on sm_86 — a packaging problem, out of scope here; the GGUF-Q5 numbers do not
   stand in for it.

## Followups (named, none committed)

1. **Independent re-derivation** of all headline stats from raw traces → `raw ->
   validity_passed`.
2. **EXP-081 compositional stress** on the frontier models (sana + z-image) to test
   whether the alignment ordering survives harder binding prompts.
3. **Cold-load single-image latency** measurement (the batched figure hides the
   model-load cost that a one-off agent call pays).
4. Flip EXP-080 doc status `planned -> done` and register the run in the DB
   experiments table.

## Source artifacts

- EXP: `docs/exp/EXP-080-local-t2i-baseline.md` (pre-reg = commit; §Deviation
  2026-07-15 for the FLUX-arm swap).
- Driver: `scripts/exp080_t2i_baseline.py` (under `.venv-diffusion`, detached
  `systemd-run`; resume path + GGUF-Q5 FLUX arm landed in commit `890f08c5`).
- Re-merge utility: `scripts/remerge_summary.py` — recomputes the summary over the
  full deduped trace set; this is why the numbers are trustworthy across the resumed
  invocations.
- Config: `conf/sweep/exp-080-t2i-baseline.yaml` (+ per-model YAMLs).
- Suite: `lab-internal-100-v1` (`INTERNAL_SUITE`, `lab.tasks.diffusion`, 100
  prompts); scorers `VQAScoreScorer` v1.0-qwen2.5-vl-3b (alignment),
  `HPSv2Scorer` v2.1 (preference); aligned_pass@k = fraction of images with
  vqascore >= 0.5 over the 8 seeds.
- ExpRun runs-of-record (resume chain): `a261c735b426` (final, 2026-07-21),
  `da59de58327b` (2026-07-21), `cdd6237146db` (2026-07-20), plus Jul-15 partials
  `e49f0c68bc24` / `66c566f0a732`. Full design merged across all
  `analysis/exp-080/trace-*.jsonl`; checkpoints `checkpoint-*.json`.
- **Authoritative numbers: `analysis/exp-080/summary-merged.json`** (full design,
  n_scored=3191, n_failed=9). The driver's `analysis/exp-080/summary.json` (1,633-cell
  resume tail, z-image shown `n/a`) is SUPERSEDED and retained only for the record.
- **MLflow: NONE** — ExpRun logged `mlflow not importable`. No MLflow run id exists.
- Corroborating power analysis: **F-067** (`docs/findings/F-067-exp-082-diffusion-metric-noise-floor.md`)
  — aggregate suite-mean gaps of this size are CI-separable; single per-image
  comparisons flip ~16%.
- Cross-links: diffusion plan `plan-diffusion-domain-expansion-2026-07-15`;
  `docs/adr/ADR-004-*` (N>=8 floor), `ADR-008-*` (trust ladder), `ADR-035-*`
  (tier=local), `ADR-076-*` (GPU placement / peak-VRAM rule).
</content>
</invoke>
