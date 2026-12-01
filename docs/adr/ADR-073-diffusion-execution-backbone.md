---
doc_id: adr-073-diffusion-execution-backbone
title: 'ADR-073: Diffusion execution backbone — diffusers-first hybrid'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags: [lab, adr, diffusion, serving, comfyui, diffusers, sandbox, gpu, nygard]
depends_on:
- kind: doc
  target: plan-diffusion-domain-expansion-2026-07-15
- kind: doc
  target: diffusion-domain-survey-2026-07-15-serving-infra
- kind: doc
  target: adr-039-agent-containerization-invariant
- kind: doc
  target: adr-052-web-agent-egress-bridge-proxy
- kind: doc
  target: adr-071-heddle-absorbs-loom
---

# ADR-073: Diffusion execution backbone — diffusers-first hybrid

Status: accepted (2026-07-15). Executes the decision recorded verbatim in
`plan-diffusion-domain-expansion-2026-07-15` §2.3, grounded in the serving-infra survey
note `diffusion-domain-survey-2026-07-15-serving-infra`.

## Context

The new `lab-diffusion` domain (plan §2) needs an execution substrate for programmatic,
LLM-agent-driven generation on one shared RTX 3080 Ti (12 GB, Ampere SM86 — bf16 yes, **no
FP8 tensor cores**), 64 GB RAM, rootless podman + NVIDIA CDI, GPU shared with the local LLM
stack (llama-swap / XTTS). The consumers are agents and Python code, not a human at a
canvas, so reproducibility, dependency hygiene, and precise VRAM control are the north
star.

The serving survey compared the field. Pure `diffusers` gives deterministic, `uv.lock`-
pinned, unit-testable pipelines with first-class offload primitives, but you build exotic
multi-stage pipelines yourself. ComfyUI has the huge node ecosystem — but that ecosystem is
its liability: custom nodes are arbitrary Python executed in the server process, and this is
a **documented, repeated, in-the-wild attack surface** (see § Consequences for the concrete
incidents). SwarmUI and Forge are human-UI / multi-GPU oriented with no agent-first
advantage; InvokeAI is a cleaner queue+API but another service to containerize with a
less-documented graph API. The decision must also cooperate with the existing GPU mutex
(`lab.core.gpu_lease` + `gpu_probe.wait_for_gpu_free()`) — a diffusion model and an LLM
cannot co-reside on 12 GB, and foreground model loads have OOM-killed the whole box twice.

## Decision

**Adopt a diffusers-first hybrid.** Pure `diffusers` is the default substrate; ComfyUI is an
optional, sandboxed, never-trusted second backend; cloud is the tier for anything over the
12 GB budget.

1. **Default substrate: pure `diffusers` in the uv workspace.** Deterministic, `uv.lock`-
   pinned, unit-testable (fixed `torch.Generator` seed → byte-identical latents). Standard
   memory posture: `enable_model_cpu_offload()` default (~10% latency hit), `vae_tiling` for
   hi-res, `enable_group_offload(use_stream=True)` where the 64 GB RAM buys prefetch overlap,
   `enable_layerwise_casting` fp8-storage (a *software* trick — no FP8 hardware needed),
   nunchaku **INT4** (never the Blackwell-only NVFP4 path) / GGUF Q4-Q5 for 12B-class models,
   `from_pipe()` + a hot-pipeline LRU for swapping. Exposed as a small `handler.py`-contract
   HTTP/UDS service behind labjobs + pueue, so bursting a job to HF Endpoints later is a
   config change, not a rewrite.
2. **Runtime venv is a dedicated `.venv-diffusion`** (diffusers + accelerate + bitsandbytes +
   gguf + nunchaku; torch cu128) — **never grow `.venv` or `.venv-interp`** (the known
   mypy-gate landmine). torch/diffusers live behind an optional `[diffusion]` extra so
   `import lab.diffusion.registry` stays safe in the torch-less gate venv. Heavy loads
   dispatch **detached + memory-capped** via `systemd-run --user -p MemoryMax=40G
   -p MemorySwapMax=0 --collect` — never foreground, never via `lab-dispatch` (which
   hardcodes the torch-less `.venv`).
3. **ComfyUI: optional, sandboxed, second backend — never a trusted library.** Reserved for
   pipelines that only exist as nodes (exotic video, ControlNet stacks). Its containment
   rules are **INVARIANT-grade consequences** (§ Consequences → Invariant), not preferences.
   Agents submit parameterized API-format JSON only; they never install or edit nodes.
4. **Cloud tier for anything over the 12 GB minimum footprint** (FLUX.2, Qwen-20B full
   precision, Wan-14B at 720p+, LTX-2 full quality, TRELLIS.2, big LoRA training). First
   adapters: OpenArt MCP (already authenticated) + scaffolded RunPod. **Every cloud call is
   approval-gated** through `require_approval` + the Heddle approval broker (ADR-071) so
   spend is always a human decision.

GPU co-scheduling is the crux and is non-optional but is scoped to its sibling ADR (plan
§2.3 → the D5 GPU-sharing/placement ADR): every backend load path takes `gpu_lease`, calls
`wait_for_gpu_free()`, is single-model-resident and a *yielding* tenant, and runs
process-per-job so VRAM is provably released. This ADR fixes the substrate choice; that one
fixes the scheduling discipline.

## Consequences

### Invariant — ComfyUI containment (non-negotiable if ComfyUI runs at all)

ComfyUI custom nodes are arbitrary Python in the server process. This is not theoretical:
the `Upscaler-4K` / `ComfyUI-Upscaler-4K` packs shipped the **Akira infostealer** (~790
downloads before an automated scan + manual review banned it, flagged 2024-10-21) and
`ComfyUI_LLMVISION` exfiltrated browser passwords / card data; in **Mar–Apr 2026, 1,000+
exposed ComfyUI instances** were swept into a Monero/Conflux cryptomining + Hysteria-V2
proxy botnet via unauthenticated RCE through raw-Python nodes (`ComfyUI-Shell-Executor`,
`ComfyUI_Fill-Nodes`, `srl-nodes`, `ComfyUI-RuiquNodes`) — the scanner would even install a
vulnerable node via ComfyUI-Manager if none was present. ComfyUI's own Jan-2025 response
ships a Windows sandbox only; **there is no first-party Linux sandbox — we supply our own.**
Therefore, whenever ComfyUI runs:

- **rootless podman + CDI GPU** (`--device nvidia.com/gpu=0`);
- **pinned, hand-vetted node set by commit** — **no ComfyUI-Manager installs in any
  agent-driven run**;
- bound to **localhost / UDS only**, never a public IP or inbound exposure;
- on a **real `--internal` egress-denied podman network** — note `services_default` does
  **NOT** enforce egress-deny (per the ADR-052 web-egress lesson); a compromised node must
  not be able to phone home;
- **model store mounted read-only** (`--base-directory`, shared with the diffusers cache so
  we don't duplicate 10–20 GB checkpoints);
- **per-job lifecycle**: spun up per job, releases the `gpu_lease` on exit.

The on-box `ComfyUI-SDStackPro` node pack (36 nodes, 92 tests, targets this exact card) is
the **first vetting candidate** — it is our own code but gets the same review bar before any
agent-driven run trusts it. This maps directly onto ADR-039: ComfyUI *is* an untrusted tool
surface.

### Positive

- One lockfile, one gate: diffusers pipelines pass `just check` like any workspace member;
  reproducibility is `uv.lock` + fixed seed.
- Precise, explicit VRAM control that co-schedules with llama-swap via the existing lease —
  diffusion holds the GPU only when it must, and yields.
- The `handler.py` contract keeps a clean migration path to cloud HF Endpoints for burst.
- ComfyUI's ecosystem stays available for exotic pipelines without importing its trust
  problem — the risk is contained to a sandboxed, egress-denied, per-job container.

### Negative

- We build multi-stage pipelines (ControlNet + upscale + face-fix + video) ourselves;
  `diffusers` can lag community/ComfyUI-only pipelines by weeks.
- Two runtimes to maintain (`.venv-diffusion` + a hardened ComfyUI image) plus the cloud
  adapters — more surface than a single tool.
- Every vetted-node update re-opens the ComfyUI review; the containment is only as strong as
  that discipline.

### Neutral / TBD

- nunchaku INT4 on sm_86 is verified-by-documentation, not by us — a Phase 2 empirical
  verify; if it fails, FLUX falls back to GGUF Q5 (slower, proven).
- The GPU-sharing discipline is load-bearing for this backbone but is decided in its own ADR
  (plan §2.3 → D5); this ADR assumes it.
- The container-gets-the-tool-surface-not-the-GPU pattern for the agent body (plan §2.2)
  sidesteps the unsolved gVisor-GPU passthrough problem; tracked with the Phase 4 body work.

## Alternatives considered

### ComfyUI-as-primary
Rejected as the default: the custom-node RCE surface is a documented, repeated, in-the-wild
threat (above), and workflow behavior is non-deterministic across node/Manager version drift
— antithetical to a lab whose north star is reproducibility. It survives only as a
sandboxed, quarantined second backend.

### SwarmUI / InvokeAI / Forge
Rejected as redundant. SwarmUI is a .NET orchestration shell **over** ComfyUI — it inherits
the node security surface and adds a runtime, while its multi-GPU load-balancing is useless
on one card. Forge/reForge is a human web UI first (A1111 API bolted on). InvokeAI is
cleaner with a narrower node set, but is another service to containerize and its
queue-a-saved-workflow API was still an open enhancement at survey time — revisit only if
ComfyUI's node risk ever proves unacceptable even when sandboxed.

### diffusers-only, no ComfyUI
Not rejected — **kept as a live fallback posture.** If ComfyUI's sandbox ever proves too
costly to maintain or a vetted-node incident recurs, the lab stays diffusers-only until a
concrete pipeline demonstrably needs a Comfy-only node. ComfyUI is opt-in per need, not a
standing dependency.

## References

- `plan-diffusion-domain-expansion-2026-07-15` §2.2 (module layout), §2.3 (this decision,
  verbatim basis), §7 (risks).
- `diffusion-domain-survey-2026-07-15-serving-infra` — grounding evidence: ComfyUI API/WS
  architecture, the security incidents (ComfyUI blog post-mortem, The Hacker News 2026-04,
  GH #11791, vpnMentor, Snyk Labs), HF `diffusers` offload/quant APIs, Nunchaku Ampere-INT4
  vs Blackwell-FP4.
- ADR-039 (agents must be containerized — ComfyUI is an untrusted tool surface).
- ADR-052 (web-egress broker — `services_default` does not enforce egress-deny; use a real
  `--internal` network).
- ADR-071 (Heddle absorbs Loom — the approval broker that gates every cloud call).
</content>
</invoke>
