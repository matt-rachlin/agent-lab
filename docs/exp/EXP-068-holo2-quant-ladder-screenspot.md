---
doc_id: exp-068-holo2-quant-ladder-screenspot
title: 'EXP-068: Holo2-8B GUI-grounding quantization ladder on ScreenSpot-v2 —
  a track-opening reproduction (Q8_0 within CI of the published 93.2) plus a
  mechanism-isolating Q8->Q4 precision ablation with the vision projector held
  constant'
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
- dispatch-gated
depends_on:
- kind: doc
  target: adr-053-scope-expansion-ai-ml-research-lab
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: lab-domains-map
- kind: doc
  target: lab-roadmap-2026-07
- kind: code
  target: packages/lab-platform/src/lab/platform/exp_persistence.py
- kind: code
  target: /data/lab/grounding/eval_screenspot.py
---

# EXP-068: Holo2-8B GUI-grounding quantization ladder on ScreenSpot-v2

Date created: 2026-07-07
Status: complete (superseded by EXP-070)
Pre-registered: this commit (per ADR-004 — pre-registration is the commit
landing this file)

## Background

This is the **track-opening experiment for the "Architectures & neural
networks" track** (ADR-053 scope expansion; `lab-roadmap-2026-07`). The
domain map (`lab-domains-map` §"Track: Architectures & neural networks",
status *opening*) names this exact asset as the quant-reproduction
precursor:

> quant reproduction (precursor) | Holo2 ScreenSpot Q4/Q8 | maturity 3
> (shared w/ Agents) | **next step: reproduction-within-CI writeup**

The track bar (domains.md) is: **"reproduction within CI of the published
result + a mechanism-isolating ablation."** EXP-068 delivers both halves —
H1 is the reproduction; the Q8->Q4 precision ladder with the vision
projector held constant (H2/H3) is the mechanism-isolating ablation.

**Model.** Holo2-8B (H Company; Qwen3-VL-8B-Thinking-based) is a released
GUI-grounding VLM. Its model card reports **ScreenSpot-v2 overall = 93.2**
at bf16. No official H Company GGUFs exist; community quants from
`mradermacher/Holo2-8B-GGUF` are vendored on disk at
`/data/lab/grounding/models/` (`Holo2-8B.Q4_K_M.gguf` 4.7 GB,
`Holo2-8B.Q8_0.gguf` 8.1 GB, plus `mmproj-f16.gguf` and `mmproj-Q8_0.gguf`).

**Harness.** A complete offline harness exists at `/data/lab/grounding/`:
`eval_screenspot.py` replicates H Company's official localization prompt
verbatim (hai-cookbook `holo2/holo_2_localization_huggingface.ipynb`),
returns JSON `{x, y}` normalized to 0-1000, scores resize-independently
(point-in-bbox on normalized coordinates), and strips `<think>` blocks
before parsing. Dataset is `HongxinLi/ScreenSpot_v2` (1272 rows) in
`/data/cache/hf` (set `HF_HOME=/data/cache/hf`). README documents the
serve recipes for both quant lanes.

### Pilot-data disclosure (ADR-008 — this is exploratory data, NOT evidence)

A **pilot** Q4_K_M full run already exists on disk:
`/data/lab/grounding/results/summary_q4km.json` (finished 2026-06-13), with
n=1272, overall **0.9261**, type:icon **0.8736** / type:text **0.9666**, 8
parse failures, greedy temp 0.0.

This pilot **predates the ExpRun invariant** (adopted 2026-06-20) and has
**no pre-registration, no ExpRun trace, no MLflow run, and did not persist
its decoding params to a run artifact**. Under ADR-008's trust lifecycle it
is **exploratory / pilot data ONLY** — `result_trust` cannot be raised, and
it **cannot be cited as finding evidence**. Its role here is limited and
declared honestly:

- It **informs** the design of H2 and H3 (it is why we can pre-specify a
  "<= 2pp" Q8->Q4 gap and an icon-concentrated degradation direction).
- Because it informs them, it **cannot also confirm** them. H2 and H3 are
  therefore marked **exploratory-confirmatory**: pilot-shaped predictions,
  re-tested on **fresh** confirmatory runs.
- The **Q4_K_M confirmatory run in this EXP must be FRESH** (new inference,
  wrapped in ExpRun, decoding params persisted). The pilot summary is not
  reused as the Q4 rung.

## Question

For Holo2-8B GUI grounding on ScreenSpot-v2 (1272 samples), hosted locally
via `llama-server` on a single RTX 3080 Ti: (1) does the **Q8_0** GGUF
**reproduce** the published bf16 model-card number **93.2** within an
item-level bootstrap CI, and (2) as LLM-weight precision drops from Q8_0 to
Q4_K_M **with the f16 vision projector held constant**, how much does
grounding accuracy degrade and **where** (icon-type vs text-type targets)?

## Method — the quantization ladder (3 rungs)

The ablation is a precision ladder. The **controlled variable is the vision
tower**: both quant lanes load the **f16 mmproj** (`Holo2-8B.mmproj-f16.gguf`)
so the vision projector is identical across lanes and **only the LLM weight
precision varies**. This is what makes the ablation mechanism-isolating —
any Q8->Q4 delta is attributable to LLM-weight precision, not to a
co-varying vision encoder. (The README already prescribes this control;
it is preserved here as a pre-registered invariant.)

| rung | precision | mmproj (held constant) | disk | how measured |
|---|---|---|---|---|
| **0 — bf16 reference** | bf16 (~16 GB) | n/a | n/a | **EXTERNAL reference only** — the published model-card ScreenSpot-v2 **93.2**. 8B bf16 (~16 GB weights + activations + KV + vision context) does **NOT fit** the 3080 Ti's ~11.6 GB usable VRAM. This rung is an external anchor, never run on-box. |
| **1 — Q8_0** | Q8_0 (~8.1 GB) | f16 | 8.1 GB | fresh full ScreenSpot-v2 run (1272 samples), ExpRun-wrapped |
| **2 — Q4_K_M** | Q4_K_M (~4.7 GB) | f16 | 4.7 GB | fresh full ScreenSpot-v2 run (1272 samples), ExpRun-wrapped |

### Held-fixed

- **Harness**: `/data/lab/grounding/eval_screenspot.py`, unchanged. Official
  localization prompt verbatim; JSON `{x, y}` 0-1000; resize-independent
  point-in-bbox scoring; `<think>`-strip.
- **Dataset**: `HongxinLi/ScreenSpot_v2`, split `test`, n=1272,
  `HF_HOME=/data/cache/hf`.
- **Vision projector**: `Holo2-8B.mmproj-f16.gguf` on **both** rungs (the
  control).
- **Decoding**: greedy, **temperature 0.0**, `--jinja` (Qwen3-VL chat
  template incl. `<think>` handling), `-ngl 99 -c 16384`. `max_tokens` and
  any seed pinned and **persisted into the run artifact** (fixing the pilot
  gap — see Reliability discipline).
- **Serving**: `llama-server` (build 8183; Qwen3-VL arch supported since
  llama.cpp PR #16780 ~b6981). Q4 lane ~6 GB VRAM; Q8 lane ~10.5 GB VRAM
  (needs the GPU fully idle — GPU-lease before dispatch).

### The variable

- LLM weight precision only: Q8_0 (rung 1) vs Q4_K_M (rung 2).

### Cohort

Single model family (Holo2-8B), two on-box precision rungs. No cross-model
comparison; no cloud actor; no judge model.

### Matrix / cost

- 2 rungs × 1272 samples × 1 pass (greedy, deterministic) = **2544 cells**.
- Wall: local VLM inference on the 3080 Ti; expect a few hours per rung
  sequential (Q8 is slower per token + larger). GPU must be idle for the
  Q8 lane. Cloud spend: **$0** (fully local).

## Hypothesis (ADR-004 reliability discipline)

The headline metric — grounding accuracy — is a **deterministic geometric
verdict** (predicted click point falls inside the normalized target bbox),
computed by the harness scorer. It is **NOT LLM-judged**: there is no judge
model and no subjective rubric. The trust ladder should treat this as
`programmatically-verified` (point-in-bbox), analogous to the verifier-stack
tiers (ADR-029/036/037/038) though the domain is geometric, not math/logic.
No verifier tool from that stack applies; the scorer itself is the verifier.

- **H1 — Reproduction (confirmatory).** Q8_0 overall accuracy reproduces
  the published bf16 card number **93.2**. GATE: the 95% item-level
  bootstrap CI for Q8_0 overall accuracy **contains 0.932** (i.e.
  `CI_lower <= 0.932 <= CI_upper`). This is the "reproduction within CI of
  the published result" half of the track bar. (Q8 is the closest on-box
  precision to bf16 and the fair reproduction rung; bf16 itself cannot run
  here.)

- **H2 — Dose-response / precision monotonicity (exploratory-confirmatory).**
  Dropping Q8_0 -> Q4_K_M does not *improve* accuracy and costs **at most
  2pp** overall. GATE: `acc(Q4) <= acc(Q8)` (point estimate) **AND** the
  paired-bootstrap 95% CI for the delta `acc(Q8) - acc(Q4)` has
  **`CI_upper <= 0.02`** (the drop is bounded at 2 percentage points, upper
  CI). Pilot-informed (the pilot Q4 overall 0.9261 sits ~0.6pp under the
  93.2 card), therefore re-tested on fresh runs.

- **H3 — Localization / where precision degrades (exploratory-confirmatory).**
  The Q8->Q4 precision drop concentrates in **icon-type** grounding more
  than **text-type** grounding. GATE: the point-estimate delta
  `acc_icon(Q8) - acc_icon(Q4)` **>** `acc_text(Q8) - acc_text(Q4)`, AND the
  paired-bootstrap 95% CI for the *difference of those deltas*
  (`(icon_delta) - (text_delta)`) has **`CI_lower > 0`** (icon degrades
  strictly more, with the CI excluding zero). Pilot-informed by the Q4
  type-split (icon 0.8736 vs text 0.9666 — icon is already the weaker,
  precision-sensitive class); re-tested on fresh runs against a fresh Q8
  baseline.

H1 is the reproduction gate (primary). H2 + H3 are the ablation; together
they are the "mechanism-isolating ablation" half of the track bar. Each
hypothesis is judged on its own evidence.

## Reliability discipline (ADR-004) — seed justification + bootstrap plan

**Why the standard N>=8-seeds requirement does not apply (written
justification, required for N<8).** Decoding is **greedy (temperature
0.0)** and therefore **deterministic**: re-running the same rung on the
same inputs yields identical outputs (modulo nondeterministic kernel
reductions, which the harness does not exercise at temp 0). Seed variance
is structurally **zero** — there is no sampling distribution over seeds to
estimate. Running N=8 identical greedy passes would produce 8 identical
result sets and measure nothing. The uncertainty that *does* exist is
**sampling uncertainty over the 1272 benchmark items**, and that is what we
quantify.

**Item-level bootstrap (replaces seed variance).**

- **Per-rung CI**: resample the 1272 per-sample outcomes with replacement,
  **B >= 1000 resamples** (target 5000), recompute overall accuracy per
  resample; report the 95% percentile CI. Applied to Q8 overall (H1) and
  to each type split.
- **Paired bootstrap for deltas (H2, H3)**: resample **sample indices**
  with replacement and recompute the Q8 and Q4 accuracies on the **same
  resampled index set** each iteration (paired, since both rungs score the
  identical 1272 items), then compute the delta. 95% percentile CI on the
  delta (H2) and on the difference-of-deltas (H3). B >= 1000 (target 5000).
- **Persist decoding params in the run artifact** (fixing a pilot gap):
  temp, max_tokens, seed (if any), `-c`, `-ngl`, mmproj filename, model
  filename, harness git rev, and llama-server build — written into the
  ExpRun checkpoint/summary, **not just the README**.

## Persistence (ExpRun invariant — 2026-06-20)

Both confirmatory rungs MUST be wrapped in
`lab.platform.exp_persistence.ExpRun`. The eval loop over the 1272
ScreenSpot-v2 samples **is** the cell loop:

- **Per-sample `record_cell(...)`** — one cell per sample (predicted point,
  target bbox, hit/miss, type, platform, raw-output tail, parse status).
- **Atomic checkpoint JSON** — survives `pueue kill` / OOM / restart mid-run
  (a fresh 1272-sample run is hours; a crash must not lose it).
- **MLflow run** — one per rung, tagged with the ADR-035 layer + the
  precision rung, so the scoreboard and the eventual finding cross-link.

Also wrap the dispatch in **labjobs** (`from lab.platform.labjobs import Job`
+ a `bar.update(...)` inside the sample loop) and dispatch via
**`~/scripts/lab-dispatch`** (never raw `pueue add`).

**ADR-039 containerization: N/A.** This is a **tool-less VLM eval** — the
model is served behind an OpenAI-compatible endpoint and the harness only
sends chat-completion requests + scores geometry. There is no
`run_agent`, no `shell_exec` / `python_eval` / `fs_write`, no tool access.
The agent-containerization invariant does not apply. (ExpRun, labjobs, and
lab-dispatch all still apply.)

## ADR-035 tier declaration (REQUIRED)

| field | value |
|---|---|
| **primary_layer** | `local` (L1) |
| **rationale_for_not_L1** | N/A — primary cohort IS local. Both rungs are local GGUF served on the 3080 Ti via `llama-server`. No cloud/frontier promotion; no rationale required. |
| **rationale_for_not_L2** | N/A |

The whole point of the EXP is the local (L1) quantization regime on the
lab's actual hardware; the only non-local rung (bf16 reference) is an
external published anchor, never dispatched.

## Contamination probe declaration (2026-06-17 amendment)

**The paired orig/perturbed n>=100 rule is N/A — this is not an FT EXP.**
Holo2-8B is a **released, third-party model**; the lab does not train it and
there is no lab training-mix that could overlap ScreenSpot-v2. The
contamination amendment targets fine-tuning EXPs where the eval suite may
overlap the *training* data the lab controls; that failure mode does not
exist here.

The relevant caveat is instead **published-benchmark caveat**: ScreenSpot-v2
is a public grounding benchmark and Holo2's training data is not disclosed,
so the model may have seen ScreenSpot-family data. This is acknowledged and
is exactly why the EXP is framed as a **reproduction of a published number**
rather than a novel-capability claim: the **reproduction-vs-card comparison
(H1) is itself the external anchor** — if our Q8 number reproduces the
card's 93.2, we have reproduced *their* measurement under *their* possible
contamination, which is the honest scope of a reproduction. No perturbed
twin is generated.

## Success / failure criteria (ADR-009 contribution)

Contributes to the **Architectures & neural networks** track's
deployable/characterization vector (not the `math_correctness` tier).

- **H1 PASS + (H2 PASS or H3 PASS)** → ships F-NNN at importance 6-7: the
  track's opening reproduction-within-CI + mechanism-isolating ablation.
  Meets the track bar in full.
- **H1 PASS only** (Q8 reproduces, ablation inconclusive) → ships at
  importance 5: reproduction half met, ablation reported as inconclusive.
- **H1 FAIL** (Q8 CI excludes 93.2) → ships at importance 4-5 as a
  *reproduction-gap* finding: our Q8 GGUF does not reproduce the card
  number; report the gap + likely causes (community quant vs official
  weights, prompt/template drift, harness scoring differences). Still a
  real, citable result for the track.

## Kill criteria

- **Q8 lane OOMs** on the 3080 Ti (would be surprising at ~10.5 GB on
  ~11.6 GB usable, but tight) → drop rung 1 to a smaller context or halt Q8;
  if Q8 cannot run, H1 cannot be tested on-box → re-scope to Q4-vs-card and
  mark H1 `infra_unavailable`.
- **Parse-failure rate > 5%** on either rung's JSON `{x,y}` output (pilot
  had 8/1272 ~= 0.6%) → halt + inspect the chat template / `<think>` strip;
  amendment commit required before continuing.
- **Wall time > 8h per rung** → checkpoint (ExpRun already does) and
  re-evaluate whether to finish; do not block the GPU indefinitely.

## Dispatch dependencies (must clear before the sweep dispatches)

1. **GGUFs on disk** — `Holo2-8B.Q8_0.gguf`, `Holo2-8B.Q4_K_M.gguf`,
   `Holo2-8B.mmproj-f16.gguf` at `/data/lab/grounding/models/`. **CLEARED**
   (symlinks into `/data/cache/hf` verified present).
2. **Dataset** — `HongxinLi/ScreenSpot_v2` (1272 rows) in `/data/cache/hf`.
   **CLEARED** (README + pilot ran against it).
3. **Harness** — `/data/lab/grounding/eval_screenspot.py`. **CLEARED**
   (offline dry-run acc=1.0 path documented; pilot ran the live path).
4. **ExpRun wiring** — the grounding harness must be wrapped so the
   1272-sample loop calls `record_cell(...)` per sample + writes an ExpRun
   checkpoint + MLflow run, and persists decoding params. **NOT YET WIRED**
   (the standalone harness writes CSV/JSON but is not ExpRun-integrated).
   Followup task; blocks dispatch under the ExpRun invariant.
5. **GPU idle for the Q8 lane** — Q8 needs ~10.5 GB; use
   `lab.platform.gpu_lease.wait_for_gpu_free()` before serving. Runtime gate,
   not a pre-reg blocker.
6. **Sweep/dispatch driver** — a `scripts/exp068_*.py` (or equivalent) that
   serves each lane, runs the harness, and is dispatchable via
   `~/scripts/lab-dispatch`. **NOT YET WRITTEN** (dispatch-gated).

## Out of scope

- **ScreenSpot-Pro** (high-resolution grounding; `likaixin/ScreenSpot-Pro`,
  1581 samples). EXP-068 is **ScreenSpot-v2 only**. A Pro follow-on to this
  EXP MUST **coordinate its number with the existing `EXP-050e` placeholder**
  (`docs/exp/EXP-050-gui-owl-deploy-smoke.md` §Out-of-scope reserves
  "EXP-050e" for GUI-Owl ScreenSpot-Pro). To avoid a collision, a Holo2 Pro
  follow-on should be an EXP-068 child (e.g. `EXP-068b`) rather than reusing
  EXP-050e, OR the two Pro efforts should be merged under one slug — decide
  at follow-on authoring time.
- **imatrix quants** (`mradermacher/Holo2-8B-i1-GGUF`), Q5/Q6 rungs, and the
  Q8_0 mmproj variant. This EXP holds the f16 mmproj constant and tests two
  LLM-weight rungs only.
- **bf16 on-box**: does not fit; external reference rung only.
- Any GUI **agent** (multi-step, tool-using) use of Holo2 — this EXP is
  single-turn grounding accuracy, not trajectory/computer-use.

## Followups gated on this verdict (none committed yet)

- **H1 PASS + ablation met** → ship F-NNN (reproduction-within-CI + precision
  ablation); promote the Holo2 track-native maturity from 3 to a
  reproduction-confirmed rung in `lab-domains-map`; consider the ScreenSpot-Pro
  follow-on (EXP-068b, coordinate with EXP-050e per §Out-of-scope).
- **H1 FAIL** → reproduction-gap finding + investigate community-quant vs
  official-weights divergence.
- **Q5_K_M / imatrix rung** as an EXP-068 child if the Q8->Q4 gap turns out
  large enough that an intermediate rung is informative.

## Cross-reference

- `lab-domains-map` §"Track: Architectures & neural networks" — names this
  asset + defines the track bar (reproduction within CI + mechanism-isolating
  ablation).
- `lab-roadmap-2026-07` — the plan to land the first non-agent track.
- **ADR-053** — scope expansion (agent factory -> AI/ML research lab); this
  EXP is a track-opening deliverable.
- **ADR-004** — reliability discipline; here satisfied via item-level
  bootstrap (greedy => zero seed variance, justified above) rather than
  N>=8 seeds.
- **ADR-008** — trust lifecycle; governs the pilot-data disclosure (pilot
  is exploratory, cannot ground a finding).
- **EXP-050 / EXP-050b** — sibling GUI/quantization EXPs (GUI-Owl); the
  EXP-050e placeholder (ScreenSpot-Pro) that a Holo2 Pro follow-on must not
  collide with.
- **Holo2-8B model card** — ScreenSpot-v2 overall 93.2 (bf16), the external
  reproduction anchor. Community GGUFs: `mradermacher/Holo2-8B-GGUF`.
- Pilot artifact: `/data/lab/grounding/results/summary_q4km.json`
  (2026-06-13; exploratory, NOT evidence).

## Amendments

(none — pre-reg this commit)

Status flip 2026-07-08: results recorded in F-045; superseded by EXP-070's clean re-run (see findings index).
