---
doc_id: adr-054-interpretability-track-mechanistic-method
title: 'ADR-054: Interpretability track — mechanistic method (TransformerLens, causal-validation bar)'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-04'
last_updated: '2026-07-04'
last_verified: '2026-07-04'
tags:
- lab
- adr
- interpretability
- mechanistic
- transformer-lens
- research-track
- nygard
depends_on:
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
  target: runbook-mech-interp-hooks
- kind: code
  target: packages/lab-interp/src/lab/interp/hooks.py
- kind: code
  target: packages/lab-interp/src/lab/interp/probes.py
---

# ADR-054: Interpretability track — mechanistic method

Date: 2026-07-04
Status: accepted (2026-07-04) — see § Decision.

## Status

Accepted (2026-07-04). This is milestone 1 of roadmap-2026-07's plan to
open the Interpretability track that ADR-053 chartered. It is the ADR the
`lab.interp` module docstrings and `lab-interp/README.md` promised as
"forthcoming ADR-028" — a reference never authored. **ADR-028 stays
unused**; this decision takes the next chronological number (054), and
the dangling references are repointed here. The methodological framing
below is a commitment; specific model / hook-point / probe choices are
deferred to each probe EXP's pre-registration (ADR-004).

## Context

ADR-053 opened the Interpretability track with `lab-interp` as its
beachhead, at **rung 1**: built but validated only against mocked tests.
What exists in `packages/lab-interp/` today, read from source:

- `hooks.py` — `install_activation_cache(model_name, layers=,
  hook_points=)` loads a TransformerLens `HookedTransformer` and returns
  an `ActivationCacheHandle` (context manager). `handle.forward(prompt)`
  runs `run_with_cache` and returns `dict[str, torch.Tensor]` keyed by
  hook point. TransformerLens is imported lazily (base install stays
  clean; a clear `RuntimeError` if the `interp` extra is absent). **This
  path is read-only — it captures activations; it does not intervene.**
- `probes.py` — a **stub**. `LinearProbe` is a placeholder dataclass;
  `attach_linear_probe` raises `NotImplementedError` by design (fail loud
  rather than return a silently-untrained probe). The training/eval loop
  is unbuilt.
- No ablation / activation-patching / steering primitive exists anywhere
  in the module.

The gap between what exists (read-only caching) and what the track's
success bar requires (causal validation) is the thing this ADR has to
name, so the track's work is scoped honestly rather than assumed.

## Decision

The Interpretability track studies **mechanisms in small local models via
activation analysis + causal intervention, on the TransformerLens
substrate, gated by a causal-validation bar.** Six commitments:

### 1. Framework: TransformerLens (already vendored, lazily)

`HookedTransformer` gives named hook points, `run_with_cache`, and the
ablation/patching primitives mech-interp needs, and it is the field's
canonical tool — reproductions and papers speak its idioms. The lazy
import in `hooks.py` stays: `import lab.interp.hooks` must not pull torch
+ transformer_lens into every process. nnsight / pyvene are noted as
alternatives (§ Alternatives) but not adopted now.

### 2. The causal-validation bar (the track's success predicate)

Per ADR-009 § per-track success bars, an interpretability claim is
`verified` only when a **targeted intervention changes model behavior as
the claim predicts** — ablate the head / patch the activation / steer the
direction, and observe the predicted behavioral delta. A probe that
merely *reads out* a feature from activations is **correlational
evidence: necessary, not sufficient.** This is the load-bearing
methodological line. Its direct consequence: **the read-only code today
cannot, on its own, produce a rung-4 finding** — intervention tooling
(§ 3 of the roadmap milestones) is a prerequisite, not an optional extra.

### 3. Model targets that fit the 12 GB envelope

`hooks.py` records the measured budget: **qwen2.5-7b in bf16 fits at the
edge** (~14 GB headline → ~11 GB with attention/MLP folding); **qwen3-14b
does NOT fit and OOMs at load.** For iteration speed and cleaner,
better-studied circuits, **prefer smaller TransformerLens-canonical
models** (GPT-2 small/medium, Pythia-1.4b/2.8b) for early probes; reserve
qwen2.5-7b for claims that must be made on a deployment-relevant model.
The exact model is pinned (with revision) in each probe's pre-reg, not
here.

### 4. Persistence + reproducibility (same invariant as every track)

Interp EXPs use `ExpRun` (incremental trace + atomic checkpoint + MLflow
run) exactly like agent sweeps. Activation caches are large tensors:
store them as MLflow artifacts or under `/data/lab/`, **never in the
repo**. Every run pins model id + revision + seed so a cache is
regenerable.

### 5. Containerization boundary (ADR-039 does NOT apply here)

Per ADR-053 §3, an interpretability probe is **not an agent given tool
access** — it loads a model and reads/patches activations. It therefore
does **not** require a `CONTAINER_SPEC` and the lab-dispatch agent gate
does not apply. Containerizing an interp run for reproducibility is
allowed but optional; it is not the ADR-039 invariant.

### 6. Pre-registration shape for interp EXPs (ADR-004)

A probe EXP pre-registers, before running: the **mechanistic hypothesis**
(which layer / head / direction carries which feature or behavior), the
**intervention** (ablation / patching / steering) that will test it, the
**predicted behavioral effect**, N seeds where any step is stochastic,
and bootstrap CIs on the effect. The hypothesis must be **falsifiable by
the intervention** — if no intervention outcome could disconfirm it, it
is not a pre-registrable interp claim.

## Consequences

### Easier
- `lab-interp` gets a decided method and a clear next build: intervention
  primitives + the `probes.py` fill-in, both scoped by § 2.
- Interp findings plug into the existing trust ladder + scoreboard + MLflow
  with no new epistemic machinery.
- The 12 GB box is a *good* interp environment: small-model mechanistic
  work is where circuits are legible and VRAM is ample.

### Harder
- The causal-validation bar (§ 2) is strict: it forbids shipping a
  probe-only "we found feature X" result as a finding. Correlational
  results are signal, not findings. This is deliberate and raises the
  build cost of the first finding (intervention tooling must land first).
- Two net-new build items before a rung-4 finding: an intervention API on
  `ActivationCacheHandle` (patch/ablate, not just read) and the
  `probes.py` training/eval loop.

### Risks
- **TransformerLens model coverage** — not every local model has a clean
  `from_pretrained` port; a deployment-relevant model may lack support.
  Mitigation: prefer supported models (§ 3); treat a port as its own
  scoped task when a specific model is required.
- **Interpretability illusions** — probes/attributions that look
  mechanistic but are confounds. Mitigation: the § 2 causal bar exists
  precisely to filter these; adversarial/refutation checks per ADR-008
  apply to interp findings as to any other.
- **Cache-size blowup** — full-model caches are large. Mitigation:
  `hook_points` / `layers` filtering (already in the API), artifact
  storage off-repo (§ 4).

## Alternatives considered

- **nnsight / pyvene instead of TransformerLens.** Rejected for now:
  TransformerLens is already vendored and lazily wired, is the field
  lingua franca for the small-model circuit work this track starts with,
  and switching costs nothing we've spent. Revisit if we need
  remote-model tracing or multi-framework intervention nnsight does
  better.
- **Ship probe-readout results as findings (drop the causal bar).**
  Rejected: correlational feature-readout is the classic interpretability
  illusion; admitting it as a finding would import exactly the
  unreliability the lab's trust ladder exists to prevent.
- **Back-fill ADR-028.** Rejected: ADR numbers are chronological
  decision records; a 2026-07-04 decision numbered 028 among June's ADRs
  misleads. The dead reference is repointed to this ADR instead.

## Implementation

Tracks roadmap-2026-07's Interpretability milestones:

1. **(this ADR)** — method decided.
2. **First live-model activation cache** — load a supported small model
   via `install_activation_cache`, cache a real forward pass, replace the
   mocked smoke with a live test. Lifts `lab-interp` to rung 2 and
   **opens the track**.
3. **Intervention API + `probes.py` fill-in** — add ablation/patching to
   `ActivationCacheHandle`; implement `attach_linear_probe` + fit/eval per
   the `probes.py` ROAD. Required by the § 2 bar.
4. **First pre-registered probe EXP** (ADR-004 + `ExpRun`) → **first
   interpretability finding** (F-NNN, trust-laddered, evidence-linked).

## Implementation update 2026-07-04 — M1–M2 landed, track OPEN

Milestones 1 and 2 are done. This ADR (M1) recorded the method. M2 landed
the first live-model activation cache: `install_activation_cache` gained a
`device` param, and `tests/integration/test_lab_interp_live_cache.py`
loads gpt2 on CPU, caches real residual-stream activations at layers
0/6/11, and asserts shapes + finiteness (green, 9.5s). That lifted
`lab-interp` from rung 1 to **rung 2**, so by ADR-053 §5 the
**Interpretability track is now open**. Install command is
`uv sync --all-packages --all-extras` (the module docstrings' earlier
`uv sync -E interp` was stale for uv 0.10 and is corrected in-tree).

## Implementation update 2026-07-04 (b) — M3 intervention API + probes landed

The **causal path is now built** (ADR-054 §2's prerequisite):

- `ActivationCacheHandle` gained `logits(prompt)`, `run_with_intervention(prompt, interventions)`,
  and the intervention builders `zero_ablation` / `mean_ablation` /
  `patch_activation` / `add_direction` (TransformerLens `run_with_hooks`).
  The read-only limitation named in § Context is resolved.
- `probes.py` is no longer a stub: `LinearProbe` + `attach_linear_probe`
  train a linear read-out on cached activations (fit / evaluate), torch
  imported lazily to keep the base module import-clean.
- Live validation on gpt2/CPU (`tests/integration/test_lab_interp_live_intervention.py`,
  green, 10.5s): **zero-ablating `blocks.6.hook_resid_post` moves the
  next-token logits by >1.0** (the causal delta the bar is defined over);
  a self-patch is verified to be the identity; a probe fits real
  activations to separate two topics. Unit tests are mocked + torch-guarded.

What this does **not** yet do: it is the *tooling*, not a *finding*. The
§ 2 bar is met only by a **pre-registered probe EXP** whose intervention
moves behavior as its hypothesis predicts (roadmap M3 → rung 3), followed
by the first interpretability **finding** (M4). Those remain open.

## Implementation update 2026-07-04 (c) — M3/M4 landed, §2 bar MET

EXP-064 + EXP-064b (renumbered from 063/063b to avoid a same-branch
collision) closed it. EXP-064b's frozen-backup path patch (freeze
`blocks.{9,10,11}.attn.hook_z` to clean, then ablate) shows the gpt2-small
name movers causally move the IOI logit diff by **+5.61 (CI [5.29, 5.93])**,
head-specific vs control, while EXP-064's naive ablation was INCONCLUSIVE
(+0.18) — the backup-name-mover / Hydra confound. This **meets the § 2
causal-validation bar** and lands **F-042** (`validity_passed`), the first
non-agent finding → `lab-interp` at rung 4. The § 2 prediction (naive
ablation cannot, on its own, produce a rung-4 finding) is itself confirmed:
it took the path patch, not the ablation, to clear the bar.

## References

- ADR-053 — chartered the track; §3 fixes the containerization boundary.
- ADR-009 § per-track success bars — the causal-validation bar this ADR
  operationalizes.
- ADR-004 (pre-reg), ADR-008 (trust ladder) — the invariant method.
- `runbook-mech-interp-hooks` — the hooks runbook.
- `packages/lab-interp/src/lab/interp/{hooks,probes}.py` — the code this
  decision governs; the `probes.py` "ADR-028 (forthcoming)" references are
  repointed here.
