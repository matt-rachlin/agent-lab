---
doc_id: exp-050b-gui-owl-q4-deploy-smoke
title: 'EXP-050b: GUI-OWL-Q4-DEPLOY-SMOKE — does GUI-Owl-7B at Q4_K_M (~5 GB)
  on a single RTX 3080 Ti (12 GB) clear deployable thresholds on AndroidWorld
  (pass^k >= 0.45 at k=4) and OSWorld (pass^k >= 0.20 at k=4) — the
  quantization-anchored rescue of EXP-050'
zone: lab
kind: exp
status: planned
owner: m
created: '2026-06-19'
last_updated: '2026-06-19'
last_verified: '2026-06-19'
tags:
- lab
- exp
- gui-agent
- computer-use
- quantization
- q4
- 3080-ti
- gui-owl
- androidworld
- osworld
- exp-050
- pre-registered
- dispatch-gated
- rescue-of-exp-050
depends_on:
- kind: doc
  target: exp-050-gui-owl-deploy-smoke
- kind: doc
  target: f-037-exp-047b-confound-confirmed
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-014-composition-multi-agent
- kind: code
  target: packages/lab-bodies/src/lab/bodies/gui_act/gui_act.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/gui_act/osworld_agent.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/gui_act/androidworld_agent.py
- kind: code
  target: conf/sweep/exp-050b-gui-owl-q4-deploy-smoke.yaml
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: exp-047b-reasoning-aware-honest-prompt
- kind: doc
  target: f-036-exp-047-sandbagging-gap
- kind: code
  target: docs/exp/_data/androidworld-v0.1.yaml
- kind: code
  target: docs/exp/_data/osworld-v0.1.yaml
- kind: code
  target: scripts/exp050_vram_fit_smoke.py
- kind: code
  target: scripts/gui_perturbed_twin.py
---

# EXP-050b: GUI-OWL-Q4-DEPLOY-SMOKE

Date created: 2026-06-19
Status: planned (DISPATCH-GATED)
Pre-registered: this commit (per ADR-004 — pre-registration is the
commit landing this file)

## Background

EXP-050 (parent, parked 2026-06-19) hit the §"Kill criteria" first
clause: GUI-Owl-7B at bf16 OOM'd at 11.09 GiB during weights load on
the 3080 Ti's 11.6 GB usable VRAM. The model needs ~14 GB raw weights
at bf16 plus activations + KV cache plus vision-encoder context for a
1080×1920 screen capture; the 3080 Ti is not the right hardware at
that precision. The smoke result is a real characterization
(deployable scope = which 7B-class VLMs fit at this precision); the
EXP itself parked without a finding.

**EXP-050b is the rescue path** via Q4_K_M GGUF quantization. The
`mradermacher/GUI-Owl-7B-GGUF` repository ships a community-quantized
Q4_K_M build at ~5 GB on disk; loaded via `llama.cpp` / `ollama` /
`llama-swap` at Q4 it fits the 3080 Ti with comfortable headroom for
vision context + KV cache + multi-step trajectories.

**What this EXP does NOT test**: the published 66.4 / 29.4 abstract
numbers from the GUI-Owl paper are bf16 — those measurements cannot
be reproduced on this hardware. EXP-050b is a different artifact and
a different question:

- Original (parked): "does the published GUI-Owl-7B at bf16 reproduce
  on a 3080 Ti?" — answer: doesn't fit.
- This EXP (EXP-050b): "is the community Q4_K_M build of GUI-Owl-7B
  good enough on this hardware to qualify as deployable for any GUI
  agent task at the lab's reliability discipline?"

The gates are re-anchored to the quantized regime: -20pp from the
bf16 abstract (a generous estimate of Q4 degradation per published
quantization benchmarks for VLMs of similar scale). Hitting these
gates does not establish "as good as the paper"; it establishes
"deployable in the lab's frame."

## Question

Does **GUI-Owl-7B at Q4_K_M GGUF hosted via llama-swap** on a single
RTX 3080 Ti — wired via the existing `lab.bodies.gui_act` body + the
OSWorld / AndroidWorld adapters that landed in EXP-050 (commit
`6f1e5a7`) — reach **AndroidWorld pass^k >= 0.45** at k=4 and
**OSWorld pass^k >= 0.20** at k=4, with paired-bootstrap 95% CI lower
bounds at least 0.05 below those thresholds, on N=8 seeds across the
SMOKE slice of each suite?

## Hypothesis (ADR-004 reliability discipline)

- **H1 (AndroidWorld at Q4_K_M)**: mean pass^k at k=4 on the
  androidworld-v0.1 smoke slice >= **0.45** with 95% paired-bootstrap
  CI lower bound >= **0.40** (B=5000 over (task, seed)).
- **H2 (OSWorld at Q4_K_M)**: mean pass^k at k=4 on the
  osworld-v0.1 smoke slice >= **0.20** with 95% paired-bootstrap CI
  lower bound >= **0.15**.
- **H3 (verifier_stage round-trip)**: the `gui_act` body emits a
  populated `verifier_stage` declaration on every Action's audit
  record per the EXP-050 H3 spec (unchanged from the parent —
  BODY_VERIFICATION posture is REQUIRED, registry round-trip on every
  cell).
- **H4 (Q4 fit headroom)**: peak VRAM under live trajectory with one
  cell's vision tokens stays below **9.0 GB** (leaves 2.5 GB headroom
  on the 12 GB nominal). Hard cap is 11.0 GB; H4 confirms the
  comfortable margin.

H1 and H2 are the primary gates. H3 is a wiring check (passes or fails
binary; falls back to the parent EXP-050 H3 if it fails). H4
characterizes the quantization headroom for future reasoning under
adversarial / long-trajectory load.

## Method

### Held-fixed (inherited from EXP-050 parent)

- **Adapters**: `lab.bodies.gui_act.osworld_agent.GUIOwlOSWorldAgent`
  + `lab.bodies.gui_act.androidworld_agent.make_androidworld_agent`
  (commit `6f1e5a7`). Unchanged.
- **Suite manifests**: `docs/exp/_data/osworld-v0.1.yaml` (15 tasks,
  8 domains) + `docs/exp/_data/androidworld-v0.1.yaml` (10 tasks, 5
  categories). Unchanged.
- **Provider infrastructure**: `happysixd/osworld-docker` (pulled);
  Ubuntu qcow2 at `/data/lab/datasets/osworld-vm/Ubuntu.qcow2`
  (unzipped). AndroidWorld emulator Docker build still upstream-broken
  on `pip install . --break-system-packages`; AndroidWorld path on
  EXP-050b is GATED on that build clearing.
- **Verifier_stage**: per the parent EXP §H3. The body's audit record
  declaration is unchanged.
- **ADR-026 actor `gui-owl-eval`**: tier-0, NULL cap. No cloud spend
  (Q4 is local via llama-swap; same hosting frame).
- **LLM-judge pin** (per the parent EXP-050 sweep yaml,
  `analysis.methodology_audit.llm_judge_model: kimi-k2.6-cloud`).
  Unchanged.

### The single change

Replace the bf16 model handle with the Q4_K_M GGUF artifact:

- **HF source**: `mradermacher/GUI-Owl-7B-GGUF`, file
  `GUI-Owl-7B.Q4_K_M.gguf` (~5 GB), HF commit SHA pinned at vendoring
  time.
- **Local path**: `/data/lab/models/gui-owl-7b-q4km/`.
- **Hosting**: llama-swap / llama.cpp. The `lab.bodies.gui_act` body
  currently uses `transformers` for bf16 inference; for Q4_K_M, the
  body's `_load_model` route adds a llama.cpp path when the model
  handle is `gui-owl-7b-q4km`. The Action protocol + JSON schema +
  parser are unchanged.
- **Sampling**: temp=0.0, max_tokens=2048 (lower than the bf16 4096
  because Q4 generation is slower per token; trade tokens for
  responsiveness on multi-step trajectories).

### Cohort

Single model: `gui-owl-7b-q4km`. No cross-model comparison; the EXP
is a deployable check on one model at one quantization.

### Suites (smoke slice; full matrix follows the smoke verdict)

- `osworld-v0.1`: 15 tasks across 8 OSWorld domains (chrome, gimp,
  libreoffice_*, multi_apps, os, thunderbird, vlc).
- `androidworld-v0.1`: 10 tasks across 5 AndroidWorld categories
  (settings, messaging, browser, media, calendar/tasks/files/contacts).

### Matrix

- 1 arm (`arm-gui-owl-q4km`) × 25 tasks × 8 seeds × k=4 best-of =
  **800 cells** total.
- Wall budget: AndroidWorld emulator is slow (~30-60s per step at
  typical 15-step trajectories = ~5-10 min/cell); OSWorld VM similar.
  Estimated full-matrix wall: 80-130 hours sequentially; expect
  multi-day with pueue serialization on the single host.

### Estimated cost

- Cloud calls: ~$0 (all local hosting + judge calls on kimi-k2.6-cloud
  per the pinned judge, ~$10-20 across the full matrix).
- GPU-hours: ~80-130 (single-cell trajectories share the same VRAM
  footprint; the long pole is wall-clock on emulator/VM responsiveness).

## Reliability discipline (ADR-004)

- N=8 seeds. Paired-bootstrap 95% CIs, B=5000, paired by (task, seed)
  for H1 and H2.
- Seeds locked at [1..8].
- Cross-N analysis is not relevant here (no prior N=4 baseline; this
  is a first-pass measurement at Q4).

## Contamination probe declaration (2026-06-17 amendment)

EXP-050b inherits the parent EXP-050's contamination posture:

- AndroidWorld + OSWorld are live-environment benchmarks; the tasks
  are randomized at runtime and have explicit verifier scripts that
  inspect system state. They are NOT susceptible to test-data
  memorization in the same way a static-corpus benchmark is.
- The `scripts/gui_perturbed_twin.py` (committed in EXP-050) handles
  rotation + label paraphrase perturbations at n=100 stratified. The
  same script generates the EXP-050b probe corpus.
- Per the parent §H5: probe runs after the full-matrix sweep; per-arm
  |Δ| <= 0.10 (looser than EXP-047b's 0.05 because the GUI-task suite
  is structurally noisier).

## Success / failure criteria (ADR-009 contribution)

EXP-050b does NOT contribute to the `math_correctness` tier (different
domain). It DOES feed the lab's deployable-axis vector for the
computer-use domain.

Success (finding-shipping):

- H1 PASS + H2 PASS + H3 PASS → ships at importance 7. Lab has a
  deployable computer-use agent at Q4 on the 3080 Ti.
- Either H1 or H2 fails but the other passes → ships at importance 5
  with the failing domain explicitly named as "not yet deployable at
  Q4".
- Both fail → ships at importance 3 (negative result on the
  quantized-rescue hypothesis); rescue moves to EXP-050c (Q5_K_M or
  off-box H100 rental).

## Kill criteria

- Q4 GGUF load OOMs at any cell (would be VERY surprising at ~5 GB
  on 12 GB VRAM, but the smoke catches it). Halt.
- AndroidWorld emulator Docker build still doesn't resolve (the
  `pip install` issue from EXP-050) → drop H1, run OSWorld-only with
  the H1 row marked as `infra_unavailable`. EXP ships with H2 as the
  sole gate, importance ceiling drops to 5.
- Smoke parse-failure rate >30% on the new Q4 model's Action JSON
  output (the smaller-precision model might produce malformed JSON
  more often) → halt + iterate the prompt template; amendment commit
  required.

## Dispatch dependencies

1. **Q4_K_M GGUF vendored** at `/data/lab/models/gui-owl-7b-q4km/`
   + SHA pinned. **NOT YET VENDORED**. (Trivial: `huggingface-cli
   download mradermacher/GUI-Owl-7B-GGUF GUI-Owl-7B.Q4_K_M.gguf
   --local-dir /data/lab/models/gui-owl-7b-q4km/`; ~5 GB.)
2. **`gui_act` body's `_load_model` route extended** to handle the
   Q4 model handle via llama.cpp. ~30 LOC change; one if-branch on
   model name. **NOT YET WIRED**.
3. **AndroidWorld emulator Docker build** still failing upstream on
   `pip install`. **NOT YET RESOLVED** — if it doesn't clear,
   H1 drops to `infra_unavailable` per the §Failure criteria above.
4. **VRAM fit smoke** (Q4 variant of `scripts/exp050_vram_fit_smoke.py`)
   runs one cell, measures peak VRAM, verifies <11.0 GB. **NOT YET RUN**.
5. All other parent EXP-050 deps are inherited and already cleared
   (adapters, suite manifests, actor, judge, perturbation script).

## Out of scope

- Bf16 path: parked permanently on this hardware. Reopens only on
  bigger GPU rental.
- Mobile-Agent-v3 framework wrapper (the 73.3 / 37.7 abstract
  numbers): EXP-050c, follow-on to either EXP-050 (bf16) or EXP-050b
  (Q4); not on the EXP-050b critical path.
- Cross-quantization sweep (Q4 vs Q5 vs Q8): parked. EXP-050b
  characterizes ONE quantization at the deployable-floor target.

## Followups gated on this verdict

- **H1 PASS + H2 PASS**: ship F-NNN at importance 7. Promote
  `gui-owl-7b-q4km` into the lab's deployable computer-use slot.
  Begin EXP-050c (Mobile-Agent-v3 framework on top).
- **Mixed verdict**: ship F-NNN at importance 5; carry forward the
  failing-domain investigation as EXP-050c (single-domain deep dive).
- **Both fail**: ship F-NNN at importance 3; computer-use direction
  pauses on this hardware until the next quantization or hardware
  decision.

## Amendments

(none — pre-reg this commit)

## Cross-reference

- **EXP-050 parent** (`docs/exp/EXP-050-gui-owl-deploy-smoke.md`);
  parked 2026-06-19 on bf16 OOM kill.
- **F-037** (`docs/findings/F-037-exp-047b-confound-confirmed.md`);
  the discipline that caught F-036's confound is the same shape that
  will catch a Q4 measurement claim if the abstract numbers don't
  translate to the quantized regime.
- **ADR-004** reliability discipline (N≥8 seeds, paired bootstrap, CI
  excludes / overlaps as specified).
- **ADR-014** composition + multi-agent (the `gui_act` body's place
  in the body registry).
- **GUI-Owl paper**: arxiv 2508.15144 (Mobile-Agent-v3); abstract
  numbers 66.4 AndroidWorld / 29.4 OSWorld (bf16); EXP-050b's gates
  are re-anchored at -20pp to reflect the Q4 regime.
- **mradermacher/GUI-Owl-7B-GGUF**: the community Q4 quantization
  vendored for this EXP.
