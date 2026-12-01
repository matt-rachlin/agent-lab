---
doc_id: adr-074-diffusion-model-registry-licensing
title: 'ADR-074: Diffusion model registry + licensing policy'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags: [lab, adr, diffusion, registry, licensing, provenance, safetensors, gguf, nygard]
depends_on:
- kind: doc
  target: plan-diffusion-domain-expansion-2026-07-15
- kind: doc
  target: diffusion-domain-survey-2026-07-15-safety-licensing
- kind: doc
  target: adr-017-workspace-package-boundaries
---

# ADR-074: Diffusion model registry + licensing policy

## Status

Accepted (2026-07-15). Executes the Phase-0 ADR-D3 decision in
`plan-diffusion-domain-expansion-2026-07-15` §2.2 / §3 / §8-item-1; the license-bucket
evidence is `diffusion-domain-survey-2026-07-15-safety-licensing`.

**Amended 2026-07-15** — rule 2 widened from "safetensors-only" to "safe-container-only"
(`safetensors` + `gguf`). See §"Amendment 2026-07-15: GGUF admitted to the format gate".

## Context

The `lab-diffusion` domain will let LLM agents load and run image / video / audio / 3D
generative models on the shared box. Unlike the LLM stack — where the lab loads a handful
of hand-picked GGUFs — the generative ecosystem is a minefield of *sharp, non-obvious
license boundaries* and a *live code-execution supply chain*. Three license buckets
dominate and their edges cut: Apache-2.0 permissive (Flux-schnell, Qwen-Image, Wan 2.2,
ACE-Step), revenue/MAU-gated community licenses (SD3.5 + Stable Audio Open at a $1M
total-company-revenue cliff that *terminates* on crossing; HunyuanVideo at 100M MAU with
EU/UK/KR carve-outs), and non-commercial research licenses (every Flux `[dev]` variant,
Sana, F5-TTS). The traps are structural, not cosmetic: a Flux-dev output is commercially
usable but the *model* is not; a LoRA fine-tuned on a non-commercial base is itself a
non-commercial derivative regardless of what its author labels it — the single
most-violated term on Civitai; even a swapped VAE carries the base license.

The supply chain is the second hazard. Pickle checkpoints (`.ckpt`, `.bin`, `.pt`)
deserialize arbitrary Python and grant RCE on load; ~1.3M pickle files still live on HF and
2025 saw multiple scanner bypasses (PickleScan CVEs, broken-pickle models that error in
`torch.load` yet still execute). Community hubs (Civitai foremost) compound this:
unverifiable provenance, frequent pickle format, and routinely-mislabeled base-model
licenses. HF scanning is defense-in-depth, not a guarantee.

The third pressure is agentic: an LLM — not a human — selects the model for a generation
request, so license compliance cannot be a human eyeballing a download page. It must be a
machine-checkable property carried on every model the domain can load, enforced at
selection time. The plan's §8-item-1 default sets the posture: internal R&D today with a
commercial-clean bias. This ADR encodes that posture as data + structure. The
artifact-store schema rides here (plan §2.2) so a sixth ADR is only needed if the schema
review turns contentious.

## Decision

**Every model, LoRA, or fine-tune the domain can load MUST have a registry entry carrying
license metadata; the registry is the single structural gate on what an agent may select,
and it is enforced by data, not by convention.** Six rules, all with teeth:

**1. Registry field set (per-model).** Each entry carries: `license_id`, `commercial_ok`
(bool/conditional), `revenue_or_mau_gate`, `output_rights` (distinct from model rights —
Flux-dev's output-usable-but-not-to-train-competitors case), `derivative_inherits`,
`jurisdiction_exclusions`, `provenance_source` (HF-canonical vs community-unverified),
`format` (safetensors/pickle), and `scanned` (HF scan status) — alongside the operational
fields `id`, `family`, `params`, `quant`, disk `path`, and VRAM class. An entry missing any
license field is invalid and refuses to load.

**2. Safe-container-only format gate — no pickle checkpoints, ever.** `registry.py` refuses
to load any weight whose `format` is not in `LOADABLE_FORMATS` (`safetensors`, `gguf` — see
the 2026-07-15 amendment; the rule was safetensors-only as first accepted). There is no
unsandboxed-pickle path in the loader at all; pickle is simply out. This removes the single
largest RCE surface by construction rather than by scanning-and-hoping.

**3. Community hubs are untrusted provenance.** HF-canonical sources are preferred and are
the only ones that may set `provenance_source: hf-canonical`. Civitai and other community
files require an explicit `scanned` status AND a recorded provenance review before an entry
may be created; absent both, license and safety are treated as *unknown* and the model is
un-loadable. Civitai license tags are never authoritative.

**4. Intent gating.** Every `GenerationRequest` carries an `intent` field
(`internal | commercial`). Agent-selectable model pools are filtered to
`commercial_ok=true` (the Apache/MIT set — Z-Image, Qwen, schnell, HiDream, Wan, ACE-Step,
MMAudio, Chatterbox, TRELLIS) by default. Models marked `internal_only=true` (Flux-dev,
Sana, F5-TTS) are excluded from the default pool and require an explicit `intent=internal`
request to select. An agent cannot reach a non-commercial model without the request
declaring internal intent.

**5. Derivative inheritance is enforced structurally.** A LoRA / fine-tune / merge inherits
its base model's license restrictions. A Flux-dev LoRA is non-commercial, full stop — the
registry computes the derivative entry's `commercial_ok` and `internal_only` from the base
entry via `derivative_inherits`, not from author-supplied metadata. The most-violated term
on Civitai becomes un-representable-as-commercial in our registry.

**6. Disk routing.** All weights live on the /home HF cache (`~/.cache/huggingface`, 555 GB
free), never on /data RAID0 (88% full, no redundancy). The registry `path` must resolve
under /home; a /data path is rejected.

**Data shape + Postgres mirror.** Registry data is per-model YAML files, directory-
discovered and **append-only** — parallel build lanes add files, and there is no central
index to merge (plan §4 steward-lane rule). The registry is mirrored into a Postgres
`gen_models` table (db `lab`, new migration) so Heddle and ad-hoc SQL read license policy
directly without importing the package. **This ADR owns that schema:**

```
gen_artifacts(id, sha256, modality, path, thumb_path, bytes, width/height/duration,
              created_at, run_ref, exp_slug)
gen_jobs(id, request_json, backend, model_id, seed, status, started/finished,
         gpu_lease_held_ms, error, cost_usd NULL)
gen_scores(artifact_id, metric, value, metric_version, judge_model, prompt_hash)
gen_lineage(artifact_id, parent_artifact_id, edge_kind)
gen_models(registry mirror: the license field set above)
```

**Verifying the decision was right:** `lab diffusion models --json` lists every registry
entry with populated license fields from a fresh shell; a request with `intent=commercial`
never returns a `commercial_ok=false` model; constructing a Flux-dev LoRA entry yields
`commercial_ok=false` regardless of input; and a pickle-format or /data-path entry is
refused at load.

## Amendment 2026-07-15: GGUF admitted to the format gate

**What changed.** `LOADABLE_FORMATS` goes from `{safetensors}` to `{safetensors, gguf}`.
Rule 2 is now a *safe-container* gate, not a *safetensors* gate. `PICKLE_FORMATS`
(`pickle`/`ckpt`/`bin`/`pt`/`pth`) is untouched and still refused unconditionally.

**Why.** The original rule conflated two different things: the *property we care about*
(the file cannot execute code on load) and the *one format we had that satisfied it*
(safetensors). GGUF satisfies the same property and was excluded only because we had not
yet needed it:

- **GGUF is a declarative tensor container, not a program.** Its structure is a magic
  number + versioned header, a key/value metadata table of scalars/strings/arrays, and
  tensor blobs described by (name, shape, dtype, offset). There is no opcode stream, no
  callable reference, no import-by-name — nothing in the format's grammar that can *name*
  code to run. This is the same structural argument that admitted safetensors (header +
  JSON metadata + raw blobs).
- **Pickle is categorically different, and the difference is by design.** `pickle`'s
  `REDUCE`/`GLOBAL` opcodes exist *in order to* import arbitrary modules and call arbitrary
  callables during deserialization; that is the format working as specified, which is why
  scan-then-load is a losing game (2025's PickleScan CVEs, broken-pickle-still-executes).
  Refusing pickle remains correct and non-negotiable.
- **The honest residual risk is parser memory-safety, and it is a tie.** Neither container
  is *magically* safe: a malformed GGUF can in principle trip a bug in whatever parses it,
  exactly as a malformed safetensors header can. That is a bounded, patchable
  implementation-quality risk that both formats share — not the unbounded, by-design
  execution grant pickle makes. Our GGUF path parses via the pure-Python `gguf` package
  under `diffusers`' `GGUFQuantizationConfig` (numpy/torch buffer reads), not llama.cpp's
  C parser, so the historical llama.cpp GGUF CVEs are not on this code path.

Refusing GGUF therefore bought no security; it only pushed real work (FLUX-class 12B models
on a 12 GB card — quantization is the *only* way they fit) outside the registry, which is
the one place license + provenance policy is enforced. A gate that makes the compliant path
impossible gets bypassed, and a bypassed gate protects nothing. Admitting GGUF keeps those
models *inside* the gate, where rules 1/3/4/5/6 still bind.

**What this does NOT relax.** GGUF entries clear every other rule unchanged. In particular
rule 3 still bites hardest here: GGUF weights are almost always *requantizations by third
parties* (city96, QuantStack, mradermacher), so they are `community-unverified` provenance
and need `scanned=True` + `provenance_reviewed=True` before they load. The format gate
moving does not make an unreviewed community quant loadable — it just stops the format
alone from being the refusal.

**Consequences of the amendment.**
- `flux1-dev-gguf-q5` (EXP-080's hero-image quality anchor) becomes loadable; it replaces
  the pre-registered nunchaku `svdq-int4` arm, which has no installable wheel for this box
  (sm_86 / py3.12 / torch 2.9) — see `docs/exp/EXP-080-local-t2i-baseline.md` §deviation.
- `qwen-image-q4` and `qwen-image-edit-q4` flip to loadable in the same pass. They were
  marked non-loadable *only* because of rule 2; both are Apache-2.0 and their refusal was
  the format gate, not a license or provenance judgment. Each still had to clear rule 3 on
  its own merits (provenance review recorded on the entry) to actually load.
- A GGUF-specific operational field (`gguf_file`) appears on registry entries: a GGUF repo
  ships many quantizations side by side, so the entry must name the exact file. Unlike a
  safetensors diffusers repo, `path` alone does not identify the weight.

**Alternative rejected: per-entry `format_override` / an allow-flag.** Let an entry opt out
of the format gate. Rejected for the same reason the gate is a module constant and not a
per-entry field: it turns a structural property into a data-entry decision, and rule 1's
whole thesis is that a data-entry error must not be able to defeat the gate. Widening the
constant is reviewable in one place; a per-entry escape hatch is not.

## Consequences

### Positive
- License compliance is a machine-checkable property, enforced at agent selection time,
  not a human's download-page memory.
- The safetensors-only gate eliminates the largest RCE surface by construction.
- Derivative inheritance makes the most-violated Civitai term un-representable-as-commercial.
- Heddle + SQL read policy directly from `gen_models`; the model-registry view surfaces
  ADR policy visibly (license-badge column) with zero package coupling.
- Append-only YAML discovery lets parallel build lanes add models with no merge conflicts.

### Negative
- **Enforcement is only as good as registry data entry.** A wrong `commercial_ok` or a
  mislabeled base propagates silently. This is named as the residual risk (plan §7); the
  mitigation is HF-canonical-preferred sourcing + provenance review for community files,
  but a data-entry error defeats the gate. Registry entries for community assets should be
  reviewed by a second agent/human before commit.
- Safetensors-only excludes some legitimately-useful community assets shipped only as
  pickle; those must be reconverted or skipped — accepted.
- The registry duplicates state into Postgres; the YAML files are canonical and the mirror
  is derived, so a mirror-drift bug is possible (mitigated by regenerating from YAML).

### Neutral / TBD
- The audit story: every load records the resolved model id + license fields; refusals
  (format/intent/provenance) should be logged so a denied selection is inspectable. The
  precise log channel is deferred to the safety/provenance ADR's `record_action` path.
- `revenue_or_mau_gate` values are informational today (internal R&D posture); they become
  load-bearing only if a deliverable ships commercially at scale — revisit then.
- Schema ownership sits here; if the Phase-1 migration review surfaces contention, a
  dedicated schema ADR splits out.

## Alternatives considered

### Alternative A: Convention + code review, no structural registry
Document the license rules in a runbook and rely on agents/humans to honor them.
Rejected: an LLM selecting a model at request time has no runbook in its context, and the
Flux-dev-LoRA inheritance trap is exactly the kind of non-obvious term that convention
misses. The lab's discipline is "structure, not convention" (cf. the two-axis scorer
contract); license policy earns the same treatment.

### Alternative B: Scan-and-allow pickle in a sandbox
Permit pickle loads via a sandboxed subprocess with `weights_only=True` under an explicit
override, as the survey's fallback allows. Rejected for the registry loader: 2025's
PickleScan CVEs and broken-pickle-still-executes cases show scan-then-load is not a
guarantee, and the domain has a safetensors alternative for every adopt-now model. A
no-pickle-path loader is strictly simpler and safer; the sandbox-override is deferred until
a concrete model exists only as pickle and is worth the risk.

### Alternative C: Trust HF's scan as sufficient, skip provenance fields
Rely on HF's Picklescan/ProtectAI/JFrog stack and drop `provenance_source` / `scanned`.
Rejected: HF scanning is defense-in-depth with documented 2025 bypasses, and it says
nothing about *license* mislabeling, which is the Civitai failure mode. Provenance and scan
status must be first-class registry fields.

## References

- `plan-diffusion-domain-expansion-2026-07-15` §2.2 (registry field list + gen_models
  mirror + artifact-store schema), §3 (disk routing), §8-item-1 (adopted license posture).
- `diffusion-domain-survey-2026-07-15-safety-licensing` — license matrix, Flux-dev LoRA
  inheritance trap, Civitai provenance risks, safetensors-vs-pickle supply chain.
- ADR-017 — package boundaries (`lab-diffusion` as a leaf sibling of `lab-interp`).
- BFL FLUX [dev] Non-Commercial License v2.0; Stability Community License ($1M gate);
  HF Pickle Scanning docs — primary sources in the survey note.
