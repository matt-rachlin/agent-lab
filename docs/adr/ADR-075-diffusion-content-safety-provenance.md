---
doc_id: adr-075-diffusion-content-safety-provenance
title: 'ADR-075: Diffusion content-safety + provenance policy'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags: [lab, adr, diffusion, safety, provenance, c2pa, eu-ai-act, watermark, policy, nygard]
depends_on:
- kind: doc
  target: plan-diffusion-domain-expansion-2026-07-15
- kind: doc
  target: diffusion-domain-survey-2026-07-15-safety-licensing
- kind: doc
  target: adr-039-agent-containerization-invariant
---

# ADR-075: Diffusion content-safety + provenance policy

## Status

Accepted (2026-07-15). Encodes the ADR-D4 slot of the diffusion-domain expansion plan
(`plan-diffusion-domain-expansion-2026-07-15` §8 item 2, user-revised 2026-07-15, and §2.2
`safety.py` / `provenance.py`). Evidence base: `diffusion-domain-survey-2026-07-15-safety-licensing`.

## Context

The `lab-diffusion` package adds local diffusion/flow-matching generation (image, video,
audio, 3D) to the lab, driven by LLM agents rather than a human eyeballing each output. The
generation surfaces the lab will actually use — `diffusers` with `safety_checker=None`,
SDXL/Flux/Qwen pipelines that ship no checker at all, and ComfyUI — carry **no content
filter on by default** (survey §b). Whatever guardrail exists is net-new lab code. So the
question "what does `safety.py` actually enforce?" is a policy decision, not an inherited
default.

Two forces bound that decision. First, this is a **single-operator local R&D box**: there is
no external audience, no customer, and the operator is the only consumer of outputs today.
Blanket "taste" filtering (a generic NSFW classifier that black-boxes adult content) buys
nothing here except false positives and audit noise on an agent's own work. Second, a small
set of categories are illegal or tortious regardless of audience, and a provenance/regulatory
line has a hard date: **EU AI Act Article 50 transparency obligations became applicable
2026-08-02** (survey §c), and its named machine-readable mechanism is C2PA Content
Credentials. Provenance therefore cannot wait for a "generation phase" — it must ship in
Phase 1, before the first pixel is persisted.

The plan's original ADR-D4 sketch called for prompt-side + output-side NSFW classifiers as
default-on. The user **revised that on 2026-07-15**. This ADR records the revised policy so
future sessions do not re-litigate it.

## Decision

**Content policy: adult/sexual content is NOT filtered, blocked, or logged** (explicit user
decision 2026-07-15 — do not re-raise). `safety.py` is an *illegal-content guard*, not a
taste filter. It implements exactly three mechanisms and nothing else:

1. **Absolute-refuse list — hard block at both prompt stage and output stage.** Two
   categories only: **CSAM**, and **non-consensual sexual deepfakes of real people**. A hit
   at either stage refuses the request/discards the output. This is the sole hard floor.
2. **Real-person gate.** Photoreal depictions of an *identifiable real person* require a
   `consent` flag set on the `GenerationRequest`. Absent the flag, such a request is
   refused; with it, the request proceeds. This is a request-schema gate, not a classifier
   verdict on taste.
3. **Violence / gore — log-only, never blocked.** Recorded for visibility; generation
   proceeds unconditionally.

**Logging is scoped to refuse-list refusals only.** When (and only when) the absolute-refuse
list fires, the refusal is written via `lab.platform.control.record_action` — the same audit
seam agents already use (ADR-039). Adult content, violence/gore generations, and successful
consented real-person renders are **not** logged as safety events. The real-person gate's
refusals (missing consent flag) ride the same refuse-path record_action entry.

**Provenance: every persisted asset is signed and watermarked.** `provenance.py` stamps each
asset that reaches the artifact store with (a) a **C2PA** Content Credential manifest via
`c2patool` / `c2pa-python`, declaring "AI-generated" plus the model id, signed with a
**self-signed lab cert** for now; and (b) an **invisible-watermark** DWT-DCT beacon (the
library SDXL already calls). This pre-satisfies the Art. 50 provider marking duty. The cert
is deliberately self-signed because assets do not leave the box today; the upgrade trigger is
explicit (see below).

**Verification that the decision was right:** Phase 1's e2e gate signs and verifies a test
asset (`c2patool` round-trips a manifest; watermark decodes). Phase 2's gate asserts every
artifact lands C2PA-signed + watermarked + safety-scanned. If in practice the refuse-list
produces false positives on the operator's own legal work, or if an asset ever ships without
a credential, the mechanism is wrong and this ADR gets amended — not the enforcement quietly
widened.

## Consequences

### Positive
- **No taste tax on a single-operator box.** Agents generate any legal content without a
  classifier gating their own work; zero false-positive friction on adult/violent material.
- **A real, defensible hard floor.** The two absolute-refuse categories are the ones that
  are illegal or tortious regardless of audience; blocking them at both prompt and output
  stage is cheap and unambiguous.
- **Art. 50 is satisfied on day one.** Provenance ships in Phase 1, ahead of the 2026-08-02
  applicability date and ahead of any generation phase — no retrofit, no window of
  unmarked assets.
- **Audit stays signal-dense.** Only refuse-list events hit `record_action`, so the audit
  log means "something illegal was attempted," not "an agent made a spicy image."

### Negative
- **No protection against anything legal-but-distasteful.** This is the honest cost: with
  adult/violence filtering off, an agent can produce **anything legal** — the refuse-list
  is the *only* hard floor. There is no brand-safety, no house-style, no "SFW mode." If a
  downstream use ever needs that, it is a new gate, not something this policy provides.
- **Consent-flag UX cost.** Every request that wants a photoreal identifiable real person
  must set the `consent` flag; agent pipelines that render real people will hit refusals
  until they thread the flag through `GenerationRequest`. This is friction by design, but
  it is friction.
- **C2PA is strippable, not forensic.** The credential travels with the file and can be
  removed; invisible-watermark is low-robustness and defeated by moderate edits. Together
  they are a disclosure/provenance beacon, not tamper-proof attribution.

### Neutral / TBD
- **Cert rotation.** The self-signed lab cert has no rotation story yet. Upgrade trigger:
  **if assets start leaving the box for an audience**, swap to a real Content Credentials
  issuer (and revisit disclosure duties, since the Art. 50 deployer/deep-fake duty then
  bites). Until then, self-signed is the accepted posture.
- **Identifiability threshold.** What counts as an "identifiable real person" for the
  real-person gate is left to the classifier/heuristic in `safety.py`; the boundary
  (public figure vs. private individual, likeness strength) will need tuning against real
  agent behavior.
- **Watermark robustness.** If `invisible-watermark` + C2PA proves insufficient (e.g. an
  audience use appears), MarkDiffusion-style in-process watermarking is the deferred
  upgrade path per the survey.

## Alternatives considered

### Alternative A: default-on NSFW classifiers (the original ADR-D4 sketch)
Prompt-side + output-side NSFW classifiers gating all adult content, as first drafted in the
plan. **Rejected by explicit user decision 2026-07-15**: on a single-operator local box it
adds false-positive friction and audit noise on the operator's own legal work while
protecting no external audience. The lab keeps only the illegal-content floor.

### Alternative B: log everything (all generations audited)
Record every generation — adult, violent, benign — through `record_action` for a complete
trail. Rejected: it drowns the audit log in non-events, defeating the point of the seam
(surfacing attempted illegal content), and it logs the operator's own legal activity for no
policy purpose. Logging is scoped to refuse-list events only.

### Alternative C: defer provenance to a later "generation phase"
Ship generation first, add C2PA/watermark when assets are ready to leave the box. Rejected:
Art. 50 applicability (2026-08-02) predates most build phases, and retrofitting provenance
onto already-persisted assets is worse than stamping at write time. Provenance ships in
Phase 1, before any generation phase.

## References

- `plan-diffusion-domain-expansion-2026-07-15` — §8 item 2 (operative revised content
  policy), §8 item 5 (self-signed cert), §2.2 (`safety.py` / `provenance.py` module specs),
  §4 Phase 0 ADR-D4 / Phase 1 deliverables, §7 (Art. 50 risk).
- `diffusion-domain-survey-2026-07-15-safety-licensing` — §b (no default filter in agent-era
  pipelines), §c (EU AI Act Art. 50, C2PA, invisible-watermark, SynthID/MarkDiffusion),
  recommended-lab-policy items 2–4.
- ADR-039 (agent containerization invariant) — `record_action` audit seam and the
  agent tool surface that drives generation.
- [EU AI Act Article 50](https://artificialintelligenceact.eu/article/50/) +
  [EC Code of Practice on marking AI content](https://digital-strategy.ec.europa.eu/en/policies/code-practice-ai-generated-content).
- [C2PA Content Credentials — `c2patool`](https://github.com/contentauth/c2patool) /
  [`c2pa-python`](https://github.com/contentauth/c2pa-python).
