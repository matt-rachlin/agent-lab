---
doc_id: plan-certify-lab-ops-2026-07-17
title: 'Program plan: certify every lab operation (from "asserted" to "certified")'
zone: lab
kind: plan
status: active
owner: m
created: '2026-07-17'
last_updated: '2026-07-17'
tags: [lab, plan, certification, reproducibility, invariants, containment, program]
depends_on:
- kind: doc
  target: lab-charter
---

# Program plan: certify every lab operation

## Motivation

The lab makes many load-bearing operational **claims** — INVARIANTs ("agents are
always contained"), fail-soft promises, "hybrid retrieval works," "zero idle VRAM,"
"experiments survive a kill," "model results are reproducible." Most are **asserted**
(an ADR says so; a unit test mocks the boundary) but not **certified** (a driver that
exercises the real path and goes red when the claim breaks). The 2026-07-17 work shipped
eight certs that proved the pattern — and repeatedly found that a line-grep *overstates*
the problem while the **falsifiable regression guard** is the durable win (e.g. only 1
floating model load in 654 files; the "D-FINE leak" was the CUDA context, not a leak).
This plan generalizes that discipline to every lab op.

## The certification standard (what "certified" means)

A claim is CERTIFIED iff it has a *certifier* that:

1. **Real path** — exercises the actual code/runtime, no stub of the thing under test.
2. **Real observable** — asserts on the external observable (nvidia-smi *tree* memory;
   actual egress reachability; the returned row set), never a proxy ("we called
   `empty_cache`").
3. **Falsifiable** — ships with a proof it goes RED on the exact failure it guards (the
   anti-vacuous-pass rule). No cert is trusted without its falsifiability proof.
4. **Positive control** — where a "blocked/absent" result could be a dead environment,
   include a control that proves the environment *could* have shown the failure (the
   containment cert's bridge-egress-open).
5. **Fails closed** — a missing prerequisite ⇒ FAIL, not skip (especially security).
6. **Durable artifact** — emits a json/md verdict with evidence.
7. **Declared cadence** — one of the tiers below.

A claim without a certifier meeting this bar is "asserted, not certified" — a
build-flaggable state for any new invariant (see Backbone §5).

## Cadence tiers (how each cert runs)

- **CI-tier** — cheap, deterministic, CPU-only ⇒ pytest / pre-commit, every commit.
  (RAG retrieval correctness; model-revision gate.)
- **Scheduled-tier** — needs real infra/GPU ⇒ the GPU scheduler + a nightly `lab cert`
  sweep. (Containment; exec-fabric matrix; ExpRun crash-recovery; gpu_probe co-tenancy.)
- **On-demand / paid-tier** — cloud spend or long compute ⇒ operator-gated.
  (Exec-fabric `--paid`; EXP-051/057; EXP-085b promotion.)

## The map of lab ops (the backlog)

Status: ✅ done (2026-07-17) · ◻ to build. Cadence in (parens).

### Runtime & containment
- ✅ **ADR-039 egress/fs containment** — `certify_containment.py` (scheduled).
- ◻ **run_agent tool-authz** — a denied tool genuinely cannot execute; an edited/injected
  resume re-enters authz from the top (INV-2 of the runtime-core work). (CI + scheduled.)
- ◻ **authz ratchet integrity** — advances only on approved+executed earnable actions;
  kill/override resets; unreachable store ⇒ fail closed. (CI.)
- ◻ **container image digest pinning** — a lint gate (twin of `lint_model_revision.py`)
  flagging any `FROM` without `@sha256`. (CI.)

### Execution fabric & serving
- ✅ **exec-fabric no-skip matrix + tier gating** — `certify_execution_fabric.py` (scheduled/paid).
- ◻ **ADR-026 spend cap** — a call over the cap is actually refused. (CI with a stub ledger + scheduled real.)
- ◻ **serving health** — llama-swap/sglang/litellm reachable; reasoning-channel answer
  surfaced (the gpt-oss `max_tokens` class). (scheduled.)

### Context & retrieval
- ✅ **hybrid retrieval correctness** — `certify_rag_retrieval.py` + CI test (CI).
- ◻ **ContextPack provenance/budget** — rejects overdrawn budgets, missing provenance,
  content mutation under a stored digest. (CI.)
- ◻ **AgentMemory recite cadence + real-store recovery** — CF-08 covered the store; add
  the mechanical recite-by-turn-5 guard. (CI + scheduled real-Valkey.)

### Trust & evidence
- ✅ **compositions evidence-envelope preservation** — `certify_compositions.py` (CI-ish).
- ✅ **trust-spine family batteries** — machinery merged; run is operator-gated (EXP-085b).
- ◻ **ADR-008 trust-ladder** — an unverified finding cannot be promoted/cited without its
  evidence link; the gate is real. (CI.)
- ◻ **ADR-009 scoreboard gate** — "deployable" cannot be claimed off a red scoreboard. (CI.)
- ◻ **contamination-probe meta-cert** — plant a known memorized-surface case, assert the
  PaCoST twin/probe flags it (certifies the certifier of findings). (CI.)

### Experiment integrity
- ◻ **ExpRun crash-recovery** — `SIGKILL` mid-cell; assert trace.jsonl + checkpoint intact
  and RESUMABLE. Highest priority — it is the safety net under every experiment. (scheduled.)
- ◻ **ADR-004 pre-registration gate** — N≥8 / pass^k / bootstrap-CI actually enforced at
  dispatch. (CI.)
- ✅ **model-weight revision pinning** — `lint_model_revision.py` gate (CI).
- ◻ **dataset/suite provenance** — every eval suite pins `source_artifact_sha256` (the
  miniF2F twin does; generalize). (CI gate.)

### Reproducible runtime
- ✅ **lab-vision runtime venv** — `vision-runtime.lock` + `provision-vision-venv.sh --check`.
- ◻ **`.venv-diffusion` / `.venv-interp` locks** — the diffusion bootstrap installs loose
  ranges; interp uses fragile `--all-extras`. Cheap analogs. (CI `--check`.)

### Platform durability (fail-soft)
- ◻ **fail-soft chaos** — stop Valkey/PG; assert labjobs/crew/approvals/messaging degrade,
  not crash/hang. (scheduled, isolated.)
- ◻ **liveness = resource-existence** — crew/labjobs liveness probes the pid, not a
  timestamp (the reaper false-reap class). (CI + scheduled.)
- ◻ **backup restorability** — the nightly `lab-backup` output actually restores. (scheduled.)

### Media toolchain
- ✅ **lab-vision zero-idle-VRAM** — persistent-child cert `_verify_sidecar_zero_vram.py` (scheduled).
- ◻ **diffusion determinism** — pinned model revisions (done via the gate) + fixed seed ⇒
  byte-stable output on a fixed input. (scheduled.)

## Shared infrastructure (the backbone — so certs don't rot)

1. **`Certifier` protocol + registry** in `lab.platform` — each cert self-registers with
   `{name, domain, cadence, run() -> CertResult, falsifiability_proof, artifact_path}`.
   (Distinct from `certification.py`, which is ADR-008 trust *promotion*.)
2. **`lab cert` CLI** — `list` / `run <name>` / `run --domain X` / `--tier ci|scheduled|paid`
   / `status`.
3. **Cert scoreboard** — a sibling to the ADR-009 scoreboard: every cert's last verdict,
   last-run age, and *falsifiability-proof-present* flag, so "certified vs asserted" is one
   glance and a red/stale cert is visible. This scoreboard becomes an input to "deployable."
4. **Wiring** — CI runs the CI-tier certs; the GPU scheduler + a nightly sweep run the
   scheduled-tier; paid-tier is operator-gated. Artifacts land under `analysis/certs/`.
5. **Authoring checklist + template** — the 7 standard points, so new certs are born rigorous;
   and an "asserted, not certified" lint that flags a new INVARIANT/ADR without a registered
   certifier.

## Waves / sequencing

- **Wave 0 (DONE 2026-07-17):** the 8 certs above.
- **Wave 1 (CI-tier regression guards, cheap):** ExpRun crash-recovery; dataset-provenance
  gate; container-digest gate; ADR-008 trust-ladder; ADR-004 pre-reg gate.
- **Wave 2 (scheduled infra):** gpu_probe co-tenancy; fail-soft chaos; serving-health;
  exec-fabric full matrix on cadence; real-Valkey memory recovery.
- **Wave 3 (backbone):** the `Certifier` registry + `lab cert` CLI + cert scoreboard + CI/
  scheduler wiring + the authoring template and the "asserted-not-certified" lint.
- **Wave 4 (capstone — reproducible findings):** `ExpRun` stamps each finding with
  `{git sha + env-lock hash + model revisions + dataset shas}`, and `lab repro <F-NNN>`
  reconstructs that exact runtime and reruns. This turns "certified ops" into "reproducible
  results" — the north star. Model-revision pinning + the venv locks + dataset provenance
  are its ingredients; build it once they exist.

## Definition of done

Every load-bearing claim in the charter/ADRs has a **registered certifier with a
falsifiability proof**; the cert scoreboard is green (or honestly red); and
"asserted, not certified" is a build-flaggable state for any new invariant. Recommended
start: **Wave 1's ExpRun crash-recovery cert** — it guards an incident that has actually
happened and protects every experiment — in parallel with the **Wave 3 backbone** so
each new cert lands in the registry from day one.
