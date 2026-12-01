---
doc_id: exp-072-orchestrator-vs-single-agent-integration
title: 'EXP-072: does a 2-tier orchestrator beat a single strong agent on tightly-coupled multi-file code changes? (scaffolded, hostile-regime pre-test)'
zone: lab
kind: exp
status: complete
owner: m
created: '2026-07-10'
last_updated: '2026-07-14'
last_verified: '2026-07-10'
tags:
- lab
- exp
- multi-agent
- orchestration
- earned-complexity
- ablation
- pre-registered
- scaffold
depends_on:
- kind: doc
  target: adr-050-hierarchical-orchestration-cloud-tier
- kind: doc
  target: adr-014-composition-multi-agent
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: orchestration-harness-v0-design
- kind: doc
  target: tiered-orchestration-harness-brief-2026-07-10
- kind: code
  target: packages/lab-platform/src/lab/platform/composition.py
---

# EXP-072: orchestrator vs single agent on tightly-coupled multi-file code

Pre-registered: this commit. Predictions are committed **before** the run;
results land in `analysis/exp-072/` and a follow-up finding. This is the
**scaffolded GO/KILL pre-test** for the tiered-orchestration-harness program
(design doc, decision D5): it runs on a hand-scripted fan-out using existing
`agent_as_tool` primitives + a minimal compaction shim — **no G4/G5 infra is
built.** A single-agent win here KILLS the program before any orchestration
infrastructure is authored.

## Background

The 2026-07-10 orchestration research (4-agent sweep + kimi-k2.6 council
critique, consult bda83927) established two hard constraints: (1) parallelize
reads, serialize writes — parallel *writers* are the #1 multi-agent failure
source; (2) complexity must be *earned* — several 2026 ablations show a single
strong agent matches/beats multi-agent at equal token budget, and the tax is
~15×. Kimi's critique #3 flagged that testing multi-agent on a read-heavy
survey task is rigged ("like testing if water is wet"). The fair first test is
therefore the **hostile regime**: tightly-coupled multi-file code changes,
where parallel workers make conflicting implicit decisions that must cohere
(Cognition's documented failure case) and the single-agent null is *expected to
win*.

## Hypothesis

All arms run on `pbs-agent-integration-v0.1` (8-12 tightly-coupled multi-file
integration tasks, deterministic agent-invisible test gate — the suite is built
to discriminate correct integration from locally-plausible-globally-wrong
changes). Conductor = **qwen3-8b** (local, tier-0) — **swapped 2026-07-14 from
the registered GLM-5.2**, which saturates the single arm (12/12 solo, no
headroom) and trips this doc's own §"Suite miscalibration" kill criterion; see
the §Arms *Conductor selection* amendment for the calibration table and
justification. Verifier = **kimi-k2.6**, reserved exclusively as the external
adversarial end-state check (different family from every in-tree actor, per
design D8; unchanged by the conductor swap).

- **H1 — the null is strong (sanity).** The single-agent arm passes a
  non-trivial fraction of tasks: `mean(pass_single) >= 0.40`. If the null can't
  do the task at all, the suite is miscalibrated (kill criterion, not a result).

- **H2 — HEADLINE: multi-agent does NOT beat single-agent at equal compute.**
  Pre-registered prediction (we expect to CONFIRM this, i.e. expect multi-agent
  to lose or tie): `mean(pass_multi) <= mean(pass_single) + 0.05` at equal total
  token budget. **Operational GO/KILL gate:** the program proceeds to build
  orchestration infra ONLY if the multi-agent arm *beats* single-agent with a
  paired bootstrap CI-lower of the difference `> 0` (`pass_multi - pass_single`,
  cluster bootstrap over tasks, B=5000). Otherwise: **KILL** — earned complexity
  not demonstrated in the fair regime.

- **H3 — the failure mode is the predicted one.** On tasks the multi-agent arm
  fails but single-agent passes, the dominant failure is *cross-file
  incoherence* (a worker's locally-valid change breaks another file's contract),
  not per-file capability. Measured by the verifier's failure classification +
  the specific integration test that failed. Confirms the mechanism, whatever H2
  concludes.

## Method

### Arms (equal token budget, enforced)

1. **single** (null): **qwen3-8b solo** (was GLM-5.2) — one `run_agent` instance
   does the whole multi-file change in the maintainer scratch-git workspace.
   Token budget B.
2. **multi** (treatment): a **hand-scripted 2-tier scaffold** (NOT built infra):
   **qwen3-8b conductor** (was GLM-5.2) decomposes the change into
   per-file/per-subtask work, fans out to worker `agent_as_tool` instances
   (**down-tiered 2026-07-14**: `qwen3-8b` local committer + `minimax-m3-cloud`
   read-only planner — see the worker-tiering note below), the conductor
   integrates, and the **local worker is the sole committer** (design D6 — the
   cloud tier returns read-only structured diffs, the local worker serializes
   the write). Total token budget across all tiers = B (equal-compute
   constraint; overspend fails the cell loudly).

**Worker-tiering (2026-07-14 amendment — companion to the conductor swap).**
Down-tiering only the conductor to `qwen3-8b` (5/12) left the original workers
(`qwen3-14b-q4` 11/12, `deepseek-v4-pro-cloud` 12/12) **stronger than the
conductor**, which would confound a multi-arm win: it could reflect access to a
more-capable worker rather than orchestration value. Per the operator decision,
both workers are down-tiered to ≤ the conductor's band so the only cross-arm
difference is orchestration (equal token budget B already controls compute):
`worker_local` → `qwen3-8b` (5/12, = conductor; the sole committer), and
`worker_cloud` → `minimax-m3-cloud` (2/12, the only cloud model below the
conductor band; it is the D6 READ-ONLY planner, so a weak proposer is a valid
test condition). No worker now exceeds the conductor's capability.

#### Conductor selection (2026-07-14 amendment — deviation from registered GLM-5.2)

**Why deviate.** The pre-reg pinned conductor = GLM-5.2 (design D7). The
single-arm calibration (below) shows GLM-5.2 **saturates** this suite (12/12
solo), which trips this doc's own kill criterion §"Suite miscalibration" (single
passing 2/2 trivially → no headroom → the H2 GO gate `pass_multi > pass_single`
is unmeasurable against a 1.0 baseline). The operator **decided to swap to a
mid-band conductor** (a legitimate §Arms deviation) rather than harden the suite
with deeper cross-file tasks. This keeps the suite, its scorer, the ADR-004
statistics stack, and all kill criteria intact; only the conductor model
changes.

**Calibration (single arm, seed 0, all 12 tasks, real agent-invisible pytest
gate).** Per-model solo score picks the conductor that leaves the widest valid
headroom band (target ~6/12, range 5–7):

| conductor (single arm, seed 0) | solo /12 | band | source |
|---|---|---|---|
| glm-5.2-cloud | 12/12 | ceiling — saturates, no headroom | pueue 219–221 (2026-07-12) |
| deepseek-v4-pro-cloud | 12/12 | ceiling | calib 313 (2026-07-14) |
| gpt-oss-20b-cloud | 11/12 | near-ceiling | pueue 219–221 |
| qwen3-14b-q4 (local) | 11/12 | near-ceiling | e1e31b34 (2026-07-12) |
| gpt-oss-120b-cloud | 10/12 | near-ceiling | calib 311 (2026-07-14) |
| **qwen3-8b (local)** | **5/12** | **MID-BAND — selected** | **calib 315 (2026-07-14)** |
| minimax-m3-cloud | 2/12 | floor — too weak | 2cb28990 (2026-07-12) |
| qwen3-coder-30b (local) | ≥6/6 (run truncated) | ceiling-trending | calib 314 — killed after 6/6 to free the GPU for the mid-band candidates |
| qwen3-coder-480b-cloud | n/a — errored | — | calib 312: agent_error on every cell — it is the sole entry in `FRONTIER_MODEL_PATTERNS` (ADR-035 L3), so each call writes `/data/lab/logs/frontier-audit.jsonl`, a path not mounted/writable in the agent container → `PermissionError`. Also an L3 model, so a poor non-frontier conductor regardless. |
| nemotron-nano-9b-v2 (local) | n/a — errored | — | calib 316: 11/12 cells `502 Bad Gateway` from the litellm→llama-swap serving layer (model-serving failure, not a capability signal). |

**Selected conductor: `qwen3-8b` (local, tier-0), 5/12 = 0.42.** It is the sole
candidate that lands in the measurable mid-band — every other capable model
saturates (≥10/12) and the one weaker cloud model (minimax-m3) floors at 2/12.
5/12 = 0.42 also clears H1's null-is-strong floor (`mean(pass_single) ≥ 0.40`),
so the swap keeps H1 satisfiable while opening real headroom for the H2 GO gate.
qwen3-8b passed integ-{field-currency, field-priority, interface-notifier,
invariant-merge-order, schema-version-bump} and failed the other 7.

**Interpretation caveat (for the H2 read).** With a mid-band conductor the multi
arm's worker tiers (qwen3-14b-q4 = 11/12, deepseek-v4-pro = 12/12) are now
*stronger* than the qwen3-8b conductor, so a multi-arm win could reflect access
to stronger worker capability rather than orchestration value per se. The
equal-compute budget B is the control against "just more tokens," but the
conductor↔worker capability inversion should be named when reading a GO result;
the operator may elect to also down-tier the workers before the scored run.

### End-state gate (agent-invisible)

The `pbs-agent-integration-v0.1` deterministic pytest suite, applied by the
harness OUTSIDE the agent's editable workspace — the producing agent cannot see
or edit the scorer (the single highest-leverage control against reward-hacking,
per the eval research; METR: 43× more hacking when the scorer is visible). Pass
= all integration tests green.

### External verifier tier

kimi-k2.6 (cross-family, adversarial: "find why this change is wrong") runs on
every arm's final diff, AFTER the deterministic gate, producing a failure
classification (cross-file-incoherence | per-file-capability | other). Its
verdict is logged, never gates (per the eval research: automated attribution is
~14-29% accurate — diagnostics, not authority). The producing tier never sees
the verifier verdict before terminating.

### Statistics

N = 8 seeds per (arm × task). Cluster bootstrap over TASKS (not seeds — the task
is the independent unit; `lab.analyze.stats.cluster_bootstrap_ci`, B=5000,
seed pinned in the driver). Report `mean`, 95% CI, and `effective_n` per arm.
The H2 GO gate is a paired bootstrap on the per-task `pass_multi - pass_single`
difference. BH-FDR not required (3 hypotheses < 10-comparison threshold).

### Compaction

The multi arm uses the design-D3 minimal compaction shim (rolling window +
worker-transcript eviction keeping only `summarize_result`) so the conductor
does not overflow context mid-run. Compaction events are logged; a run that
compacts away load-bearing state and fails for that reason is flagged (a
finding about the shim, not about orchestration).

### Tier (per ADR-026 / ADR-050)

Multi-tier: GLM-5.2 (cloud, tier-1), DeepSeek-V4-pro (cloud, tier-1),
Qwen3-14B (local, tier-0), kimi-k2.6 verifier (cloud, tier-1). Per-role
`CloudBudget` with a declared `max_dollars` cap; every cloud call carries a
`role=` label. **Target deliverable declaration (ADR-050 §2a, required):** this
EXP targets **(i) — a diagnostic result about earned complexity**, NOT a
deployable and NOT a `verified` claim. Any body that ships from this line would
cap at `validity_passed` (cloud actors present). Trust ceiling: `validity_passed`.

## Success / failure criteria

This EXP's *scientific* success = a clean, pre-registered answer either way:

- **GO (build the harness):** H2's GO gate fires — `CI_lower(pass_multi -
  pass_single) > 0` AND H1 holds (null is non-trivial). Multi-agent earned its
  complexity in the hostile regime → author ADR-061 + the failure-mode analysis
  (design D9) + build G4/G5/G6-production.
- **KILL (stop the program):** H2 confirmed (multi-agent does not beat single at
  equal compute) → the harness is not justified; record the null loudly, do NOT
  build orchestration infra. This is a *valid, cheap, publishable* outcome and
  the primary expected result.
- **INCONCLUSIVE:** H1 fails (suite miscalibrated — null too weak) → fix the
  suite, re-run; not a program verdict.

## Kill criteria (abort the run, not the program)

- **Suite miscalibration:** if a smoke on the first 2 tasks shows single-agent
  passing 0/2 or 2/2 trivially (no headroom), stop and recalibrate the suite
  before the full run.
- **Budget breach:** any arm exceeding the equal-compute token budget B on >20%
  of cells → the equal-compute comparison is void; fix the harness accounting.
- **Scaffold leak:** if the multi arm's local sole-writer invariant is violated
  (a cloud tier mutates the workspace) → stop; the serialize-writes constraint
  is broken and the comparison is confounded.

## Invariants

- **Pre-registration:** enforced (`--enforce-pre-registration` now default-on;
  this doc exists at dispatch).
- **ExpRun + labjobs** on the driver (>2s). Per-role `CloudBudget` + `role=`
  labels (ADR-050 §6).
- **ADR-039 containerization:** every tool-bearing worker runs containerized;
  the orchestrator is a `run_agent` instance (design D1 — inherits per-turn
  kill/budget checks + the audited `_post_chat` chokepoint; a bespoke loop is
  forbidden).
- **Agent-invisible scorer:** the deterministic gate is applied outside the
  agent's workspace.

## Out of scope

- Recursion / deeper-than-2 tiers (ADR-014 §7 deferred; leaf workers cannot
  re-spawn).
- The read-heavy regime (survey/research task) — deliberately excluded as the
  rigged-favorable case; a research-heavy EXP with kimi-as-conductor is a
  separate future pre-reg IF this one goes GO.
- Kill-propagation to in-flight workers + recursive union authority (design D2)
  — build requirements on G4, not exercised by this hand-scripted scaffold.

## Followups gated on this result

- **On GO:** ADR-061 (bounded parallel fan-out, amends ADR-014 §7) + failure-mode
  analysis (D9) + build G4/G5 + productionize G6; then a research-heavy EXP
  (kimi-conductor) to test the *favorable* regime as the complement.
- **On KILL:** a finding recording that multi-agent orchestration did not earn
  its complexity on tightly-coupled code at equal compute (a real contribution
  to the single-vs-multi literature); the harness program stops.

## Relationship

- **ADR-050** — the governing ADR; §2a (2026-07-10) resolves the trust-ceiling
  gate and requires this deliverable-target declaration.
- **orchestration-harness-v0-design** — decisions D1-D9; this EXP is the D5
  scaffolded pre-test that D4 specifies.
- **EXP-013** — the eval→train→eval flywheel; the ADR-050 §2a distillation path
  (c) that would turn a GO result into a *verified local* agent routes through
  an EXP-013-shaped follow-on, not this EXP.

## Calibration-smoke findings (2026-07-11, single-arm, glm-5.2-cloud)

First end-to-end dispatch of `scripts/exp072_orchestrator_integration.py --arms single`
(pueue 207-210) surfaced four container-integration issues; three fixed, one is a
genuine dispatch-gating decision:

1. FIXED — new task-fixture dirs unreadable by the container uid: parent `tasks/`
   was `750` (no o+x traversal) + new files needed `a+rX`. Host-state chmod; a
   fresh checkout re-introduces it (git doesn't track o+x). Consider a dispatch
   preflight `chmod`.
2. FIXED — `lab-inspect` missing from the spec PYTHONPATH → `ModuleNotFoundError:
   lab.inspect_bridge` (committed).
3. HARNESS VALIDATED — tasks load, scorer imports, MLflow run created, ExpRun
   cells recorded, budget accounting runs (2 cells, budget_breach=0).
4. **DISPATCH-GATE (unresolved):** both cells `agent_error / PoolTimeout /
   fe_sendauth: no password supplied`, tokens_out=0 — the agent never ran. The
   crown-jewel env strip (N-1 exfil-prevention) removes `PGPASSWORD`, but
   `run_agent`'s maintainer path needs Postgres. The single arm needs a **scoped
   PG credential** in the agent container (N-1 scoped-key domain) before the
   calibration signal (0<pass<1 headroom) can be measured. Security decision, not
   a quick patch.

## Calibration RESOLVED (2026-07-12, single-arm) — suite discriminates

Item 4 above is resolved and the single-arm baseline is now measured. Three
fixes landed the signal:

- **Scoped PG credential built** — least-privilege role `lab_agent_runtime`
  (INSERT+SELECT `agent_action_log` append-only, SELECT+UPDATE `agent_control`,
  SELECT `experiment_runs`, spend tables; DENIED on trust/models/secrets). The
  agent now runs (tokens_out>0 on all cells). Working spec at
  `/tmp/claude/text-only-scoped.yaml` (fold the scoped `LAB_PG_DSN` into a
  committed spec + `cs`-persist the password to make durable).
- **Scorer false-floor fixed (commit f8741d5)** — `integration_pytest` set
  `env["PYTHONPATH"]=tmp`, dropping the inherited venv path, so inside the
  container the image's base python (no pytest) failed **every** cell with
  `No module named pytest` — a false 0/12. Now keeps `tmp` first, appends the
  inherited path, isolates plugins via `PYTEST_DISABLE_PLUGIN_AUTOLOAD`.
- **12-task single-arm sweep (pueue 219-221)** — the suite discriminates by
  conductor strength (real pytest, agent ran all 12 in every run):

  | conductor (single arm) | pass@seed0 | band |
  |---|---|---|
  | glm-5.2-cloud | 12/12 | ceiling — no headroom for the gate |
  | gpt-oss-20b-cloud | 11/12 | near-ceiling |
  | qwen3-14b-q4 (local) | 11/12 | near-ceiling |
  | minimax-m3-cloud | 2/12 | strong headroom |

  The suite is **easy for capable models** — glm-5.2, gpt-oss-20b, and the local
  qwen3-14b-q4 all score ≥11/12. Only a notably weaker model (minimax-m3, 2/12)
  leaves a wide headroom band. So the paired gate's conductor is either
  **minimax-m3-cloud** (the sole headroom option found) OR the suite must be
  hardened (author deeper cross-file tasks) to pull a strong model into the
  measurable band. This is itself a result about the suite's difficulty ceiling.

  So the pre-registered glm-5.2 conductor **saturates** this suite single-handed —
  the orchestrator arm cannot beat a 1.0 baseline. To make the gate measurable,
  the single/multi conductor must sit in the headroom band. **minimax-m3-cloud
  (2/12) is a usable no-GPU baseline**; a mid-band local 8-14B (qwen3-8b /
  qwen3-14b-q4 / nemotron-nano-9b-v2) is the cleaner choice and can be calibrated
  in a GPU window. Amend §Arms to the chosen headroom-band conductor before the
  paired dispatch.

**Multi arm BUILT + verified (2026-07-12, commit 6a3bbe4).** `run_multi_arm` is
the D1-D6 2-tier scaffold: conductor (`run_agent`, no direct write tool) →
`cloud_planner` (read-only) + `local_committer` (sole writer); worker payloads
evicted to `summarize_result` (D3); per-tier `tokens_out` accumulated for the
equal-compute KILL criterion. A 1-task container smoke passed (integ-field-
currency 1/1, 52s, 1273/24000 tokens, no breach) and the hash-chained action log
confirms D6: conductor did 0 direct writes (6 reads + 1 planner + 3 committer
delegations), `worker_cloud` did reads only (no scaffold leak), `maintainer`
(local committer) did all 3 writes.

**Conductor RESOLVED (2026-07-14).** Item 1 below is done — the §Arms *Conductor
selection* amendment records the full candidate calibration (six new candidates
screened at seed 0 on all 12 tasks: gpt-oss-120b-cloud 10/12, deepseek-v4-pro
12/12, qwen3-coder-30b ceiling-trending [truncated], qwen3-coder-480b errored
[frontier-audit], nemotron-nano-9b-v2 errored [502], **qwen3-8b 5/12**) and
selects **qwen3-8b (local, 5/12 = 0.42)** as the mid-band conductor for both
arms. It is the only candidate in the 5–7 headroom band and still clears H1's
≥0.40 null floor.

**Remaining before the paired GO/KILL run:** dispatch the full N=8 × 12-task ×
2-arm paired sweep with `--conductor-model qwen3-8b` (both arms share the
conductor). Local conductor + local sole-committer means the run is
GPU-serialized; budget for wall-clock accordingly.
