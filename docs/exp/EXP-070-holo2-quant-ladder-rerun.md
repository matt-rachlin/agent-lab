---
doc_id: exp-070-holo2-quant-ladder-rerun
title: 'EXP-070: Holo2-8B quantization ladder on ScreenSpot-v2 — clean re-run
  promoting the errors-excluded reproduction to a PRE-REGISTERED primary
  (Q8_0 within CI of the published 0.932; a pre-registered NULL Q8->Q4
  quantization effect with the f16 vision tower held constant), superseding
  EXP-068''s gate verdicts and lifting F-045 off post-hoc'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-07-07'
last_updated: '2026-07-10'
last_verified: '2026-07-07'
tags:
- lab
- exp
- architectures-track
- quantization
- reproduction
- gui-grounding
- screenspot-v2
- holo2
- vlm
- 3080-ti
- q4
- q8
- q5
- null-effect
- error-handling
- rerun
- dispatch-gated
depends_on:
- kind: doc
  target: exp-068-holo2-quant-ladder-screenspot
- kind: doc
  target: f-045-holo2-screenspot-quant-robustness
- kind: doc
  target: adr-053-scope-expansion-ai-ml-research-lab
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: lab-domains-map
- kind: doc
  target: lab-roadmap-2026-07
- kind: code
  target: scripts/exp068_holo2_quant_ladder.py
- kind: code
  target: /data/lab/grounding/eval_screenspot.py
---

# EXP-070: Holo2-8B quantization ladder on ScreenSpot-v2 — clean re-run

Date created: 2026-07-07
Status: complete
Pre-registered: this commit (per ADR-004 — pre-registration is the commit
landing this file)

## Background — why this re-run exists

**EXP-070 exists to promote a post-hoc reanalysis to a pre-registered test.**

EXP-068 (`docs/exp/EXP-068-holo2-quant-ladder-screenspot.md`) reproduced the
Holo2-8B ScreenSpot-v2 quantization ladder. **All three of its pre-registered
gates FAILED as-computed** (H1: Q8 overall 0.908, CI [0.8915, 0.9237],
excludes the card 0.932 by 0.83pp; H2: dose-response not significant and CI
upper bound 2.83pp > 2pp gate; H3: localization diff-of-deltas CI brackets 0).

**Finding F-045** (`docs/findings/F-045-holo2-screenspot-quant-robustness.md`,
`trust_level: raw`) established that those failures are driven by a **2-4%
infrastructure image/request error floor charged to the model as misses**,
NOT by quantization. That floor is asymmetric across lanes (Q8: 27 errors,
2.1%; Q4: 46 errors, 3.6%), and the asymmetry manufactures the apparent
+1.34pp "dose-response." **Excluding errors:** Q8 = **0.9277** (1155/1245)
and Q4 = **0.9282** (1138/1226) are statistically identical (0.05pp gap) and
**both reproduce the published bf16 card 0.932 within CI** (~0.4pp under,
inside the ~1.6-1.7pp per-lane bootstrap half-width). The mechanism-isolating
Q8->Q4 precision ladder returns a **NULL quantization effect**.

That headline is F-045's **strongest result — but it came from a post-hoc
reanalysis**, so F-045 is held at `raw` and the Architectures-track bar is
only **conditionally** met (flagged for decision in F-045 §Track-opening
status, not asserted).

**EXP-070's job:** re-run the same ladder with (1) the infrastructure error
rate driven down and (2) **errors-excluded accuracy committed up front as the
pre-registered PRIMARY metric**, and the flat-ladder / null quantization
effect committed up front as a **pre-registered null**. Clearing H1 on those
pre-registered terms + delivering the interpretable (null) ablation is what
**opens the Architectures & neural networks track cleanly** — versus EXP-068's
conditional pass — and promotes F-045 off `raw` toward `validity_passed`.

This EXP **supersedes EXP-068's gate verdicts.** EXP-068 + its runs remain the
exploratory precursor; EXP-070 is the confirmatory instrument.

## Question

For Holo2-8B GUI grounding on ScreenSpot-v2 (n=1272), hosted locally via
`llama-server` on a single RTX 3080 Ti, **with the serving image/request error
rate driven below 1% and errors-excluded accuracy pre-registered as the primary
metric**: (1) does the Q8_0 GGUF **reproduce** the published bf16 card 0.932
within an item-level bootstrap CI; (2) is the Q8->Q4 quantization effect (f16
vision tower held constant) **null** — i.e. is the paired delta CI bracketing
0; and (3) is icon-vs-text differential degradation **null** — diff-of-deltas
CI bracketing 0?

## Method — the quantization ladder (same as EXP-068; error handling changed)

Same ladder as EXP-068. The **controlled variable is the vision tower**: both
(all) quant lanes load the **f16 mmproj** (`Holo2-8B.mmproj-f16.gguf`) so the
vision projector is identical across lanes and **only the LLM weight precision
varies**. This is the mechanism-isolating control — any Q8->Q4 delta is
attributable to LLM-weight precision, not a co-varying vision encoder.

| rung | precision | mmproj (held constant) | disk | how measured |
|---|---|---|---|---|
| **0 — bf16 reference** | bf16 (~16 GB) | n/a | n/a | **EXTERNAL reference only** — published model-card ScreenSpot-v2 **0.932**. 8B bf16 does not fit the 3080 Ti's ~11.6 GB usable VRAM; external anchor, never run on-box. |
| **1 — Q8_0** | Q8_0 (~8.1 GB) | f16 | 8.1 GB | fresh full ScreenSpot-v2 run (1272 samples), ExpRun-wrapped, retry-until-success serving |
| **1.5 — Q5_K_M (OPTIONAL)** | Q5_K_M (~5.7 GB) | f16 | ~5.7 GB | fresh full run **IF the Q5_K_M GGUF is already on disk**; a 3-point ladder strengthens the null dose-response. Marked optional (see below). |
| **2 — Q4_K_M** | Q4_K_M (~4.7 GB) | f16 | 4.7 GB | fresh full ScreenSpot-v2 run (1272 samples), ExpRun-wrapped, retry-until-success serving |

**Optional intermediate rung (Q5_K_M).** A middle rung makes a null
dose-response more convincing (3 flat points vs 2). It is **optional**: include
it **iff** `Holo2-8B.Q5_K_M.gguf` is already vendored under
`/data/lab/grounding/models/` at dispatch time. If it is not on disk, do NOT
block the re-run on a download — run the 2-rung ladder (Q8_0, Q4_K_M) and note
Q5 as a follow-on. H1/H2/H3 do not depend on the Q5 rung; it only reinforces H2.

### Held-fixed (unchanged from EXP-068)

- **Harness**: `/data/lab/grounding/eval_screenspot.py` scoring logic
  unchanged. Official Holo2 localization prompt verbatim; JSON `{x, y}` 0-1000;
  resize-independent point-in-bbox scoring; `<think>`-strip.
- **Dataset**: `HongxinLi/ScreenSpot_v2`, split `test`, n=1272,
  `HF_HOME=/data/cache/hf`.
- **Vision projector**: `Holo2-8B.mmproj-f16.gguf` on **all** rungs (control).
- **Decoding**: greedy, **temperature 0.0**, `--jinja`, `max_tokens` + any seed
  pinned and **persisted into the ExpRun artifact**.
- **Driver**: reuse `scripts/exp068_holo2_quant_ladder.py` with the
  GPU-vision serving config (mmproj on GPU, Q8 at `ngl 16`, `--parallel 1`),
  plus the error-handling change below.

### THE KEY CHANGE — error handling (pre-registered up front)

Two changes, both committed **before** the run (this is the difference from
EXP-068, where errors-excluded was post-hoc):

1. **Drive the infra error rate down — bounded retry-until-success.** For the
   transient "failed to process/decode image" serving failures, retry the image
   up to **5 attempts with backoff** before recording an outcome. A sample only
   counts as a **model result** once its image processes. A sample that is still
   unprocessable after the retry budget is recorded as an **infra-failure**,
   **NOT a model miss**, and is excluded from the primary accuracy denominator.
   Target unrecovered-error rate **< 1%** (the pilot floor was ~0.6%).

2. **Errors-excluded accuracy is the PRE-REGISTERED PRIMARY metric** — accuracy
   over successfully-processed samples (hits / served, where "served" = samples
   whose image processed and produced a parseable response). **Errors-as-misses
   accuracy is reported as a SECONDARY / robustness number**, not the gate
   metric. This ordering is committed at pre-reg time; it is the exact metric
   whose post-hoc computation produced F-045's headline.

### The variable

- LLM weight precision only: Q8_0 (rung 1) vs Q4_K_M (rung 2) [vs Q5_K_M
  (optional rung 1.5)]. Vision projector precision (f16) identical across lanes.

### Cohort

Single model family (Holo2-8B), two (or three) on-box precision rungs. No
cross-model comparison; no cloud actor; no judge model.

### Matrix / cost

- 2 rungs × 1272 samples × 1 pass (greedy, deterministic) = **2544 cells**
  (3816 if the optional Q5 rung is included).
- Wall: local VLM inference on the 3080 Ti; a few hours per rung sequential
  (Q8 slower + larger; the retry loop adds bounded overhead on the ~2-4% of
  samples that previously errored). GPU must be idle for the Q8 lane. Cloud
  spend: **$0** (fully local).

## Hypothesis (ADR-004 reliability discipline)

The headline metric — grounding accuracy — is a **deterministic geometric
verdict** (predicted click point falls inside the normalized target bbox),
computed by the harness scorer. It is **NOT LLM-judged**: no judge model, no
subjective rubric. The trust ladder treats this as `programmatically-verified`
(point-in-bbox); the scorer itself is the verifier. No verifier-stack tool
(ADR-029/036/037/038) applies — the domain is geometric, not math/logic/code.

**All primary gates are computed ERRORS-EXCLUDED** (accuracy over
successfully-processed samples), pre-registered as such.

- **H1 — Reproduction (primary, CONTAINS test).** The Q8_0 **errors-excluded**
  overall accuracy reproduces the published bf16 card **0.932**. GATE: the 95%
  item-level bootstrap CI for Q8_0 errors-excluded overall accuracy
  **CONTAINS 0.932** (`CI_lower <= 0.932 <= CI_upper`). This is the
  "reproduction within CI of the published result" half of the track bar, now
  on the pre-registered primary metric. (EXP-068's errors-excluded Q8 point was
  0.9277; we pre-register the CI-contains-card gate.)

- **H2 — Quantization is NULL / flat ladder (pre-registered NULL, opposite
  framing from EXP-068's dose-response gate).** The paired Q8−Q4
  **errors-excluded** delta is **not distinguishable from 0**. GATE: the
  paired-bootstrap 95% CI for `acc_ee(Q8) − acc_ee(Q4)` **CONTAINS 0**
  (`CI_lower <= 0 <= CI_upper`). **Explicit framing note:** this is a test for
  a **CI-brackets-0 null** (equivalence-ish flatness), NOT EXP-068's
  "bounded ≤2pp drop" dose-response. **A CI that EXCLUDES 0 would REFUTE the
  flat-ladder claim** (it would mean a real, measurable precision effect
  survives the error-handling fix) — that outcome refutes H2 rather than
  confirming a dose-response. If the optional Q5_K_M rung runs, the additional
  pre-registered null is that its errors-excluded point lands between (or
  statistically among) Q8 and Q4 — the ladder is flat across all three points.

- **H3 — Localization is NULL (pre-registered NULL, matching EXP-068's
  finding).** The icon−text **differential** degradation Q8->Q4 is not
  distinguishable from 0. GATE: the paired-bootstrap 95% CI for the
  **difference of deltas** `(acc_ee_icon(Q8) − acc_ee_icon(Q4)) −
  (acc_ee_text(Q8) − acc_ee_text(Q4))` **CONTAINS 0**
  (`CI_lower <= 0 <= CI_upper`). A CI excluding 0 would REFUTE the
  no-differential-degradation claim.

**Framing contrast with EXP-068 (be explicit).** EXP-068 pre-registered H2 as a
*bounded dose-response* (`acc(Q4) <= acc(Q8)` AND delta `CI_upper <= 0.02`) and
H3 as a *directional* icon-worse gate (`CI_lower > 0`). EXP-070 **inverts the
framing to nulls** because F-045's errors-excluded reanalysis showed the effect
is flat: here H2/H3 PASS when the CI **brackets 0** and would be REFUTED if the
CI excluded 0. This inversion is deliberate and is the scientific content being
promoted from post-hoc to pre-registered.

### Success gate (Architectures track bar)

The track bar (`lab-domains-map` §"Track: Architectures & neural networks") is
**"reproduction within CI of the published result + ≥1 mechanism-isolating
ablation."** EXP-070 clears it when:

- **H1 PASS** (Q8_0 errors-excluded CI contains the card 0.932) — the
  reproduction half, on the pre-registered primary metric; **AND**
- **the Q8->Q4 ablation delivers an interpretable result** — H2 (a
  pre-registered null / flat ladder) is the interpretable outcome; a REFUTED H2
  (real precision effect) is equally interpretable and equally clears the
  "mechanism-isolating ablation" half.

**Clearing H1 with errors-excluded-as-primary + the ablation is what opens the
Architectures track CLEANLY** — versus EXP-068, whose reproduction half was met
only under a post-hoc errors-excluded accounting (F-045 held at `raw`). On
success, F-045 promotes toward `validity_passed` and the track opens.

## Reliability discipline (ADR-004) — seed justification + bootstrap plan

**Why N>=8 seeds does not apply (written justification, required for N<8).**
Decoding is **greedy (temperature 0.0)** and therefore **deterministic**:
re-running a rung on the same inputs yields identical outputs (modulo
nondeterministic kernel reductions the harness does not exercise at temp 0).
Seed variance is structurally **zero** — there is no sampling distribution over
seeds to estimate; N=8 identical greedy passes would measure nothing. The
uncertainty that exists is **sampling uncertainty over the 1272 benchmark
items**, quantified by item-level bootstrap. (Same justification as EXP-068.)

**Item-level bootstrap (B=5000).**

- **Per-rung CI**: resample the per-served-sample outcomes with replacement,
  **B = 5000** resamples, recompute **errors-excluded** overall accuracy per
  resample; 95% percentile CI. Applied to Q8 overall (H1) and each type split.
- **Paired bootstrap for deltas (H2, H3)**: resample **served sample indices**
  common to both rungs with replacement, recompute Q8 and Q4 errors-excluded
  accuracies on the **same resampled index set** each iteration (paired — both
  rungs score the identical items), then the delta. 95% percentile CI on the
  delta (H2) and on the difference-of-deltas (H3). B = 5000.
- **Persist decoding params in the ExpRun artifact**: temp, max_tokens, seed
  (if any), `-c`, `-ngl`, mmproj filename, model filename, harness git rev,
  llama-server build, **retry budget + backoff schedule**, and the
  **served vs infra-failure counts per rung** — written into the ExpRun
  checkpoint/summary, not just the README. The infra-failure count is
  first-class data (it is the denominator adjustment for the primary metric).

## Persistence (ExpRun invariant — 2026-06-20)

Every confirmatory rung MUST be wrapped in
`lab.platform.exp_persistence.ExpRun`. The eval loop over the 1272 samples
**is** the cell loop:

- **Per-sample `record_cell(...)`** — predicted point, target bbox, hit/miss,
  type, platform, raw-output tail, parse status, **retry count**, and
  **served / infra-failure** flag (so errors-excluded can be recomputed from
  the trace and the primary/secondary split is auditable).
- **Atomic checkpoint JSON** — survives `pueue kill` / OOM / restart mid-run.
- **MLflow run** — one per rung, tagged with the ADR-035 layer + precision rung,
  so the scoreboard and the eventual finding cross-link.

Also wrap the dispatch in **labjobs** (`from lab.platform.labjobs import Job` +
`bar.update(...)` inside the sample loop) and dispatch via
**`~/scripts/lab-dispatch`** (never raw `pueue add`).

**ADR-039 containerization: N/A.** This is a **tool-less VLM eval** — the model
is served behind an OpenAI-compatible endpoint and the harness only sends
chat-completion requests + scores geometry. No `run_agent`, no `shell_exec` /
`python_eval` / `fs_write`, no tool access. The agent-containerization
invariant does not apply. (ExpRun, labjobs, lab-dispatch all still apply.)

## ADR-035 tier declaration (REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | N/A — primary cohort IS local. All rungs are local GGUF served on the 3080 Ti via `llama-server`. No cloud/frontier promotion; no rationale required. |
| **rationale_for_not_L2** | N/A |

### Models

| model | layer | role |
|---|---|---|
| Holo2-8B Q8_0 GGUF (`Holo2-8B.Q8_0.gguf` + `mmproj-f16.gguf`) | local (L1) | subject under test — reproduction rung |
| Holo2-8B Q4_K_M GGUF (`Holo2-8B.Q4_K_M.gguf` + `mmproj-f16.gguf`) | local (L1) | subject under test — quantized rung |
| Holo2-8B Q5_K_M GGUF (optional, if on disk) | local (L1) | subject under test — intermediate rung |
| Holo2-8B bf16 card 0.932 | external | published reference anchor — never run on-box |

The whole point of the EXP is the local (L1) quantization regime on the lab's
actual hardware; the only non-local rung (bf16) is an external published
anchor, never dispatched.

## Contamination probe declaration (2026-06-17 amendment)

**The paired orig/perturbed n>=100 rule is N/A — this is NOT an FT EXP.**
Holo2-8B is a **released, third-party model**; the lab does not train it and
there is no lab training-mix that could overlap ScreenSpot-v2. The contamination
amendment targets fine-tuning EXPs where the eval suite may overlap
lab-controlled training data; that failure mode does not exist here.

The relevant standing caveat is the **published-benchmark caveat**:
ScreenSpot-v2 is a public benchmark and Holo2's training data is undisclosed,
so the model may have seen ScreenSpot-family data. This is exactly why the EXP
is framed as a **reproduction of a published number** (H1 anchors to the card),
not a novel-capability claim. No perturbed twin is generated. (Same posture as
EXP-068 §Contamination and F-045 §Caveats.)

## Success / failure criteria (ADR-009 contribution)

Contributes to the **Architectures & neural networks** track's
deployable/characterization vector (not the `math_correctness` tier).

- **H1 PASS + H2 interpretable (null or refuted)** → ships F-NNN (or promotes
  F-045 toward `validity_passed`) at importance 6-7: the track's opening
  reproduction-within-CI on the pre-registered primary metric +
  mechanism-isolating ablation. **Track bar met cleanly** (no post-hoc
  dependency). Supersedes EXP-068's gate verdicts.
- **H1 PASS only** (Q8 reproduces, ablation somehow inconclusive) → importance
  5: reproduction half met on pre-registered terms; ablation reported.
- **H1 FAIL** (Q8 errors-excluded CI excludes 0.932 even after driving the
  error rate < 1%) → importance 4-5 as a **reproduction-gap** finding: the
  community Q8 GGUF does not reproduce the card even with clean error handling;
  report the gap + likely causes (community quant vs official weights,
  prompt/template drift, harness scoring). Still a real, citable result — and it
  would mean F-045's errors-excluded reproduction did not survive a clean
  pre-registered re-run, which itself is important.
- **H2 REFUTED** (Q8−Q4 CI excludes 0 after clean error handling) →
  importance 6: a **real** quantization effect survives the error-handling fix,
  refuting F-045's flat-ladder headline. This would retract the null and is a
  high-value negative result — report prominently.

## Kill criteria (early-abort)

- **Retry loop does not drive the error rate below 1%** on either lane
  (unrecovered-error rate stays ≥1% after the 5-attempt budget) → the primary
  metric's denominator adjustment is larger than intended; halt, inspect the
  serving path (VRAM pressure on the Q8 `ngl 16` lane, image decode failures),
  amendment commit before continuing. Do NOT silently ship a run whose error
  floor is still high — that reproduces EXP-068's confound.
- **Q8 lane OOMs** on the 3080 Ti → drop context or halt Q8; if Q8 cannot run,
  H1 cannot be tested on-box → re-scope to Q4-vs-card and mark H1
  `infra_unavailable`.
- **Parse-failure rate > 5%** on either rung's JSON `{x,y}` output after
  retries → halt + inspect chat template / `<think>` strip; amendment required.
- **Wall time > 8h per rung** → checkpoint (ExpRun already does) and
  re-evaluate; do not block the GPU indefinitely.

## Trust lifecycle (ADR-008)

Runs are fresh, ExpRun-wrapped, deterministic (greedy), B=5000-bootstrapped,
with errors-excluded pre-registered as primary. On H1 PASS + interpretable
ablation, the resulting finding (or the F-045 promotion) can move to
`validity_passed` — the gate metric is now the pre-registered primary, removing
the post-hoc dependency that pinned F-045 at `raw`. The bf16 0.932 anchor stays
an external published reference (never run on-box), so H1 is a
reproduction-vs-published comparison, not an on-box bf16 measurement.

## Dispatch dependencies (must clear before the sweep dispatches)

1. **GGUFs on disk** — `Holo2-8B.Q8_0.gguf`, `Holo2-8B.Q4_K_M.gguf`,
   `Holo2-8B.mmproj-f16.gguf` at `/data/lab/grounding/models/`. **CLEARED for
   EXP-068** (verify still present). **Q5_K_M GGUF: check at dispatch** — if
   `Holo2-8B.Q5_K_M.gguf` is absent, drop the optional rung (do not block).
2. **Dataset** — `HongxinLi/ScreenSpot_v2` (1272 rows) present in the dispatch
   venv's `HF_HOME=/data/cache/hf`. **CLEARED for EXP-068** (verify).
3. **Harness** — `/data/lab/grounding/eval_screenspot.py` scoring unchanged.
   **CLEARED** (EXP-068 ran the live path).
4. **Driver error-handling change — NOT YET WIRED (blocks dispatch).** The
   `scripts/exp068_holo2_quant_ladder.py` driver must be extended with:
   (a) bounded per-image **retry-until-success** (≤5 attempts + backoff) that
   records unrecovered images as **infra-failures, not misses**; (b)
   **errors-excluded** accuracy computed as the **primary** summary metric
   (errors-as-misses retained as secondary); (c) per-cell `served /
   infra-failure` + `retry_count` fields in the ExpRun trace. Followup task;
   this is the load-bearing change EXP-070 is built around.
5. **GPU idle for the Q8 lane** — Q8 (`ngl 16`, f16 mmproj on GPU) needs the
   card; use `lab.platform.gpu_lease.wait_for_gpu_free()` before serving.
   Runtime gate, not a pre-reg blocker.
6. **ExpRun wiring in the driver** — confirmed present in the EXP-068 driver
   (F-045 cites ExpRun/MLflow run ids); preserve it plus the new trace fields.

## Out of scope

- **ScreenSpot-Pro** (high-resolution grounding; `likaixin/ScreenSpot-Pro`).
  EXP-070 is ScreenSpot-v2 only. A Pro follow-on MUST coordinate its number
  with the existing `EXP-050e` placeholder (GUI-Owl ScreenSpot-Pro) — author as
  an EXP-068/EXP-070 child or merge the Pro efforts under one slug at follow-on
  time (same constraint as EXP-068 §Out-of-scope and F-045 follow-up #2).
- **imatrix quants** (`mradermacher/Holo2-8B-i1-GGUF`), Q6 rungs, and the
  Q8_0-mmproj variant. This EXP holds the f16 mmproj constant and tests the
  Q8/Q4 (optionally Q5) LLM-weight rungs only.
- **bf16 on-box**: does not fit; external reference rung only.
- Any GUI **agent** (multi-step, tool-using) use of Holo2 — single-turn
  grounding accuracy only, not trajectory/computer-use.

## Followups gated on this verdict (none committed yet)

- **H1 PASS + H2 null** → promote F-045 (`raw` → `validity_passed`) or ship a
  successor finding; update `lab-domains-map` to mark the Holo2 quant
  reproduction confirmed and the Architectures track **opened cleanly**;
  consider the ScreenSpot-Pro follow-on (coordinate with EXP-050e).
- **H2 REFUTED** → retract F-045's flat-ladder headline; ship a real
  quantization-effect finding.
- **H1 FAIL after clean error handling** → reproduction-gap finding; investigate
  community-quant vs official-weights divergence.
- **Q5_K_M rung deferred** (GGUF not on disk at dispatch) → optional download +
  a lightweight 1-rung amendment to confirm the flat ladder at the midpoint.

## Cross-reference

- **EXP-068** (`docs/exp/EXP-068-holo2-quant-ladder-screenspot.md`) — the
  precursor whose three gates failed as-computed; **EXP-070 supersedes its gate
  verdicts** (promotes F-045's post-hoc errors-excluded reanalysis to a
  pre-registered primary). EXP-068 runs remain exploratory precursor data.
- **F-045** (`docs/findings/F-045-holo2-screenspot-quant-robustness.md`,
  `raw`) — the reanalysis EXP-070 pre-registers; on success F-045 promotes
  toward `validity_passed`.
- `lab-domains-map` §"Track: Architectures & neural networks" — the track bar
  (reproduction within CI + mechanism-isolating ablation).
- `lab-roadmap-2026-07` — landing the first non-agent track.
- **ADR-053** — scope expansion (agent factory -> AI/ML research lab).
- **ADR-004** — reliability discipline; here satisfied via item-level bootstrap
  (greedy => zero seed variance, justified above) rather than N>=8 seeds.
- **ADR-008** — trust lifecycle; governs the F-045 `raw` → `validity_passed`
  promotion this EXP enables.
- **ADR-009** — scoreboard objective.
- **Holo2-8B model card** — ScreenSpot-v2 overall 0.932 (bf16), the external
  reproduction anchor. Community GGUFs: `mradermacher/Holo2-8B-GGUF`.

## Amendments

(none — pre-reg this commit)

Status flip 2026-07-08: results recorded in F-045 (see findings index).
