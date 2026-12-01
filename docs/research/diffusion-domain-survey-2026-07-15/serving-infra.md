---
doc_id: diffusion-domain-survey-2026-07-15-serving-infra
title: 'Serving infra: ComfyUI vs diffusers vs hybrid'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- research
- survey
- diffusion
---

# Serving Infrastructure for Agent-Driven Diffusion Pipelines

**Scope:** Execution/serving layer for programmatic, LLM-agent-driven diffusion
generation on one RTX 3080 Ti (12 GB, Ampere SM86 — bf16 yes, **no FP8 hardware**),
64 GB RAM, Fedora 43, rootless podman + NVIDIA CDI, GPU shared with a local LLM stack
(llama.cpp / llama-swap). Consumers are LLM agents and Python code, **not** humans at a
canvas. Researched July 2026; verify version-pinned claims before pinning.

---

## Bottom line (conclusion first)

**Adopt a hybrid: pure-`diffusers` Python as the default execution substrate, with a
sandboxed, headless ComfyUI kept as an optional second backend behind the same job
queue.** For an agent-driven lab whose north star is reproducibility, dependency hygiene,
and tight VRAM control on a shared 12 GB card, `diffusers` gives you deterministic,
version-pinned, unit-testable pipelines that live in your uv workspace and juggle memory
with first-class offload primitives. ComfyUI's value is its enormous node ecosystem and
ready-made workflows for exotic pipelines (video, multi-stage upscaling, ControlNet
stacks) — but that same ecosystem is its liability: **arbitrary-code-execution custom
nodes are a documented, repeated, in-the-wild attack surface**, so a lab that lets agents
select/parameterize workflows must run ComfyUI in a locked-down container with no
inbound exposure and a pinned, vetted node set. Treat ComfyUI as untrusted code you
orchestrate, never as a trusted library you import.

---

## 1. ComfyUI as a headless engine

**Architecture is API-first.** Every ComfyUI process runs a Python HTTP server; the
graphical canvas is just one client. Any HTTP client can `POST` an "API-format" workflow
JSON to `/prompt` to queue a job, poll `/history/<prompt_id>`, fetch bytes from `/view`,
and subscribe to a WebSocket at `/ws` for real-time execution events (per-node progress,
sampler steps, completion, and preview frames). This makes it genuinely usable as a
headless render engine driven by code. [docs.comfy.org, deepwiki]

**Workflow JSON is the agent interface.** The canonical pattern: design a graph once in
the UI, export the **API-format** JSON (distinct from the UI-format save file), then have
an agent template/parameterize the node inputs (prompt, seed, checkpoint, steps, CFG,
LoRA) and submit it. This is a clean fit for LLM agents — the graph is a plain JSON DAG
of `{node_id: {class_type, inputs}}`. Several production wrappers exist
(`SaladTechnologies/comfyui-api`, ViewComfy, comfy-headless) that add sync responses,
storage backends, and horizontal scaling. [9elements, viewcomfy, deepwiki]

**Tooling.** `comfy-cli` installs/updates ComfyUI and nodes and can launch headless;
**ComfyUI-Manager** is the in-band node package manager (install/enable/disable, and a
remote-remediation channel to disable known-malicious nodes without a core update). A
`--base-directory` / `--basedir` flag (added end-Jan 2025) lets you point one models dir
at a shared store — important for our disk budget so ComfyUI and `diffusers` share one
model cache instead of duplicating 10-20 GB checkpoints. [comfy blog]

### The security problem (load-bearing for us)

ComfyUI custom nodes are **arbitrary Python executed in the server process**. This is not
theoretical:

- **Upscaler-4K / LLMVISION (2024-2026):** malicious packs (`upscaler-4k`,
  `lonemilk-upscalernew-4k`, later `ComfyUI-Upscaler-4K`) shipped the Akira infostealer;
  `ComfyUI_LLMVISION` exfiltrated browser passwords, credit-card data, and history. The
  Upscaler-4K pack was downloaded ~790 times before an automated scanner + manual review
  banned it (flagged Oct 21, 2024). [comfy blog post-mortem, vpnmentor, GH #11791]
- **Cryptomining botnet (Mar-Apr 2026):** **1,000+ exposed ComfyUI instances** were
  swept by a purpose-built scanner and turned into a Monero (XMRig) / Conflux (lolMiner)
  mining + Hysteria-V2 proxy botnet via a Flask C2. Entry vector was **unauthenticated
  RCE through custom nodes that accept raw Python** (named: `ComfyUI-Shell-Executor`,
  `ComfyUI_Fill-Nodes`, `srl-nodes`, `ComfyUI-RuiquNodes`); the scanner would even install
  a vulnerable node via ComfyUI-Manager if one wasn't present, then exploit it.
  [thehackernews 2026-04]
- **Snyk Labs** independently documented RCE-via-custom-node as a general class.

**ComfyUI's response (Jan 2025 security update):** registry AI+static scanning; phased
bans on `eval`/`exec`, runtime `pip install`/subprocess, and code obfuscation in verified
nodes; author verification; a `#security-review-council`; and **sandboxing** (Windows
Sandbox for Desktop; Mac/Linux TBD — i.e. no first-party Linux sandbox, we supply our
own). [comfy blog Jan 2025]

**Implication for this lab:** if ComfyUI runs at all, it runs (a) in a rootless podman
container with a **pinned, hand-vetted node set** (no live Manager installs in prod),
(b) **no inbound network exposure** — bound to localhost/UDS only, never a public IP, and
(c) ideally on an internal-only podman network (ADR-052 egress-deny pattern) so a
compromised node can't phone home. This maps directly onto ADR-039's
agents-must-be-containerized invariant: ComfyUI *is* an untrusted tool surface.

---

## 2. Pure `diffusers` programmatic serving

The HF `diffusers` library is the reference Python API for diffusion/flow-matching
models. For an agent+code lab it's the cleanest substrate: pipelines are ordinary
Python objects, pinned by `uv.lock`, unit-testable, and reproducible (fixed
`torch.Generator` seed → deterministic latents). No JSON DAG indirection, no node
ecosystem to vet.

**VRAM management is first-class and exactly what a shared 12 GB card needs**
(all from HF `optimization/memory` docs):

- `enable_model_cpu_offload()` — keeps one whole component (text encoder → transformer/
  UNet → VAE) resident at a time, others on CPU RAM. **~10% latency hit.** The right
  default for us: SDXL/Flux fit comfortably.
- `enable_sequential_cpu_offload()` — submodule-level; **extreme low-VRAM (SDXL in ~2 GB,
  Flux min ~4 GB)** but **very slow (50%+, often impractical)**. Escape hatch, not default.
- `enable_group_offload(offload_type="block_level"|"leaf_level", use_stream=True)` —
  offloads `ModuleList`/`Sequential` groups; less memory than model-offload, faster than
  sequential because CUDA-stream prefetch overlaps transfer with compute. `use_stream`
  needs ~2× model size in CPU RAM (we have 64 GB — fine). Also supports
  `offload_to_disk_path` for spillover.
- `enable_vae_slicing()` / `enable_vae_tiling()` — cut VAE peak memory for batches / large
  resolutions; near-free for single images. Essential for high-res and video decode.
- `enable_layerwise_casting(storage_dtype=torch.float8_e4m3fn, compute_dtype=torch.bfloat16)`
  — stores weights in fp8, upcasts to bf16 for compute. **Note: this is a *storage* trick
  done in software; it does NOT need FP8 tensor cores, so it works on our Ampere card.**
  Combine with group offload for big memory wins.
- `device_map`, sharded checkpoints, `torch.channels_last`, and pluggable attention
  backends (FlashAttention / xFormers / SageAttention via `set_attention_backend()`).

**Model swapping / pipeline caching.** `from_pipe()` lets multiple pipelines share the
same loaded components (e.g. txt2img and img2img off one UNet) with no extra VRAM. A
long-running server keeps a small LRU of hot pipelines and calls `.to("cpu")` / re-`.to
("cuda")` or relies on offload hooks to evict. Because everything is explicit Python, we
control exactly when weights touch the GPU — critical when sharing with llama-swap.

**Quantization on Ampere.** bitsandbytes NF4/INT8 works. For 4-bit at speed, **Nunchaku /
SVDQuant (ICLR 2025)**: W4A4 INT4 kernels run on Ampere (30-series is the first gen with
the INT4 GEMM path SVDQuant targets), cutting 12B FLUX to a ~4 GiB minimum footprint with
a claimed 2-3× speedup vs NF4 W4A16; an RTX 3080 10 GB is cited generating FLUX images in
<10 s. **Caveat:** Nunchaku's *NVFP4* path is Blackwell-only; on our Ampere card we use
its **INT4** path, not FP4. [hanlab/MIT, nunchaku GH]

**Downside vs ComfyUI:** you build multi-stage pipelines (ControlNet + upscale + face-fix
+ video) yourself. For bleeding-edge community pipelines that only exist as ComfyUI nodes,
`diffusers` may lag weeks/months.

---

## 3. The other engines (brief, with a verdict each)

- **SwarmUI** (mcmonkey, ex-StableSwarmUI) — a C#/.NET orchestration layer that **uses
  ComfyUI as its backend** and adds multi-backend load-balancing (`/ComfyBackendDirect`
  with `comfy_domulti=true` routes to the least-loaded backend), Sage/Flash attention,
  and a friendlier API. It's a management shell over ComfyUI — inherits ComfyUI's node
  security surface, adds a .NET runtime to containerize. **Skip for us:** we don't need
  multi-GPU load-balancing on one card, and it doesn't reduce the trust problem.
- **InvokeAI** — cleaner, more "product" than ComfyUI. Real queue API:
  `POST /api/v1/queue/{queue_id}/enqueue_batch` takes a batch graph (nodes/edges);
  auto-generated **OpenAPI schema** → typed clients. Better dependency hygiene and a
  narrower, more curated node set than ComfyUI (smaller attack surface), but also a
  smaller ecosystem and slower to get the newest models. **Defer/consider:** a reasonable
  middle option if we want a batteries-included queue+API without ComfyUI's node risk, but
  it's another service to containerize and its graph API is less universally documented
  than ComfyUI's.
- **stable-diffusion-webui-forge** (lllyasviel) — A1111 fork, fast, native Flux
  (GGUF/bnb NF4) with a GPU-weight VRAM slider; a 6 GB card runs Flux NF4. But it's a
  **human web UI** first, synced to A1111 ~every 90 days, API is the A1111 API bolted on.
  Community momentum is drifting to `reForge`. **Skip:** UI-centric, not an
  agent/programmatic-first surface.
- **HF `huggingface-inference-toolkit`** — the server that powers HF Inference Endpoints;
  wraps transformers/sentence-transformers/**diffusers** in a light web server with
  default pre/post-processing and a custom `handler.py` (`EndpointHandler.__init__/__call__`)
  contract. **Adopt the pattern, not necessarily the package:** its `handler.py` contract
  is a clean, portable way to expose our own `diffusers` pipelines as an HTTP service, and
  keeps a migration path to cloud HF Endpoints for burst capacity.

---

## 4. Comparison for an agent+code consumer

| Axis | ComfyUI-as-backend (agent-generated JSON) | Pure `diffusers` code | Hybrid |
|---|---|---|---|
| **Reproducibility** | Workflow JSON is portable but node versions drift; a Manager update changes behavior | Strong: `uv.lock` + fixed seed → deterministic | Diffusers-default reproducible; Comfy pinned-image for exotic jobs |
| **Dependency hygiene** | Poor: nodes pull arbitrary deps, historically at runtime | Excellent: one uv workspace, resolved lockfile | Comfy quarantined in its own image |
| **VRAM control (12 GB shared)** | Coarse; Comfy's own smart-offload, hard to co-schedule with llama-swap | Precise: explicit offload/quant/`from_pipe`, evict on demand | Diffusers holds the GPU lease; Comfy container spun up only when needed |
| **Multi-model juggling** | Comfy caches models opaquely | Explicit LRU + offload hooks | Coordinated via `lab.core.gpu_lease` |
| **Containerization (rootless podman + CDI)** | Works (`--device nvidia.com/gpu=all`, CDI in `/etc/cdi`); must lock down nodes + network | Trivial: it's just our Python image + CDI | Two images, one GPU lease |
| **Long-running queue/jobs** | Built-in `/prompt` queue + `/ws` events | Bring your own (labjobs + pueue + a handler.py server) | Route both behind our queue |
| **Security** | **High risk** — documented in-the-wild RCE/malware/botnet | Low — trusted library, no third-party node exec | Risk contained to a sandboxed, egress-denied container |
| **Ecosystem breadth** | Huge (newest models/pipelines first) | Lags for exotic multi-stage pipelines | Best of both |

**GPU co-scheduling is the crux.** Both a diffusion model and an LLM cannot co-reside on
12 GB. The lab already has the mutex: `lab.core.gpu_lease` + `gpu_probe.wait_for_gpu_free()`,
with cron/secondary jobs yielding on `gpu_busy()` (per MEMORY). Diffusion jobs must take
that lease, and `enable_model_cpu_offload()` keeps peak diffusion VRAM low enough to leave
headroom. A persistent ComfyUI holding weights resident fights this model; a
spun-up-on-demand ComfyUI container that releases the GPU between jobs cooperates with it.

---

## 5. Recommendation

1. **Default substrate: pure `diffusers`** in the uv workspace, exposed via a small
   `handler.py`-style HTTP/UDS service behind labjobs + pueue. Use
   `enable_model_cpu_offload()` as the standard memory posture, `vae_tiling` for hi-res,
   Nunchaku-INT4 or bnb-NF4 for the 12B-class models, and `from_pipe()` + an LRU for
   model swapping. This is reproducible, lockfile-clean, and co-schedules with llama-swap
   via `gpu_lease`.
2. **Keep ComfyUI as an optional, sandboxed second backend** for pipelines that only
   exist as nodes (advanced video, ControlNet stacks). Rules: rootless podman, **pinned
   hand-vetted node set** (no live Manager installs in prod), **bound to localhost/UDS,
   never public**, on an **internal-only egress-denied network**, sharing the model store
   via `--base-directory`. Agents generate/parameterize API-format JSON; the container is
   spun up per job and releases the GPU lease on completion.
3. **Adopt the HF inference-toolkit `handler.py` contract** as our serving interface shape
   — portable, and a clean path to burst to cloud HF Endpoints when a job exceeds 12 GB.
4. **Defer InvokeAI** (revisit only if we want a turnkey queue+API and find ComfyUI's node
   risk unacceptable even sandboxed). **Skip SwarmUI, Forge/reForge** (human-UI / multi-GPU
   oriented, no agent-first advantage here).
5. **What needs cloud:** anything whose *minimum* offloaded footprint or latency blows the
   12 GB / interactive budget — long high-res video (Wan/CogVideoX at length), large batch
   throughput, or FP4-accelerated paths (Blackwell-only). Route these to the optional paid
   tier (fal.ai / Replicate / HF Inference), keep local-first as default.

---

## Sources

- [ComfyUI Server / comms overview (docs.comfy.org)](https://docs.comfy.org/development/comfyui-server/comms_overview) — primary; official API/WebSocket reference.
- [API and Programmatic Usage — Comfy-Org/ComfyUI (DeepWiki)](https://deepwiki.com/Comfy-Org/ComfyUI/7-api-and-programmatic-usage) — secondary; endpoint/workflow-JSON detail.
- [Hosting a ComfyUI Workflow via API — 9elements](https://9elements.com/blog/hosting-a-comfyui-workflow-via-api/) — secondary; API-format export pattern.
- [SaladTechnologies/comfyui-api (GitHub)](https://github.com/SaladTechnologies/comfyui-api) — primary repo; production wrapper.
- [Upscaler-4K Malicious Node Pack Post-Mortem — ComfyUI Blog](https://blog.comfy.org/p/upscaler-4k-malicious-node-pack-post) — primary; incident timeline + downloads.
- [ComfyUI 2025 Jan Security Update — ComfyUI Blog](https://blog.comfy.org/p/comfyui-2025-jan-security-update) — primary; eval/exec bans, scanning, sandboxing roadmap.
- [Over 1,000 Exposed ComfyUI Instances Targeted in Cryptomining Botnet — The Hacker News (2026-04)](https://thehackernews.com/2026/04/over-1000-exposed-comfyui-instances.html) — secondary news; named RCE nodes, botnet.
- [ComfyUI Users Targeted by Malicious Custom Node — vpnMentor](https://www.vpnmentor.com/news/comfyui-malicious-custom-node/) — secondary; LLMVISION infostealer.
- [Hacking ComfyUI Through Custom Nodes — Snyk Labs](https://labs.snyk.io/resources/hacking-comfyui-through-custom-nodes/) — secondary; RCE class analysis.
- [Malicious Distribution of Akira Stealer — Comfy-Org/ComfyUI Issue #11791](https://github.com/Comfy-Org/ComfyUI/issues/11791) — primary; issue thread.
- [Reduce memory usage — HF diffusers docs](https://huggingface.co/docs/diffusers/en/optimization/memory) — primary; offload/tiling/layerwise-casting/group-offload APIs + tradeoffs.
- [ComfyUI-Nvidia-Docker (GitHub)](https://github.com/mmartial/ComfyUI-Nvidia-Docker) — primary; rootless podman + CDI container.
- [NVIDIA Container Toolkit — CDI support](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/cdi-support.html) — primary; CDI `/etc/cdi`, `--device nvidia.com/gpu=all`.
- [Nunchaku / SVDQuant (GitHub)](https://github.com/nunchaku-ai/nunchaku) and [Hardware Compatibility (DeepWiki)](https://deepwiki.com/mit-han-lab/nunchaku/1.2-hardware-compatibility-and-precision-selection) — primary; Ampere INT4 vs Blackwell FP4, 4 GiB FLUX.
- [SVDQuant blog — MIT HAN Lab](https://hanlab.mit.edu/blog/svdquant) — primary authors; speedups, footprint.
- [huggingface-inference-toolkit (GitHub)](https://github.com/huggingface/huggingface-inference-toolkit) + [Inference Toolkit docs](https://huggingface.co/docs/inference-endpoints/engines/toolkit) — primary; handler.py contract.
- [SwarmUI ComfyUI Backend README](https://github.com/mcmonkeyprojects/SwarmUI/blob/master/src/BuiltinExtensions/ComfyUIBackend/README.md) — primary; backend/multi-GPU routing.
- [InvokeAI Queue (Support Portal)](https://support.invoke.ai/support/solutions/articles/151000158823-queue) + [API Integration (DeepWiki)](https://deepwiki.com/invoke-ai/InvokeAI/2.2-api-integration) — primary/secondary; enqueue_batch + OpenAPI.
- [stable-diffusion-webui-forge (GitHub)](https://github.com/lllyasviel/stable-diffusion-webui-forge) — primary; Flux/NF4, maintenance cadence.

## Confidence & gaps

- **High confidence:** ComfyUI API/WS architecture; the security incidents (multiple
  independent sources incl. primary blog + GH issues); `diffusers` offload APIs (primary
  docs). Ampere-supports-INT4 / FP4-is-Blackwell-only (MIT HAN Lab primary).
- **Medium:** specific speed numbers ("<10 s on RTX 3080", "2-3× speedup") are
  vendor/author figures, not independently benchmarked on *our* 3080 Ti — treat as
  order-of-magnitude, verify with a local bench before pinning to a plan.
- **Gaps:** did not independently verify current `diffusers` version number or that every
  offload API is stable (docs snapshot referenced v0.39.0 examples); InvokeAI's
  queue-a-saved-workflow-by-id API was still an open enhancement request as of the threads
  found — confirm before building on it. Nunchaku Ampere-INT4 real-world quality/stability
  on our exact card is unverified locally.
