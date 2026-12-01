---
doc_id: lab-roadmap-2026-07
title: 'Lab roadmap 2026-07: executing the scope expansion (ADR-053) — land the first non-agent track'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-04'
last_updated: '2026-07-14'
last_verified: '2026-07-14'
tags:
- lab
- roadmap
- planning
- scope-expansion
- interpretability
depends_on:
- kind: doc
  target: adr-053-scope-expansion-ai-ml-research-lab
- kind: doc
  target: lab-charter
- kind: doc
  target: lab-domains-map
- kind: doc
  target: adr-009-scoreboard-objective
- kind: code
  target: packages/lab-interp/README.md
supersedes: lab-roadmap-2026-06
---

# Lab roadmap 2026-07 — execute the scope expansion

ADR-053 widened the lab from an agent factory to an AI/ML research lab
(object broadened, method held invariant). This roadmap is the execution
plan. The governing discipline (ADR-053 §5): **prove the expansion by
landing ONE non-agent track end-to-end through the existing machinery
before widening.** Not "declare all of ML" — land interpretability, then
decide the second track from evidence.

## The one thing this month: open the Interpretability track

`lab-interp` is the beachhead. As of **2026-07-04 it is at rung 2 and the
track is OPEN**: milestones 1–2 landed (ADR-054 method + a live gpt2
activation cache), and the **causal-intervention API + linear probes are
now built and live-validated** (zero-ablating a mid-layer residual moves
gpt2's next-token logits >1.0). What remains is rung 3 — a
**pre-registered probe EXP** whose intervention moves behavior as its
hypothesis predicts — and the lab's first non-agent **finding**
(milestone 4).

### Milestones (ordered; each gates the next)

| # | milestone | rung | success gate |
|---|---|---|---|
| 1 | ✅ **DONE (2026-07-04) — ADR-054.** Wrote the interpretability ADR (new number; the "ADR-028" the README promised was never authored). Records the method, causal-validation bar, and 12 GB model targets. | — | ADR `accepted`, `depends_on` → ADR-053 ✅ |
| 2 | ✅ **DONE (2026-07-04).** Live gpt2 activation cache on CPU via `install_activation_cache` (added a `device=` param); real activations asserted in `tests/integration/test_lab_interp_live_cache.py`. Replaced the mocked smoke. **Track is now OPEN.** | **→ 2** ✅ | non-mocked live test green (integration suite; excluded from default `just check` as it needs network + the interp extra) |
| 3 | ✅ **DONE (2026-07-04).** Pre-registered EXP-064 (naive ablation) + EXP-064b (frozen-backup path patch), n=96, bootstrap CIs, `ExpRun`. EXP-064b PASS: name-mover ablation moves the logit diff +5.61 (CI [5.29, 5.93]) with backups frozen; naive ablation (EXP-064) INCONCLUSIVE. | **→ 3** ✅ | (renumbered from 063/063b to avoid a same-branch collision with a concurrent EXP-063) |
| 4 | ✅ **DONE (2026-07-04) — F-042.** First interpretability finding: name movers causally carry the IOI logit diff; backups mask ~97% under naive ablation. Trust `validity_passed`, evidence EXP-064 (`0a454917878c`) + EXP-064b (`64d069608a3b`). | **→ 4** ✅ | first non-agent finding — closes the ADR-053 scope-expansion loop |
| 5 | ✅ **DONE (added 2026-07-14) — EXP-069 / F-044.** True edge-level path patching confirms the direct effect (+5.06, CI [4.78, 5.34]) and quantifies the EXP-064b frozen-backup bias (~10% over-statement). EXP complete; F-044 trust `validity_passed`; both arms independently reproduced exactly in a fresh session 2026-07-14. | 4 (consolidates) | F-044 amendment 2026-07-14 = reproduction record |
| 6 | ⏸ **STALLED (noted 2026-07-14) — EXP-074** (FT mechanistic diff, base vs tool-call SFT). **Smoke-inconclusive** per the 2026-07-13 audit relabel: committed run was seed-0 / 8 pairs vs the pre-registered N=8×96 design — degenerate CIs, do not cite. Needs a compute window (GPU or gpuw worker, ~32 h CPU otherwise). | — (gates nothing) | pre-registered N=8×96 run executed |

### Hardware frame (unchanged governor)

12 GB VRAM. Interpretability favors small models — this track is a good
fit precisely because mechanistic work on 1–4B models is where the
science is legible and the VRAM is ample. TransformerLens loads a
`HookedTransformer`; keep to models with published TL support or a clean
`from_pretrained` path. No frontier-scale interp on this box.

## Second track — OPENED 2026-07-08: Architectures & neural networks

The ranked-#1 candidate landed. **F-045 (EXP-070)** reproduces Holo2-8B
ScreenSpot-v2 within CI as a pre-registered test and returns a null Q4→Q8
quantization effect (mechanism-isolating ablation), clearing the Architectures
track bar. Path: EXP-068 pilot (post-hoc, gates failed on an infra error-floor
confound) → EXP-070 clean pre-registered re-run (0% infra, all 3 gates PASS) →
F-045 promoted raw→validity_passed. **Architectures is now the second open
non-agent track** after Interpretability — the scope expansion (ADR-053) has
landed two tracks end-to-end.

Original ranking (for the record):

1. **Architectures & neural networks** — cheapest to open: precursors
   (EXP-014 efficiency archs, Holo2 quant reproduction) already sit at
   rung 3 inside the Agents/Architecture pillar. Promoting one to a
   track-native reproduction + ablation is low marginal cost.
2. **Training & optimization** — already a track (promoted from the
   Agents pillar); EXP-013's SFT/RFT work is rung 3. Needs a non-agent
   training/optimization domain to become more than a rename.
3. **ML algorithms / Theory** — highest setup cost (no beachhead); defer.

## Downstream program — Loom (the integration platform), started 2026-07-10

Not a research track — the lab's **integration layer** (charter § Direction
amendment 2026-07-10). A ground-up local-first multi-agent platform where
deployable `lab.bodies.*` agents reside as callable components under a
kimi/GLM orchestrator, with a TUI (chat + total observability + steering) and
a Claude Code control-plane socket. Spec/design/plan: `loom-platform-*`;
architecture: `platform-context-package-2026-07-10`. Home:
`~/code/experimental/loom/` (exploration until intent is proven).

Build order (observability first, orchestrator last — OpenHands' proven lesson):

| Slice | Deliverable | Gated on |
|---|---|---|
| **0 DONE** | Event backbone: `Event` schema + Postgres `events` (append-only, source of truth) + `append_event`/`replay`/`project` + Valkey fan-out. A CLI that appends+replays. | — (in progress 2026-07-10) |
| **1 DONE** | One worker, fully event-sourced + watchable: a stateless agent spec running Action→Execution→Observation, every step logged, wired into the (council-based) TUI as a live subscriber. **Success = watch a real agent run event-by-event and replay it.** | Slice 0 |
| **2 DONE** | Commands + steering (human seam): command channel + CQRS handler (pause/inject/approve/kill), confirmation events, interrupt/resume via checkpoint. **Success = pause a running agent from the TUI, change its next action, resume.** | Slice 1 |
| **3 DONE** | External controller seam: event+command exposed (REST+WS or MCP server, AG-UI subset); Claude Code attaches as a client. **Success = Claude Code steers the same run the TUI watches, neither privileged in transport.** | Slice 2 |
| **4** | Orchestrator + tiered workers (kimi/GLM). **Built only on an EXP-072 GO** (earned-complexity pre-test). Local/Remote worker symmetry (the gpuw offload path). | **EXP-072 GO** + Slice 3 |
| **5** | Pluggability + registry (versioned agent specs, MCP tool/skill registry, pluggable orchestrator strategies). | Slice 4 |
| **6** | Control-plane hardening (scheduling, replay/fork tooling, policy-as-code + evals, compaction/checkpointing). | Slice 5 |

**Slices 0–3 BUILT 2026-07-10** (buildlog `buildlog-loom-slices-0-3-2026-07-10`): the
spine, one watchable worker (proven with a live qwen3-4b run), human steering (fail-closed
confirmation gate), and the Claude Code MCP control seam (a real MCP client steered a live
run). 95 tests, mypy --strict clean, at `~/code/experimental/loom/`. Next: Slice 4 (the
kimi/GLM orchestrator) stays gated on EXP-072; Slices 5-6 are hardening.

### Mode B — headless containerized pipelines (workstream, started 2026-07-10)

A second IO surface on the same substrate (ADR-065; design `loom-pipeline-mode-design`):
**containerized agentic pipeline automators** — a container takes stdin, runs a multi-tier
multi-agent workflow, emits structured output + artifacts on stdout, deployable anytime.
A headless job runs on the same event log → observable in the TUI + steerable. Near-term,
unblocked, parallel to Mode-A's TUI:

| Item | Deliverable | Phase |
|---|---|---|
| Pipeline abstraction + registry | `PipelineSpec` (composition + recipe + typed IO), name→spec registry, versioning | **DONE 2026-07-10** |
| Typed IO contracts | JSON-Schema input/output validation at the container boundary | **DONE 2026-07-10** |
| Job harness | `loom pipeline run` stdin→stdout + served mode; exit-code taxonomy | **DONE 2026-07-10** |
| Artifact store | pipeline outputs = documents/files + manifest (MinIO/FS, content-addressed) | **DONE 2026-07-10** |
| Reproducibility/pinning | pin models/agents/skills per version; replay + content-addressed cache | **DONE 2026-07-11** (cache-serve layer + `--cache`) |
| Per-pipeline budget/trust | CloudBudget + hard job cap; ADR-050 §2a ceiling | **DONE 2026-07-10** |
| **`context-package-gen`** reference pipeline (dogfood today's Loom-design research) | first eval-certified pipeline container | **DONE 2026-07-10** (stub-certified; live cert = a spend job, pending) |
| Container packaging | base + per-pipeline images, build/deploy, secret injection (ADR-039) | **DONE 2026-07-10** |
| Pipeline eval/certification | pre-registered eval → a "deployable pipeline" predicate | **DONE 2026-07-10** (CERTIFIED/NOT-CERTIFIED/INCONCLUSIVE; pass^k fail-closed) |
| `code-review` reference pipeline | second output shape (findings); deterministic planted-defect discrimination eval | **DONE 2026-07-11** |
| Checkpoint-resume | `loom pipeline resume <run_id>` — the log IS the checkpoint, via the content-addressed cache | **DONE 2026-07-11** |
| SDK/templating | `loom pipeline new` — scaffold a working pipeline + eval; template gated pristine | **DONE 2026-07-11** |
| Scheduling/triggers, portability (gpuw), per-tier retry/escalate | operationalize the fleet | mid |
| Pipeline-calls-pipeline (composition) | peer/cyclic — **gated with the orchestrator** | EXP-072 |

Full gap-fill (16 items + reference pipelines) in `loom-pipeline-mode-design` §"gap-fill".
Buildlog: `buildlog-loom-mode-b-trust-efficiency-2026-07-10`. Mission bridge (real
`lab.bodies.*` as callables): design complete (`loom-mission-bridge-design`); code gated on
the env-coupling decision + governance-core review of the `record_action` sink.

**Governance:** inherits ADR-013/026 (authz/spend), ADR-039 (containerization),
ADR-057 (event bus), ADR-058 (MCP), ADR-050 §2a (cloud trust ceiling). New ADRs
for the event backbone, callable-agent contract, and control-plane protocol
(ADR-062+); the orchestrator ADR (ADR-061) is gated on EXP-072.

## Downstream program — Privileged Core vertical systems, started 2026-07-12

Named in **ADR-066** (charter § Direction amendment 2026-07-12). Not a research track — a
downstream **product program**: building **verifier-grounded vertical agent systems** (two-tier
orchestrator + sandboxed verifier-grounded `lab.bodies.*` fleet + a result-minimization boundary),
delivered as **Loom eval-certified pipeline containers** (ADR-065), for specific professional
domains. The sixteen-edition white-paper library + the `/whitepaper` skill are the market
articulation. Readiness audit + plan: `privileged-core-vertical-systems-readiness-2026-07-12`
(verdict: ~80% ready — one missing component, three engineering workstreams, no research risk).

Gap-closing order (the first vertical does NOT wait on the boundary):

| # | Milestone | Gap | Gated on |
|---|---|---|---|
| 1 | **Pick + scaffold vertical #1** — a public-data / ground-truthed domain (software / research / astronomy) where the referee is native and there is little to redact, so it needs no boundary yet | — | Loom Mode B (built) |
| 2 | **Build + register one domain verifier** for that vertical (ADR-042 registry) | G2 | milestone 1 |
| 3 | **Assemble vertical #1 as a Loom pipeline** (compose `lab.bodies.*` behind typed IO) | — | milestones 1–2 |
| 4 | **Boundary ADR + spec + `result_boundary` build** (three levers + provenance log + leakage probe), in parallel | **G1** | ADR-066 |
| 5 | **First per-vertical labelled eval** + pre-registered `deployable-vertical` claim → cert predicate | G3 | milestone 3 |
| 6 | **Onboarding runbook** from vertical #1 | G4 | milestone 5 |
| 7 | **First sensitive-data vertical** (legal / clinical / fund-admin) — the regulated-buyer demonstration | — | milestone 4 (boundary live) |

**Governance:** inherits ADR-066 (architecture), ADR-065 (pipeline packaging), ADR-042/039/050
(emission / containerization / orchestration + trust ceiling), and the method invariant
(pre-reg / trust ladder / scoreboard / contamination). Home: `~/code/experimental/` alongside
Loom until a first certified vertical proves intent (exploration→project lift). Sequenced behind
the Agents-track mission and the open research tracks; does not displace in-flight EXPs.

## What explicitly does NOT happen this month

- No wholesale domain declaration. Tracks open one at a time, gated on a
  validated beachhead (ADR-053 §5).
- No new agent-suite work displaced. The Agents track's in-flight items
  (roadmap-2026-06 priorities) continue in parallel; the expansion adds a
  track, it does not pause the flagship.
- No relaxation of any gate. Interp findings clear ADR-004 + ADR-008 +
  the ADR-009 interpretability bar exactly like agent findings clear
  theirs.

## Cross-reference

- ADR-053 — the scope-expansion decision this roadmap executes.
- `lab-charter` § Scope expansion 2026-07-04 — mission framing.
- `lab-domains-map` § Track: Interpretability — the beachhead's row.
- ADR-009 § per-track success bars — the interpretability success gate.
- roadmap-2026-06 — the Agents-track priorities that continue in parallel.
- `platform-context-package-2026-07-10` / `loom-platform-*` — the Loom program docs.
