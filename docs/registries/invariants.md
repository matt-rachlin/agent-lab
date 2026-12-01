---
title: 'Invariant ledger — every lab invariant, its enforcement class, and its bypasses'
doc_id: registry-invariants
zone: lab
kind: index
status: active
last_updated: '2026-07-15'
created: 2026-07-15
owner: Matt Rachlin
tags: [hardening, enforcement, invariants, registry]
related: [spec-lab-hardening-2026-07-15, adr-039-agent-containerization-invariant]
---

# Invariant ledger

The single index of lab invariants: what the rule is, how hard it is enforced, where
the mechanism lives, and what bypasses exist. Seeded 2026-07-15 from the hardening
assessment (`spec-lab-hardening-2026-07-15`). **New invariants land here with their
class declared; CONVENTION entries carry a one-line justification for why they can't
be HARD/SOFT.** (Hardening principle 1.)

Classes: **HARD** = a tool refuses/raises · **SOFT** = detected + alerted, not blocked
· **CONVENTION** = prose only, relies on model/human discipline.

| Invariant | Source | Class | Mechanism | Known bypasses / gaps |
|---|---|---|---|---|
| Agents always containerized | ADR-039 | HARD (runtime+dispatch), HARD (commit) | `agent_runtime._enforce_containerization`; `dispatch._adr_039_gate` (not skippable); `lint_lab_gates` | commit-layer exempt markers (being removed, plan 2.1); bash-wrapper grep vs AST (2.2); container-marker env spoofable |
| Sweeps use ExpRun (trace+checkpoint+MLflow) | CLAUDE.md 2026-06-20 | HARD (commit+dispatch) | `lint_exp_persistence`; lab-gates; lab-dispatch | `# EXP_PERSISTENCE_EXEMPT`; `--skip-lint`; glob-scoped (files outside `scripts/exp*` unchecked) |
| ExpRun fast-bails on repeated identical / transport errors | plan-lab-hardening 1.1 | HARD (runtime) | `ExpRun.record_cell` counters → `FastBailError` | constructor opt-out (must carry reason) |
| labjobs visibility for >2 s jobs | CLAUDE.md | HARD (dispatch), SOFT (commit) | lab-dispatch lint; lab-gates | bare `pueue add` skips wrapper entirely; `# LABJOBS_EXEMPT` |
| LLM calls via `lab_completion` only | ADR-035 | SOFT | `lint_lab_gates` completion sub-gate (commit only) | AST covers `.post` on chat path only; not in dispatch/runtime |
| Pre-registration = commit, no placeholder SHA | ADR-004 | HARD (push+CI) | `pre-push-check.sh`; CI re-check | `SKIP=pre-push-check` local |
| N≥8 seeds + pass^k + bootstrap CI | ADR-004 | CONVENTION → SOFT pending | audit-remediation 1d building numeric validator | until landed: honor system |
| Contamination probe on FT-overlap suites | CLAUDE.md 2026-06-17 | SOFT (presence only) | `lint_lab_gates` contamination sub-gate | `status: not_run` passes; substance (n≥100) unchecked (plan 2.6) |
| Monitoring code not stubbed | drive-1 postmortem | SOFT (commit) | `lint_stub_monitoring` | commit-only (plan 2.4 adds dispatch chokepoint); glob-scoped |
| Trust lifecycle edges (raw→…→verified) | ADR-008 | HARD (runtime) | `trust.record_transition` edge/state machine + hash chain | signatures unenforced while keyless (`LAB_TRUST_SIGNING_KEYS` unset) |
| Importance≥7 finding ⇒ evidence link | CLAUDE.md | CONVENTION | promotion-time check only (`finding.promote_finding`) | importance value itself untested (plan 2.5) |
| Only verified runs cited in findings | ADR-008 | CONVENTION (prose scan absent) | promotion gate | nothing scans finding bodies for unverified run ids |
| Scoreboard gates "deployable" | ADR-009 | CONVENTION | scoreboard computed, never gating | ADR-032 auto-pause parked (plan 3.6) |
| Record-claim on finding/EXP load-bearing claims | CLAUDE.md (EXP-030b) | CONVENTION | `lab-shadow-claim` subagent (model-invoked) | no `git add` gate; justification: re-run 07-13→27 decides permanence |
| Shadow fence: never read `exp030b/shadow/` | EXP-030b §5 | CONVENTION → HARD pending | none today | plan 2.7: permission deny rule in repo `.claude/settings.json` |
| Package import DAG | ADR-017/022 | HARD (commit+CI) | `lint_import_dag` (import-linter) | `--no-verify` local only |
| No hardcoded `/data/lab` paths | audit P3.1 | HARD (commit) | pre-commit hook | `packages/` only; `# noqa: P3.1` |
| Crew claim before shared-tree writes | ADR-069 | SOFT (fail-open) | `crew claim` collision warn; SessionStart hook | warns, never blocks; wiring untracked (plan 2.9); CLI crashes in sandbox (2.9) |
| GPU work serialized (`-g gpu` + lease) | memory + ADR-076 | SOFT (lease) / CONVENTION (group) | `lab.core.gpu_lease`; pueue group by hand | group mismatch undetected (plan 2.10) |
| GPU/model loads detached + mem-capped | 2026-07-12 OOM ×2 | SOFT (wrapper exists) | `~/scripts/lab-run-detached` | using it is convention; justification: can't intercept arbitrary python |
| Containers get tmpfs outside image HOME | gVisor StartRoot | HARD (runtime) | `container_runner` spec validation (plan 1.5) | — |
| Alert channel delivers to a human | hardening principle 3 | SOFT | sentinel own-channel probe (plan 0.3) + notify-no-swallow (0.2) | route+subscription is user-held (plan 0.1) |
| Every daily timer actually fired recently | principle 6 | SOFT | sentinel `probe_daily_timers` staleness (plan 1.10) | — |
| New service ⇒ OnFailure + healthcheck + probe | principle 6 | CONVENTION → SOFT | ship-checklist extension (plan 3.2) | pending |
| Exempt markers carry reason+expiry | principle 5 | CONVENTION → SOFT | sentinel marker sweep (plan 2.3) | pending |
| Both remotes stay private | CLAUDE.md | CONVENTION → SOFT | sentinel visibility probe (plan 3.5) | pending |
| Backups fresh <26 h | runbook | SOFT | sentinel `probe_backup_fresh` | same-chassis only; off-site key gap (user) |

Maintenance: update the row when a mechanism lands or a bypass is found; the weekly
sentinel exemption sweep (once built) appends marker counts here. Do not let this file
state *live* status of runs/sweeps — mechanisms and classes only.
