---
title: 'Lab-wide process hardening — implementation plan'
doc_id: plan-lab-hardening-2026-07-15
zone: lab
kind: plan
status: active
last_updated: '2026-07-15'
created: 2026-07-15
owner: Matt Rachlin
tags: [hardening, process, enforcement, reliability, observability]
related: [spec-lab-hardening-2026-07-15, plan-audit-remediation-campaign-2026-07-14]
---

# Lab-wide process hardening — implementation plan

Companion to `spec-lab-hardening-2026-07-15` (read that first: findings P1-P5,
principles 1-8, scope fence). Execution model: single-committer from the
`wt/lab-hardening` worktree; disjoint file sets per batch; every item ends in the
disposition table (§6) — fixed / deferred+reason / killed+reason.

## Phase 0 — URGENT: reconnect the human (P1) — same day

| # | Item | Files | Who |
|---|---|---|---|
| 0.1 | **Restore ntfy delivery route**: :8443 is occupied by boston-trees; either move ntfy's tailscale serve to a free port (e.g. `tailscale serve --https=8444 127.0.0.1:8090` + update `base-url`) or re-home boston-trees. Then **re-subscribe the phone app** and send a test alert end-to-end. | `/data/lab/services/ntfy/server.yml`, tailscale serve | **USER decision** (port choice + phone subscribe); session preps config |
| 0.2 | Sentinel notify-swallow fix: persist alerted-signature only when `_notify()` delivered; fallback local channel (desktop notify / `gpuw say`) on POST failure | `packages/lab-observability/.../sentinel.py` | session (this one) |
| 0.3 | Sentinel own-channel probe: ntfy reachable at base-url + `subscribers >= 1` (or last-poll age) | sentinel.py | session |
| 0.4 | **EXP-030b gate-health**: flag `agreement=0.000` + `rubric_cells=0` to the drive owner NOW (verdict-format mismatch suspicion at `exp030b_drive.py:~974`); add a daily-eval degenerate-metric alert during the armed window. Fence respected — no shadow reads. | crew msg + exp030b_drive.py alert hook | crew msg now; alert hook owner = drive session |
| 0.5 | pueue triage: `pueue clean` of pytest debris; document a 48-h acknowledge-or-clean rule; sentinel signature → count+newest-id so stale ids don't mask new failures | sentinel.py + runbook | session |

## Phase 1 — land the already-designed guards (P4) — this session

| # | Item | Chokepoint | Est |
|---|---|---|---|
| 1.1 | **ExpRun fast-bail**: same-error-prefix counter (default 50) + consecutive-transport-error counter (default 10) in `record_cell`, raise `FastBailError`; per-run opt-out arg with reason. Kills the chmod-drift / litellm-restart / pg_hba cliff class for every future sweep. | `lab-platform/.../exp_persistence.py` + tests | M |
| 1.2 | lab-dispatch dir-perm sweep (`-type d ! -perm /o=x` → `chmod o+rx`) next to the existing file sweep | `~/scripts/lab-dispatch` | S |
| 1.3 | lab-dispatch `--venv <path>` flag — unforks interp/torch EXPs back into the gated path | `~/scripts/lab-dispatch` | S |
| 1.4 | `~/scripts/lab-run-detached` — wraps `systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect` + venv selection + labjobs; the box-OOM killer | new script | S |
| 1.5 | gVisor tmpfs-under-image-HOME validation → clear error at spec parse | `lab-platform/.../container_runner.py` + test | S |
| 1.6 | `finish_reason=length` ceiling detector (WARN when total_tokens ≈ round num_ctx) | `lab-platform` litellm client | S |
| 1.7 | Blackbox alert rules for litellm/valkey/postgres/ollama/mlflow (probes already scrape; only llama-swap has a rule). NOTE: Prometheus loads rules from the mounted `/data/lab/services/alerts.yml` (the plan's original blackbox-probes path doesn't exist); apply script merges there. | staged at `scripts/hardening/alerts-blackbox.yml` | S |
| 1.8 | Healthchecks on the socat forwarders + hostfwd (host-side path test). **Apply = container recreate → deferred until GPU battery idle; config staged now.** | `/data/lab/services/compose.yml` | S |
| 1.9 | `OnFailure=` user-layer template (clone system `service-failure-notify@`) attached to backup/sentinel/canary/watchdog/verify-chain/crew-reaper/steward/exp030b-* | `~/.config/systemd/user/` | S |
| 1.10 | Sentinel `probe_daily_timers`: implement the promised staleness check; probe steward by artifact (today's brief + delivery.jsonl row), not enqueue exit code | sentinel.py + tests | M |
| 1.11 | bwrap dir-symlink probe in session-start hook | `.claude/hooks/session-start-brief.sh` | S |
| 1.12 | Worktree commit fix — permanent: `install-git-hooks.sh` provisions `.real` hook symlinks for every existing worktree + new-worktree path; `scripts/wt-commit.sh` exporting `UV_NO_SYNC=1 UV_PROJECT_ENVIRONMENT=/data/lab/code/.venv` | `scripts/install-git-hooks.sh`, new `scripts/wt-commit.sh` | S |
| 1.13 | Orphan-container probe in sentinel (lab-experiment/agent image, >N h, no Running pueue task) | sentinel.py | S |

## Phase 2 — gate integrity (P2 + P3) — next session(s)

| # | Item | Notes |
|---|---|---|
| 2.1 | Strip containerization from the exemptable set in `lint_lab_gates.py` (ADR-039 divergence); migrate any live `ADR039_EXEMPT` markers or fail them | check tree for existing markers first |
| 2.2 | Unify bash lab-dispatch ADR-039 gate on the AST detector (call the Python module, drop the grep) | |
| 2.3 | Exemption markers carry `reason=` + `expires=`; sentinel weekly sweep counts + flags expired | principle 5 |
| 2.4 | Stub-monitoring lint added to `lab-dispatch` + `dispatch()` (principle 8) | audit-remediation owns the lint itself; this is the extra chokepoint |
| 2.5 | Importance≥7 ⇒ evidence-link **lint** on `docs/findings/*.md` frontmatter (commit-time), decoupled from trust promotion | |
| 2.6 | Contamination substance: `status: not_run` older than 14 days fails the gate for FT-eval suites; n≥100 checked when status=run | coordinate with audit-remediation 1d |
| 2.7 | Shadow-fence mechanical teeth: Claude Code permission deny rule for `Read(/data/lab/exp030b/shadow/**)` in repo `.claude/settings.json` | cheapest real enforcement |
| 2.8 | CI: widen branch patterns (`'**'`), add docs-lint job, add gitleaks (install binary step) | |
| 2.9 | crew: commit lifecycle-hook wiring into repo `.claude/settings.json` (reproducible from clone); CLI fail-soft (one-line degraded notice, not traceback — observed live this session); document/decide sandbox carve-out |
| 2.10 | pueue GPU-group gate: lab-dispatch refuses GPU-flagged work outside `-g gpu`; document raw-`pueue add` as SOFT-only path | belt to gpu_lease's braces |
| 2.11 | README-counter auto-fix on merge (or generate counters at build, not commit) — kills the recurring merge blocker | |
| 2.12 | Assign the `test_mcp::test_excluded_tools` orphan (currently red on main, no owner) | crew msg → opal-walrus |

## Phase 3 — meta-process (principles made durable)

| # | Item |
|---|---|
| 3.1 | **Invariant ledger** `docs/registries/invariants.md`: every invariant → enforcement class → mechanism path → known bypasses; seeded from the 2026-07-15 matrix; CLAUDE.md links it; new-ADR template gains an "Enforcement" section |
| 3.2 | ship-checklist skill gains the definition-of-done items (OnFailure, healthcheck-tests-real-path, doctor probe, alert rule) |
| 3.3 | Memory-loop convention: incident memories carry `mechanized:` field; monthly sweep lists unmechanized ones (extends lab-memory-scribe) |
| 3.4 | `lab doctor` command aggregating m doctor + crew doctor + sentinel status + docs status into one surface |
| 3.5 | Repo-privacy tripwire: daily sentinel probe `gh repo view --json visibility` = private on both remotes |
| 3.6 | Deployable-claim gate (ADR-009/ADR-032 revival) — needs its own ADR; out of scope here beyond registering in the ledger |

## §4 User decisions needed (blocking marked ⚠)

- ⚠ **0.1 ntfy route + phone re-subscribe** — everything in P1 detection is moot until a human receives alerts. Recommend: serve ntfy at a dedicated HTTPS port (8444), leave boston-trees on 8443.
- 2.9 crew sandbox carve-out: add crew to the sandbox-disable allowlist convention (like psql/pueue), or teach crew to fail-soft in-sandbox. Recommend both.
- Off-site restic password/age key (pre-existing gap, re-surfaced here once per the "surface once" rule).

## §5 Execution notes

- Worktree `wt/lab-hardening`, single committer (this session). Disjoint batches:
  observability (sentinel/services) / platform (exp_persistence, container_runner,
  litellm client) / scripts+hooks / lints.
- Live-service changes (compose healthchecks, litellm anything) are **staged only**
  while the BFCL battery + EXP-077 run; applying them mid-sweep is the exact
  litellm-restart-poisons-sweeps failure this plan exists to prevent.
- Sentinel package is an editable install — merged changes deploy on the next timer
  fire; tests must be green before merge.

## §6 Disposition table (append-only; updated as items land)

| Item | Disposition |
|---|---|
| 0.1 ntfy route + subscribe | ROUTE RESTORED 2026-07-15 (tailscale serve :8444 → ntfy :8090, base-url updated, e2e publish+poll verified over tailnet). **Phone subscribe to topic `lab-alerts` at https://host.example.ts.net:8444 still USER ACTION** |
| 0.2 sentinel notify-swallow | FIXED + VERIFIED LIVE 2026-07-15 (live run delivered the pueue FAIL to ntfy; streak=0) |
| 0.3 sentinel own-channel probe | FIXED + VERIFIED LIVE 2026-07-15 (probe green against restored route) |
| 0.4 EXP-030b gate-health | Crew-flagged to all sessions 2026-07-15 (verdict-format mismatch suspicion); alert hook left to drive owner — fence respected |
| 0.5 pueue triage | PARTIAL: sentinel signature → count+newest-id FIXED; actual `pueue clean` of 167 tasks deferred to user/owner (destructive; other sessions may reference) |
| 1.1 ExpRun fast-bail | FIXED 2026-07-15 (`FastBailError`, same-error-prefix=50 + transport=10, checkpoint-before-raise; 7 tests) |
| 1.2 lab-dispatch dir-perm sweep | FIXED 2026-07-15 (`~/scripts/lab-dispatch`, fixture-verified) |
| 1.3 lab-dispatch --venv | FIXED 2026-07-15 (unforks interp/torch EXPs into the gated path) |
| 1.4 lab-run-detached | FIXED 2026-07-15 (new `~/scripts/lab-run-detached`; live smoke-tested: .env sourcing, venv PATH, mem caps) |
| 1.5 tmpfs-under-HOME validation | FIXED 2026-07-15 (runsc-only ValueError at spec parse; 5 tests) |
| 1.6 finish_reason=length detector | FIXED 2026-07-15 (WARN at `_post_chat`, never raises; 5 tests) |
| 1.7 blackbox alert rules | APPLIED LIVE 2026-07-15 (all 5 rules confirmed loaded in Prometheus) |
| 1.8 socat healthchecks | APPLIED LIVE 2026-07-15 in GPU-idle window (5 forwarders recreated, all healthy; litellm :14000 / ollama / pg / mlflow :5050 verified; compose.yml committed 0e360451) |
| 1.9 OnFailure user-layer | APPLIED LIVE 2026-07-15 (drop-ins installed, daemon-reloaded; ntfy-user-notify@smoke-test delivered to lab-alerts) |
| 1.10 timer staleness + steward artifact probe | FIXED 2026-07-15 (26 h staleness on InactiveExit/ExecMainExit; steward probed via brief-latest.md mtime + delivery.jsonl today-row) |
| 1.11 bwrap symlink probe | FIXED + VERIFIED 2026-07-15 (session-start hook warns on dir-symlinks under .claude/; fault-injection tested both ways) |
| 1.12 worktree hook fix | FIXED 2026-07-15 (install-git-hooks.sh provisions all worktrees via --git-common-dir; new `scripts/wt-commit.sh`) |
| 1.13 orphan-container probe | FIXED 2026-07-15 (podman ps × pueue map, both JSON shapes, degrades to skip) |
| 3.1 invariant ledger | FIXED 2026-07-15 (`docs/registries/invariants.md`, 26 invariants seeded) |
| lab-dispatch `2>>1` typo | FIXED 2026-07-15 (pre-existing; found by shellcheck during 1.2) |
| Phase 2 (2.1-2.12), Phase 3 (3.2-3.6) | OPEN — next session(s); 2.12 crew-flagged to opal-walrus |
| e2e verification pass (2026-07-15, same session) | Sentinel live run: 8/9 probes green, the FAIL (51 pueue tasks) DELIVERED to ntfy; OnFailure smoke delivered; alert path publish+poll proven over tailnet. Full `just check`: 4106 passed / ruff / mypy / pyright / pre-commit green; ONLY red = HF revision-pin ratchet 35>25 from lab-diffusion loader sites (pre-existing, crew-flagged to lucid-isotope) |
