---
doc_id: diffusion-domain-survey-2026-07-15-kimi-orchestration
title: 'Kimi-k2.6 consult: build-swarm orchestration strategy for the diffusion expansion'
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
- orchestration
---

# Kimi-k2.6 consult — build-swarm orchestration (2026-07-15)

Consulted via ollama (`kimi-k2.6:cloud`) on lane overlap, team topology, shared-file
commit strategy, GPU-gated verification, and missed risks for the diffusion expansion
build. Incorporated into `docs/plans/diffusion-domain-expansion-2026-07-15.md` §4.

=== MODEL: kimi-k2.6:cloud ===
1. **Overlap and Hard Barriers**
   - **Barrier A (Phase 0 → 1):** ADRs must land before any skeleton code. Hard serialize.
   - **Barrier B (Phase 1 → {2,3,4,8}):** Phase 1 owns root `pyproject`, `uv.lock`, CLI, and registries. Nothing else touches shared registry files until Phase 1 is merged and CI-green.
   - **Barrier C (Phase 2 → {3,8}):** Image-backend GPU e2e must pass before Phase 3 (eval consumes it) and Phase 8 (GUI renders it).
   - **Barrier D (Phase 4):** Another registry-touching phase; run single-worktree pipeline, zero overlapping registry writers.
   - **Safe overlaps:** Phase 5 (disjoint video/audio/3D files) can overlap with Phase 6 (LoRA) and Phase 7 (language-diffusion) using crew-claimed worktrees, *provided* GPU jobs are queued and not concurrent. Phase 8 frontend/backend can fan out once Barriers B and C are clear. Unattended 139GB downloads can overlap everything.

2. **Team Topology**
   - **Solo:** Phase 0 (Fable), Phase 7 (Opus). Parallelism adds coordination noise; keep it single-agent.
   - **Pipeline (single worktree, handoff):** Phase 1 and Phase 4. Fable → Opus → Sonnet serially. Fan-out here would deadlock on shared registry commits.
   - **Pair/triage:** Phase 2, 3, 6. Opus builds; Sonnet backfills tests/mocks in the same lane sequentially.
   - **Fan-out (multi-worktree, crew claims):** Phase 5 (3 Sonnet lanes + Opus overseer) is the main payoff—files are disjoint. Phase 8 also pays if you split frontend/backend by API contract.

3. **Commit Strategy for Shared Registration Files**
   - **Steward lane:** Only one agent (Fable or designated Sonnet) commits to `pyproject.toml`, `uv.lock`, CLI table, and body registry. Individual lanes open PRs/patches against the steward; never commit directly.
   - **Append-only registries:** Convert CLI table and body registry to directory-based auto-discovery (e.g., `cli/commands/*.py`, `registry/*.yaml`) so parallel lanes only *add* files, avoiding merge conflicts on central indices.
   - **uv.lock:** Never let distributed lanes regenerate it. Steward batches dep changes and runs `uv lock` once.
   - **Collision-check agent:** Run before any >2-agent dispatch. If the intersection set contains shared registry files, force the steward-queue.

4. **Verification / Keeping the Swarm Honest**
   - **CPU-first gating:** Lint/type/unit + mocked-backend tests must pass in the lane’s worktree before a job is eligible for GPU queue time. No exceptions.
   - **GPU executor lane:** One agent owns the GPU. All other lanes submit immutable job specs (container digest + script + expected checksum) to a FIFO queue. Agents never touch CUDA directly.
   - **Deterministic artifacts:** What enters the GPU queue is exactly what passed CPU gates—no live code edits after queue submission.
   - **Failure isolation:** If GPU e2e fails, the executor tags the submitting crew claim. Revert only that worktree; do not block unrelated lanes.
   - **Telemetry:** Every GPU run captures `nvidia-smi`, peak VRAM, and artifact checksums so agents can debug offline.

5. **GPU Sequencing and Batching**
   - **Download tier:** Start 139GB pulls immediately to shared read-only cache; unattended, zero GPU impact.
   - **Single-occupancy rule:** 12GB means one CUDA job in flight. Enforce with a durable semaphore/queue file; each job must exit its process after running to guarantee VRAM release.
   - **Priority queue:**
     1. Fast smoke tests (<5 min, lightweight model load + 1-step gen).
     2. Running incumbent experiment campaign (protected time slice; new campaign yields).
     3. Phase-gate e2e verifications (batched into agreed daily windows when incumbent yields).
     4. Long training/experiment runs (overnight batch only).
   - **Phase 2 ordering:** Smoke-gen must pass before Phase 3 or Phase 8 are allowed to submit any GPU jobs.

6. **Top 3 Missed Risks**
   1. **uv.lock non-determinism:** It’s a single file outside path-claims. Multiple agents regenerating it will introduce hidden version drift and irreproducible environments even if git merges cleanly.
   2. **Model cache disk/corruption:** The 139GB HuggingFace cache lives outside git. Parallel downloads can clash on partial writes, corrupt shards, or exhaust disk, causing opaque GPU smoke failures that look like code bugs.
   3. **GPU memory fragmentation as false signal:** On a 12GB card, residual CUDA cache or a previous job’s memory fragments can cause the next agent’s e2e to OOM. Without process-per-job isolation, you will misattribute environmental state to code defects and revert working lanes.
