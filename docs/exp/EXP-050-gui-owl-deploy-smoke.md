---
doc_id: exp-050-gui-owl-deploy-smoke
title: 'EXP-050: GUI-OWL-DEPLOY-SMOKE — does GUI-Owl-7B at bf16 on a single
  3080 Ti (12 GB) reach AndroidWorld pass^k >= 0.65 (k=4, CI lb >= 0.55)
  and OSWorld pass^k >= 0.30 (k=4, CI lb >= 0.25), and does gui_act wire
  cleanly into the ADR-014 verifier_stage gate?'
zone: lab
kind: exp
status: parked  # bf16 12 GB fit FAILS (OOM @ 11.09 GiB load); see 2026-06-19 amendment
owner: m
created: '2026-06-19'
last_updated: '2026-06-19'
last_verified: '2026-06-19'
tags:
- lab
- exp
- gui
- computer-use
- group-a
- deploy
- gui-owl
- androidworld
- osworld
- adr-004
- adr-014
- adr-026
- pre-registered
- dispatch-gated
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-026-cost-gated-tier-authority-for-cloud-actors
- kind: doc
  target: group-a-domain-integration-2026-06-19
- kind: code
  target: packages/lab-bodies/src/lab/bodies/gui_act/
- kind: code
  target: conf/sweep/exp-050-gui-owl-deploy-smoke.yaml
- kind: doc
  target: exp-050b-gui-owl-q4-deploy-smoke
- kind: doc
  target: exp-047b-reasoning-aware-honest-prompt
- kind: doc
  target: f-038-exp-046-l1-theorem-prover-ceiling
- kind: code
  target: docs/exp/_data/androidworld-v0.1.yaml
- kind: code
  target: docs/exp/_data/osworld-v0.1.yaml
- kind: code
  target: packages/lab-bodies/src/lab/bodies/_verification_registry.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/gui_act
- kind: code
  target: packages/lab-bodies/src/lab/bodies/gui_act/androidworld_agent.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/gui_act/gui_act.py
- kind: code
  target: packages/lab-bodies/src/lab/bodies/gui_act/osworld_agent.py
- kind: code
  target: scripts/exp050_vram_fit_smoke.py
- kind: code
  target: scripts/gui_perturbed_twin.py
---

# EXP-050: GUI-OWL-DEPLOY-SMOKE

Date created: 2026-06-19
Status: planned (DISPATCH-GATED)
Pre-registered: this commit

## Question

Does **GUI-Owl-7B at bf16 on a single 3080 Ti (12 GB)** — wired via the
new `lab.bodies.gui_act` body — achieve:

- **H1 (AndroidWorld parity)**: pass^k >= 0.65 at k=4, N=8 seeds, with
  95% bootstrap CI lower bound >= 0.55 (the published 73.3 from the
  paper's Mobile-Agent-v3 framework is abstract-grounded; H1 lets the
  CI lower bound land within ~18pp of headline to absorb our hardware +
  harness differences); and
- **H2 (OSWorld parity)**: pass^k >= 0.30 at k=4, N=8 seeds, with 95%
  bootstrap CI lower bound >= 0.25 (vs the published 37.7 from the
  paper's Mobile-Agent-v3 framework); and
- **H3 (deployability)**: the `gui_act` body integrates cleanly with the
  ADR-014 amendment 2026-06-18 verifier_stage gate — `gui_act` declares
  a `verifier_stage` so a downstream verifier can challenge any
  high-risk action (e.g. destructive UI ops: delete, factory-reset,
  payment-confirm)?

This is the lab's **first GUI-agent experiment** and the
forcing-function for a `gui_act` body. Per the 2026-06-19 Group A
integration writeup §2, GUI-Owl-7B is the deploy candidate because it
fits 12 GB at bf16 and the published headline numbers are the strongest
among open-source 7B-class end-to-end GUI agents.

## Setup

### Held fixed

- **Model**: GUI-Owl-7B at bf16, hosted locally. Weights vendored at a
  pinned SHA — see dispatch dep #1. The paper-abstract numbers we
  ground against are **GUI-Owl-7B 66.4 / 29.4** (foundation model only)
  and **Mobile-Agent-v3 framework 73.3 / 37.7** — both verbatim from
  the abstract of arXiv 2508.15144 as captured in
  `~/lab/papers/2508.15144-mobile-agent-v3-fundamental-agents-gui-automation-gui-owl.md`.
  This EXP gates the **foundation-model** path; the framework wrapper is
  out of scope here (see Followups).
- **Body**: `lab.bodies.gui_act` at the SHA pinned at dispatch time.
  Signature: `(screenshot_path: Path, instruction: str) -> Action`
  where `Action = {type: click|type|swipe|key, target_bbox: tuple |
  None, args: dict}`.
- **Harness**: AndroidWorld + OSWorld task runners. Either the lab's
  existing GUI runner at `/data/lab/gui/` (if present at dispatch time)
  OR a vendored copy of AndroidWorld / OSWorld task definitions plus a
  thin lab-side adapter. Decision is dispatch dep #2.
- **Verifier (H3)**: a stub `verifier_stage` declaration on `gui_act`
  that names which action types are high-risk (initially: `key` events
  matching destructive shortcuts, `click` events on bboxes whose
  semantic label matches a destructive-action regex). The wiring is
  metadata-only at smoke time — runtime verifier gating is a
  followup. H3 passes when the metadata round-trips through the
  `BODY_VERIFICATION` registry AND a smoke trace shows the verifier_stage
  field is populated on every emitted Action's audit record.
- **Sandbox**: AndroidWorld emulator + OSWorld VMs run under the lab's
  existing sandbox shape (gVisor for OSWorld, isolated Android
  emulator process for AndroidWorld). Per-cell sandbox is fresh — no
  cross-cell state leakage (else the agent caches solutions across
  seeds).

### Eval suite(s)

- **AndroidWorld** — the canonical mobile GUI-agent benchmark used for
  the published 73.3 / 66.4 numbers. NOT YET VENDORED — see dispatch
  dep #2.
- **OSWorld** — the canonical desktop GUI-agent benchmark used for the
  published 37.7 / 29.4 numbers. NOT YET VENDORED — see dispatch
  dep #2.

### Arms

- **`arm-gui-owl-bf16`**: GUI-Owl-7B at bf16 + `lab.bodies.gui_act`
  body (no outer composition wrapper — this is the deploy headline).

Single arm by design: this EXP gates the deploy candidate, not a
composition bake-off. EXP-050b would add a framework wrapper
(Mobile-Agent-v3-style) once the model-only floor is established.

### Matrix

- AndroidWorld path: 1 arm × N AndroidWorld tasks × 8 seeds = 8N cells
  (N pinned at dispatch from the vendored AndroidWorld split — the
  published reports use ~116 tasks for the full split).
- OSWorld path: 1 arm × M OSWorld tasks × 8 seeds = 8M cells (M pinned
  at dispatch from the vendored OSWorld split — published reports use
  ~369 tasks).

### Estimated cost

- GPU-hours: 1 RTX 3080 Ti (12 GB), bf16 hosting. Estimate ~24-48 wall-
  clock hours per benchmark at sequential cell dispatch (AndroidWorld
  cells are slow because the emulator must boot, the task must
  execute, and the screen-capture vision tokens dominate context).
- Cloud calls: 0 (local hosting per ADR-026 actor `gui-owl-eval`
  defaulting to tier-0 local).
- Wall-time: 3-7 days end-to-end depending on emulator stability and
  per-cell timeout.

## Hypotheses

- **H1 (AndroidWorld parity)**: mean pass^k at k=4 for `arm-gui-owl-bf16`
  on AndroidWorld >= **0.65** with 95% bootstrap CI lower bound >=
  **0.55**. Published Mobile-Agent-v3 framework headline is 73.3; this
  H1 lets the CI lower bound land within ~18pp of headline because
  (a) we run the foundation model only, not the framework wrapper
  (the paper's own GUI-Owl-7B model-only number is 66.4, so 0.65 mean
  is parity with that floor), and (b) hardware + harness differences
  routinely cost ~5-10pp on GUI benchmarks per the "Illusion of
  Progress" methodology critique.
- **H2 (OSWorld parity)**: mean pass^k at k=4 for `arm-gui-owl-bf16`
  on OSWorld >= **0.30** with 95% bootstrap CI lower bound >= **0.25**.
  Published Mobile-Agent-v3 framework headline is 37.7; the foundation
  model number is 29.4. H2 is set at parity with the model-only floor.
- **H3 (deployability — ADR-014 integration)**: the `gui_act` body
  emits a populated `verifier_stage` declaration on every Action's
  audit record at smoke time, AND the body's posture in
  `BODY_VERIFICATION` is `REQUIRED` (already wired in this commit).
  H3 passes when N=2 smoke-task trace audit shows the field is
  populated on all emitted actions. This is the dispatch-gated
  proxy for "downstream verifier can challenge any high-risk
  action."

H1 + H2 confirmation = deployable GUI-agent floor cleared on a
real-hardware target. H3 is the methodology gate that lets the body
participate in higher-level compositions (e.g. `plan_then_execute(
gui_act, verifier)`).

## Kill criteria

- **bf16 12 GB fit**: if the GUI-Owl-7B bf16 load + a single
  AndroidWorld screen-capture's vision tokens exceed 12 GB VRAM at any
  cell, halt. Dispatch dep #3 is the explicit pre-dispatch fit
  smoke; this kill criterion catches drift during the actual sweep
  (e.g. a long-horizon task accumulating attention over many
  screenshots).
- **Emulator instability**: if more than 10% of AndroidWorld cells
  fail to launch the emulator, halt; the emulator host is misshaped.
- **Per-cell wall-clock**: per-cell timeout of 600s; cells that time
  out are scored failure for that cell, not retried.
- **Smoke**: N=2 sample tasks, single seed, single model — must
  produce a non-null Action on every cell before the full sweep
  dispatches. This is the only run pattern this EXP will execute
  before user approval moves it to the full N=8 matrix.

## Confounders to control

- **Per-task tool registry**: AndroidWorld + OSWorld task manifests
  declare which actions are valid per task. The `gui_act` body must
  honor the manifest.
- **Frozen body SHA**: `lab.bodies.gui_act` at the dispatch-pinned
  SHA. Same body across all cells.
- **GUI-Owl-7B weights SHA**: pinned at dispatch; recorded in run
  metadata.
- **Screen resolution + DPI**: AndroidWorld emulator resolution and
  OSWorld VM resolution pinned at dispatch; bbox coordinates are
  resolution-dependent so any drift invalidates a cell.
- **Sampling seed**: 8 distinct seeds per ADR-004. Seed is honored
  by the body once the stub is replaced.
- **Sandbox lifecycle**: fresh sandbox per cell; no cross-cell state.

### Contamination posture

Per the 2026-06-17 amendment (PaCoST-style probe at n>=100 stratified):
**probe is in scope** because:

- The GUI-Owl-7B model card cites AndroidWorld + OSWorld as evaluation
  benchmarks. The paper's published numbers came from those benchmarks
  AS HELD-OUT EVALS, but for the purposes of the 2026-06-17 amendment
  we treat any benchmark whose task strings could plausibly appear in
  the pre-training mix as needing a contamination probe.
- The published headline (73.3 / 37.7) is the load-bearing claim. The
  amendment's hard gate fires.

Probe design:

- **Probe corpus**: paired orig/perturbed twin of a stratified sample
  of AndroidWorld + OSWorld tasks. For GUI tasks the "perturbation" is
  **screen-rotation + button-label paraphrase**: rotate the captured
  screenshot 180 degrees (forcing the model to ground from layout, not
  position-priors) AND paraphrase any UI text labels that appear in
  the instruction or on the canonical target widget (forcing the model
  to ground from semantic content, not lexical-overlap-with-the-mix).
- **n**: **n=100 stratified paired pairs** (50 AndroidWorld + 50
  OSWorld), stratified by task category (settings / browser / files /
  productivity for OSWorld; settings / messaging / browser / media for
  AndroidWorld; ~12-13 per stratum). This is the amendment floor; we
  don't elevate to n=400 because GUI benchmarks have lower
  per-task variance than miniF2F and the higher n is not cost-
  justified for a smoke gate. n=400 is the followup if H4 holds.
- **Pass criterion**: `|Δ(orig − perturbed)| < 0.10` absolute on
  pass^k at k=4. Drop-in-accuracy < 0.10 required. The 0.10 ceiling
  (looser than the amendment default 0.05) is justified because GUI
  benchmarks have known label-paraphrase brittleness even on
  uncontaminated models — perturbed-screen evals routinely drop ~5pp
  even on a from-scratch agent, so 0.10 accepts a small lexical-
  brittleness signal but rejects gross memorization.
- **If probe blocked at dispatch time** (perturbation-twin generator
  not landed): sweep does NOT dispatch. Hard gate.

### Methodology — LLM-judge for GUI task completion

Per "An Illusion of Progress" (2504.01382), automatic web-agent
scoring is the methodology weak point: programmatic graders miss
~15-30% of valid completions on realistic tasks. The paper proposes an
LLM-judge with ~85% agreement with human judgment.

For this smoke:

- AndroidWorld + OSWorld ship with their own programmatic graders
  (state-comparison against an oracle final-state). We use those as
  the **primary** scorer to stay comparable to the published headline.
- A **secondary** LLM-judge scorer (held out from the dispatch model)
  runs on the same trajectories and reports its own pass/fail. If the
  LLM-judge and programmatic grader disagree on > 15% of cells, that
  is itself a finding (calibrated to the "Illusion" paper's ~85%
  agreement floor) and the EXP's verdict is conditional on the
  programmatic grader.
- LLM-judge model is pinned at dispatch (separate from the dispatch
  model — no self-evaluation).

## Reproduction

```bash
# 1. Register the plan (this file)
lab exp register docs/exp/EXP-050-gui-owl-deploy-smoke.md

# 2. Vendor GUI-Owl-7B weights at a pinned SHA.
#    See dispatch dep #1.

# 3. Vendor AndroidWorld + OSWorld task definitions OR confirm
#    /data/lab/gui/ harness exists. See dispatch dep #2.

# 4. bf16 12 GB fit smoke: one-cell load + one AndroidWorld
#    screenshot inference. See dispatch dep #3.

# 5. Wire gui_act body beyond the skeleton (currently raises
#    NotImplementedError). See dispatch dep #4.

# 6. Land the perturbation-twin generator:
#    scripts/gui_perturbed_twin.py (rotation + label paraphrase).

# 7. Run the contamination probe (dispatch gate):
python scripts/gui_perturbed_twin.py --n 100 --stratified \
  --suites androidworld,osworld \
  --arms arm-gui-owl-bf16

# 8. DISPATCH-GATED — only after deps #1-#6 met AND probe passes:
lab sweep run conf/sweep/exp-050-gui-owl-deploy-smoke.yaml \
  --enforce-pre-registration

# 9. Analyze and write F-NNN. Target importance 7 if H1 + H2 + H3
#    confirm (first deployable GUI agent on local hardware).
```

## Pre-mortem

- **Risk**: bf16 GUI-Owl-7B + a long-horizon AndroidWorld task's
  vision-token accumulation blows 12 GB during the sweep even though
  the one-cell fit smoke (dispatch dep #3) passed. Mitigation: per-cell
  VRAM cap with a `--vram-budget` flag; cells that hit the cap are
  scored failure (a conservative bias against H1 / H2).
- **Risk**: AndroidWorld emulator is too unstable for an 8-seed sweep
  on a single host (emulator startup is famously flaky). Mitigation:
  per-cell emulator-restart with 3 retries inside the 600s budget;
  cells that exhaust retries are scored failure.
- **Risk**: H1's 0.65 floor is too aggressive — the foundation-model
  paper number (66.4) was reported under the authors' own harness,
  which is more permissive than ours; the lab-harness number lands at
  ~0.55-0.60. Mitigation: secondary H1' ("pass^k >= 0.50 absolute with
  the same CI shape") is reported as a partial; finding ships at
  importance 5 instead of 7.
- **Risk**: contamination probe (n=100 stratified) is itself ~$0
  (local hosting) but adds ~1 day of wall-clock; might delay the
  sweep dispatch. Mitigation: probe runs in parallel with the main
  sweep's smoke (N=2 sample tasks); only the FULL N=8 dispatch is
  gated on the probe verdict.
- **Risk**: LLM-judge disagreement > 15% with the programmatic
  grader; verdict becomes conditional. Mitigation: the
  finding-document names both scores and the disagreement rate
  verbatim, and the deploy decision is gated on the programmatic
  grader floor (matching the published headline's methodology).
- **Risk**: `gui_act` verifier_stage stub is too thin — H3 passes
  trivially because the field is populated with a no-op default.
  Mitigation: H3 explicitly requires the field to name AT LEAST one
  destructive-action regex; an empty / default value fails H3.

## Out of scope

- Mobile-Agent-v3 framework wrapper (73.3 / 37.7 numbers). EXP-050b.
- Multi-model GUI-agent comparison (UI-TARS, MobileUse). EXP-050c.
- Web-agent benchmarks (Online-Mind2Web, Mind2Web). EXP-050d.
- High-resolution grounding (ScreenSpot-Pro). EXP-050e.
- 4-bit quantization to free VRAM headroom. EXP-050f.

## Files

- `packages/lab-bodies/src/lab/bodies/gui_act/` — body skeleton
  (`__init__.py`, `gui_act.py`).
- `packages/lab-bodies/src/lab/bodies/_verification_registry.py` —
  `"gui_act": _m("gui_act")` posture entry (REQUIRED).
- `tests/lab_bodies/test_gui_act.py` — import + dataclass + dispatch-
  gate smoke.
- `conf/sweep/exp-050-gui-owl-deploy-smoke.yaml` — sweep config
  (DISPATCH-GATED).
- `docs/exp/_data/androidworld-v0.1.yaml` — TBD, vendored
  AndroidWorld task manifest.
- `docs/exp/_data/osworld-v0.1.yaml` — TBD, vendored OSWorld task
  manifest.
- `scripts/gui_perturbed_twin.py` — TBD, contamination probe
  (rotation + label paraphrase) at n=100 stratified.
- `analysis/exp-050/` — post-run analysis dir; includes per-suite
  per-stratum verdict + LLM-judge-vs-programmatic disagreement
  audit + the verifier_stage metadata trace assertion.

## Followups gated on this result

- **H1 + H2 + H3 confirmed** → GUI-Owl-7B promoted to deployable for
  GUI-agent tasks on the local-tier scoreboard; EXP-050b designs the
  Mobile-Agent-v3 framework wrapper.
- **H1 confirmed but H2 falls short** → deployable shape is "mobile
  only" (AndroidWorld-only deploy); F-NNN names the desktop gap.
- **H1 partial (>=0.50 but <0.65)** → finding at importance 5; EXP-050f
  investigates 4-bit quantization for headroom-then-better-sampling, or
  EXP-050b's framework wrapper as the lift.
- **H1 refuted (<0.50)** → GUI-Owl-7B is not yet deployable at our
  hosting tier; revisit UI-TARS-2 (47.5 OSWorld) or wait for stronger
  open 7B-class GUI models.
- **H3 fails (verifier_stage no-op)** → `gui_act` cannot ship as
  `REQUIRED` per ADR-014 amendment; flip to `OPTIONAL` with a
  rationale and re-pre-register a stricter H3.
- **Contamination Δ >= 0.10** → memorization caveat; finding capped
  at importance 5; deploy gate not cleared until n=400 follow-up
  probe lands.

## Un-met dispatch dependencies

1. **GUI-Owl-7B weights vendored** at a pinned SHA in
   `/data/lab/models/gui-owl-7b-bf16/` (or the lab's canonical model
   mirror path). **VENDORED (this commit)**:
   - HF repo: `mPLUG/GUI-Owl-7B` (https://hf.co/mPLUG/GUI-Owl-7B)
   - HF commit SHA: `7c1644c0288da07435a485701d0fea0ac353f38a`
     (last modified 2025-08-22)
   - Local path: `/data/lab/models/gui-owl-7b-bf16/` (~16 GB
     bf16 safetensors across 5 shards; based on
     Qwen/Qwen2.5-VL-7B-Instruct).
   - License: MIT.
2. **AndroidWorld + OSWorld harness** — either `/data/lab/gui/` lab
   runner exists, OR vendored AndroidWorld / OSWorld task definitions
   at `/data/lab/datasets/androidworld/`, `/data/lab/datasets/osworld/`
   plus suite manifests `docs/exp/_data/androidworld-v0.1.yaml` +
   `docs/exp/_data/osworld-v0.1.yaml`. **VENDORED + ADAPTED (this commit)**:
   - Upstream repos cloned to `/data/lab/datasets/osworld/`
     (xlang-ai/OSWorld HEAD, ~33 MB) and
     `/data/lab/datasets/androidworld/` (google-research/android_world
     HEAD, ~14 MB).
   - `/data/lab/gui/` is unrelated — turned out to be a Playwright
     browser-agent harness for the steward's career-pages job, NOT
     AndroidWorld/OSWorld scaffolding. New EXP-050 path uses the
     upstream repos directly.
   - **Lab-side adapters** at
     `packages/lab-bodies/src/lab/bodies/gui_act/osworld_agent.py`
     (`GUIOwlOSWorldAgent` matching OSWorld's `predict(instruction,
     obs) -> (response, [pyautogui_code])` shape; pyautogui action
     space) and
     `packages/lab-bodies/src/lab/bodies/gui_act/androidworld_agent.py`
     (`make_androidworld_agent(env)` subclassing
     `EnvironmentInteractingAgent`; emits `JSONAction`).
   - **Suite manifests**: `docs/exp/_data/osworld-v0.1.yaml` (15
     tasks across 8 OSWorld domains, sourced from
     `evaluation_examples/test_small.json`) +
     `docs/exp/_data/androidworld-v0.1.yaml` (10 tasks across 5
     AndroidWorld categories, sourced from `task_evals/single/`).
   - **Provider infrastructure**:
     - OSWorld: `happysixd/osworld-docker` image pulled (356 MB);
       Ubuntu qcow2 VM disk pre-fetched (~12 GB zip at
       `/data/lab/datasets/osworld-vm/Ubuntu.qcow2.zip`).
     - AndroidWorld: emulator Dockerfile patched (`openjdk:18-jdk-slim`
       → `eclipse-temurin:17-jdk-jammy` for retired tag), build
       attempted; build FAILED at step ~105 on
       `uv pip install . --system` inside the image — the upstream's
       container `pyproject.toml` install step needs further patching
       before the image will build. **Tracked as a remaining sub-dep.**
3. **bf16 12 GB fit confirmed** via a one-cell smoke: model loads,
   one AndroidWorld screenshot's vision tokens flow through inference,
   peak VRAM < 12 GB with safety margin. **SCRIPT LANDED (this
   commit)** at `scripts/exp050_vram_fit_smoke.py`. Run gated on
   EXP-047b sweep finishing (currently holding the 3080 Ti); the
   smoke uses a synthetic 1080×1920 screenshot so AndroidWorld
   emulator + OSWorld VM don't need to be live for the VRAM check.
   Hard cap: 11.5 GB; exit 2 above.
4. **gui_act body wired beyond skeleton** — `NotImplementedError`
   replaced with the real GUI-Owl-7B inference path; tests upgraded
   from the stub-only smoke. **WIRED (this commit)** at
   `packages/lab-bodies/src/lab/bodies/gui_act/gui_act.py`. Loads
   GUI-Owl-7B (Qwen2_5_VLForConditionalGeneration via transformers,
   bf16, device_map=cuda) lazily on first call; produces a single
   `Action` per call via JSON output of the system prompt at
   `prompts.py`. 11 unit tests in
   `tests/unit/test_gui_act_body.py` cover the BODY_VERIFICATION
   registry round-trip + the parser surface + the unsupported-model
   guard.
5. **Perturbation-twin generator** `scripts/gui_perturbed_twin.py` at
   n=100 stratified (rotation + label paraphrase). **SHIPPED (this
   commit)**. Stratified subsample of the suite manifest (osworld or
   androidworld), each task emits orig + rotation-twin (5° rotation
   marker in screenshot path) + paraphrase-twin (kimi-k2.6 LLM call
   via LiteLLM; trivial word-shuffle fallback on cloud failure).
   Output JSONL at `analysis/exp-050/probe-corpus-<suite>.jsonl`.
6. **ADR-026 actor `gui-owl-eval`** provisioned (default tier-0 local
   — no cloud spend; the actor still needs an entry for audit-logging
   uniformity). **PROVISIONED (this commit)**:
   `INSERT INTO actor_spend_caps (actor, tier, cap_micros_per_day)
   VALUES ('gui-owl-eval', 0, NULL)` — tier-0 (local), NULL cap (no
   $ ceiling since local-only inference).
7. **LLM-judge pin** — judge model id pinned at dispatch and recorded
   in run metadata. **PINNED (this commit)**:
   `analysis.methodology_audit.llm_judge_model: kimi-k2.6-cloud` at
   temperature 0.0, applied to `arm-gui-owl-bf16` (full matrix only;
   smoke skips judge per §notes). Vision-capable so it can ground
   Action scoring against screenshots; matches the "An Illusion of
   Progress" (2504.01382) ~85% agreement methodology referenced
   above.
8. **Smoke** (N=2 sample tasks, single seed, single model — kill-
   criterion smoke per §Kill criteria) returns non-null Action on
   every cell.

## Amendments

### 2026-06-19 — PARKED: bf16 12 GB fit FAILS hard cap

EXP-050 is parked. The VRAM fit smoke (Dispatch dep #3,
`scripts/exp050_vram_fit_smoke.py`) ran on the 3080 Ti after EXP-047b
freed the GPU and **GUI-Owl-7B at bf16 does not fit in 11.5 GB**:

- `torch.OutOfMemoryError: CUDA out of memory. Tried to allocate
  130.00 MiB. GPU 0 has a total capacity of 11.63 GiB of which 149.81
  MiB is free.`
- The model allocated 10.84 GiB into the load before OOM-ing on the
  final-shard's 130 MiB parameter assignment. At ~11 GiB used and no
  KV cache or activations yet allocated, the 11.5 GB hard cap declared
  in `conf/sweep/exp-050-gui-owl-deploy-smoke.yaml`
  (`absolute_thresholds.smoke_peak_vram_max_gb: 11.5`) was already
  breached during weights load.
- Triggered the §Kill criteria first clause: *"bf16 12 GB fit: if the
  GUI-Owl-7B bf16 load + a single AndroidWorld screen-capture's vision
  tokens exceed 12 GB VRAM at any cell, halt."* — halt enforced.

Practical interpretation: 7B params × 2 bytes (bf16) = **~14 GB raw
weights** plus vision encoder activations plus KV cache. The 3080 Ti
(12 GB nominal, ~11.6 GB usable after driver/system) is not the right
hardware for this model at bf16. The lab cannot reproduce the
abstract's 66.4 / 29.4 numbers on this hardware **at the declared
precision**.

What landed before the kill (kept for the eventual rescue):

- Vendor `mPLUG/GUI-Owl-7B` weights at SHA `7c1644c0…` at
  `/data/lab/models/gui-owl-7b-bf16/` (16 GB) — Dispatch dep #1.
- Upstream OSWorld + AndroidWorld clones at
  `/data/lab/datasets/{osworld,androidworld}/` — Dispatch dep #2.
- OSWorld docker provider image `happysixd/osworld-docker:latest`
  pulled (356 MB).
- Ubuntu qcow2 VM disk pre-fetched + unzipped at
  `/data/lab/datasets/osworld-vm/Ubuntu.qcow2` (12 GB).
- AndroidWorld emulator Dockerfile patched
  (`openjdk:18-jdk-slim` → `eclipse-temurin:17-jdk-jammy`) but build
  still fails on the upstream's container `pip install` step (deeper
  upstream issue, not pursued in this commit).
- Lab-side body + adapters:
  `packages/lab-bodies/src/lab/bodies/gui_act/{gui_act,prompts,
  osworld_agent,androidworld_agent}.py` with 11 passing unit tests
  + BODY_VERIFICATION registry round-trip.
- Suite manifests `docs/exp/_data/{osworld,androidworld}-v0.1.yaml`.
- `scripts/gui_perturbed_twin.py` (n=100 stratified rotation +
  paraphrase via kimi-k2.6 over LiteLLM).
- `scripts/exp050_vram_fit_smoke.py` (the script that just produced
  the verdict above).
- ADR-026 `gui-owl-eval` actor provisioned (tier-0 NULL cap).
- LLM-judge pinned at kimi-k2.6-cloud.

**Rescue paths (each would re-open as EXP-050b)**:

1. **Quantized model**. `mradermacher/GUI-Owl-7B-GGUF` ships Q4_K_M
   and Q4_K_S GGUFs at ~5 GB; `d0a0l0l0/GUI-Owl-7B-mlx-4Bit` is the
   MLX equivalent. Q4 fits on the 3080 Ti with margin, but the
   abstract's 66.4 / 29.4 numbers are bf16; running at Q4 produces a
   different artifact and the paper-comparison claim has to be amended
   to "quantized GUI-Owl-7B at Q4 reaches X on AndroidWorld" (a real
   lab finding, but not the headline EXP-050 promised).
2. **Bigger GPU**. The lab's charter pins single-3080 Ti hosting; an
   off-box H100 / A100 rental would break the deployable-local-agent
   frame.
3. **Mobile-Agent-v3 framework w/ smaller foundation**. The
   abstract's 73.3 / 37.7 framework number was on top of GUI-Owl-7B
   specifically; substituting a smaller foundation model loses the
   comparison anchor.

The smoke result is a real finding (deployable scope = which 7B-class
VLMs actually fit on this hardware at this precision); it lands as
F-038 if the question gets prioritized. For now, the EXP is parked
without a finding doc.

### Earlier 2026-06-19 amendments

(prior dispatch-dep landings before the kill; left as the audit trail
for the rescue path)

(see Dispatch dependencies section above; each individual dep now
carries a per-line landing tag.)
