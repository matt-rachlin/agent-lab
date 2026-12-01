---
doc_id: adr-076-diffusion-gpu-sharing-placement
title: 'ADR-076: Diffusion is a yielding tenant — GPU-sharing + local/cloud placement policy'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags: [lab, adr, diffusion, gpu, gpu-lease, scheduling, placement, cloud, nygard]
depends_on:
- kind: doc
  target: plan-diffusion-domain-expansion-2026-07-15
- kind: doc
  target: diffusion-domain-survey-2026-07-15-onbox-inventory
- kind: doc
  target: adr-039-agent-containerization-invariant
---

# ADR-076: Diffusion is a yielding tenant — GPU-sharing + local/cloud placement policy

## Status

Accepted (2026-07-15). This is ADR-D5 of the Phase 0 pack for
`plan-diffusion-domain-expansion-2026-07-15` §4; it encodes the co-scheduling decision
called "the crux and non-optional" in that plan's §2.3 and the executor/priority rules in
its §4 "Orchestration schedule".

## Context

The diffusion domain adds a family of generative models (SDXL-class image, Z-Image,
FLUX-INT4, Sana, sub-3B audio, LTX/Wan-5B video) that all want the same single **RTX 3080
Ti, 12 GB** card that already hosts running EXP campaigns and the XTTS voice daemon. The
on-box inventory (`onbox-inventory` §1, §8) measured the card at **2442 MiB free / 12288**
during survey — ~9.8 GB already resident to a running EXP — so a diffusion model cannot
co-load even at its most favorable moment. This is a scheduling-discipline problem, not a
capacity problem: two tenants cannot share the card, they can only take turns.

The failure mode is concrete and has fired. A **foreground, uncapped model load has
OOM-killed the whole box twice** (2026-07-12), taking Postgres, MLflow, and the live
session down with it (memory: "GPU/model loads run detached + memory-capped"). CUDA-cache
fragmentation from an in-process pipeline swap has also masqueraded as a code defect in a
downstream run. The lab already owns the coordination primitives — `lab.core.gpu_lease`
(a Valkey-backed mutex lease with heartbeat + dead-holder reclaim) and
`lab.platform.gpu_probe.wait_for_gpu_free()` / `gpu_busy()` (free-VRAM + lease probes) —
but nothing yet binds the diffusion package to them, and every latency number in the plan
assumes a free card the card usually is not (plan §7, first risk). Without a written
policy, each new backend re-decides load posture ad hoc and the OOM regression returns.

## Decision

**Diffusion is a *yielding* tenant on the shared 12 GB card: it acquires the lab GPU lease
and waits for the card to be free before every load, keeps exactly one generative model
resident, runs every heavy load detached + memory-capped in a fresh process, and offloads
to an approval-gated cloud tier anything that will not fit.** Seven binding rules:

1. **Lease-and-wait on every load path.** Every backend model-load path (`diffusers_local`,
   the per-job ComfyUI container, any bench/eval loader) acquires `lab.core.gpu_lease` and
   calls `lab.platform.gpu_probe.wait_for_gpu_free()` **before** touching CUDA. Diffusion
   never preempts: running EXP campaigns and the XTTS voice daemon hold priority and
   diffusion queues behind them. `gpu_busy()` yield checks apply to any timer/cron-adjacent
   generation the same way lab cron tasks already yield.

2. **Single-model-resident.** At most one generative model in VRAM at a time. `from_pipe()`
   / LRU swaps **unload before load** — the outgoing pipeline is released and the CUDA
   cache cleared before the incoming one allocates. No two-generator co-residency, ever.

3. **Detached + memory-capped loads are an INVARIANT.** Every heavy load runs detached
   under `systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect`, never in the
   foreground, never uncapped. This is non-negotiable because the foreground path has
   OOM-killed the box; the cap converts an OOM cascade into a single killed unit.

4. **Process-per-job.** Every GPU job runs in a **fresh process that exits after the run**,
   so VRAM release is provable (the OS reclaims it on exit) and CUDA-cache fragmentation
   cannot leak into the next lane's e2e and masquerade as a code defect. Every run captures
   **peak-VRAM + an `nvidia-smi` snapshot** (plus artifact checksums) for offline debugging.

5. **GPU priority order** (highest first): (1) the **incumbent EXP campaign** — protected,
   diffusion always yields; (2) **fast smoke verifications (<5 min)**; (3) **phase-gate e2e
   batches** in agreed windows; (4) **long training / EXP runs** — overnight `pueue` batches
   only. One agent owns the GPU queue per build window; other lanes submit immutable job
   specs (no live edits after submission) and must be gate-green on CPU first.

6. **Placement routing — local vs cloud.** Runs **local** on the 12 GB card: SDXL-class
   (+distills, ControlNet-Union), Z-Image-Turbo, FLUX.1 dev/schnell nunchaku INT4 (~8.7 GB,
   sm_86), Sana-Sprint, sub-3B audio (ACE-Step, Stable Audio Open Small, MMAudio, F5-TTS),
   and — Phase 5, queued — LTX-Video 2B and Wan 2.2 TI2V-5B. Routes to the **cloud tier**
   (OpenArt MCP / RunPod adapters) anything whose offloaded footprint or latency blows
   12 GB: FLUX.2, Qwen-Image 20B full precision, 14B+ video at 720p+, LTX-2 full quality,
   TRELLIS.2, and big LoRA / full fine-tune training. The authoritative routing table is
   plan §3 (model shortlist + disk budget) crossed with the §1 taxonomy verdicts; this ADR
   summarizes it, the plan governs the per-model line.

7. **Cloud is approval-gated.** Every cloud call goes through `require_approval`
   (`HEDDLE_APPROVALS=1`, broker row in db `lab`) so **spend is a human decision** — a
   $25/mo cap and per-job approval per plan §8.3. No cloud submit proceeds unattended.

**Verifying the decision was right:** the Phase 2 gate proves the lease round-trip live —
generate through each local model family while `vram` shows an LLM resident before and
after, and explicitly confirm generation queues politely behind a running EXP. EXP-D1 /
EXP-D6 replace the extrapolated s/image and peak-VRAM numbers with measured values; a
recurrence of the foreground-OOM box crash, or any two generators co-resident, is a
policy breach to be caught in review.

## Consequences

### Positive
- The twice-seen box-killing OOM is structurally prevented: mem-capped detached units +
  single-residency + process-per-job make an uncapped foreground load unrepresentable.
- Provable VRAM release per job — no fragmentation carries between lanes; a failed e2e is a
  real defect, not a leaked cache.
- One written priority order lets parallel build lanes share the card by queuing, not
  colliding; the incumbent EXP campaign is never disturbed.
- Cloud spend stays a human decision; local-first keeps the common path zero-dollar.

### Negative
- **Latency under contention is real and expected.** When an EXP holds the card, diffusion
  waits; interactive work must use the **Sana-Sprint / SDXL-distill fast tier** (sub-second
  to ~1 s) rather than a hero model. Users will perceive slowness that is scheduling, not
  the domain — name it as such (plan §7).
- Process-per-job pays a cold-load penalty on every job (no warm pipeline reuse across
  jobs); the fast-tier and batch-window discipline are the mitigations.
- Cloud offload adds an approval round-trip in the loop for heavy/urgent work.

### Neutral / TBD
- **Orphan-container check is mandatory after any `pueue kill`.** `pueue kill` does not kill
  the podman container (memory: "pueue kill doesn't kill the container"); always `podman ps`
  and `podman stop` orphans before redispatch, per the standing gotcha.
- nunchaku INT4 on sm_86 is verified-by-documentation, not by us — a Phase 2 empirical
  verify; GGUF Q5 is the proven fallback if it fails (plan §7).
- The containerized agent tool surface (Phase 4) gets the **HTTP/UDS generation surface,
  not the GPU device** — gVisor GPU passthrough is unsolved in this repo (plan §2.2); that
  keeps ADR-039 satisfied without a runsc-GPU spec and leaves the lease on the host service.

## Alternatives considered

### Alternative A: Exclusive GPU windows (diffusion owns the card on a schedule)
Rejected. The card's primary tenant is the incumbent EXP campaign, which runs for hours to
days; carving out exclusive diffusion windows would either starve EXPs or leave the card
idle. Yielding-tenant + priority queue extracts interleaved use without preempting research
work, which is the lab's actual unit of success.

### Alternative B: Second GPU / cloud-only diffusion
Rejected. No second card exists (single 3080 Ti), and cloud-only defeats the local-first
mission and the ~130 GB of already-cached SDXL stack that fits this card natively
(onbox-inventory §3, §6). Cloud is the offload tier for what genuinely won't fit, not the
default substrate — and every cloud call costs money, gated by rule 7.

### Alternative C: In-process pipeline residency with soft VRAM budgeting
Rejected. Keeping pipelines warm in a long-lived process is faster per job but reintroduces
exactly the two failures this ADR exists to prevent: an uncapped foreground process that
can OOM-kill the box, and CUDA-cache fragmentation that leaks between jobs. Process-per-job
trades warm-start latency for provable release; the fast tier recovers the interactivity.

## References

- `docs/plans/diffusion-domain-expansion-2026-07-15.md` — §2.3 (co-scheduling crux), §3
  (routing table + disk budget), §4 (orchestration schedule: GPU executor lane, priority
  order, process-per-job), §7 (contention risk), §8.3 (cloud spend cap).
- `docs/research/diffusion-domain-survey-2026-07-15/onbox-inventory.md` — §1/§6/§8 VRAM
  evidence, shared-GPU reality, XTTS co-tenancy; `acceleration.md` — fast-tier / distill
  numbers.
- `lab.core.gpu_lease` (Valkey mutex + heartbeat) and `lab.platform.gpu_probe`
  (`wait_for_gpu_free()`, `gpu_busy()`) — the primitives every load path binds to.
- ADR-039 (agent containerization invariant) — governs the Phase 4 tool-surface container.
- Memory: "GPU/model loads run detached + memory-capped"; "pueue kill doesn't kill the
  container"; "cron/timer jobs need GPU coordination".
