---
doc_id: adr-072-diffusion-domain-charter
title: 'ADR-072: Diffusion domain charter — agent-lab adds a generative diffusion track'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags: [lab, adr, charter, scope, diffusion, flow-matching, generative, research-tracks, nygard]
depends_on:
- kind: doc
  target: plan-diffusion-domain-expansion-2026-07-15
- kind: doc
  target: diffusion-domain-survey-2026-07-15-index
- kind: doc
  target: lab-charter
- kind: doc
  target: adr-053-scope-expansion-ai-ml-research-lab
- kind: doc
  target: adr-073-diffusion-execution-backbone
- kind: doc
  target: adr-074-diffusion-model-registry-licensing
- kind: doc
  target: adr-075-diffusion-content-safety-provenance
- kind: doc
  target: adr-076-diffusion-gpu-sharing-placement
---

# ADR-072: Diffusion domain charter — agent-lab adds a generative diffusion track

Date: 2026-07-15
Status: accepted (2026-07-15). Executes the "proceed with everything" decision recorded in
`plan-diffusion-domain-expansion-2026-07-15`; evidence base is the 15-agent survey at
`docs/research/diffusion-domain-survey-2026-07-15/`. This is the first of the ADR-072..076
pack (charter → backbone → registry/licensing → safety/provenance → GPU-sharing) and, per
ADR-053's track structure, opens a new research track at maturity rung 0.

## Context

The lab's mission (charter, ADR-053) is deployable **local agents that drive real software
workflows** — "broaden the object, keep the method." Generative diffusion/flow-matching
(image, video, audio, 3D, and diffusion-LLMs) is a large capability class that the existing
LLM-agent stack can *use as a tool*: the survey measured a model-agnostic +12–17%
compositional win from the generate → VLM-critique → regenerate loop, which is precisely the
"agent driving a real workflow" shape the lab exists to build. Much of the substrate is
already on-box (~130 GB of SDXL-stack assets cached; the card fits SDXL/Z-Image/FLUX-INT4
natively at bf16).

The risk is not capability but scope: diffusion is a bottomless field (image quality
leaderboards, world models, molecule design, 4D) and can eat the lab if adopted without a
boundary. The plan's §7 names this "scope gravity" as the structural risk. This ADR exists
to draw the boundary *before* any code lands — to say what is in, what is out, and what
"success" means, so the next four ADRs and eight build phases have a fixed frame to build
against rather than re-litigating scope per phase.

## Decision

**agent-lab adopts a "Generative diffusion" domain/track.** Its scope is the §1 taxonomy of
the plan doc, and its unit of success is **agent-driven generation pipelines that produce
assets** — not image-quality leaderboard standing.

**Scope = the taxonomy, verdict-classed.** Every leaf in the plan's §1 tree carries one of
four verdicts: **ADOPT-NOW** (Phases 1–4, on-box workhorse), **ADOPT-LATER** (Phases 5–7,
planned), **RESEARCH-TRACK** (EXP-gated, no production commitment), **OUT-OF-SCOPE** (named
so we stop re-litigating). At modality level: **Image** — the ADOPT-NOW core (SDXL + distills
+ ControlNet-Union, Z-Image-Turbo, FLUX INT4, Sana-Sprint) plus ADOPT-LATER Qwen-Image and
editors; **Video** — ADOPT-LATER at Phase 5 (Wan 2.2 5B quality, LTX-2B fast, VACE control);
**Audio** — ADOPT-LATER at Phase 5 (ACE-Step, Stable Audio Open, MMAudio, F5-TTS);
**3D/motion** — one ADOPT-LATER pipeline (TRELLIS → GLB, TripoSR preview); **language
diffusion (dLLMs)** — RESEARCH-TRACK only (draft/infill sub-engines inside AR agent loops,
not agent drivers). The full leaf-level table with per-model verdicts, quant, VRAM class and
sources lives in the plan doc §1 and is not duplicated here — the plan is the authoritative
scope register; this ADR is the durable frame.

**Unit of success ties to the charter.** A win is a working, agent-driven pipeline
(brand-kit, illustrated-doc, narrated-short, dataset-generation — plan §6) that produces a
usable asset under the lab's own discipline: two-axis metrics, pre-registration, gpu_lease
co-scheduling, safety + C2PA provenance as default-on lab code. A high HPSv2/aesthetic score
on a synthetic prompt set is a smoke signal, not the goal — same standard the lab applies to
LLM evals. Whether the decision was right is verified by EXP-D2 (does the critique loop pay,
replicated locally) and by at least one composed pipeline shipping an asset end-to-end
through the agent tool surface.

**OUT-OF-SCOPE lines are explicit and load-bearing.** The following are named out so they
are not re-opened as side quests: **molecule/protein diffusion** (orthogonal to the mission);
**world models / scene generation / 4D** (Genie/Oasis-class); **local training or full-
precision inference of 32B+ models** (FLUX.2, Qwen-20B full-precision, Wan-14B at 720p+) —
these route to a spend-gated cloud adapter tier, not the on-box path; and **closed-model API
dependence as a core capability path** (Mercury/Gemini Diffusion and equivalents) — cloud is
an approval-gated overflow tier, never the spine.

**Amendment rule (the scope-gravity defense).** Anything not already in the §1 taxonomy —
a new modality, a promotion of an OUT-OF-SCOPE line, a new production commitment for a
RESEARCH-TRACK item — requires a **charter amendment to this ADR**, not an ad-hoc side quest.
The EXP-gated phase ordering (RESEARCH-TRACK items ship a finding before they earn a
production pipeline) is the second defense.

## Consequences

### Positive
- A fixed scope frame lets the ADR-072..076 pack and the 8-phase build proceed without
  per-phase scope debate; the taxonomy is the shared contract.
- The critique-loop and composition pipelines directly extend the lab's core "agents driving
  workflows" thesis into a new, largely-on-box modality with a measured payoff.
- Success is defined against the lab's own discipline (deployable pipelines, pre-registered
  EXPs), immune to leaderboard drift.

### Negative
- A new `lab-diffusion` workspace package plus a `.venv-diffusion` runtime venv is real
  surface to maintain; how it slots (leaf sibling of lab-interp, torch behind an optional
  extra) is governed by ADR-073, not decided here.
- Committing to the ADOPT-NOW/LATER tiers implies a ~139 GB /home download budget and a
  standing GPU-contention tax — diffusion is a yielding tenant sharing one 12 GB card with
  EXP campaigns and the XTTS voice daemon (governed by ADR-076).
- The taxonomy's currency decays: models named ADOPT-LATER may be superseded before their
  phase; the plan doc (not this ADR) absorbs those churn edits.

### Neutral / TBD
- **Scope gravity remains the tracked risk.** The amendment rule and EXP-gating are the
  defense, but enforcement depends on discipline; treat any "just one more model outside the
  taxonomy" as the signal to write an amendment.
- Note-to-box calibration gap: the plan's latency/VRAM figures are extrapolated; EXP-D1/D6
  replace them with measured values before anything is promised.
- Cloud tier and dLLM RESEARCH-TRACK boundaries may need revisiting after first evidence;
  the governing ADR is the place to overturn a default.

## Alternatives considered

### Alternative A: Adopt diffusion as loose tooling, no charter ADR
Add pipelines opportunistically as needs arise, without a scope boundary. Rejected: this is
exactly the "scope gravity" failure mode — no fixed frame means every phase re-litigates
what's in, OUT-OF-SCOPE lines get re-opened, and the domain eats the lab. The survey and
plan already did the scoping work; encoding it as an accepted charter is cheap insurance.

### Alternative B: Cloud-API-first generative domain
Depend on hosted diffusion APIs (Mercury, Gemini Diffusion, fal/Replicate) as the core path
and skip the on-box stack. Rejected: violates the local-first, deployable-local-agent
mission; recurring spend; no interp/mech-analysis substrate; and the card already fits the
workhorse models natively. Cloud stays an approval-gated overflow tier for genuinely-too-big
models, never the spine.

## References

- `docs/plans/diffusion-domain-expansion-2026-07-15.md` — §1 taxonomy (authoritative scope
  register), §6 pipelines, §7 risks (scope gravity), §8 adopted defaults.
- `docs/research/diffusion-domain-survey-2026-07-15/` — 15-agent evidence base.
- ADR-073 (execution backbone) · ADR-074 (model registry + licensing) · ADR-075 (safety +
  provenance) · ADR-076 (GPU-sharing + placement) — the rest of the pack.
- ADR-053 (research-track structure) · `docs/charter.md` (deployable-local-agents mission).
