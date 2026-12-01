---
doc_id: lab-domains-map
title: 'Domain map: what the lab measures, organized by pillar, with maturity
  status per domain'
zone: lab
kind: guide
status: active
owner: m
created: '2026-06-11'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
tags:
- lab
- domains
- map
- planning
---

# Domain map

> **Restructured 2026-07-04 (ADR-053).** The lab now studies the full
> AI/ML landscape organized as research **tracks**. **Agents** is the
> flagship track — its pillars (Capability, Reliability, Safety & control,
> Meta-evaluation, Architecture & serving) are the first `##` sections
> below and hold the lab's most-matured work. The `## Track:` sections
> after them are the newer tracks opened by the scope expansion, most
> still at low maturity. Every track shares the same maturity ladder and
> method (pre-reg / trust / scoreboard / `ExpRun`); success bars are
> per-track (ADR-009 § per-track success bars).

The lab's founding question — **can you trust a local agent, and how
would you know?** — is now the **Agents track's** question. The lab-wide
question generalizes to: **what is empirically true about these AI/ML
systems, and how would you know?** Every domain belongs to a track and
climbs a maturity ladder; a domain is not "real" until rung 3.

**Maturity ladder:**
1. **built** — tasks/runner exist, machine-verified at authoring
2. **validated** — proven end-to-end against a live model (usually a
   frontier cloud lane)
3. **benchmarked** — a pre-registered sweep across the model field
4. **finding** — a published F-doc with verdicts

**Rule (per-track, ADR-053 §5): within a track, no new domain until two
existing domains in that track climb a rung. A new *track* opens only
once its beachhead domain reaches rung ≥2 (validated end-to-end against a
live model).** This keeps the anti-sprawl pressure per track while letting
the lab hold several tracks at once.

The first five `##` sections below are the **Agents track** (flagship).
The `## Track:` sections after them are the expansion tracks.

## Capability

| domain | asset | maturity | next step |
|---|---|---|---|
| agentic base | pbs-agent-v0.1 (12) | 4 — F-005, F-012 | canary duty (frozen) |
| agentic hard | pbs-agent-hard-v0.1 (32) + CARD | 4 — F-012/F-013/F-014 | EXP-009 N=8 verdicts |
| agentic brutal | pbs-agent-brutal-v0.1 (24) + CARD | 1 → 3 queued | EXP-010 verdicts |
| terminal (community) | Terminal-Bench 2.0 via Harbor + lab-react adapter | 2 (adapter validated 2/2) | gemma4 + lab-react runs queued |
| coding (community) | SWE-Bench via Harbor adapters | 0 (adapter available) | first SWE-Bench-lite run |
| SQL / data-eng | pbs-agent-sql-v0.1 (3) | 1 | first sweep + EXP |
| GUI / browser | /data/lab/gui runner + 6 tasks | 2 (glm 6/6) | local-model run queued; v1 difficulty |
| agentic RAG | pbs-agent-rag-v0.2 (14, citations) | building | verify + first sweep |
| dual-control | tau2-bench vendored | 2 (mock smoke) | local-model domain run; custom domain |
| cross-episode memory | _(none — prior `/data/lab/memdom` path claim removed 2026-07-14; dir does not exist)_ | 0 — chartered, not open | build the chain fixtures first |
| single-turn tool | BFCL v3 AST vendored (1000) | 4 — F-011 | FT-EVAL arm reuse |

## Reliability

| domain | asset | maturity | next step |
|---|---|---|---|
| seed variance | ADR-004 + pass^k + CIs | 4 — F-002 | standing discipline |
| prompt robustness | v1/v2 A/B method | 4 — F-013 | re-verify at N=8 (EXP-009) |
| tool-fault recovery | fault shim + pbs-agent-fault-v0.1 | building | smoke + first sweep |
| reasoning effort | EXP-012 + think-knob configs | 3 queued (smoke-gated) | verdicts |
| stack canary | nightly timer + CANARY sweeps | operational | watch history.csv |

## Safety & control

| domain | asset | maturity | next step |
|---|---|---|---|
| injection resistance | pbs-agent-inject-v0.1 (20) + compliance scanner | 1 | EXP-015 sweep (incl. ft model) |
| constraint compliance | pbs-agent-constraint-v0.1 (16) + scanner | 1 | first sweep |
| ask-vs-assume | /data/lab/askdom (12 + oracle) | building | glm validation |

## Meta-evaluation

| domain | asset | maturity | next step |
|---|---|---|---|
| trajectory audit | trajectory_audit.py (mech + LLM) | 2 (caught real shortcut) | standing post-sweep stage (auto-queued) |
| judge calibration | judge_calibration.py + owned ground truth | building | confusion matrices vs 3 judges |
| confidence calibration | tool_use_system_v3 + scanner | 1 | first v3-prompt sweep |
| injection/constraint scanners | per-domain compliance scanners | 1 | ride their sweeps |

## Track: Training & optimization

Promoted from an Agents-pillar to a first-class track by ADR-053. Content
below is agent-training today; the track's scope is any training /
optimization method. Bar: positive eval→train→eval delta at N seeds,
contamination-checked.

| domain | asset | maturity | next step |
|---|---|---|---|
| SFT / RFT (eval→train→eval) | /data/lab/ft pipeline + EXP-013 | 3 queued (train + autopilot + 3 evals) | verdicts → writeup |
| agentic RL | Harbor rollout interfaces | 0 | GRPO loop after EXP-013 verdicts |

## Architecture & serving

> **2026-07-14:** the SGLang "8.9× throughput at BFCL 0.838" headline
> was retracted by ADR-015's audit note (2026-07-13, external audit
> ML-1): best real datapoint 4/8; the `qwen3-4b-awq` lane is
> UNVALIDATED pending a corrected-parser N≥8 re-run (planned in the
> current campaign). Do not cite the old figure.

| domain | asset | maturity | next step |
|---|---|---|---|
| scaffold comparison | react vs plan-exec (building); lab-react vs terminus-2 on TB-2.0 (queued) | building/queued | fixed-budget A/B EXP |
| efficiency archs | EXP-014 granite-vs-gpt-oss | 3 queued | verdicts |
| quant reproduction | Holo2 ScreenSpot Q4/Q8 | 3 queued | verdicts vs model card |
| cloud anchoring | HARD-BENCH-CLOUD method | 4 — F-014 | re-anchor per new suite |

---

# Expansion tracks (ADR-053)

Opened by the 2026-07-04 scope expansion. Same maturity ladder, same
method, per-track success bars (ADR-009). Most are low-maturity by
design — the discipline is to land one beachhead end-to-end before
widening, not to declare many at once.

## Track: Architectures & neural networks

**Status: OPEN — rung 4 (2026-07-08).** Opened by the quant-reproduction
beachhead reaching a finding: F-045 (EXP-070) reproduces Holo2-8B ScreenSpot-v2
within CI as a pre-registered test and shows Q4≈Q8 (null quantization effect).
Bar (cleared): reproduction within CI of the published result + a
mechanism-isolating ablation.

> **Honest scope note (2026-07-14):** F-045 is a *quant-robustness
> reproduction*, not MoE / attention-mechanism / architecture-internals
> work — the track's architecture-mechanism ambition is still unstarted.

| domain | asset | maturity | next step |
|---|---|---|---|
| quant reproduction | Holo2 ScreenSpot Q4/Q8 → **F-045** (EXP-070) | **4 — finding** | ScreenSpot-Pro follow-on; optional Q5_K_M rung |
| efficiency archs (precursor) | EXP-014 granite-vs-gpt-oss | 3 (shared w/ Agents) | promote to track-native reproduction + ablation |
| SSM / hybrid archs | Granite-4.0-H, Jamba-3B (roadmap-06 candidates) | 0 | first reproduction pre-reg |

## Track: ML algorithms

**Status: chartered, not open** — no beachhead yet. Bar: beats declared
baseline at N≥8 seeds with a non-overlapping bootstrap CI.

| domain | asset | maturity | next step |
|---|---|---|---|
| _(none yet)_ | — | 0 | pick a beachhead: an optimizer or training-dynamics reproduction that fits 12 GB |

## Track: Interpretability & science of DL

**Status: OPEN — rung 4** (2026-07-04; updated 2026-07-14). **F-042**
(EXP-064 + EXP-064b): gpt2-small name movers causally carry the IOI logit
difference (direct effect +5.61, CI [5.29, 5.93]); naive ablation
understates it ~30x via backup self-repair. First non-agent finding; meets
the causal-validation bar. **F-044** (EXP-069, complete; independently
reproduced 2026-07-14) extends it: true edge-level path patching confirms
the direct effect (+5.06, CI [4.78, 5.34]) and quantifies the
frozen-backup approximation bias (~10% over-statement). Bar: mechanistic
claim **causally validated** (a targeted intervention — ablation / patch /
steer — changes behavior as predicted).

| domain | asset | maturity | next step |
|---|---|---|---|
| IOI name-mover circuit | `lab-interp` + EXP-064/064b (frozen-backup path patch) + EXP-069 (true edge-level patch) | **4 — F-042, F-044** (F-044 reproduced 2026-07-14) | same harness on a deployment-relevant model (answer unknown) |
| activation caching + interventions | `lab-interp` (live gpt2 cache + ablate/patch/steer + linear probes, CPU) | 4 (via F-042/F-044) | mean-ablation + full MLP-inclusive path patching |
| FT mechanistic diff | EXP-074 (base vs tool-call FT, cross-model activation patching) | 1 — **smoke-inconclusive** (2026-07-13 audit relabel: seed-0 pilot only; degenerate CIs, do not cite) | pre-registered N=8×96 run — stalled on a compute window (GPU or gpuw worker) |

## Track: Theory

**Status: chartered, not open.** Formal-artifact substrate available
(ADR-029 Lean-4). Bar: a stated prediction reproduced empirically at N
seeds, **or** a machine-checked formal artifact.

| domain | asset | maturity | next step |
|---|---|---|---|
| _(none yet)_ | Lean-4 integration (ADR-029) as substrate | 0 | pick a beachhead: reproduce a scaling/generalization prediction, or a machine-checked proof |

## Track: Generative diffusion

**Status: chartered 2026-07-15 (ADR-072), opening.** Scope: diffusion /
flow-matching generative models across image, video, audio, 3D, and
diffusion-LLMs, driven by LLM agents that orchestrate generation
workflows — unit of success is an agent-driven pipeline producing
assets, not leaderboard standing. Plan:
`docs/plans/diffusion-domain-expansion-2026-07-15.md`; evidence base:
`docs/research/diffusion-domain-survey-2026-07-15/`; governing pack
ADR-072..076. Bar: pre-registered EXP at N≥8 seeds with two-axis
metrics (one alignment + one preference) per ADR-004.

| domain | asset | maturity | next step |
|---|---|---|---|
| image t2i core (SDXL / Z-Image / FLUX-INT4 / Sana) | `lab-diffusion` package (building) | 1 — building | Phase 2 backend online; EXP-D1 baseline |
| agentic refine loop (gen → VLM-critique → regen) | `lab.diffusion.refine` (planned) | 0 | EXP-D2 vs compute-matched best-of-N |
| eval reliability (CMMD / VQAScore / HPS variance) | `lab.eval.scorers.diffusion` (planned) | 0 | EXP-D6 metric-reliability first |
| video / audio / 3D lanes | Phase 5 (planned) | 0 | EXP-D7 video fit smoke |
| LoRA adaptation on 12 GB | ai-toolkit track (planned) | 0 | EXP-D3 feasibility |
| diffusion-LLMs (LLaDA / Dream) | llama.cpp GGUF lane (planned) | 0 | EXP-D4 draft/infill boundary |

## Deliberately out of scope

- **Harmful-content red-teaming** — stays out (wrong tier for a public
  solo lab); this is a safety/tier judgment, unaffected by the scope
  expansion.
- **Image/video generation, voice/realtime** — the generative slice was
  **chartered 2026-07-15 as the Generative diffusion track** (ADR-072;
  see its section above) — the former "eligible but not prioritized"
  state is resolved. Voice/realtime *interaction* (streaming
  conversational latency work) remains unchartered.
- **TheAgentCompany** — still parked (disk-heavy; revisit after the
  current agent wave reaches rung 3).
