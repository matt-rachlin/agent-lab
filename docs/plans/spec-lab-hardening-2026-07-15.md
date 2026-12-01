---
title: 'Lab-wide process hardening — brittleness assessment + specification'
doc_id: spec-lab-hardening-2026-07-15
zone: lab
kind: spec
status: active
last_updated: '2026-07-15'
created: 2026-07-15
owner: Matt Rachlin
tags: [hardening, process, enforcement, reliability, observability]
related: [plan-lab-hardening-2026-07-15, plan-heddle-hardening-2026-07-14, plan-audit-remediation-campaign-2026-07-14, adr-039-agent-containerization-invariant, adr-069-crew]
---

# Lab-wide process hardening — specification

**Problem.** The lab's processes largely work, but a disproportionate share of them are
held up by convention, prose, or Claude's memory files rather than by mechanisms. The
incident record proves the cost: EXP-030b drive-1 self-voided after 3 weeks of `STUB:`
monitoring; a dead litellm host port went 4 days misdiagnosed; a lancedb silent 10-row
cap gutted production RAG for ~4 days; a chmod drift burned 1295 cells; foreground model
loads OOM-killed the whole box twice. Each got a *point* fix. This spec addresses the
*classes*.

**Method (2026-07-15).** Four parallel assessment sweeps: (1) invariant→enforcement
matrix over CLAUDE.md/ADRs vs the four enforcement layers (runtime, lab-dispatch,
pre-commit, CI); (2) mechanization audit of all 53 incident-memory files, verified
against the tree; (3) infra silent-failure sweep (systemd, podman, pueue, sentinel,
doctors); (4) overlap map against in-flight campaigns (heddle-hardening COMPLETE,
audit-remediation ACTIVE, privileged-core factory ACTIVE).

## Findings — five systemic brittleness patterns

### P1. Dead or unverified feedback channels (severity: CRITICAL)

The system built to catch silent failures is itself silently disconnected from the human.

- **ntfy publishes into the void**: `lab-ntfy` shows `messages_published=224,
  subscribers=0` with no poll traffic ≥96 h. Its configured base-url
  (`https://m-box.…:8443`) is now tailscale-served to the boston-trees map, and the
  actual listener is loopback-only (`127.0.0.1:8090`). Every producer — sentinel
  (15-min probes), steward brief pings, lab-watchdog (41 findings on 07-13),
  lab-verify-chain — fires-and-forgets into an unread cache. Sentinel has printed
  `FAIL pueue: 51 real failed/killed task(s)` every 15 minutes with no human delivery.
- **Sentinel swallows alerts permanently**: `sentinel.py:366-385` ignores `_notify()`'s
  return and persists the failure signature regardless — a failure that fires while
  ntfy is down never re-fires (dedup) even after ntfy recovers.
- **`probe_daily_timers` is itself part-stub**: its docstring promises a staleness
  check; the code fetches the timestamps and never uses them. A timer that silently
  stops firing is invisible. Steward is probed via the *enqueue* unit's exit code
  (always 0), not the actual run — pueue shows `steward-daily` Failed ×3. This is the
  drive-1 STUB class, inside the tool built in response to drive-1.
- **No `OnFailure=` on any user-level lab unit** (backup, sentinel, canary, watchdog,
  verify-chain, crew-reaper, steward, exp030b-*) — the pattern exists at the system
  layer (`service-failure-notify@`) but was never applied to the user layer.
- **Healthchecks test the wrong path**: lab-litellm's healthcheck curls *inside* the
  container — exactly the green-while-host-port-dead trap. The three socat forwarders
  (the component class that has died silently twice) have **no** healthchecks. 12 of 16
  lab containers have none.
- **EXP-030b drive-2 is trending toward re-voiding, one level up**: monitoring now runs
  real code, but daily-eval shows `agreement=0.000` (signature of a verdict-format
  mismatch — exact-equality compare at `exp030b_drive.py:~974`) and
  `rubric_cells=0` → gates 'unavailable'. Nothing alerts on degenerate metric values or
  unavailable gates. If this persists to 07-27, drive-2 voids with real code.

### P2. Invariants with declared teeth but real bypasses (severity: HIGH)

- **ADR-039 "no exceptions" is false at commit time**: runtime enforcement is genuinely
  non-skippable, but the commit-time linter honors `# ADR039_EXEMPT` /
  `# LAB_GATES: exempt=all`. The bash `lab-dispatch` gate is grep-based (aliased
  imports evade it) while `dispatch.py` is AST-based.
- **Path-scoping is the dominant bypass pattern**: persistence/labjobs/stub-monitoring
  fire only on `scripts/{exp\d+,build_,*_perturbed_twin}.py`; contamination only on
  `tasks/*.yaml`; hardcoded-path lint only on `packages/`. Renaming a file out of the
  glob silently disables the gate (this is not hypothetical — torch EXPs are already
  dispatched outside lab-dispatch because of the venv fork).
- **Nothing forces the gated entry point**: a bare `pueue add` or direct script run
  skips every dispatch-layer gate. The gates bite only if you choose to walk through
  them.
- **Exempt markers are unaudited debt**: `--skip-lint` and `# *_EXEMPT` are logged to
  an audit file nobody reviews; markers carry no reason/expiry.
- **CI holes**: CI runs only on specific branch patterns (off-pattern push = no CI);
  omits gitleaks and docs-lint entirely; `--no-verify` remains a total local bypass
  with CI as the only (holed) net.

### P3. Convention-only invariants with high blast radius (severity: HIGH)

Ranked by blast radius, none of these have mechanical teeth today:

1. **EXP-030b shadow fence** — zero enforcement; one contaminating read voids a day.
2. **ADR-004 statistical power** (N≥8 seeds, bootstrap CIs, single-seed justification)
   — only dataset-overlap/tier are checked. *(owned by audit-remediation 1d — scope-fenced out of this spec)*
3. **Contamination substance** — the gate checks block *presence*; `status: not_run`
   passes; n≥100 unchecked.
4. **Importance≥7 ⇒ evidence link** — gate triggers on trust promotion, not importance;
   an `importance: 8` finding at `trust_level: raw` never trips it.
5. **Verified-runs-only citations** — enforced at promotion, never at prose; signature
   enforcement is off by default (keyless).
6. **Record-claim before `git add`** on findings/EXPs — subagent-invoked only.
7. **Crew claims are fail-open** — collisions warn, never block; the lifecycle wiring
   lives in untracked `~/.claude/settings.json` (not reproducible from a clone); the
   CLI hard-crashes with a 200-line PoolTimeout traceback from sandboxed shells
   (observed live 2026-07-15) instead of degrading.
8. **Scoreboard gates "deployable"** (ADR-009) — the mission-level claim has no
   mechanical backing; ADR-032 auto-pause is parked.
9. **pueue GPU-group discipline** — a group mismatch ran two EXPs concurrently on one
   12 GB GPU; convention only.
10. **Repo privacy** — one `gh repo edit --visibility public` exposes both remotes.

### P4. Fixes designed but never landed (severity: MEDIUM, cheapest wins)

Of 53 incident memories: 21 fully mechanized, 11 partial, 16 not (6 genuinely
behavioral). The unmechanized remainder is mostly *sentences the memories already
wrote*: ExpRun fast-bail (would have saved 1295+298+55 cells across three incidents),
lab-dispatch dir-perm sweep, `lab-run-detached` (box-OOM ×2), lab-dispatch `--venv`
(unforks torch EXPs back into the audit path), gVisor tmpfs-under-HOME validation,
`finish_reason=length` ceiling detector in `lab_completion`, blackbox alert rules
(probes exist for litellm/valkey/pg/ollama/mlflow; only llama-swap has an alert),
bwrap dir-symlink doctor probe, worktree-commit env wrapper.

### P5. Multi-session coordination is convention + goodwill (severity: MEDIUM-HIGH)

Recurring, unowned: worktree hook `.real` symlinks hand-created per worktree; README
counter drift blocking merges; silent commit races on `main` (46 commits once sat
unpushed); single-committer discipline advisory; `test_mcp::test_excluded_tools` red as
a cross-campaign orphan nobody owns; pueue holding 167 failed/killed tasks (~116 pytest
debris) with no cleanup or triage path anywhere.

## Hardening principles (the durable part of this spec)

These govern all future lab development, so expansion doesn't regress reliability:

1. **Every invariant declares its enforcement class.** HARD (refuses), SOFT (detects +
   alerts), or CONVENTION (prose). New invariants land with the class stated in their
   ADR; CONVENTION requires a one-line justification why it can't be HARD/SOFT. The
   invariant ledger (`docs/registries/invariants.md`, created by this campaign) is the
   single index: rule → class → mechanism path → bypasses.
2. **Chokepoints, not globs.** Enforce at the narrow waist (runtime `dispatch()`,
   `ExpRun`, `lab_completion`, `pg_pool`) first; path-scoped commit lints are
   defense-in-depth, never the primary gate. A gate whose scope is a filename glob is
   declared SOFT, not HARD.
3. **Watch the watcher.** Every alert channel gets an end-to-end delivery probe
   (subscriber present / last-poll age), and alert emitters must not mark
   alerted-on-failure. A monitoring component may not be its own only observer.
4. **Fail loud on integrity, fail soft on availability.** Coordination/visibility tools
   (crew, labjobs) degrade gracefully but must *say* they're degraded (one line, not a
   traceback, not silence). Anything gating correctness (trust, containerization,
   persistence) refuses hard.
5. **Exemptions are dated debt.** Every `# *_EXEMPT` marker carries `reason=` and
   `expires=YYYY-MM-DD`; a weekly sweep (sentinel probe) counts markers and flags
   expired ones. Non-exemptable invariants (ADR-039) accept no marker at any layer.
6. **Definition-of-done for new services/jobs**: unit file has `OnFailure=`, container
   has a healthcheck that tests the *user-facing* path, sentinel/doctor probe exists,
   and the ship-checklist skill checks these. No new silent-failure surface.
7. **Close the memory loop.** An incident memory that proposes a guard is not "done"
   until the guard lands or the memory records why it can't. `MEMORY.md` entries for
   operational gotchas link the mechanism path once it exists.
8. **Stubs are dispatch-fatal, not just commit-flagged.** The stub-monitoring lint runs
   in `lab-dispatch`/`dispatch()` too, so a `--no-verify` commit still can't dispatch.

## Scope fence (do not double-own)

Owned elsewhere, referenced not duplicated: pre-reg numeric validation + stub-lint
extension + decoding-surface calibration (audit-remediation 1d); CERTIFY barrier +
trust transitions (2e); verifier_stage wiring (2b.2 / DEP-06); Heddle GUI hardening
(COMPLETE); result-minimization boundary + leakage CI (factory WS1); crew ratification
+ gpu_lease consolidation (audit-remediation C3).

## Acceptance criteria

- Alert path verified end-to-end: a test alert reaches a human device, and the
  delivery-channel probe fails loudly when subscribers drop to 0.
- The five multi-incident guard classes (fast-bail, perm-sweep, detached-load, venv
  fork, ceiling detector) enforced at their chokepoints with tests.
- Invariant ledger exists and CLAUDE.md links it; ADR-039 exemption divergence closed.
- Sentinel: notify-swallow fixed, timer-staleness implemented, steward probed by
  artifact, own-channel probe added.
- Zero unowned red gates: pueue triage path exists; `test_mcp` orphan assigned.
- Every item in the companion plan lands with a disposition (fixed / deferred+reason /
  killed+reason) — no silent drops.
