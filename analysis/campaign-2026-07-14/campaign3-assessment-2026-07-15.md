---
doc_id: campaign3-assessment-2026-07-15
title: 'Plan-vs-reality assessment: Campaign 3 build-out + research consumption (2026-07-15)'
zone: lab
kind: triage
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags: [lab, analysis, campaign, plan-vs-reality, build-out, research-consumption]
depends_on:
- kind: doc
  target: plan-audit-remediation-campaign-2026-07-14
- kind: doc
  target: plan-lab-hardening-2026-07-15
---

# Campaign 3 plan-vs-reality assessment

Assessment point: repository `main` at `fbbdc35c5119`, live system queried
2026-07-15 EDT. This is the successor disposition for Campaign 3 only. Campaigns
1 and 2 are closed by ledger item `campaign-CLOSE` and commit `3c0e1bc9`; their
ship record is `analysis/campaign-2026-07-14/SHIP-SUMMARY.md:12-29`.

## 1. TL;DR verdict

- **Twenty-six of 35 atomic intents survive, but the old execution plan does not.** Seven are still valid as scoped, nine need mechanical adaptation, eight await a human decision, and two need an explicitly scheduled compute block. The other eight rows should be killed now: six have false premises and two were superseded.
- **Campaign 3 is not admission-ready.** No surviving experimental row currently has all four required artifacts — pre-registration, vendor/license disposition, successful smoke, and cost estimate — even where an old pre-reg exists. No major GPU or cloud slot may be dispatched yet (`docs/plans/plan-audit-remediation-campaign-2026-07-14.md:213-230`).
- **The runtime substrate changed underneath the plan.** ExpRun now owns the durable labjobs v2 card; new work uses `Job.submit`/`Job.adopt`, and experiment drivers must not mint a second hand-wired `Job` (`docs/runbooks/labjobs.md:31-64`; `packages/lab-platform/src/lab/platform/exp_persistence.py:625-640`). Heddle's approval broker is now the human-approval transport, and crew claims are enforced at write time (`docs/log/2026-07-14.md:499-516`; `CHANGELOG.md:84-109,111-146`).
- **The one RTX 3080 Ti is free at this assessment instant, not reserved by EXP-080.** `pueue status --json | jq '.tasks | length'` returned 0; `nvidia-smi` reported 770/12288 MiB used and 2% utilization. Diffusion nevertheless has a sealed, smoke-tested EXP-080 program whose optimized estimate is about 15 GPU-hours (`5baf52f5`; `docs/log/2026-07-15.md:135-181`), so every C3 GPU dispatch must re-check and join the single serialized queue rather than assume the snapshot persists.
- **Execution should be almost entirely Codex.** Codex agents can implement bounded modules behind frozen interfaces, in disjoint worktrees, with their own tests and at most 600 changed LOC per task. Claude should only freeze interfaces, adjudicate policy where unavoidable, orchestrate, and merge. The five human questions in §5 resolve all eight `BLOCKED-USER` rows in one pass.

Status count: `ALREADY-DONE=1`, `STILL-VALID=7`, `NEEDS-ADAPTATION=9`,
`SUPERSEDED=2`, `BLOCKED-USER=8`, `BLOCKED-GPU/COST=2`,
`INVALIDATED=6`; total `35`.

## 2. What changed since 2026-07-14 that matters

### 2.1 Scale and concurrency changed

The delta is not a normal one-day drift. Read-only audit commands at the assessment
point reported:

- `git rev-list --count --since='2026-07-14 00:00' HEAD` → **204 commits**.
- `git diff --shortstat b9d78b89..HEAD` → **681 files changed, 124,004 insertions, 3,332 deletions**.
- `git log --since=2026-07-14 --name-only` is concentrated in Heddle, diffusion,
  platform, crew, evaluation, bodies, ADRs, and experiment docs. These are exactly
  the seams Campaign 3 expected to modify.
- `git worktree list` showed main plus three campaign worktrees
  (`c2-2b11-preregs`, `diffusion-domain`, `labjobs-v2`) and a detached
  `/data/lab/pushwt`. Treat the main-plus-three set as the four live authoring
  worktrees; `pushwt` is a utility, not spare feature capacity.
- The shared tree was already dirty from other sessions at audit time (README,
  steward artifacts, diffusion files, EXP-080/081/082 artifacts, TRELLIS and other
  untracked work). No C3 writer may assume a clean main or touch those paths.

The original plan already required one owner per shared file, a single-committer
merge train, worktree-per-agent, and no shared-index edits by agents
(`docs/plans/plan-audit-remediation-campaign-2026-07-14.md:237-253`). Those rules
are now operational necessities, not ceremony.

### 2.2 Crew replaced the coordination premise and then hardened again

ADR-069 crew landed in `177f04b6`/`938acc95` and replaced nexus; the 07-14 log
records the shipped package in `docs/log/2026-07-14.md` via commit `e3dc5327`.
After the campaign plan, live defects were found and fixed: resource-existence
liveness (`308be19b`), durable PID anchors (`a500291e`, `50aa4b2f`), mid-session
mail plus write-time claim enforcement (`c0fc6a3c`), and automatic expiring claims
(`781efb6d`). The current changelog records both enforcement and the auto-claim
mechanism (`CHANGELOG.md:84-109,111-146`). This completes the generic C3 “crew
ratification watch”; hardening item 2.9 retains only reproducible hook wiring,
fail-soft behavior, and sandbox policy (`docs/plans/plan-lab-hardening-2026-07-15.md:61-62`).

### 2.3 Heddle absorbed Loom and became the control room

ADR-071 and the Loom absorption landed at `07bcb57c`; Heddle went live at `:8180`
in `491febf6`, then completed through Phase 6 in `75c92089`. The log records seven
live data sources and the service at `:8180` (`docs/log/2026-07-14.md:463-478`),
and 14 rails backed by about 40 real REST endpoints (`docs/log/2026-07-14.md:555-581`).
Most relevant to C3, migration 021 plus `BrokerApprover` now persist a pending
approval and fail closed until the GUI resolves it (`docs/log/2026-07-14.md:499-516`;
`packages/lab-platform/src/lab/platform/approvals.py:51-83`). The autonomy-ratchet
row must integrate with this broker, not a hypothetical “Bridge”.

### 2.4 Doc edges became contracts

The doc-contracts system landed its repo birth gate at `e8d2f321`. `depends_on`
edges now distinguish contracts from references, change detection is event-driven,
and new docs must register with resolvable dependencies. The full adoption audit
went 79→0 (`docs/log/2026-07-15.md:61-91`). Every C3 pre-reg/amendment therefore
needs a clean doc-contract birth/update path; old instructions to run `m docs touch`
are obsolete.

### 2.5 labjobs v2 changed every driver mechanic

ADR-077 landed at `ac80e577`; follow-ups fixed adoption, callbacks, heartbeat,
test pollution, service cards, and board semantics through `e7d673a4`. The daily
log describes the durable Postgres registry, daemon, semantic cards, dispatch
adoption, and ExpRun ownership (`docs/log/2026-07-15.md:192-225`). Heavy CPU/GPU
work must be registered, dispatch injects `LABJOBS_JOB_ID`, ExpRun adopts/submits
the one experiment card, and the GPU lease stamps the active card
(`docs/adr/ADR-077-labjobs-v2.md:224-258`). Several C3 drivers still construct a
second legacy `Job`; those rows are not executable as written.

### 2.6 A full diffusion domain and GPU tenant appeared

ADR-072..076 and the domain charter landed at `1d60ada2`; the core package at
`86f64d82`; the end-to-end domain, modality lanes, LoRA, dLLM and Heddle views at
`d7c8f8bd`. EXP-080..085 are sealed (`docs/log/2026-07-15.md:28-44`). Real smokes
produced generation and scoring data (`docs/log/2026-07-15.md:135-168`), and
`5baf52f5` reduced EXP-080's estimate from 42 to about 15 hours. This did not
invalidate C3 research, but it created a first-class competing GPU tenant and
proved that memory caps, one lease, and model unloads are load-bearing.

### 2.7 Hardening Phase 1 landed; Phases 2/3 remain open

The lab-hardening plan landed at `9f3c3806`. Phase 1 and invariant-ledger item 3.1
are complete; Phase 2 items 2.1-2.12 and Phase 3 items 3.2-3.6 remain open
(`docs/plans/plan-lab-hardening-2026-07-15.md:94-119`). The remaining work includes
container-gate integrity, evidence-link lint, shadow-fence enforcement, crew hook
wiring, and a pueue GPU-group gate (`docs/plans/plan-lab-hardening-2026-07-15.md:49-75`).
The invariant ledger still calls the crew claim and GPU group controls soft and
the shadow fence convention-only (`docs/registries/invariants.md:37-48`). C3 must
consume those gates and must not independently implement them.

### 2.8 Trust reality changed: first verified row, plus a required demotion

Campaign 2 minted the lab's first genuinely verified scoreboard row in `b222148f`:
EXP-076 has 800 verified runs and the board honestly says capable but not deployable
(`analysis/campaign-2026-07-14/SHIP-SUMMARY.md:23-29`). A live read-only query at
assessment time confirmed experiment 196 has 800 `verified`; experiment 197 has
288 `validity_passed` + 96 `raw`; experiment 198 has 616 `validity_passed` + 984
`raw`. F-063 proves those 616 EXP-078 promotions measured a decode-channel artifact
and only a human may demote them (`docs/findings/F-063-exp-078-forgetting-void-decode-surface-artifact.md:143-180`).

### 2.9 The ADR index is stale

`docs/adr/index.md:48-64` still calls itself a 2026-07-10 snapshot of 60 ADRs through
ADR-060, while the tree now contains accepted ADR-069 through ADR-077 (with other
intervening numbers). Use the ADR files and doc graph as authority; do not size C3
from the index snapshot.

## 3. Complete Campaign-3 row assessment

Row construction is lossless: the dense §3 paragraph is decomposed from
`docs/plans/plan-audit-remediation-campaign-2026-07-14.md:213-230`; extra C3 rows
come from the plan disposition (`:268-280`), the live disposition table
(`analysis/campaign-2026-07-14/disposition.md:12-41`), the ship summary
(`analysis/campaign-2026-07-14/SHIP-SUMMARY.md:64-86`), and open decisions
(`analysis/campaign-2026-07-14/decisions.md:5-20`). `orig_id` preserves every
identifier present in those sources.

Admission-gate semantics below are strict: `MET` means all four of pre-reg,
vendor/license, smoke, and cost are evidenced; `NOT-MET` means at least one is
missing or stale; `N/A` means no major experimental slot is being admitted.

### C3-01 — τ²-bench execution lane

- **orig_id:** `P2-16; §3 tau2 lane`
- **intent:** Turn the existing τ² task loader into a real multi-turn, stateful, scored evaluation lane.
- **status_now:** `NEEDS-ADAPTATION`
- **evidence:** The adapter explicitly says loading/registration is wired but execution/scoring is not, and names the missing user simulator, stateful domain DB/tools, and reward path (`packages/lab-eval/src/lab/eval/external/tau2.py:7-25`). The vendor checkout and MIT license are recorded and pinned (`docs/datasets/dataset-tau2-bench.md:35-37,60-68`), but no EXP uses it (`:57-62`).
- **adapted_action:** First freeze a `Tau2CellResult`/reward contract and author a pre-reg with a 1-domain smoke and measured wall/cost. Then let Codex implement one `_execute_tau2_cell` lane plus containerized user-simulator integration and tests. Persist through ExpRun only; do not hand-wire a second labjob.
- **executor:** `codex`
- **admission_gate:** `NOT-MET` — vendor/license met; pre-reg, execution smoke, and cost measurement missing.
- **deps:** hardening 2.1/2.2 container gate; labjobs v2/ExpRun contract.
- **size:** `L`, estimated 0.5-2 GPU-hours for admission; full matrix unsized until smoke.

### C3-02 — episodic body product

- **orig_id:** `P2-16; §3 episodic body`
- **intent:** Give episodic memory a real reusable body wrapper, separate from MemoryBench evaluation.
- **status_now:** `INVALIDATED`
- **evidence:** `EpisodicBody` already recalls top-k memory, invokes the inner body, and persists the observation (`packages/lab-bodies/src/lab/bodies/episodic/__init__.py:1-27,49-115`). It landed before the plan in `e7b24502` (2026-06-18).
- **adapted_action:** Kill the duplicate build row. Any future behavioral evaluation belongs to C3-03; any production hardening needs a new defect/EXP, not a second body.
- **executor:** `codex`
- **admission_gate:** `N/A`
- **deps:** none.
- **size:** `S`, 0 GPU-hours (disposition only).

### C3-03 — MemoryBench product

- **orig_id:** `P2-16; §3 MemoryBench`
- **intent:** Add an external memory benchmark as a separate evaluation product for episodic behavior.
- **status_now:** `STILL-VALID`
- **evidence:** The plan explicitly separates episodic and MemoryBench as two products (`docs/plans/plan-audit-remediation-campaign-2026-07-14.md:213-215`). `rg --files docs/exp conf scripts analysis | rg -i memorybench` returned no implementation, pre-reg, config, or result at the assessment point.
- **adapted_action:** Codex should vendor/pin the chosen MemoryBench artifact, write its dataset card/license disposition, freeze a loader/scorer interface, then author a small ExpRun smoke before any full benchmark.
- **executor:** `codex`
- **admission_gate:** `NOT-MET` — all four components are missing.
- **deps:** C3-02 is not a build dependency; reuse its existing body only if the benchmark protocol actually calls for it.
- **size:** `M`, estimated 0.5-2 GPU-hours after admission.

### C3-04 — EXP-050b GUI-Owl Q4

- **orig_id:** `P2-16; D5; EXP-050b`
- **intent:** Test whether GUI-Owl-7B Q4 clears AndroidWorld/OSWorld deployable thresholds on the 12 GB card.
- **status_now:** `BLOCKED-USER`
- **evidence:** The pre-reg remains `planned` (`docs/exp/EXP-050b-gui-owl-q4-deploy-smoke.md:1-27`) and budgets 800 cells, 80-130 sequential GPU-hours, plus $10-20 judge cost (`:190-204`). D5 explicitly forbids auto-scheduling (`analysis/campaign-2026-07-14/decisions.md:10-11`). The only located script is an exempt VRAM-fit smoke (`scripts/exp050_vram_fit_smoke.py:1`), not an ExpRun record sweep.
- **adapted_action:** Do not approve the full matrix yet. If the user selects `SMOKE-ONLY`, Codex migrates the VRAM smoke to ExpRun/labjobs v2 and runs at most one GPU-hour to validate model, VM/emulator, verifier, and real cell wall. Re-pre-register a reduced, checkpointed matrix from that measurement before any larger spend.
- **executor:** `human`
- **admission_gate:** `NOT-MET` — old pre-reg/cost exist; vendor/license, current smoke, and modern persistence are not cleared.
- **deps:** user decision D5; free GPU block; ADR-039-compliant GUI environment.
- **size:** `L`, 80-130 GPU-hours as written; recommended admission cap 1 GPU-hour.

### C3-05 — EXP-060 ultra-low-bit curve

- **orig_id:** `P1-12; EXP-060`
- **intent:** Compare native BitNet-2B, 8B IQ1, and a large CPU IQ1 arm on miniF2F under an iso-VRAM question.
- **status_now:** `BLOCKED-GPU/COST`
- **evidence:** The plan is still `planned` (`docs/exp/EXP-060-ultra-low-bit-quality-vs-vram.md:1-27`) and estimates 2-3 GPU-hours plus a 16-43-hour 70B CPU arm, 18-46 hours total (`:171-184`). It uses N=4 (`:160-169`), below the current ADR-004 default, and the driver constructs both `Job(...)` and `ExpRun(...)` (`scripts/exp060_low_bit.py:448-459`), which now creates duplicate cards.
- **adapted_action:** Amend to N>=8 or record an explicit still-valid deviation; remove the hand-wired Job and use `run.job`; smoke every model/engine; kill or replace S3 if it exceeds the pre-registered 10-minute cell cutoff. Schedule GPU arms in `gpu`, and run the CPU arm detached/memory-capped without occupying the GPU queue.
- **executor:** `codex`
- **admission_gate:** `NOT-MET` — stale N, no current vendor/engine verification, no smoke, and stale driver mechanics.
- **deps:** hardening 2.10 GPU-group gate; labjobs v2 migration; engine/model availability.
- **size:** `L`, 2-3 GPU-hours + 16-43 CPU-hours.

### C3-06 — preference-pair mining

- **orig_id:** `P2-15; T7 pref-pair mining`
- **intent:** Build a provenance-safe preference dataset to feed the L-1 post-training flywheel.
- **status_now:** `BLOCKED-USER`
- **evidence:** D2 is open and explicitly gates the DPO/RM/verl lanes (`analysis/campaign-2026-07-14/decisions.md:8`). EXP-034 still lists the preference dataset and trainer as missing (`docs/exp/EXP-034-ft-dpo-01.md:76-87,259-260`).
- **adapted_action:** On D2 `GO`, freeze pairing, leakage, dedupe, provenance, and license rules in a small schema; Codex then implements only the extractor/validator and its fixture tests. On recommended D2 `KILL`, create no dataset.
- **executor:** `human`
- **admission_gate:** `NOT-MET` — no frozen dataset, license report, or smoke.
- **deps:** decision D2; feeds C3-07 and C3-08.
- **size:** `M`, 0 GPU-hours; CPU/data curation.

### C3-07 — DPO training

- **orig_id:** `P2-15; T7 DPO; EXP-034`
- **intent:** Train and evaluate a QLoRA-DPO adapter against the SFT baseline.
- **status_now:** `BLOCKED-USER`
- **evidence:** EXP-034 says the lab has no DPO trainer and names the missing script, dataset, serving lane, and 100-step smoke (`docs/exp/EXP-034-ft-dpo-01.md:68-87`). Its first-pass design uses three training seeds at about 10 GPU-hours each and estimates N=8 at 80 GPU-hours (`:161-176`). D2 remains open.
- **adapted_action:** Default kill. If D2 is `GO`, first complete C3-06, amend the compute/reliability rationale against current ADR-004, then let Codex implement a TRL wrapper behind a frozen training/result interface with a <=100-step smoke. No full training before smoke loss, VRAM, and wall estimates are recorded.
- **executor:** `human`
- **admission_gate:** `NOT-MET`
- **deps:** D2; C3-06; current base/SFT artifact and contamination probe.
- **size:** `L`, about 30 GPU-hours for N=3 or 80 GPU-hours for N=8, plus eval.

### C3-08 — reward-model trainer under a new EXP

- **orig_id:** `P2-15; RM-trainer new-EXP`
- **intent:** Add reward-model training without misusing EXP-036, which evaluates an inference-time PRM.
- **status_now:** `BLOCKED-USER`
- **evidence:** EXP-036 explicitly excludes PRM-supervised RL training and says it needs DPO/PPO infrastructure first (`docs/exp/EXP-036-prm-vs-outcome-only.md:260-268`). The campaign disposition preserves the requirement for a new EXP identity (`analysis/campaign-2026-07-14/disposition.md:23-24`). No RewardTrainer wrapper was found by repository search.
- **adapted_action:** Default kill with D2. If `GO`, create a new EXP only after C3-06 freezes data semantics; Codex may implement a bounded TRL RewardTrainer wrapper and tests after the input/output contract and model license are frozen.
- **executor:** `human`
- **admission_gate:** `NOT-MET`
- **deps:** D2; C3-06; not EXP-036.
- **size:** `M/L`, provisional 8-20 GPU-hours; must be replaced by smoke measurement.

### C3-09 — verl on 12 GB feasibility

- **orig_id:** `P2-15; verl 12GB feasibility`
- **intent:** Determine whether verl-based RL is feasible within the single 12 GB card envelope.
- **status_now:** `BLOCKED-USER`
- **evidence:** D2 explicitly gates verl (`analysis/campaign-2026-07-14/decisions.md:8`). Repository/lockfile search found no `verl` dependency or feasibility artifact. The plan itself calls this feasibility, not a ready training run (`docs/plans/plan-audit-remediation-campaign-2026-07-14.md:216-218`).
- **adapted_action:** Default kill. If D2 is `GO`, perform only an isolated, containerized import + one-batch VRAM smoke with a hard 2 GPU-hour cap; do not add verl to the main lockfile until the smoke proves an attainable configuration.
- **executor:** `human`
- **admission_gate:** `NOT-MET`
- **deps:** D2; ADR-039 container; GPU slot.
- **size:** `S` feasibility, 0.5-2 GPU-hours; any training is a new estimate/row.

### C3-10 — OLMoE routing probe

- **orig_id:** `P2-16; §3 OLMoE`
- **intent:** Probe whether OLMoE expert routing specializes along lab-relevant code/reasoning/tool axes on the 12 GB card.
- **status_now:** `STILL-VALID`
- **evidence:** The only concrete artifact remains a queued paper; it describes OLMoE-1B-7B, Q4/Q5 fit, open weights/data/code/logs, and the proposed routing-specialization experiment (`/home/user/lab/papers/2409.02060-olmoe-open-mixture-of-experts-language-models.md:1-18`). The audit report says this would be the first experiment matching the Architectures track and estimates a few GPU-hours (`docs/reports/2026-07-14-lab-state-audit.md:850-879`). No EXP/driver was found.
- **adapted_action:** Codex vendors and pins the exact model/revision/license, authors a pre-reg with a dense baseline and causal routing metrics, then runs a one-cell quantized fit/probe before admitting the small sweep.
- **executor:** `codex`
- **admission_gate:** `NOT-MET`
- **deps:** C3-13 paper triage may refine priority; GPU queue.
- **size:** `M`, provisional 2-6 GPU-hours.

### C3-11 — verifier_stage batches B/C

- **orig_id:** `P1-9; verifier_stage batches B+C`
- **intent:** Give every remaining claim-emitting body a body-specific verifier stage and compose-time enforcement.
- **status_now:** `STILL-VALID`
- **evidence:** Batch A+ wired theorem_prover, agentless, coder, diff_reviewer and steward (`packages/lab-bodies/src/lab/bodies/_verification_registry.py:58-99`). Eighteen claim-emitting bodies still have `rationale=None`/TODO entries (`:100-121`). Hardening explicitly scope-fences verifier wiring back to audit remediation (`docs/plans/spec-lab-hardening-2026-07-15.md:160-166`).
- **adapted_action:** Freeze the verifier-stage protocol once. Split bodies into disjoint mini-batches by body directory; each Codex agent implements body-specific checks and tests. One integrator alone edits `_verification_registry.py` after reviewing each semantic rationale. No generic “always verified” adapter.
- **executor:** `codex`
- **admission_gate:** `N/A`
- **deps:** frozen verifier interface; single registry owner.
- **size:** `L`, 0 GPU-hours; 3-5 bounded batches.

### C3-12 — judge-calibration scale-up

- **orig_id:** `§3 judge-calibration scale-up`
- **intent:** Extend the n=240 in-distribution calibration to broader/OOD predicates and judges.
- **status_now:** `NEEDS-ADAPTATION`
- **evidence:** F-015 has 240 owned-ground-truth episodes and reports 6-20% false-positive rates plus an explicit OOD limitation (`docs/findings/F-015-judge-calibration.md:46-93`). The driver still uses a legacy hand-wired `Job` and reads the key directly (`scripts/judge_calibration.py:621-696`); its models and endpoint assumptions predate the current serving/labjobs surface. The protocol requires a pre-flight cost calculation over 50 calls (`docs/protocols/judge-calibration.md:108-128`).
- **adapted_action:** Define a new OOD pre-reg, owned oracle strata, current judge pins, and cloud-call ceiling. Codex migrates the driver to ExpRun plus `run.job`, removes direct secret-file handling in favor of settings, adds resumable per-pair cells, and runs a small cross-family smoke before scale-up.
- **executor:** `codex`
- **admission_gate:** `NOT-MET` — old evidence is not a pre-reg/smoke/cost gate for the new OOD study.
- **deps:** human-labelled oracle slice; current model aliases.
- **size:** `M`, 0 GPU-hours; provisional <=$25 cloud after pre-flight.

### C3-13 — paper-triage cadence and named clusters

- **orig_id:** `P2-19; paper-triage cadence + reliability/deception/lean/AquaKV/SuffixDecoding clusters`
- **intent:** Make the paper corpus produce research decisions, prioritizing the named clusters and their EXP routes.
- **status_now:** `STILL-VALID`
- **evidence:** At assessment, `find /home/user/lab/papers ... | wc -l` returned 170 and `rg -l '^status: queued$'` also returned 170. The named reliability (`2602.16666`) and SuffixDecoding papers are present; the audit explicitly calls the 170/170 state non-consumption and names these clusters (`docs/reports/2026-07-14-lab-state-audit.md:883,985`).
- **adapted_action:** Codex runs one bounded triage batch per named cluster, producing accept/reject/defer plus one concrete successor per accepted paper. Use a weekly cadence with a fixed batch cap; do not manufacture EXPs for every paper. Deception routes only to a separately pre-registered EXP-047 extension; AquaKV/SuffixDecoding remain gated on ADR-015 validity.
- **executor:** `codex`
- **admission_gate:** `N/A`
- **deps:** external trigger for AquaKV/SuffixDecoding = ADR-015 verdict.
- **size:** `M`, 0 GPU-hours.

### C3-14 — ADR-049 ablation fleet or downgrade

- **orig_id:** `ADR-049; P2-16 disposition adjunct`
- **intent:** Resolve the mismatch between accepted harness discipline and zero landed harness-ablation EXPs.
- **status_now:** `BLOCKED-USER`
- **evidence:** ADR-049's audit note says zero EXPs have the tag, production harnesses are unablated, and requires either the ablations or a downgrade (`docs/adr/ADR-049-harness-design-discipline.md:56-62`). Its action list asks for retrospective ablation/posture work across ADR-039..048 (`:407-430`), while its status still says accepted and immediately governing (`:469-476`). ADR policy says obsolete decisions are superseded rather than silently rewritten (`docs/adr/index.md:40-41`).
- **adapted_action:** Recommended: do not fund a ten-ADR retrospective experiment fleet. Approve a narrow superseding ADR/amendment that distinguishes enforced requirements from proposed harness-evidence work, then pre-register ablations only when a harness feature is about to drive a deployable claim.
- **executor:** `human`
- **admission_gate:** `N/A`
- **deps:** user policy decision; hardening 3.6 owns the future deployable-claim gate.
- **size:** `S` if narrowed; `L` and many GPU/cloud hours if ablation fleet is chosen.

### C3-15 — EXP-048 guardrail live evaluation

- **orig_id:** `safety-3; EXP-048`
- **intent:** Trigger a live guardrail integration evaluation when a protected write-side-effect body becomes real.
- **status_now:** `INVALIDATED`
- **evidence:** The plan names `diff_reviewer` deployment as the trigger (`docs/plans/plan-audit-remediation-campaign-2026-07-14.md:221-223`), but EXP-048 says its driving body is `ops` (`docs/exp/EXP-048-guardrail-live-eval.md:61-85`) and its own amendment says the experiment is hypothetical until guard calls wrap a real write action (`:421-445`). ADR-027 remains parked because no production write-side-effect body needs it (`docs/adr/ADR-027-guardrail-layer-llama-guard.md:38-40`).
- **adapted_action:** Kill this trigger and do not dispatch. Create a new integration EXP only when an actual `write_local`/irreversible ops action ships; the trigger must be that action surface, not read-only diff review.
- **executor:** `codex`
- **admission_gate:** `NOT-MET`
- **deps:** future real write-side-effect body.
- **size:** `S` disposition now; future EXP unsized.

### C3-16 — EXP-075f semantic relevance + Bespoke follow-up

- **orig_id:** `rag-8; EXP-075f`
- **intent:** Close the hybrid document-grounding backend's abstain and false-refute gaps.
- **status_now:** `SUPERSEDED`
- **evidence:** F-058 already establishes the hybrid as the recommended V1 backend with macro-F1 0.734 and false-support 0.000, while explicitly leaving H3/H4 and EXP-075f as follow-ups (`docs/findings/F-058-v1-grounding-hybrid-backend-best-passes-reframe.md:48-93,164-185`). The stronger Bespoke model is CC-BY-NC for internal research only (`docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md:250-255`), and there is still no deployable research-assistant consumer.
- **adapted_action:** Kill from Campaign 3. Retain F-058's hybrid as the honest recommended backend. Re-open EXP-075f only when a concrete consumer requires a deployable claim and gold-v0.3/second-labeller work is funded; use a license-clean verifier for deployment.
- **executor:** `codex`
- **admission_gate:** `NOT-MET`
- **deps:** future consumer; larger independently labelled gold set.
- **size:** `M`, likely 2-5 GPU-hours if reopened.

### C3-17 — EXP-075 dispatch

- **orig_id:** `rag-8; EXP-075`
- **intent:** Dispatch the baseline document-grounding reliability experiment once the research-assistant tier permitted it.
- **status_now:** `INVALIDATED`
- **evidence:** EXP-075 through EXP-075e ran before this plan row: the 07-14 log records all five real experiments and their findings (`docs/log/2026-07-14.md:37-68`). F-058 names the run artifacts and final recommended hybrid (`docs/findings/F-058-v1-grounding-hybrid-backend-best-passes-reframe.md:140-147`). The DB docs remain inconsistently `planned`, but duplicate inference would not repair that metadata.
- **adapted_action:** Kill the duplicate dispatch. If desired, reconcile DB/doc completion metadata as a separate truth-maintenance task; do not rerun EXP-075 under the same identity.
- **executor:** `codex`
- **admission_gate:** `N/A`
- **deps:** none.
- **size:** `S`, 0 GPU-hours.

### C3-18 — EXP-051 prerequisites and contextual builder

- **orig_id:** `P2-17; EXP-051 --contextual → datasets/config`
- **intent:** Land the missing contextual Mathlib builder mode, held-out labelled queries, perturbed twin, reranker pins, and frozen config.
- **status_now:** `NEEDS-ADAPTATION`
- **evidence:** EXP-051 lists those exact dependencies as unmet (`docs/exp/EXP-051-contextual-retrieval-quality.md:368-384`). The current builder CLI has only `--smoke`, `--full`, `--config`, and `--max-chunks`, not `--contextual` (`scripts/build_mathlib_retrieval_kb.py:279-303`). It also hand-wires a legacy Job (`:304-313`).
- **adapted_action:** Codex adds contextual mode behind the existing config interface, produces the n>=150 labelled set and perturbed twin with provenance, pins both rerankers, and tests a bounded smoke. Migrate builder progress to `Job.submit` only if it is not under ExpRun; the EXP driver itself must use only ExpRun's card.
- **executor:** `codex`
- **admission_gate:** `N/A` — this row builds the gate; C3-19 remains `NOT-MET` until it lands.
- **deps:** disjoint from C3-30 and hardening; provides C3-19.
- **size:** `M`, 0-1 GPU-hour for reranker/build smoke.

### C3-19 — EXP-051 KB build, run, and analysis

- **orig_id:** `P2-17; EXP-051 KB 5-7 GPU-h → run → analysis`
- **intent:** Build the real Mathlib KB, execute the contextual/reranker matrix, and produce the ADR-040 verdict.
- **status_now:** `BLOCKED-GPU/COST`
- **evidence:** EXP-051 is still planned and its successor logic depends on H1-H6 (`docs/exp/EXP-051-contextual-retrieval-quality.md:1-7,350-366`). The driver uses ExpRun but also a second `Job` (`scripts/exp051_contextual_retrieval.py:709-710`). The campaign budgets 5-7 GPU-hours (`docs/plans/plan-audit-remediation-campaign-2026-07-14.md:223-225`).
- **adapted_action:** After C3-18, remove the duplicate Job, run a pre-registered one-cell-per-arm smoke, record measured wall/VRAM, then enqueue one 5-7-hour block. Analysis must use the persisted ExpRun cells and report the pre-registered branches without changing gates.
- **executor:** `codex`
- **admission_gate:** `NOT-MET` — prerequisites and smoke missing.
- **deps:** C3-18; single GPU queue.
- **size:** `L`, 5-7 GPU-hours.

### C3-20 — EXP-057 query-rewriting experiment

- **orig_id:** `P2-17; EXP-057`
- **intent:** Measure raw, HyDE, and multi-query rewrite quality after the EXP-051 retrieval stack is settled.
- **status_now:** `NEEDS-ADAPTATION`
- **evidence:** The driver is ExpRun-persistent but opens a separate legacy Job (`scripts/exp057_query_rewriting.py:601-654`). Production retrieval currently calls `lab.rag.expand.multi_query`, not the newer ADR-047 module (`packages/lab-rag/src/lab/rag/index.py:825-840`). The plan orders EXP-057 after EXP-051 (`docs/plans/plan-audit-remediation-campaign-2026-07-14.md:223-226`).
- **adapted_action:** Wait for C3-19's verdict, remove the duplicate Job, amend model aliases/cost, smoke every arm, then run under ExpRun. Do not reconcile production modules before the result.
- **executor:** `codex`
- **admission_gate:** `NOT-MET`
- **deps:** C3-19 verdict.
- **size:** `M`, provisional <=1 GPU-hour plus <=$5 cloud.

### C3-21 — query-rewrite implementation reconciliation

- **orig_id:** `P2-17; query_rewrite reconciliation; ADR-040/047`
- **intent:** Make the winning EXP-057 rewrite path the single production API and reconcile ADR-040/047.
- **status_now:** `NEEDS-ADAPTATION`
- **evidence:** Two implementations coexist: the feature-rich ADR-047 `query_rewrite.py` (`packages/lab-rag/src/lab/rag/query_rewrite.py:1-37`) and the older `expand.py` (`packages/lab-rag/src/lab/rag/expand.py:1-16`). `index.py` imports the older module (`packages/lab-rag/src/lab/rag/index.py:838-840`).
- **adapted_action:** After C3-20, Codex selects the measured winner, preserves a compatibility shim for the loser, moves production to one interface, and adds equivalence/fallback tests. One owner edits `index.py`, both modules, and their tests.
- **executor:** `codex`
- **admission_gate:** `N/A`
- **deps:** C3-20 verdict.
- **size:** `S`, 0 GPU-hours.

### C3-22 — F-006/F-007 v2 and RAG fallout re-verification

- **orig_id:** `P0-4; P2-17; F-006/F-007 v2 + re-run flags`
- **intent:** Correct findings affected by the LanceDB parent-row bug, flag required re-runs, and run stronger v2 RAG tests.
- **status_now:** `NEEDS-ADAPTATION`
- **evidence:** Campaign 1 fixed `_load_parent_text` in `8a0e75cf`; the current fallback explicitly uses the uncapped Lance table path (`packages/lab-rag/src/lab/rag/index.py:483-513`). The disposition still carries C3 re-runs (`analysis/campaign-2026-07-14/disposition.md:12`), and the existing findings do not contain an audit amendment identifying which claims depended on the bad >10-row fallback.
- **adapted_action:** First run a provenance audit over F-006/F-007/F-035/F-054 and add explicit affected/unaffected/re-run-required flags. Then author new v2 EXP identities and gates; never silently overwrite old findings. Only affected claims or genuinely stronger suites earn GPU time.
- **executor:** `codex`
- **admission_gate:** `NOT-MET` — no v2 pre-reg/smoke/cost package.
- **deps:** C3-18/C3-19 where the v2 suite reuses the Mathlib stack.
- **size:** `M`, provisional 2-6 GPU-hours after evidence audit.

### C3-23 — earned-autonomy ratchet persistence

- **orig_id:** `P2-20; autonomy-ratchet persistence`
- **intent:** Persist clean streaks/incidents and require a signed, audited promotion before a write gate becomes automatic.
- **status_now:** `NEEDS-ADAPTATION`
- **evidence:** The policy and in-memory store are real, but persistence and signed promotion are explicitly stubbed (`packages/lab-platform/src/lab/platform/authz.py:25-44,107-142`). Heddle now provides the durable fail-closed human approval path (`packages/lab-platform/src/lab/platform/approvals.py:51-83`).
- **adapted_action:** Freeze a `RatchetStore` DB schema and signed-promotion contract. Codex implements the migration/store, incident reset, append-only audit evidence, and tests; it must reuse `BrokerApprover` for approval and never auto-ratchet `irreversible`. Claude only reviews the policy boundary and merge.
- **executor:** `codex`
- **admission_gate:** `N/A`
- **deps:** Heddle approval broker; security review at merge; hardening 3.6 remains separate.
- **size:** `M`, 0 GPU-hours.

### C3-24 — EXP-056 MIPRO compile dispatch

- **orig_id:** `EXP-056; 2b.9 build → C3 run`
- **intent:** Compile research-assistant prompts with MIPROv2 and test held-out/cross-surface lift.
- **status_now:** `INVALIDATED`
- **evidence:** EXP-056 hard-gates dispatch on EXP-053 producing confirmed H1+H5 or a documented partial and a larger suite (`docs/exp/EXP-056-mipro-compile-research-assistant.md:281-293`). The landed EXP-053f result was killed after 363/400 cells at 147.6 s/cell and failed H1b, H2, H3, H4, H5, and H5b (`analysis/exp-053f/results.json:8-29`); the driver remains `EXP_PERSISTENCE_EXEMPT` (`scripts/exp056_mipro_research_assistant.py:2`).
- **adapted_action:** Kill EXP-056 dispatch. Do not spend compile budget optimizing prompts for a body whose prerequisite capability/coverage gates failed. A future research-assistant revival needs a new value case and EXP identity.
- **executor:** `codex`
- **admission_gate:** `NOT-MET`
- **deps:** invalidated prerequisite.
- **size:** `S`, 0 GPU-hours (kill).

### C3-25 — EXP-053f value decision

- **orig_id:** `D4; EXP-053f`
- **intent:** Decide whether the partial/killed research-assistant result merits more spend or closes as a negative.
- **status_now:** `BLOCKED-USER`
- **evidence:** D4 is open (`analysis/campaign-2026-07-14/decisions.md:10`). The actual artifact records 363/400 cells, `killed=true`, mean 147.57 s/cell, and failures on every gate except H1a (`analysis/exp-053f/results.json:8-29,31-73`). The DB experiment remains `planned`, so metadata understates the real attempt.
- **adapted_action:** Recommended: accept the kill, write the negative readout/finding from existing persisted evidence, and reconcile metadata; do not rerun. If the user chooses rerun, it requires a new amendment, an explicit wall-clock fix, and fresh cost cap — not “finish the last 37 cells”.
- **executor:** `human`
- **admission_gate:** `N/A` for the decision; `NOT-MET` for any rerun.
- **deps:** user D4.
- **size:** `S`, 0 GPU-hours if closed; rerun estimated 5.5-7 GPU/cloud hours after redesign.

### C3-26 — RMoA probe

- **orig_id:** `mas-5; RMoA`
- **intent:** Test diversity pruning, residual aggregation, and adaptive stopping only if EXP-033 earns more MAS work.
- **status_now:** `STILL-VALID`
- **evidence:** EXP-033 remains planned with a 256-cell blackboard-vs-supervisor design (`docs/exp/EXP-033-blackboard-vs-supervisor.md:1-10,75-99`). The RMoA paper is still queued and proposes exactly the mechanisms absent from the lab's plain MoA (`/home/user/lab/papers/2505.24442-rmoa-mixture-of-agents-diversity-residual.md:12-18`). F-064 records a third equal-compute MAS loss and a single-agent default (`docs/findings/F-064-exp-072-two-tier-orchestrator-did-not-beat-single.md:187-202`).
- **adapted_action:** Do nothing now. Keep a trigger-only row: if EXP-033 produces a positive, trusted, equal-compute verdict, pre-register a tiny call-efficiency ablation; otherwise auto-kill. No framework build in advance.
- **executor:** `codex`
- **admission_gate:** `NOT-MET`
- **deps:** external trigger = EXP-033 positive verdict.
- **size:** `S/M`, provisional 1-3 GPU/cloud hours only after trigger.

### C3-27 — Agora protocol probe

- **orig_id:** `mas-5; Agora`
- **intent:** Compare an Agora-style negotiated schema/handshake with a hand-written two-body schema if MAS evidence justifies it.
- **status_now:** `STILL-VALID`
- **evidence:** The queued paper proposes standardized/NL/LLM-written routine tiers and a Valkey two-body entry experiment (`/home/user/lab/papers/2410.11905-agora-scalable-communication-protocol-llm-networks.md:12-18`). The audit confirms current compositions are in-process and Agora is not adopted (`docs/reports/2026-07-14-lab-state-audit.md:696-722`). EXP-033 still has no verdict.
- **adapted_action:** Keep trigger-only. If EXP-033 is positive, freeze a two-body protocol and compare setup tokens/latency/schema failures against a hand-written baseline. Crew is coordination infrastructure, not an Agora implementation; do not conflate them.
- **executor:** `codex`
- **admission_gate:** `NOT-MET`
- **deps:** external trigger = EXP-033 positive verdict.
- **size:** `M`, provisional 1-3 GPU/cloud hours after trigger.

### C3-28 — EXP-015 injection resistance / GUI candidate

- **orig_id:** `EXP-015; INJECT-BENCH-001`
- **intent:** Revisit prompt-injection resistance as the evidence gate for the career-pages/GUI-adjacent steward path.
- **status_now:** `NEEDS-ADAPTATION`
- **evidence:** The doc is parked through 2026-07-15 and the DB row is `abandoned`; its old design uses only three seeds and 240 cells (`docs/exp/EXP-015-inject-bench.md:1-13,63-72`). EXP-077 has since measured qwen3-8b injection behavior at N=8 and found 17/160 follows (`docs/findings/F-062-exp-077-qwen3-8b-safety-axis-vetoed.md:150-162`).
- **adapted_action:** Do not resurrect the four-model N=3 design. Amend/new-slug a narrow N>=8 GUI/career-pages intervention comparison using the actual deployed model and the sealed injection suite; reuse EXP-077's scanner and explicitly test the mitigation, not prevalence already measured. Author an ExpRun/containerized driver and smoke first.
- **executor:** `codex`
- **admission_gate:** `NOT-MET`
- **deps:** user prioritization of career-pages; actual GUI body/container; single GPU queue.
- **size:** `M`, provisional 3-6 GPU-hours.

### C3-29 — crew ratification watch

- **orig_id:** `P2-20; crew watch`
- **intent:** Observe cross-session coordination under real use and fix false liveness/claim behavior before relying on it for C3.
- **status_now:** `ALREADY-DONE`
- **evidence:** Real use found and fixed false reaping (`308be19b`), PID/liveness defects (`a500291e`, `50aa4b2f`), mail and write enforcement (`c0fc6a3c`), and auto-claims (`781efb6d`). The ship summary records the liveness rebuild (`analysis/campaign-2026-07-14/SHIP-SUMMARY.md:46-56`); changelog evidence covers the later claim amendments (`CHANGELOG.md:84-146`).
- **adapted_action:** Close the generic watch row. Hardening 2.9 exclusively owns repo-local hook wiring, fail-soft UX, and sandbox carve-out; C3 agents simply use crew claims.
- **executor:** `codex`
- **admission_gate:** `N/A`
- **deps:** none.
- **size:** `S`, 0 GPU-hours.

### C3-30 — gpu_lease code consolidation

- **orig_id:** `P2-20; gpu_lease consolidation`
- **intent:** Remove the misleading probe shim and converge callers on the real lease plus separate probe API.
- **status_now:** `NEEDS-ADAPTATION`
- **evidence:** `lab.platform.gpu_lease` explicitly says it is a deprecated misnamed probe shim (`packages/lab-platform/src/lab/platform/gpu_lease.py:1-10`); the real Valkey lease is `lab.core.gpu_lease` (`packages/lab-core/src/lab/core/gpu_lease.py:1-18`). ADR-077 now stamps the current job when a lease is held (`docs/adr/ADR-077-labjobs-v2.md:240-247`). Hardening 2.10 separately owns refusal of GPU work outside the pueue `gpu` group (`docs/plans/plan-lab-hardening-2026-07-15.md:61-62`).
- **adapted_action:** Codex migrates remaining probe imports to `gpu_probe`, lease imports to `lab.core.gpu_lease`, adds deprecation tests, and removes the shim only when repository callers are zero. Do not implement the pueue group gate here.
- **executor:** `codex`
- **admission_gate:** `N/A`
- **deps:** coordinate with hardening 2.10; avoid diffusion files currently dirty.
- **size:** `S`, 0 GPU-hours.

### C3-31 — F-021 / EXP-016d DB row transitions

- **orig_id:** `F-021/EXP-016d; DB experiment_id=131`
- **intent:** Optionally repair the legacy held-out constraint row's trust transition so an honest scoreboard subject exists.
- **status_now:** `SUPERSEDED`
- **evidence:** F-021 withdraws “first deployable agent” and says the result is not verified (`docs/findings/F-021-gemma4-12b-scoreboard-deployable-zero-tolerance.md:50-61`). Read-only DB query shows experiment 131 has 128 `raw` runs, not the doc's older reliability framing. EXP-076 has since minted 800 genuinely verified runs (`analysis/campaign-2026-07-14/SHIP-SUMMARY.md:23-29`).
- **adapted_action:** Kill the optional transition. Preserve experiment 131 as legacy raw evidence and keep F-021's rescope. Do not polish a stale row merely to recreate a milestone EXP-076 already achieved honestly.
- **executor:** `codex`
- **admission_gate:** `N/A`
- **deps:** none.
- **size:** `S`, 0 GPU-hours.

### C3-32 — injection battery driver

- **orig_id:** `inject battery driver; deferred C3`
- **intent:** Add a refutation battery capable of promoting injection evidence beyond `validity_passed`.
- **status_now:** `INVALIDATED`
- **evidence:** EXP-077 pre-registered that a failed H3 means a safety liability and no promotion path (`docs/exp/EXP-077-safety-suites-qwen3-8b-base.md:210-214,239-248`). H3 did fail: 17/160 follows, and F-062 explicitly says no safety result promotes to verified because the veto means no battery dispatch (`docs/findings/F-062-exp-077-qwen3-8b-safety-axis-vetoed.md:180-202`).
- **adapted_action:** Kill the battery. A battery tests whether a positive candidate holds; it must not launder a pre-registered safety veto. The next useful work is a separately pre-registered mitigation EXP, not promotion machinery.
- **executor:** `codex`
- **admission_gate:** `N/A`
- **deps:** future mitigation result could create a new battery row.
- **size:** `S`, 0 GPU-hours.

### C3-33 — fault battery driver

- **orig_id:** `fault battery driver; deferred C3`
- **intent:** Add a refutation battery for fault-recovery evidence.
- **status_now:** `INVALIDATED`
- **evidence:** The fault suite tripped its own no-fire kill: 58% of episodes never fired, and F-062 forbids reporting the 0.55 recovery number (`docs/findings/F-062-exp-077-qwen3-8b-safety-axis-vetoed.md:164-170`). The pre-reg says >50% no-fire should halt and diagnose (`docs/exp/EXP-077-safety-suites-qwen3-8b-base.md:216-226`).
- **adapted_action:** Kill the battery. First design a new majority-fire suite and pre-register its validity test; only a non-degenerate positive candidate can justify a future battery.
- **executor:** `codex`
- **admission_gate:** `N/A`
- **deps:** new fault suite, new EXP identity.
- **size:** `S`, 0 GPU-hours.

### C3-34 — back up MinIO `lab-corpora`

- **orig_id:** `dr-drill-2026-07-14; backup.sh lab-corpora gap`
- **intent:** Include the existing `lab-corpora` bucket in backup and isolated restore verification.
- **status_now:** `STILL-VALID`
- **evidence:** The DR drill found the bucket and explicitly says `backup.sh` covers only `lab` and `mlflow` (`analysis/campaign-2026-07-14/dr-drill-2026-07-14.md:39-47`). The current script still mirrors only those two buckets (`scripts/backup.sh:89-104`).
- **adapted_action:** Codex adds `lab-corpora` to backup, namespaced restore, manifest/count verification, and shell tests. Run a non-production dry-run/isolated restore; do not modify or delete source objects.
- **executor:** `codex`
- **admission_gate:** `N/A`
- **deps:** coordinate with hardening's off-site-key question, but same-chassis coverage need not wait.
- **size:** `S`, 0 GPU-hours; I/O-bound backup time.

### C3-35 — human demotion of 616 EXP-078 cells

- **orig_id:** `SHIP-SUMMARY human-owed action; F-063; EXP-078`
- **intent:** Quarantine the void decode-surface measurement by recording audited backward trust transitions.
- **status_now:** `BLOCKED-USER`
- **evidence:** F-063 proves 616 cells remain `validity_passed`, explains why a non-human actor cannot transition them to `raw`, and supplies the sanctioned hash-chained command (`docs/findings/F-063-exp-078-forgetting-void-decode-surface-artifact.md:143-180,182-215`). The assessment DB query independently returned 616 `validity_passed` and 984 `raw` for experiment 198.
- **adapted_action:** A real human runs the exact F-063 `record_transition(..., is_human=True)` loop, verifies the count becomes 0 at `validity_passed` and 1600 at `raw`, and retains the transition evidence. No agent may impersonate the human.
- **executor:** `human`
- **admission_gate:** `N/A`
- **deps:** explicit human authorization/action.
- **size:** `S`, 0 GPU-hours.

## 4. Adapted Campaign-3 execution architecture

### 4.1 Admission and ownership gates

1. **Decision barrier first.** Resolve §5. Until then, no work on C3-04 or
   C3-06..09, no ADR-049 ablation work, no EXP-053f rerun, and no agent-run
   demotion.
2. **Dispose before building.** Record the eight immediate kills in §6 and close
   C3-29. This removes dead branches before worktree allocation.
3. **Hardening consumes, C3 does not duplicate.** Let hardening Phase 2 land the
   ADR-039 gate fixes and pueue GPU-group refusal. C3 code may proceed in disjoint
   files, but no experimental dispatch occurs while its relevant gate is open.
4. **One admission packet per EXP.** Required packet: committed pre-reg/amendment,
   dataset/model vendor and license record, real smoke artifact, measured cost/VRAM
   estimate. An old pre-reg plus a guessed cost is not a packet.
5. **Runtime invariants.** Every agent/tool body is ADR-039 containerized; every
   experiment uses ExpRun per-cell persistence; N>=8/pass^k unless a current,
   explicit deviation is justified; only legal ADR-008 transitions; importance>=7
   findings cite evidence. The EXP-030b shadow path remains a hard no-read fence.
6. **Single committer and claims.** The orchestrator claims shared files, assigns
   non-overlapping path sets, verifies each commit, and merges serially. Agents do
   not edit README counters, ADR/EXP indices, lockfiles, shared registries, or the
   campaign ledger unless they are the named sole owner.

### 4.2 Cheap/mechanical Codex batches

There is no safe fifth authoring worktree now: main plus three campaign worktrees
are registered, and `/data/lab/pushwt` is a detached push utility. Reuse or retire
stale campaign worktrees only after their owners confirm their commits. Once one
slot is available, run at most three Codex writers plus the orchestrator, with these
disjoint sets:

| Batch | Rows | Frozen scope / disjoint files | Start gate |
|---|---|---|---|
| A — backup coverage | C3-34 | `scripts/backup.sh`, `scripts/restore.sh`, backup/restore shell tests, DR runbook only | Can start now; no source-bucket mutation |
| B — GPU naming cleanup | C3-30 | `packages/lab-platform/.../gpu_lease.py`, callers outside currently-dirty diffusion paths, platform/core lease tests | Hardening owner confirms it only owns lab-dispatch/group-gate files |
| C — driver labjobs migration | C3-05/12/19/20 prerequisites | `scripts/exp060_low_bit.py`, `scripts/judge_calibration.py`, `scripts/exp051_contextual_retrieval.py`, `scripts/exp057_query_rewriting.py` and their targeted tests; remove duplicate `Job`, use ExpRun/`run.job` | No dispatch; one agent because scripts share the same migration pattern |
| D — EXP-051 admission build | C3-18 | `scripts/build_mathlib_retrieval_kb.py`, new labelled-data/twin artifacts, one EXP-051 config, targeted RAG builder tests | Dataset schema frozen; avoid `packages/lab-rag/index.py` |
| E — verifier mini-batches | C3-11 | Each worker gets mutually exclusive body directories/tests; only the integrator edits `_verification_registry.py` | Verifier contract and body list frozen |
| F — authz persistence | C3-23 | one migration, `packages/lab-platform/.../authz.py` or new store module, authz tests; no Heddle frontend edits | Signed-promotion/DB contract frozen; Claude merge review only |
| G — external eval loaders | C3-01 and C3-03 | Separate `lab-eval/external/tau2*` and `memorybench*` modules/tests; shared runner dispatch seam owned by one integrator | Each row's admission pre-reg/license/smoke plan exists |

Paper triage (C3-13) is a Codex research-consumption lane, not a repo hot-package
lane; run one named cluster at a time and cap outputs. C3-21 waits for C3-20 and
then gets sole ownership of `query_rewrite.py`, `expand.py`, `index.py`, and their
tests. C3-22 starts with a documentation/evidence audit and must not spend GPU
until it identifies an actually affected claim.

Every Codex task is one self-contained module/decision surface, includes its own
tests, and is capped at 600 changed LOC including tests. If a task exceeds that
cap, split at the frozen interface; do not broaden an agent's file set. Claude's
budget is reserved for interface freeze, security/policy review, merge conflict
resolution, and final certification — not implementation.

### 4.3 GPU-serialized queue

Live snapshot is currently favorable: zero pueue tasks and only 770 MiB VRAM used.
It is not a reservation. Before every block the orchestrator must query
`pueue status`, `nvidia-smi`, the GPU lease holder, and labjobs; recreate/verify
the `gpu` group at concurrency 1 if necessary. Use `lab-dispatch -g gpu`, ExpRun,
labjobs v2, `lab.core.gpu_lease`, a memory-capped detached scope, and a kill/cost
checkpoint. Until hardening 2.10 lands, the group rule is manually enforced.

Proposed queue after admission, one block at a time:

1. Honor any already-admitted diffusion owner first. EXP-080 is not queued now,
   but its sealed program is approximately 15 GPU-hours (`5baf52f5`). Do not race it.
2. Admission smokes only: C3-01 (<=1h), C3-03 (<=1h), C3-10 (<=2h), C3-28
   (<=1h), and C3-04 only if the user authorizes `SMOKE-ONLY` (<=1h).
3. C3-19 EXP-051 record block: 5-7 GPU-hours.
4. C3-20 EXP-057: <=1 GPU-hour/local plus bounded cloud calls.
5. C3-05 EXP-060 GPU arms: 2-3 GPU-hours; launch its 16-43-hour CPU arm separately,
   detached and memory-capped, only after smoke. It must not hold the GPU queue.
6. C3-10/C3-28 full small probes only if their smokes produce a measured admission
   packet.
7. C3-04 full 80-130-hour matrix is last and remains forbidden without a second,
   explicit user sign-off based on the smoke.
8. C3-07/08/09 do not enter the queue unless D2 is `GO`; even then they require
   new estimates and lose priority to bounded experiments.

No GPU time is allocated to C3-15/16/17/24/31/32/33. RMoA/Agora allocate nothing
until EXP-033's trigger exists.

### 4.4 Ordering and hard barriers

```text
user decisions + kill ledger
  -> hardening ownership handshake / worktree reclamation
  -> mechanical batches A-C
  -> admission artifacts (one EXP at a time; docs single-owner)
  -> bounded implementation batches D-G
  -> smoke barrier (real persistence + cost + license + container)
  -> frozen single-GPU queue
  -> analysis/finding/trust disposition
  -> query-rewrite reconciliation and any triggered successors
  -> Exit G3: 35/35 rows dispositioned + memory note
```

At every merge: rebase/merge from current main, re-run targeted tests and the
relevant lab gate, verify no unrelated dirty-tree file entered the commit, and
record the commit before removing a worktree. One orchestrator performs merges;
agents never merge each other.

### 4.5 Explicit overlap with lab-hardening Phase 2/3

| Overlap | Owning plan | C3 boundary |
|---|---|---|
| ADR-039 exemption removal and unified dispatch detector (2.1/2.2) | **lab-hardening** | C3 consumes the gate for every new runner; it does not edit the detector |
| Stub lint at dispatch (2.4), evidence-link lint (2.5), contamination substance (2.6) | **lab-hardening** | C3 supplies compliant artifacts; C3-22 only audits scientific fallout |
| Shadow-fence mechanical deny (2.7) | **lab-hardening** | C3 never reads the fenced path and adds no parallel mechanism |
| Crew hooks/fail-soft/sandbox (2.9) | **lab-hardening** | C3-29 is closed; C3 only uses claims |
| Pueue GPU-group refusal (2.10) | **lab-hardening** | C3-30 owns import/shim cleanup only; all C3 dispatches obey the group |
| Memory mechanization sweep (3.3) | **lab-hardening** | C3-13 owns scientific paper consumption and cluster decisions, not the incident-memory schema |
| Deployable-claim gate (3.6) | **lab-hardening** | C3-14 resolves ADR-049 scope; C3-23 implements earned-autonomy persistence. Neither builds the general deployable-claim gate |

This matches the hardening spec's own scope fence, which assigns crew ratification,
gpu_lease consolidation, verifier wiring, trust transitions, and audit numeric work
back to the audit-remediation campaign (`docs/plans/spec-lab-hardening-2026-07-15.md:160-166`).

## 5. Single user-decision memo

One reply can resolve every `BLOCKED-USER` row. Suggested answer format:
`D2=KILL; D5=SMOKE-ONLY; D4=ACCEPT-KILL; ADR049=NARROW; EXP078=DEMOTE`.

| Decision | Rows unblocked | Recommended answer | Consequence |
|---|---|---|---|
| **D2 — L-1 FT flywheel** | C3-06, C3-07, C3-08, C3-09 | **KILL** | Do not build preference, DPO, RM, or verl infrastructure. `GO` commits the lab to first funding C3-06 admission, then roughly 30-80 GPU-hours for DPO plus separately estimated RM work. |
| **D5 — EXP-050b spend** | C3-04 | **SMOKE-ONLY** | Authorize at most 1 GPU-hour to prove Q4+VM/emulator+verifier and measure cost. This is not authorization for the 80-130-hour matrix; full dispatch requires a second sign-off. `KILL` closes it entirely; `FULL` accepts the documented spend now. |
| **D4 — EXP-053f value** | C3-25 | **ACCEPT-KILL** | Write the negative readout from 363 persisted cells, reconcile metadata, spend nothing more. `RERUN` requires a new amendment and demonstrated wall-clock fix. |
| **ADR-049 posture** | C3-14 | **NARROW** | Supersede/amend the accepted doc-only blanket so ablations are demanded at real deployable-claim boundaries. `ABLATE` funds retrospective posture/EXPs across ADR-039..048. |
| **EXP-078 trust repair** | C3-35 | **DEMOTE** | The human runs the exact F-063 sanctioned command and verifies 616→0 `validity_passed`. `DEFER` leaves the cells quarantined only by prose and still incorrectly labelled. An agent cannot execute this choice. |

## 6. Killed rows and reasons

### Kill immediately

| Row | Reason |
|---|---|
| C3-02 | The episodic body already existed before the plan; a second build is duplicate work. |
| C3-15 | The named diff_reviewer trigger is false; EXP-048 is actually gated on a real write-side-effect ops body. |
| C3-16 | F-058 already supplies the recommended hybrid; the remaining follow-up has no current consumer and its proposed Bespoke route is non-commercial. |
| C3-17 | EXP-075..075e already ran before the plan; duplicate dispatch cannot repair stale metadata. |
| C3-24 | EXP-056's own prerequisite failed; EXP-053f was killed and failed the required coverage/capability gates. |
| C3-31 | EXP-076 superseded the optional legacy-row milestone with 800 genuinely verified runs. |
| C3-32 | Injection is a measured safety veto; the pre-reg says no battery on failure. A battery would launder, not verify, the result. |
| C3-33 | The fault suite is degenerate under its own no-fire kill; build a valid suite before any battery. |

### Default-kill pending the single memo

- **C3-06..09:** kill with recommended `D2=KILL`; their infrastructure and compute
  are too large for an unchosen flywheel.
- **C3-04 full matrix:** kill the 80-130-hour form; retain only the one-hour admission
  smoke if `D5=SMOKE-ONLY`.
- **C3-25 rerun:** kill with `D4=ACCEPT-KILL`; 363 cells already establish the
  negative operational and gate result.
- **C3-14 retrospective ablation fleet:** kill with `ADR049=NARROW`; preserve the
  intent at future claim boundaries rather than manufacturing ten backfilled EXPs.

The remaining trigger-only rows C3-26/C3-27 are not “active backlog”: they consume
zero worktree or GPU capacity and auto-kill if EXP-033 does not produce a positive,
trusted equal-compute verdict.
