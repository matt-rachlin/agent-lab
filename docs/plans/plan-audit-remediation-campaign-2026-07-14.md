---
doc_id: plan-audit-remediation-campaign-2026-07-14
title: 'Campaign plan: full 2026-07-14 audit remediation + red-to-gold (router + safety-veto scoreboard) + build-out'
zone: lab
kind: plan
status: active
owner: m
created: '2026-07-14'
last_updated: '2026-07-14'
tags: [lab, plan, campaign, audit, remediation, orchestration, router, scoreboard, trust]
depends_on:
- kind: doc
  target: lab-state-audit-2026-07-14
- kind: doc
  target: adr-008-result-trust-lifecycle
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: adr-039-agent-containerization-invariant
---

# Campaign: audit remediation + red-to-gold + build-out (3 sequential campaigns)

## 1. Mission, scope, done-definition

Execute everything the 2026-07-14 lab-state audit calls for, plus the two sub-gold
one-pager items, plus the named build-out. Completeness gate = the **disposition
table** (§5): every item ends as exactly one of **fixed** · **measured** (run +
finding + honest trust label) · **deferred** (named successor + reason) · **killed**
(explicit) · **decision-recorded**. A deferral with a reason is a valid
disposition; a silent omission is not.

Gold definitions (one-pager red items):
- **Router (E)**: `should_orchestrate()` at the real seam (`lab.bodies.router` +
  EXP-072 arm switch), tested, exercised by a pre-registered EXP with BOTH branches
  run and decisions MLflow-logged. Sequenced AFTER EXP-072 GO/KILL (roadmap m4 +
  charter gate). GO → full prototype fronting the two-tier team. KILL →
  default-single router with escalation seam + in-EXP-only multi branch, framed as
  honoring the KILL. Either outcome = "built, unproven", honestly.
- **Scoreboard (G)**: board renders ≥1 real row-set from genuinely `verified` runs
  minted through the real ladder; safety axes honestly instrumented. **Subject
  model: qwen3-8b carries BOTH the capability suite (bfcl-v3-ast) AND the safety
  suites (one model-grain row-set — the board's v0 grain); gemma4-12b optional
  second subject.** Honest-scope callouts REQUIRED in gold-G and the ship summary:
  (a) pbs-agent-fault-v0.1 is a 3-task stub; (b) **inject/fault runs enter the DB
  at ≤validity_passed (no battery drivers exist for them) and are therefore
  INVISIBLE to the verified-only board — the verified safety axis is carried by
  constraint alone; inject/fault drivers are a named campaign-3 row, not silently
  counted.** No human-override shortcuts; no synthetic rows in prod DB.

## 2. Consultation record

| Consult | Key adoptions |
|---|---|
| kimi-k2.6 #1 (7ef98530) | eligibility-audit-first; codex kill-switch; no shared-index writes; ≤2h templated checkpoints; certify gate |
| kimi-k2.7-coder (ollama) | codex task = 1 module ≤500 LOC behind frozen iface + own tests (operative gate: ≤600 changed LOC incl. tests); context-pack spec; 3-min garbage tax; two-strikes |
| kimi-k2.6 #2 (3fbcfb65) | 3 hard-gated campaigns; append-only ledger + stateless orchestrator; GPU chunking + hygiene; certify BARRIER; interface→impl phasing; EXP-014 emergency lane |
| codex gpt-5.6-sol (repo-grounded, 31 findings) | EXP-072→router ordering; verifier wiring before EXP-027/067 re-runs; EXP-053c already ran (F-051); EXP-036 ≠ RM-training; EXP-050b/060 out of core queue (80-130h / 18-46h); codex/Claude re-partition; code+artifact freeze; re-entry protocol; runtime namespacing; off-box ledger; evidence-preserving cleanup; DR isolation; serving maintenance blocks; ADR-048 baseline materialization + revision pin |
| Adversarial review R1 (Claude, repo-grounded) | 6 MUST-FIX + 12 SHOULD folded (see §9) |

Ground truth (this session): scoreboard/router maps; trust-eligibility audit
(cloud/composition ceiling `validity_passed`; battery floor ≥16 seeds/≥5 variants/
≥2 regrade paths/≥2 anchor classes×2; only the BFCL battery driver exists; generic
runner structurally cannot mint `verified`); GPU preflight; delta-verify seeded
@f765de02 (1a step-zero re-seeds at live HEAD).

## 3. Campaign architecture — three sequential campaigns, hard gates

### Campaign 1 — FOUNDATION. Target ~1 day. Concurrency cap: 3 writers GLOBAL across 1b/1c/1d (wave them); 1e writes only isolated non-repo targets (exempt). Every shared file one owner. No feature code outside gate-hardening and P0 bugfixes.
- **1a Baseline & safety (orchestrator, serial, FIRST):**
  **STEP ZERO: land THIS plan as `docs/plans/plan-audit-remediation-campaign-2026-07-14.md`
  (+ the consult outputs into `analysis/campaign-2026-07-14/consults/` — source:
  the `*.out` files beside this plan in the authoring session's scratchpad),
  commit, `m docs scan` — before any other 1a work; the recovery story starts at
  a committed plan.** Then: record base SHA; inventory dirty/untracked (README
  drift, `.env.pre-steward-fix-2026-07-14`); ledger bootstrap (§4); evidence-preserving cleanup ONLY after stranded-work
  inventory (Pi-agent + web-agent branches: extract/record before deletion);
  crew **split-brain verify task FIRST** (which store each surface reads: PG
  roster vs hook roster; `crew_*` in db `lab` vs db `m`) — doctor-green alone
  insufficient, and it must complete BEFORE the orchestrator-role crew claim (§4)
  becomes load-bearing; until verified, the dual-resume lock is the first line of
  `campaign.jsonl` (lock record); decision memo out (§8).
  **1a FIRST re-seeds §5 verdicts at actual HEAD** (it moved twice today —
  session-3 already fixed steward [root cause: missing PG cred in .env, NOT
  litellm] and canary [green, --exploratory pre-reg path]; expect canary/steward/
  sentinel 1b items to resolve verify-only). "Delta-verify"/"re-seed" everywhere
  in this plan = re-check §5 verdicts against live repo state.
  **EXP-014: no script exists — it dispatches via the generic runner from
  conf/sweep/arch-bench-v1.yaml (created 2026-06-11; committed pre-reg N=3,
  grandfathered — runs under ITS pre-reg, not 1d's new floor). Preflight = hydra
  compose vs current conf + pre-reg gate + model availability (granite4-tiny-h is
  a new lane — confirm pulled/servable) + VRAM free. LATEST DISPATCH 23:30 (est
  2-4h → complete before canary 04:00 / steward 07:15); past cutoff →
  park-extension note WITHOUT further analysis; if still running at 03:30 → let
  run; a canary red from collision = diagnosed, per root-cause-aware G1.**
- **1b Substrate fixes (within the global cap):** `:4000` sweep (4 scripts + 4
  env-fallbacks + 5 runbooks — guardrails, contextual-retrieval-implementation,
  math-reasoning-agent-shape, nemo-agent-toolkit, garak-safety-scanning); canary/steward = VERIFY tonight's fires green (code only
  if red, root-cause-aware); sentinel litellm probe + document pueue-debris
  exclusion as intentional; pueue test-debris isolation; `_load_parent_text`
  lancedb fix + kb_query (F-043) check + regression test; RAG-fallout audit →
  re-run flags for C3; `grep -r qwen3-4b-awq conf/sweep/` (stale unvalidated-lane
  check, serving rec #2).
- **1c Doc-truth pass (present-tense only; evidence flips wait for 2e):** ADR-027
  false deployment text; ADR-052 status downgrade (default per memo); ADR-015
  retraction → domains.md + sglang-phase1.md ("as of 2026-07-14, re-run pending");
  domains.md memdom row + SQL count + interp-rung update + F-045/Architectures
  honest retag note; roadmap-2026-07 interp rows (EXP-069/F-044, EXP-074 stalled);
  stale frontmatter (EXP-069→complete, EXP-074→smoke-inconclusive, EXP-053 family);
  research_assistant body.py stale docstring; EXP-059 counts; gpu_lease pointers
  (CLAUDE.md/memory); store/README (in ~/lab spine, fix there). Then lab-doc-graph
  touch/scan. (ADR-069 caveat already present — DONE, not re-edited.)
- **1d Gate-hardening (BEFORE campaign-2 pre-reg authoring):** pre-reg validator
  numeric checks (N≥8; contamination-probe when FT-mix-adjacent; BH-FDR >10
  comparisons) [Claude semantics]; stub-monitoring lint [codex, separate task];
  decoding-surface calibration → shared pre-dispatch module [Claude].
- **1e DR restore drill** into ISOLATED targets (never prod PG/paths) [sysadmin].
- **Exit G1:** gate green at tip; canary+steward green (root-cause-aware: an
  EXP-014-collision red is diagnosed, not campaign-failed); doc scan clean; ledger
  live + pushed; EXP-014 dispositioned; memo delivered.

### Campaign 2 — RED-TO-GOLD + HONEST MEASUREMENT. Target ~3-5 days (GPU-bound; sizing rule at post-2b checkpoint: any run sized >6h drops to an overnight block or C3 — G2 unaffected via honest-block wording).
- **2a Interface freeze (Claude-only, merged first):** router contract + ADR
  (proposed; EXP-072 gate named); constraint-battery driver interface (mirrors
  bfcl_battery + statistical goldens); telemetry field names (F-030 #3);
  diff_reviewer severity-gate interface; BFCL adapter correction contract (golden
  fixtures + published-baseline materialization + BFCL revision pin, per
  F-059/ADR-048).
- **2b Build wave** (hot-package owners: ONE each for lab-bodies/lab-platform/
  lab-sweep + ONE lockfile owner; **lab-bodies owner sequence: 2b.3 → 2b.2 →
  2b.6 → (2b.5 if repo-side lands in coder body; 2b.8 body-side hunks) → 2d
  router** — the owner serializes ALL lab-bodies edits, other lanes parallel):
  | id | item | executor |
  |---|---|---|
  | 2b.1 | constraint-axis battery driver (dispatches its OWN floor coverage: ≥16 seeds × ≥5 variants + ≥2 regrade paths + anchors ≥2 classes×2, cloud anchors OK) | codex → Claude verify |
  | 2b.2 | verifier_stage wiring: steward, diff_reviewer, theorem_prover, coder, agentless | Claude per-body |
  | 2b.3 | diff_reviewer severity gating + find_definition/find_references | codex |
  | 2b.4 | DEP-05 verify (binding already done in 8 bodies) + schedule re-verification | Claude |
  | 2b.5 | qwen3-coder XML tool-parse: DIAGNOSE FIRST (may be Ollama serving-config/GGUF chat-template, not repo code — prior fix of this class was a template edit); codex only if repo-side, and its two-strikes clock starts at confirmation | debugger → codex/ml-engineer |
  | 2b.6 | agentless run_tests=True restore | Claude |
  | 2b.7 | BFCL adapter fix + collapse preflight + baseline materialization | codex impl / Claude semantics |
  | 2b.8 | per-stage token telemetry | Claude + codex leaf helpers |
  | 2b.9 | EXP-056 sweep yaml: AUTHOR from conf/sweep/exp-043-dspy-mipro-verifier-v4.yaml template + EXP-056 doc appendix (the stale-worktree copy was DELETED 07-14 ~17:25 — do not hunt for it; fresh risk-#1 evidence) | codex |
  | 2b.10 | EXP-074 H4-control diagnosis (CPU) → WRITTEN readiness verdict | debugger |
  | 2b.11 | pre-regs batch for 2c: NEW pre-regs (safety suites incl. inject/fault; **NEW local BFCL-AST pre-reg: subject qwen3-8b N=8 REQUIRED, gemma4-12b arm declared optional/exploratory INSIDE the pre-reg (so dropping it isn't a deviation) — do NOT amend/un-hold EXP-058: its held L1 arm is deepseek-r1-7b + qwen3-14b-q4 @ N=4, wrong models and wrong N**; forgetting check) AND EXPLICIT AMENDMENTS to committed pre-regs — EXP-033 (+equal-compute arm, +telemetry fields), EXP-027 (harness change), EXP-067 (run_tests=True DECLARED in pre-reg). All authored AFTER 1d validator. Each new/amended EXP doc: record-claim (finding-draft-claim) before git add | lab-exp-author ×N |
  | 2b.12 | Pi-agent stranded finding (trust raw, re-verify flag) + record-claim | lab-finding-writer |
  | 2b.13 | ABC-checklist audit vs pbs-agent suites | paper-analyst |
  | 2b.14 | forgetting-check config (ungated by L-1) | codex |
- **2c Measurement.** CODE+ARTIFACT FREEZE (pin commit, container digest, config
  hash, dataset revision, model digest per dispatch; no code affecting active runs
  merges until queue done; findings DRAFT in branches only — batteries/runs in 2c
  PRODUCE EVIDENCE ONLY, every trust transition executes in 2e). All dispatches
  **via lab-dispatch** into pueue `gpu` group (never raw pueue add) EXCEPT 2c.10
  (interp venv): `systemd-run --user -p MemoryMax=40G` under `.venv-interp`;
  serialization directive: PAUSE the pueue `gpu` group for item 10's duration
  (the `lab.core.gpu_lease` mutex is belt-and-braces; the probe alone is a
  TOCTOU race against queued-not-yet-loaded tasks). Per-job
  hygiene wrapper: podman-ps sweep, chmod-drift check, `chmod -R a+rX .venv/...`
  venv-perms check, VRAM check, litellm-transport fast-bail armed, ledger append
  (+push — one small file, every queue-item completion). Re-entry per run declared
  in its pre-reg/config (completed-cell detection, resume cmd, idempotent slug,
  ≤2 retries then quarantine, container cleanup, partial→amendment trigger).
  Runtime namespacing: unique out_dir/MLflow name/pueue label per task (EXP-075/
  075b shared-out_dir lesson, daily log 2026-07-14).
  **Queue (deps-correct):**
  1. EXP-027 re-run (AFTER 2b.2+2b.3+2b.11 amendment) ~12min
  2. DEP-05 re-verification + forgetting check ~1-2h
  3. **EXP-072 paired GO/KILL** ~4-6h → gates 2d. Quarantine ≠ queue halt: two
     infra failures → quarantine EXP-072, CONTINUE to item 4; a verdict-absent
     EXP-072 → 2d + item 12 dispositioned honestly-blocked at G2
  4. safety suites v0.1 base runs, subject qwen3-8b (+gemma4-12b optional): N=8
     base (ADR-004 rung) ~2-3h — the batteries (items 6-7) carry the 16-seed floor
  5. local BFCL mini-sweep N=8 (qwen3-8b [+gemma4-12b optional per pre-reg]) ~2h
  6. BFCL battery (own floor dispatch, local subject + cloud anchors) ~2-4h
  7. constraint battery via 2b.1 (own floor dispatch; 640+ local cells) ~5-7h
     (overnight block per sizing rule)
  8. EXP-033 per amended pre-reg (sized at checkpoint; >6h → overnight/C3)
  9. EXP-067 re-run (AFTER 2b.2 coder/agentless + 2b.5 + 2b.6 + amendment) ~2-4h
  10. EXP-074 grid ONLY on 2b.10 written verdict (~3-6h, systemd-run lane)
  11. SGLang maintenance block: pre-health→swap→corrected-parser N≥8 BFCL→restore
      →post-health (AFTER 2b.7) ~1h
  12. router e2e = the router EXP DISPATCH per its 2d pre-reg (both branches,
      declared N — not a smoke; if sized >6h at checkpoint → overnight block)
  Cloud-parallel throughout: BFCL adapter-fixed cloud re-run (ADR-048 leg).
  Freeze carve-out: router code (2d) may merge after queue item 3 — items 4-11
  dispatch from pinned commits regardless; item 12 pins the post-router commit.
  Ad-hoc (non-script) dispatches need `lab-dispatch --skip-lint` (label alone
  doesn't bypass the lint block) — use only for audited one-liners.
- **2d Router build (opens on EXP-072 verdict, i.e. after queue item 3):**
  router EXP pre-reg authored NOW (post-verdict, shape-correct) + record-claim;
  implementation per §1 [Claude policy/seam; codex leaf extractors + fixtures
  behind 2a contract]; mock-injection seam test; then e2e = queue item 12.
- **2e C3 CERTIFY BARRIER (single reviewed merge train; the ONLY place trust
  transitions execute):** validity gates → reliability confirmations → battery
  verdicts → `verified` transitions via drivers (never manual SQL) → certify
  checklist per promotion (evidence links, CIs, contamination, battery coverage)
  → tag-scoreboard → findings train (EXP-027/033/067/072/074/BFCL/safety/router;
  **each new/amended F-NNN/EXP-NNN gets `exp030b_drive.py --action record-claim
  --kind finding-draft-claim` before git add — active re-run window 07-13→27;
  shadow fence: nothing EVER reads /data/lab/exp030b/shadow/**) → ADR flips with
  evidence (ADR-048, ADR-015, ADR-050, as earned) → scoreboard render → one-pager
  regen (items flipped per §1; verify no other item falsified) → ship summary:
  did-NOT-run list, fault-suite thinness, **EXP-067 run_tests=True asserted from
  the RUN CONFIG artifact, not the code**.
- **Exit G2:** both items **gold OR honestly-blocked** (blocking verdict — e.g.
  battery `artefact-suspected` — reported + dispositioned; an honest block
  satisfies G2; a forced promotion never does). **Partial promotion: if only one
  axis mints verified (e.g. constraint yes, BFCL artefact-suspected), gold-G is
  NOT claimed — a safety-only partial row does not render as gold; disposition =
  honestly-blocked with the partial named.** Every campaign-2 row dispositioned;
  gate green; pushed.

### Campaign 3 — BUILD-OUT + RESEARCH CONSUMPTION (scoped at its own P0; admission gate per item: pre-reg + vendor/license + smoke + cost estimate before any major slot).
tau2 lane [Claude-led]; episodic + MemoryBench [Claude-led, split as two products];
EXP-050b (80-130 GPU-h — explicit user sign-off); EXP-060 (18-46h, CPU-heavy —
background block); T7 on L-1 GO: pref-pair mining [Claude spec → codex extractor] →
DPO; RM trainer under NEW EXP identity (EXP-036 is inference-time eval); verl 12GB
feasibility; OLMoE routing probe; verifier_stage batches B+C [Claude];
judge-calibration scale-up (cloud); paper-triage cadence + clusters
(reliability-science mapping, deception→EXP-047-ext, lean-finder, AquaKV/
SuffixDecoding post-ADR-015); ADR-049 ablation EXP or downgrade; **EXP-048
guardrail live eval (trigger: diff_reviewer deployment makes ADR-027 live)**;
**EXP-075f + EXP-075 dispatch (gated on research_assistant driver tier)**;
EXP-051 chain (--contextual [codex] → datasets → KB 5-7 GPU-h → run → analysis →
**EXP-057** → query_rewrite reconciliation → ADR-040/047); F-006/F-007 v2 (+1b
re-run flags); autonomy-ratchet persistence [Claude]; **EXP-056 dispatch (cheap
cloud/GPU block)**; EXP-053f value decision (vs landed EXP-053c/F-051);
**RMoA/Agora: deferred rows, trigger = EXP-033 verdict**; **EXP-015 GUI
injection-resistance (unlocks career-pages steward gate) — candidate, sized at
admission**; crew ratification watch; gpu_lease code consolidation.
- **Exit G3:** disposition table 100%; retro → memory notes.

**Checkpoints:** campaign boundaries + post-2b + post-2c: templated checklist
(≤2h): merge state; ledger vs reality; decisions; queue health; sizing rule
application; scope creep.

## 4. Durable state (stateless orchestrator)
- `analysis/campaign-2026-07-14/campaign.jsonl` append-only:
  `{ts, item, status: planned|claimed|building|verifying|merged|queued|running|
  landed|promoted|deferred|killed|failed, agent, worktree, commit, base_sha,
  queue_id, retries, note}`. Recovery = replay. Committed + PUSHED at every
  checkpoint AND every 2c queue-item completion.
- `analysis/campaign-2026-07-14/decisions.md` + `disposition.md` (§5).
- **Orchestrator role is itself a crew claim** — resume requires acquiring it (no
  dual-resume; if the claim is held by a dead session, crew-reaper sweeps it before
  takeover; until crew is split-brain-verified, the lock is the ledger's first
  line). **Resume = ADOPT, never re-dispatch:** replay ledger, then check each
  `queue_id`'s live state in pueue/podman — a running task is adopted; only
  ledger-`failed`/absent tasks re-enter per their re-entry protocol. The
  orchestrator registers crew claims on behalf of subagent lanes (subagents don't
  run session hooks). Worktree-per-agent (+hook `.real`
  symlinks); single-committer train; no agent edits shared indices; hot-package
  owners; one lockfile owner.

## 5. Disposition table (seeded @ f765de02; HEAD has since moved to 45454b52 — 1a step-zero re-seeds; full audit-recommendation ID → row mapping)
Seed verdicts from delta-verify:
- **DONE pre-campaign (7):** red gate; exp072 fixture+PGPASSWORD; ADR-069 caveat;
  junk `1`; EXP-069 finding = F-044 amendment (finding of record); ADR-048
  disposition recorded (F-059 NEEDS-MORE); DEP-05 binding (8 bodies — re-verify
  run remains).
- **PARTIAL (5):** litellm sweep (4 scripts + 4 fallbacks + 5 runbooks); canary
  (verify-green only); SHA backfill (9 legacy docs; scoreboard DB rows unaffected
  → fresh pre-registered runs remain the row path); EXP-051 (drivers merged;
  datasets/config/--contextual missing); diff_reviewer (both fixes open).
- **OPEN (16):** doc-truth 5a-5g + store/README; .env backup file; README drift;
  pueue debris; sentinel probe; gpu_lease; DR drill; stub lint; pre-reg numeric
  checks.
- **Explicit rows also for:** EXP-048, EXP-075/075f, EXP-057, query-rewrite
  reconciliation, F-006/7 v2, DPO, RM-trainer new-EXP, EXP-056 (build 2b.9 + run
  C3), MemoryBench, ADR-049, verl, crew watch, EXP-050b sign-off, EXP-060,
  EXP-053f, RMoA/Agora (deferred, trigger EXP-033), EXP-015 (candidate),
  EXP-046/046b (parked by explicit user decision 2026-06-29 — decision-recorded),
  **F-021/EXP-016d (DB experiment_id 131) row transitions — superseded by the
  fresh v0.1 path; optional C3 follow-up**, EXP-014 (per 1a), **EXP-058's
  still-held L1 arm (deepseek-r1-7b/qwen3-14b-q4 @N=4 — superseded by the new
  local BFCL pre-reg; recorded, not silently dropped)**, **inject/fault battery
  drivers (deferred C3; trigger: constraint driver proves the pattern)**,
  tau2 lane, episodic body, OLMoE probe, judge-calibration scale-up,
  verifier_stage batches B+C, paper-triage cadence, autonomy-ratchet persistence,
  ADR-032 stays-parked (decision-recorded), interp steering-unvalidated
  (flag-not-fix, decision-recorded).
  **ID scheme:** Part-4 recs = `P0-1…P2-20`; per-section recs = `<section>-N`
  (e.g. `rag-3`, `mas-5`); one row per ID, plus campaign-added rows keyed by
  §3 lane ids.

## 6. Codex pipeline (maximal safe use per user directive + codex's own envelope)
Codex-primary (frozen iface + goldens + own tests): 2b.1, 2b.3, 2b.5-if-repo-side,
2b.7-impl, 2b.9, 2b.14, stub lint, C3: --contextual port, kb_query regression test,
pref-pair extractor (post-spec), RM-trainer wrapper (post-contract), router leaf
extractors + fixtures. Claude-owned (policy/integration/semantics/security):
verifier_stage, telemetry (2b.8 lead — codex leaf helpers only), tau2,
episodic+MemoryBench, decoding calibration, agentless
test-selection, autonomy ratchet, router policy/seam, pre-reg validator semantics,
all merges.
**Envelope definitions (self-contained):** *context pack* = frozen interface
stubs/schemas + the exact target file list + invariants (ADR-039 marker, ExpRun,
FORBIDDEN: network/subprocess/new deps off whitelist) + golden input→output cases
+ the exact test command with expected output + branch/workflow instructions.
*3-min garbage tax* = before full review, ≤3 min of cheap checks: branch/commit
exists, diff-paths within scope, module imports, quick targeted pytest, AST scan
for forbidden constructs, ≥1 new test file, ≤600 changed LOC — any failure skips
full review and triggers reassignment. *Kill-switch* = empty/off-scope diff at
T+30min → purge worktree, reassign to Claude. *Two-strikes* = second failed
attempt on a task moves its whole lane to Claude. Full consult transcripts:
`analysis/campaign-2026-07-14/consults/`.

## 7. Risks
1. Parallel sessions (happened today) → delta-verify at every campaign/checkpoint;
   crew claims; ledger truth.
2. Codex 0/1 base rate → §6 armor; swappable ≤30min tasks.
3. Mid-queue GPU failure → per-run re-entry, hygiene wrapper, overnight blocks,
   ExpRun checkpoints.
4. Battery `artefact-suspected` → honest outcome IS the outcome (G2 honors it).
5. EXP-072 KILL → router gold via default-single path.
6. Doc double-edits → 1c present-tense; 2e evidence flips.
7. Scope gravity (tau2/050b/060) → campaign-3 gate + admission gates + sign-offs.

## 8. User decision memo (defaults; campaign proceeds; answers flip lanes)
| decision | default |
|---|---|
| EXP-014 (expires 07-15) | preflight-then-dispatch tonight (cutoff 23:30); else park-extension note, no further analysis |
| L-1 FT flywheel | build deferred to campaign 3; ungated forgetting check runs in campaign 2 |
| ADR-052 web-operator | status downgrade now; branch NOT landed; stranded work inventoried first |
| EXP-053f spend | gate on EXP-053c/F-051 review |
| EXP-050b 80-130 GPU-h | NOT auto-scheduled; explicit sign-off |
| origin push cadence | at every checkpoint + every 2c queue item |

## 9. Review-round log
- R0: kimi-k2.6 #2 (9) + codex (31) folded → v5.
- R1 (Claude adversarial, repo-grounded): 6 MUST-FIX + 12 SHOULD + NITs — ALL
  folded → this v6. Highlights: EXP-048/EXP-075 rows; G2 "gold OR honestly-blocked"
  reword; pre-reg AMENDMENTS named (EXP-033/027/067); battery floor propagated into
  2c sizing (+sizing rule); record-claim woven into 2b.11/2b.12/2e; EXP-074
  systemd-run lane; ledger push per queue item; orchestrator-role crew claim;
  EXP-014 03:30 deadline + root-cause-aware G1; crew split-brain as verify task;
  hygiene wrapper +litellm-fast-bail +venv-perms; run_tests=True asserted from run
  config; lab-bodies sequencing; RMoA/Agora + EXP-056-run + interp-doc rows.
  Self-review (7): subject-model coherence (qwen3-8b both axes); router pre-reg
  post-verdict; fault-suite thinness named; F-021/exp-131 row; EXP-015 + EXP-046b
  rows; EXP-014 compliance preflight; orchestrator-held claims.
- R2 (Claude adversarial, fresh eyes, repo-verified): REVISE — 3 MUST-FIX (EXP-058
  un-hold mislabel → new pre-reg; inject/fault verified-board invisibility named in
  gold-G + drivers as C3 row; EXP-056 yaml authored-not-recovered) + 7 SHOULD
  (router-EXP-not-smoke wording; freeze carve-out; split-brain-before-claim
  ordering + ledger-line lock fallback; pueue-pause directive for interp lane;
  2b.5 diagnose-first; §5 ID scheme + 7 missing rows; EXP-016d id fix) + 5 NIT
  (model-grain wording; items-6-7; --skip-lint note; §6 telemetry harmonize;
  ADR-032/steering rows). ALL folded → this revision.
- R3 (Claude adversarial, simulation lens, repo @45454b52): REVISE — 2 MUST-FIX
  (EXP-014 preflight redefined for a config-driven sweep + real timer times +
  23:30 dispatch cutoff; lab-bodies owner queue extended 2b.3→2b.2→2b.6→(2b.5/
  2b.8)→2d) + 6 SHOULD (global writer cap; quarantine≠halt + verdict-absent
  honest-block; gemma4 arm optional INSIDE pre-reg; 1a re-seeds §5 at HEAD +
  steward-root-cause note; resume=adopt-not-redispatch + reaper sweep; runbook
  count 5) + 4 NIT (07:55; grandfathered N=3; safety-only partial row ≠ gold;
  count fix). ALL folded → this revision. Clean-verified: 2b.11 no circularity;
  2e train order; R1/R2 fixes mutually coherent; delivery standard; day-1 file
  collisions none; G1 checkable.
- R4 (Claude adversarial, final-gate + regression lens, repo @45454b52): REVISE —
  3 MUST-FIX (plan lands itself as 1a step-zero + consults archived; one-pager
  item list inlined as Appendix A [PDF at ~/outputs/claude/lab-onepagers/
  lab-capabilities.pdf]; §5 runbook count 5) + 3 SHOULD (steward timer is 07:15 —
  R3's 07:55 was itself wrong, reverted; §6 envelope terms defined inline; SHA
  label updated) + 3 NIT (item-5 optional qualifier; full .env filename;
  delta-verify defined). ALL folded. Clean-verified: EXP-014 cross-section
  consistency; queue numbering; lock-fallback; EXP-058 facts; §6↔2b harmony;
  single-sourced §2 claims spot-checked TRUE; audit Part-4 numbering continuous.
- R5 (Claude adversarial, final gate, live-verified): **CLEAN** — zero MUST-FIX;
  1 SHOULD (consult-source path named — folded) + 2 NIT (re-seed label; LOC
  thresholds annotated — folded). All regression checks on R1-R4 fixes passed;
  fresh-session executability confirmed. Review loop TERMINATED per the
  zero-flaws criterion.

## Appendix A — one-pager item inventory (source: ~/outputs/claude/lab-onepagers/lab-capabilities.pdf, colors extracted 2026-07-14)
Legend: normal=production · gold=prototype (built, unproven) · red=early (declared/empty).
- A Model production: quantize-to-12GB ✦normal · registry+promotion gates ✦normal · QLoRA fine-tune ✦gold
- B Serving & routing: gateway ✦normal · VRAM-aware local serving ✦normal · tiered routing ✦normal · ~20-local+~10-cloud fleet ✦normal
- C Retrieval: ingest/chunk/embed/index+provenance ✦normal · hybrid+rerank+recall-harness ✦normal
- D Runtime & tools: audited agent loop ✦normal · tool surface incl. MCP ✦normal · gVisor sandbox 2×-enforced ✦normal · 4-tier permissions+action log ✦normal · kill-switch+spend-cap ✦normal
- E Orchestration: composition blocks ✦normal · two-tier plan-and-commit team ✦gold · **single-vs-multi-agent router ✦RED → target gold (this campaign)**
- F Deployable agents (~40 bodies): all six families ✦gold
- G Certification/trust: pre-reg in dispatch path ✦normal · hash-chained trust ladder ✦normal · contamination twins + external harnesses ✦normal · verify-or-abstain ✦gold · adversarial refutation battery ✦gold · **multi-axis safety-veto scoreboard (code built, board empty) ✦RED → target gold (this campaign)**
- H Specialized-model augmentation: council consultation ✦gold · interp tooling w/ causal results ✦gold
- I Observability & infra: 14 dashboards+job bus ✦normal · append-only ledger ✦normal · 11-container fleet ✦normal · GPU-lease ✦normal
- J Strategic layer: two-tier orchestrator+sealed-worker w/ result-minimization ✦gold · compliance layer (13 regimes) ✦gold
2e regen check: flip ONLY the two red items (if earned per G2); verify campaign
results didn't falsify any other color (e.g. an ADR-015 pull could touch B's
wording; an EXP-067 re-run failure changes nothing — F was already gold=unproven).
