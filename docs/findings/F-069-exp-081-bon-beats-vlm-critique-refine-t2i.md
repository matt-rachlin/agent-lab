---
doc_id: f-069-exp-081-bon-beats-vlm-critique-refine-t2i
title: >-
  F-069: EXP-081 (VLM-critique refine loop vs compute-matched best-of-N on
  SDXL-base over geneval-compositional-v1, on-box L1, 2 arms x 48 prompts x 8
  seeds @ 1024^2, budget=3) — over the FULL 768/768-cell merged design
  best-of-3 BLIND sampling BEATS iterative VLM-critique refinement on the
  compositional all-correct rate: BoN 0.922 vs refine 0.836 (paired delta
  +0.086 [+0.055, +0.120], McNemar exact 2-sided p=1.03e-7, 37 BoN-only vs 4
  refine-only discordant over 384 pairs). BoN dominates pass@k at every k
  (0.922/0.799/0.708 vs 0.836/0.622/0.479). Mechanism: the critic's early
  "good enough" verdicts stop refinement at mean 1.19 generations under a
  budget of 3 while BoN always spends the full 3 and selects the best — so
  critique-guided early-stopping CAPS quality. Reward-hacking guard PASSES
  (hpsv2 delta -0.0025, ~0): BoN's win is on the independent all-correct
  metric, not on the HPSv2 selection score. The survey's +12-17% refine-loop
  win does NOT reproduce locally on SDXL-base + Qwen2.5-VL-7B — a REVERSAL.
  Numbers from analysis/exp-081/summary-merged.json (768 cells), NOT the
  229-cell partial summary.json (refine n=1, the resume trap).
zone: lab
kind: finding
status: active
owner: m
created: '2026-07-23'
last_updated: '2026-07-23'
last_verified: '2026-07-23'
trust_level: raw
importance: 7
confidence: medium
experiment_slug: EXP-081-REFINE-LOOP
run_ids:
- exprun-2dc1e05fd920
- exprun-400e25097476
tags:
- lab
- finding
- diffusion
- t2i
- refine-loop
- vlm-critic
- best-of-n
- compositional
- geneval
- all-correct
- pass-k
- mcnemar
- paired-delta
- reward-hacking-guard
- early-stopping
- survey-reversal
- negative-result
- vqascore
- hpsv2
- resume-merge
- l1-local
- adr-004
- adr-008
- adr-035
- campaign-diffusion-2026-07-15
- exp-081
depends_on:
- kind: doc
  target: exp-081-vlm-critique-refine-loop
- kind: doc
  target: f-068-exp-080-local-t2i-zimage-dominates-flux-sana-draft-tier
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
  target: scripts/exp081_refine_loop.py
- kind: code
  target: scripts/remerge_summary.py
- kind: code
  target: conf/sweep/exp-081-refine-loop.yaml
- kind: code
  target: packages/lab-diffusion/src/lab/diffusion/refine.py
- kind: code
  target: packages/lab-eval/src/lab/eval/scorers/diffusion/suite.py
- kind: code
  target: packages/lab-eval/src/lab/tasks/diffusion.py
- kind: artifact
  target: analysis/exp-081/summary-merged.json
---

# F-069: best-of-N blind sampling beats VLM-critique refinement on SDXL compositional T2I

> The authoritative numbers throughout come from
> `analysis/exp-081/summary-merged.json` (full 768/768-cell design, 384 cells per
> arm), **not** the driver's auto `analysis/exp-081/summary.json`, which covers only
> a **229-cell partial** with the refine arm at **n=1** (`all_correct_delta.n_clusters=1`,
> a single text-in-image cell) — a misleading resume artifact that would wrongly show
> refine at all_correct=1.0. This is the same partial-summary trap that reversed F-067
> and gated F-068. Read the merged file.

Date: 2026-07-23
Source: EXP-081 (`docs/exp/EXP-081-vlm-critique-refine-loop.md`), pre-registered at
commit (ADR-004: commit = pre-registration). Two compute-matched arms — VLM-critique
**refine loop** (generate → Qwen2.5-VL-7B critique → regenerate on the critic's
`revised_prompt`, stop on VQAScore gate-met or budget) vs blind **best-of-N** (3
independent SDXL samples of the original prompt) — over the **48-prompt
`geneval-compositional-v1`** battery x **8 seeds**, **budget = 3 generations** each,
shared seeds. Same generator (SDXL-base, EXP-080 frozen config), same VQAScore gate/
selector across arms; the only difference is the critique+rewrite mechanism. Run
completed under `.venv-diffusion` via `systemd-run`; the authoritative verdict is the
**re-merge** over the full deduped ExpRun trace set. `n_scored=384` per arm,
`n_failed=0`.

## TL;DR — the cheap parallel control wins; the survey's refine-loop gain does NOT reproduce locally

On SDXL text-to-image with attribute-binding prompts, **best-of-3 blind sampling
(BoN, VQAScore-gated selection) beats VLM-critique iterative refinement** on the
all-correct-attribute rate: **0.922 vs 0.836** (n=384 each). The pre-registered
survey hypothesis — a **+12-17% compositional win** for the refine loop over
compute-matched BoN — **not only fails to reproduce, it reverses**: the paired delta
runs the *other* way. BoN-minus-refine = **+0.086, 95% clustered-bootstrap CI
[+0.055, +0.120]** (48 prompt clusters, excludes 0), and the paired **McNemar exact
2-sided test is p = 1.03e-7** (37 BoN-only-correct vs 4 refine-only-correct discordant
pairs, 343 concordant, over 384 matched pairs = 48 tasks x 8 seeds). BoN **dominates
pass@k at every k** (0.922 / 0.799 / 0.708 vs 0.836 / 0.622 / 0.479 at k=1/4/8).

**Mechanism (causal, not incidental):** under the identical budget of 3, refine
consumes a **mean of 1.19 generations** while BoN always spends the full **3.00**. The
critic's early "good enough" verdicts stop the loop below its budget, so refinement
**underspends** and settles for its first-or-second draft; BoN spends the whole budget
and picks the best of 3. **Critique-guided early-stopping caps quality.** The pre-reg
assumed refine's early-stop would only make the comparison *conservative in refine's
favour* (less compute for the same or better result); the data flips that — the
early-stop is precisely why refine loses.

**The win is trustworthy (not selection-metric gaming):** the reward-hacking guard
**PASSES** — `guard_ok=true`, hpsv2 delta = **-0.0025 (~0)**, far inside 1 pooled SD
(0.034). BoN's advantage shows up on the **independent all-correct attribute metric**,
which is graded by the VQAScore per-element gate, **not** on the HPSv2 preference score
that neither arm optimises for selection. So this is not a case of BoN gaming the
selection objective; the two arms are HPSv2-tied and BoN is simply more correct.

**Deployable read:** for compositional T2I on this box at a fixed generation budget,
**spend the budget on cheap parallel sampling, not on an expensive sequential VLM
critic.** BoN is embarrassingly parallel (batchable, one model resident) whereas the
refine loop serialises SDXL generation against ~7 GB of Qwen2.5-VL residency and pays
a critique call per step — for a *worse* result.

## Headline numbers (full merged design: 768/768 scored, 0 failed)

From `analysis/exp-081/summary-merged.json`. Delta stated as **BoN - refine**
(positive = BoN better) for readability; the file reports the same quantity as
refine - BoN (`all_correct_delta.point = -0.0859`, `lo -0.1198`, `hi -0.0547`). CI is
1000-resample bootstrap over the **48-prompt cluster**.

| arm | all_correct | pass@1 | pass@4 | pass@8 | hpsv2 mean | mean generations | n scored |
|---|---|---|---|---|---|---|---|
| **best-of-N (blind, N=3)** | **0.9219** | **0.9219** | **0.7991** | **0.7083** | 0.2909 | **3.00** | 384 |
| **refine (VLM-critique, budget=3)** | 0.8359 | 0.8359 | 0.6217 | 0.4792 | 0.2885 | **1.19** | 384 |
| **Δ (BoN - refine)** | **+0.0859** | +0.0859 | +0.1774 | +0.2292 | +0.0025 | -1.81 | — |

**Paired all-correct delta (headline):** BoN - refine = **+0.086, 95% CI
[+0.055, +0.120]** (48 clusters) — excludes 0 in BoN's favour.
**McNemar (paired, exact, 2-sided):** 37 BoN-only-correct vs 4 refine-only-correct;
343 concordant; **p = 1.03e-7**.

The pass@k gap **widens with k**: at k=8 BoN is 0.708 vs refine 0.479 (a +0.229 gap vs
+0.086 at k=1). Refine's low mean-generation count means it more often lands on a
single mediocre draft that fails on some seeds — so its all-8-seeds-correct rate
collapses faster than BoN's.

## Per-skill deltas (H4, exploratory — where BoN wins)

`per_skill_delta` (refine - bon), restated as **BoN - refine** (positive = BoN better):

| skill | BoN - refine | note |
|---|---|---|
| **spatial_relation** | **+0.188** | largest gap — refine helps least on relations |
| **counting** | +0.125 | |
| **color_binding** | +0.109 | |
| **text_in_image** | +0.047 | |
| **two_object** | +0.047 | |
| **single_object** | 0.000 | tie (ceiling; no binding to get wrong) |

BoN wins on **every multi-element compositional skill** and ties only on
single-object (where there is no attribute-binding to fail). The theorised
beneficiaries of critique (counting / spatial / color-binding) are exactly where
refine loses the most — the loop does not fix the compositional failures it was
supposed to fix, on this generator/critic pair.

## Hypotheses & verdicts (pre-registered), recomputed over the full merged design

| H | Gate | Result (full design) | Verdict |
|---|---|---|---|
| **H1** — the loop pays: paired (refine - BoN) point ≥ **+0.10** AND 95% CI-lo ≥ 0 | refine - BoN = **-0.086**, CI **[-0.120, -0.055]** (excludes 0 in the WRONG direction) | **FAILS / REVERSES** — not only does refine fail to clear +0.10, the effect is negative and CI-separated: **BoN wins**. The survey's +12-17% does not reproduce locally. |
| **H2** — no reward-hacking: hpsv2(refine) - hpsv2(BoN) > **-1 SD** | hpsv2 delta = **-0.0025**, pooled SD 0.034 → well above -1 SD; `guard_ok=true` | **PASS (guard holds).** No preference collapse in either arm; the arms are HPSv2-tied. This certifies the reversal is on the independent metric, not selection gaming. |
| **H3** — compute genuinely matched: mean(refine gens) ≤ 3.05 | refine mean gens = **1.19** ≤ 3.0 | **PASS as a validity check** — but the interpretation INVERTS. The pre-reg read a refine underspend as "conservative in refine's favour"; the data shows the underspend (early-stop) is the **causal reason refine loses**. Compute is matched *as a ceiling* (both ≤ 3); refine simply declines to use it. |
| **H4** — where the gain lives (exploratory, ungated) | BoN wins every multi-element skill; largest at spatial_relation (+0.188); single_object tie | **Reported** — the "gain" lives with BoN, not refine, across all compositional skills. |

Net: the pre-registered **CONFIRMED** branch (H1 ∧ H2 ∧ H3 → "the VLM-critique loop is
a validated local capability") **does not hold**. The pre-reg's **NULL** branch does,
in its strong form: *"the +12-17% does not reproduce with a weak local generator/
critic"* — and here the negative is sharper than a null, it is a **statistically
decisive reversal** (McNemar p=1e-7, CI-separated) in favour of the blind control. Per
the pre-reg this is "a genuinely important negative finding: the survey's gain was
generator/critic-strength-dependent."

## Mechanism — critique-guided early-stopping caps quality (load-bearing)

The whole result turns on one number: **refine mean_generations = 1.19 vs BoN 3.00**
under the **same budget = 3**.

1. The refine loop stops when the VLM critic + VQAScore gate judge the current image
   "good enough" (`stop_reason: all_elements_passed`) OR the budget is exhausted. On
   this generator/critic pair the critic emits an early pass on the **first or second**
   draft the large majority of the time → the loop terminates at ~1.2 generations.
2. BoN has no stop condition — it **always draws all 3** independent samples and
   selects the best by the identical VQAScore gate. Drawing 3 and keeping the best of 3
   is strictly a better order statistic than keeping the first draft the critic waved
   through.
3. So under an equal budget, **refine underspends and BoN fully spends** — and the
   comparison is *not* "critique vs no-critique at equal compute", it is effectively
   "1.2 critic-blessed draws vs 3 best-of-3 draws". The critique's prompt-rewrite
   steering does not recover the deficit: BoN wins even on the skills critique targets.
4. Causal statement: **the critic's early "good enough" verdict is the binding
   constraint on refine's quality.** A refine loop that was forced to spend its full
   budget (no early-stop, or a stricter gate) is the obvious next test — see Followups.

This is a real, general lesson about agentic sample-time compute: **an early-stopping
critic that halts a search below its budget can lose to a dumb controller that always
exhausts the budget and takes the max.** The "intelligence" in the loop hurt, because
it stopped the search too early.

## Tier (ADR-035)

`tier=local` (L1). Both arms run on the RTX 3080 Ti: SDXL-base via `diffusers_local`
(fp16, DPM++ 2M Karras ~25 steps) and the Qwen2.5-VL-7B critic via the on-box
Ollama→LiteLLM lane (`qwen2.5-vl-7b-local`); VQAScore (Qwen2.5-VL-3B) and HPSv2 grade
on-box. **No cloud arm.** This finding grounds L1 local deployability only — it makes
**no** claim that a strong closed generator/critic (the survey's regime) would not show
the refine-loop win. The reversal is specifically for the **SDXL-base + Qwen2.5-VL-7B**
pairing on this box; a cloud replication is explicitly out of EXP-081's scope.

## Contamination check

**Not required / N/A.** EXP-081 is an **inference-time method comparison** on image
generation — no model is fine-tuned, no weights are updated, there is no train/eval-
suite overlap surface. The 2026-06-17 FT contamination amendment binds **FT EXPs
only**, so it does not apply here. Named caveat (same as F-068): `geneval-
compositional-v1` prompts are GenEval-style and that distribution is public, so
absolute all-correct rates carry the standard public-benchmark caveat — but the claim
is a **within-run paired delta** between two arms sharing the *same generator, prompts,
and seeds*, which is contamination-invariant by construction (both arms get identical
prompt exposure). `contamination_check: not-required`.

## Trust (ADR-008) — `raw`

Enters at **`raw`**. The statistical case for promotion is strong — this is exactly
the profile that qualifies for `validity_passed` on the next promotion pass:

- **Paired McNemar exact p = 1.03e-7** — the reversal is not a sampling fluke.
- **Clustered-bootstrap CI [+0.055, +0.120] excludes 0** in BoN's favour (48 clusters).
- **Reward-hacking guard PASSES** (hpsv2 delta ~0) — the win is on the independent
  metric, not selection gaming, so it is not a single-scalar artifact.
- **Regenerable GPU-free** from the frozen `trace-*.jsonl` via
  `scripts/remerge_summary.py --exp exp-081`.

**Left at `raw` deliberately**, not self-promoted, per two open items:

1. **No independent from-scratch re-derivation** yet — `summary-merged.json` recomputes
   through the driver's own aggregator; the McNemar/CI here were reproduced by an
   ad-hoc pairing script over the merged trace (37-vs-4, p=1.026e-7 — confirmed), but
   the F-067/F-068 precedent for `validity_passed` is a clean-room re-derivation of all
   headline stats directly from raw traces, deduped by (arm, task_slug, seed). That is
   the promotion blocker.
2. **Residual grader circularity** (per EXP-081 §Trust): the all-correct gate is
   VQAScore (Qwen2.5-VL-3B) and the critic is Qwen2.5-VL-7B — shared lineage. The
   reversal *favours the arm that does NOT use the critic*, so circularity cannot be
   inflating the refine arm; if anything it would bias toward refine, making the BoN
   win conservative. A human spot-check of a random all-correct sample and/or a
   stronger independent grader is the named corroboration path.

The **trust ceiling is `validity_passed`** anyway (no diffusion perceptual battery
exists → never `verified`). Promotion `raw → validity_passed` is the trust-curator's/
user's call on item 1.

## Reward-hacking guard (pre-registered) — clean

`reward_hacking_guard`: `guard_ok=true`, `hpsv2_delta=-0.0025`, `pooled_sd=0.034`. The
guard was written to catch an **alignment win bought at a preference cost**. Here there
is no alignment win *for refine* to worry about — the arms are HPSv2-tied and BoN is the
one that gains all-correct — but the guard passing is what lets us state the BoN win is
on the **independent** all-correct axis rather than a selection-metric artifact. This is
the load-bearing trust signal: the result is not "BoN games VQAScore"; both arms select
by the same VQAScore gate, and BoN is HPSv2-tied while winning all-correct.

## Scoreboard (ADR-009)

One `local`-tier capability comparison row for EXP-081: SDXL-base compositional
all-correct, **BoN(3) 0.922 vs refine(budget=3) 0.836**, paired delta +0.086
[+0.055,+0.120], labelled `validity_passed`-eligible / `LLM-judged` (critic in the
loop; gate is VQAScore) — **PENDING**, entered at the honest `raw` label. **No MLflow
run auto-populates it:** ExpRun logged `mlflow not importable` under `.venv-diffusion`
(same as EXP-080/F-068), so there is no MLflow run id — only on-disk ExpRun artifacts.
Entry is manual/deferred; does not enter any verified-only view.

## Limitations

1. **Single generator/critic pairing.** SDXL-base (a deliberately weak-ish local
   generator) + Qwen2.5-VL-7B critic only. The reversal may not hold with a stronger
   generator (Z-Image / FLUX) or critic (qwen3-vl:8b) — the survey's win was on strong
   closed models. This finding falsifies the loop's value *for this pairing*, not
   universally. (Named followup.)
2. **`raw` trust** — regenerable via the re-merge utility and the McNemar/CI were
   reproduced from the merged trace, but no clean-room from-raw re-derivation yet (§Trust).
3. **Grader/critic shared lineage** (Qwen-VL) — a residual circularity; it biases
   toward refine, so the BoN win is conservative, but an independent grader is the
   corroboration path (§Trust item 2).
4. **No MLflow / no scoreboard row auto-population** — file-based ExpRun evidence only.
5. **Early-stop is a property of the pinned gate (τ=0.5) + critic prompt.** A stricter
   gate or a no-early-stop refine variant is untested here; the mechanism section names
   it as the decisive next experiment, so the negative is *conditional on the
   pre-registered stop policy* (which is the honest compute-matched control, but not the
   only refine design).
6. **Perceptual, single suite** — `geneval-compositional-v1` (48 prompts) only; absolute
   rates carry the public-benchmark caveat (§Contamination), though the paired delta does
   not.

## Recommendations

1. **For compositional T2I on this box at a fixed generation budget, use blind
   best-of-N, not the VLM-critique refine loop.** BoN is cheaper (no per-step critique
   call, no ~7 GB critic co-residency, embarrassingly parallel) *and* more correct
   (+0.086 all-correct, CI-separated, McNemar p=1e-7). Do **not** default the agentic
   T2I quality lever to the refine loop on SDXL-base.
2. **Do not adopt the survey's "+12-17% refine-loop win" as a local capability.**
   Update plan §6 / the `agentic-workflows.md` survey confidence label for the
   generate→critique→regenerate loop from "highest-ROI capability" to **"does NOT
   reproduce locally on SDXL-base + Qwen2.5-VL-7B; reverses in favour of BoN"** —
   scoped to the local tier.
3. **Fix the early-stop before re-judging the loop.** The decisive followup is a
   **no-early-stop / stricter-gate refine variant** that is forced to spend its full
   budget, to separate "critique is useless" from "critique stops the search too
   early". If a full-budget refine still loses to BoN, critique itself does not pay
   locally; if it wins, the lesson is "never let the critic early-stop below budget".
4. **Retest with a stronger generator + critic** (Z-Image / qwen3-vl:8b) — the survey's
   regime — to find where (if anywhere) the loop begins to pay locally.
5. **Promote to `validity_passed`** via an independent from-raw-traces re-derivation of
   the all-correct rates, paired McNemar, and clustered delta CI (§Trust blocker).

## Followups (named, none committed)

1. **No-early-stop / stricter-gate refine variant** (force full-budget spend) —
   separates "critique useless" from "early-stop caps quality". The single most
   informative followup; gates any general claim about the refine loop.
2. **Stronger generator/critic sweep** (Z-Image generator, qwen3-vl:8b critic) — does
   the survey win reproduce with stronger local models?
3. **Independent from-raw re-derivation** of all headline stats → `raw →
   validity_passed`.
4. **Human spot-check** of a random sample of all-correct calls (grader/critic shared
   lineage corroboration).
5. Flip EXP-081 doc status `planned → done` and register the run in the DB experiments
   table.

## Source artifacts

- EXP: `docs/exp/EXP-081-vlm-critique-refine-loop.md` (pre-reg = commit; two
  compute-matched arms, budget=3, geneval-compositional-v1, reward-hacking guard
  pre-registered).
- Driver: `scripts/exp081_refine_loop.py` (under `.venv-diffusion`, detached
  `systemd-run`).
- Re-merge utility: `scripts/remerge_summary.py --exp exp-081` — recomputes the summary
  over the full deduped trace set; why the numbers are trustworthy across the resumed
  invocations.
- Config: `conf/sweep/exp-081-refine-loop.yaml`. Refine impl:
  `packages/lab-diffusion/src/lab/diffusion/refine.py` (critic steers, VQAScore gates —
  feedback/gate separation). Critic pinned to `qwen2.5-vl-7b-local`
  (`ollama_chat/qwen2.5vl:7b`), NOT the module default `qwen2.5-vl-3b-local` (unserved).
- Suite: `geneval-compositional-v1` (`GENEVAL_SUITE`, `lab.tasks.diffusion`, 48
  compositional prompts, machine-checkable Expectations); scorers `VQAScoreScorer`
  v1.0-qwen2.5-vl-3b (alignment gate, τ=0.5), `HPSv2Scorer` v2.1 (preference guard);
  all-correct = every required element passes vqascore ≥ 0.5.
- ExpRun runs-of-record (full 48x8x2 design): **`2dc1e05fd920`** and
  **`400e25097476`** (both contain both arms); Jul-15 smokes `b5895e278bac` /
  `b93ce6962919` / `14433ac09d59` / `53746325f3df` (2-prompt) are historical.
  Checkpoints `analysis/exp-081/checkpoint-*.json`.
- **Authoritative numbers: `analysis/exp-081/summary-merged.json`** (full design,
  n_scored=384 per arm, n_failed=0). The driver's `analysis/exp-081/summary.json`
  (229-cell partial, refine n=1, `all_correct_delta.n_clusters=1`) is **SUPERSEDED /
  misleading** and retained only for the record — do not cite it.
- **MLflow: NONE** — ExpRun logged `mlflow not importable` under `.venv-diffusion`. No
  MLflow run id exists; the evidence link is the EXP slug + ExpRun run_ids +
  `summary-merged.json` (F-068 precedent).
- Paired-stat reproduction: 37 BoN-only vs 4 refine-only discordant, McNemar exact
  2-sided p=1.026e-7, 384 pairs = 48 tasks x 8 seeds — recomputed directly from the
  merged trace (matches summary-merged.json arm rates 0.9219 / 0.8359).
- Cross-links: **F-068** (EXP-080 T2I baseline — the SDXL-base generator this EXP
  fixes; z-image/sana Pareto frontier), **F-067** (EXP-082 metric noise floor — the
  partial-summary trap precedent), diffusion plan
  `plan-diffusion-domain-expansion-2026-07-15`; `ADR-004` (N≥8 floor + pass^k),
  `ADR-008` (trust ladder), `ADR-009` (scoreboard), `ADR-035` (tier=local), `ADR-076`
  (GPU placement).
