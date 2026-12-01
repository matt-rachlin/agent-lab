# Changelog

All notable changes to this lab are recorded here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Backfilled at phase granularity on 2026-06-11 from git history (the file
sat untouched at 0.0.1 from scaffold until then).

## [Unreleased]

### Changed (2026-07-15) — labjobs: every ending leaves the board; the log holds history (ADR-077 amendment c)

Amendment (a) kept `failed`/`terminated` on the board until a human reconciled
them. Lived with for an afternoon that is an outbox, not a board: failures pile up
on the live surface and the operator clears them by hand (33 in one sitting). The
board is not where you diagnose a failure and was never going to be.

The fear behind making failures sticky was losing them — misplaced twice over:
**clearing has never meant deleting** (rows keep 90 days, `labjobs list --cleared`),
and failures already page you via the callback. Meanwhile the TUI's "Job log" pane
tailed the *selected* job's box log, which was blank for 99.7% of jobs (4 of 1240
ever carried log lines; none carried boxes). The place history belonged was empty
and the board was carrying it.

- `autoclear_succeeded` → **`autoclear_finished`**: `done`/`failed`/`terminated`
  all clear themselves; `cleared_by` records `auto:<status>` so the audit says how
  each ended. Still gated on callback delivery — which matters *more* for a
  failure, whose callback is the one someone is waiting on.
- **The job log pane is now history**: finished jobs from Postgres
  (`finished_at DESC`, independent of `cleared_at`) with outcome mark, kind,
  title, duration, and a failure's first error line. The board holds what is live;
  the log holds what left. It went from 0 to 225 lines on the live box.
- **"durable board" is gone from the TUI** (pane title, sub-title, docstrings,
  `--help`). The name asserted the opposite of what it is: a board that is durable
  is a log.

### Changed (2026-07-15) — labjobs: a service is not a job (ADR-077 amendment b)

With the board reduced to live work, what was left was mostly not work: `heddle
web`, `heddle serve :8180` and the `lab-diffusion` UDS service were sitting on it
as running jobs. A service runs until killed, never reaches `done`, and so can
never clear itself off — a permanent resident of a surface whose whole meaning is
"these rows want attention".

- `kind="service"` is **excluded from the board** — `list_jobs` (uncleared, no
  explicit kind) and the TUI's default view. Naming the kind still returns them
  (`labjobs list --kind service`, or the TUI's `service` filter): excluded, not
  hidden. `Job.submit`'s contract now states that anything running until killed
  must declare `kind="service"`; watch those with systemd / `m status`.
- **Fixed: the TUI's client-side sort overrode the SQL `ORDER BY`.** `_sort_key`
  sorted `-created_at` (newest-first), so amendment (a)'s queue-run-order sort
  never reached the screen — and was reported verified on a data-layer check.
  `_sort_key` now sorts oldest-first within its status group (running → paused →
  queued), and the smoke test asserts order through `_visible_jobs`, the layer
  that is actually displayed.

### Changed (2026-07-15) — labjobs: the board is live work, not a log (ADR-077 amendment)

ADR-077 §3 made clearing wholly explicit — a job stays on the board until its
issuer clears it. One day in, the board was **56 done / 8 failed / 5 running**:
81% finished work nobody needed, burying the rows that wanted attention. And
`purge_cleared` only deletes *cleared* rows, so an uncleared job is immortal —
hiding done jobs in the TUI would have made the pile invisible, not smaller.

- **`labjobsd` autoclear subsystem** — `done` → `cleared_at`,
  `cleared_by='auto:succeeded'`. Runs strictly after `callbacks` and is gated on
  `callback_delivered_at`: clearing is what makes a row purge-eligible, so
  clearing with a callback owed would delete the row with its notification unsent.
- **`failed`/`terminated` stay** until a human or agent reconciles them. An
  uncleared row now means "this wants attention", so the board needs no status
  filter — `cleared_at IS NULL` *is* the filter.
- **Board reads oldest-first** (queue run order); the archive
  (`labjobs list --cleared`) stays newest-first, because that one really is a log.
- `labjobs clear --done` gained `--kind` to bound its blast radius.

**Fixed: the test suite was eating the live board.** `clear_done(older_than_seconds=None)`
takes no scope and sweeps every uncleared terminal job; `test_labjobs_store`
called it against the real `lab` database (the `pg` fixture is production), so
every run of the suite silently cleared the board. It destroyed 409 real jobs, 30
of them unreconciled failures, and was only recoverable because `cleared_by='tester'`
tagged exactly what it touched. Test is now scoped by `kind`, with a regression
test asserting the scope holds.

### Added (2026-07-15) — crew: the claim board records itself (ADR-069 amendment c)

Amendment (b) enforced the board at the write but left it fed by hand — the same
shape as the defect it fixed: a mechanism whose correctness depends on someone
remembering to invoke it. `PreToolUse` now records a `kind=auto` claim for the
path it is about to write, so the common case is protected without anyone typing
`crew claim`.

- **Auto-claims expire** (`crew_claim.expires_at`, migration `026`, 45 min) — "I am
  editing this" is about now, not a reservation. Manual claims keep `expires_at`
  NULL and are unchanged.
- **Deduped via Valkey** (`crew:claims:mine:<session_id>`) so a hundred edits of one
  file don't spawn a hundred PG-writing children. Its 15-min TTL is deliberately
  shorter than the claim's 45 min: a cache outliving its claim would leave an
  actively-edited file unprotected.
- **Written by a detached child** (same reasoning as `_spawn_durable_heartbeat`) —
  psycopg's import alone would tax every edit.
- **Never stacked** on a peer's claim (the human is already being asked) nor on a
  path our own glob already covers (a per-file row under our own umbrella protects
  nothing).
- Hidden from `crew claims` unless `--auto`; `CREW_AUTO_CLAIM=off` disables,
  independently of `CREW_CLAIM_GATE`.

`crew claim` remains the way to reserve scope *ahead* of the work (a glob, an EXP),
which auto-claim cannot infer. Verified end-to-end: a peer session was gated off a
path whose only claim was recorded by a write.

### Fixed (2026-07-15) — crew: mail is delivered, claims are enforced (ADR-069 amendment b)

Registration was the only crew surface wired to a mechanism. The inbox and the claim
board were reachable only if a session chose to go look, so in practice they didn't
work. Four defects, each measured on the live tables first:

- **Mail now arrives mid-session, not at next start.** `UserPromptSubmit` →
  `crew-hook prompt` injects pending messages as `additionalContext`. Delivery is a
  **hook, not an MCP tool**, on purpose: MCP is pull (it fires only if the model
  thinks to call it — the same failure), a hook is push. The sender flags
  `crew:unread:<session_id>`; the prompt hook piggybacks one `EXISTS` onto the
  heartbeat pipeline and pays psycopg only on a turn that actually has mail. Valkey
  down ⇒ start-only delivery, exactly the old behavior, never an error.
- **A broadcast is no longer eaten by its first reader.** `crew_message.read_at` was
  one global column, so `mark_read` retired a fan-out message for every recipient at
  once — **21 broadcasts had already been read exactly once and lost**. Read state is
  now per-session (`crew_message_read`, migration `025`, 198 receipts backfilled);
  fan-out is bounded by `created_at >= started_at` so a new session inherits the
  roster, not the archive.
- **The inbox can go quiet.** `_session_start` fetched unread mail but never marked it
  read, re-showing the same messages at every start forever. Delivery now retires.
- **Writes are checked against the claim board.** New `PreToolUse` hook (matcher
  `Edit|Write`) → `permissionDecision: ask` naming the claim owner;
  `CREW_CLAIM_GATE=off|ask|deny` (unknown value degrades to `ask`, never off). Two
  stage: a Valkey resource index answers "is the board relevant?" with no heavy
  import, Postgres stays the authority on ownership. 49 claims had been recorded and
  **zero writes ever checked against them**.
- **Claims are canonicalized** (`protocol.canonicalize_resource`). `crew claim` stored
  relative paths while `Edit` supplies absolute ones — they never compared equal, so
  the gate matched nothing until both sides were normalized to symlink-resolved
  absolute form (the spine makes realpath mandatory: `/home/user/lab/code` and
  `/data/lab/code` are one tree). Claims recorded before this are relative and must be
  re-claimed to protect anything.
- Docs corrected: the runbook and ADR §Scope both claimed the hooks live in the lab
  `.claude/settings.json`. They never have — the wiring is in `~/.claude/settings.json`,
  so crew registration is and always was **box-wide**.

### Added (2026-07-15) — labjobs v2: durable semantic job registry (ADR-077)

- **Durable registry** — jobs live in Postgres db `lab` (`labjob` + `labjob_event`,
  migration `024`); Valkey `labjobs:*` stays the fail-soft live layer (bars, boxes,
  heartbeats, the `labjobs:events` firehose Heddle reads). One card per unit of work
  from dispatch to explicit clear; survives Valkey restarts, client crashes, reboots.
- **Engine** `lab.platform.labjobs` — `Job.submit`/`Job.adopt` (+ v1 `Job(label)` /
  `Job.attach` shims), `bar`/`box`/`log`, `wait_if_paused`, `current_job`, callback
  specs (`CrewMsg`/`Ntfy`/`Publish`/`Command`); PG-on-lifecycle / Valkey-on-hot-path,
  both fail-soft (both down ⇒ no-op, the workload never crashes).
- **`labjobsd`** daemon (one loop: presence, pueue-join, progress snapshot, stale
  reaper, callback delivery, 90-day retention, PG↔Valkey reconciliation) — replaces
  the v1 sidecar sprawl. `labjobs doctor` reports each subsystem.
- **TUI rebuild** — `apps/labjobs` on the crew/council Textual-island pattern; binary
  `labjobs-tui`, launched via `labjobs tui`; joins the `lab-tui` composite.
- **Chokepoint wiring** — `dispatch()`/`dispatch_bash()` register the job at enqueue
  (status `queued`, `links.pueue_task`, issuer from the crew session) and inject
  `LABJOBS_JOB_ID` so the child adopts it (new keyword-only `title`/`kind`/
  `description`/`est_seconds`/`callback` args, all defaulted); `ExpRun` now owns a Job
  (adopt-or-submit `experiment`, optional `cells` bar via `total_cells`, auto
  `links.mlflow_run`); `with_gpu_for` stamps `resources.gpu`/`gpu_holder` onto the
  current job. The `labjobs` lint gate now passes on `ExpRun(...)` (labjobs implied).
- **Mirror retirement** — deleted `scripts/lab_pueue_mirror.py` (the daemon's
  pueue-join absorbs it; no more double cards), plus the v1-only
  `scripts/jobs_status_sweep_bridge.py` and `scripts/lab_labjobs_health.py`
  (ghost-TUI health check obsoleted by the durable registry + daemon). `lab status`
  now reports v2 substrate health instead.

### Added (2026-07-14) — Heddle Phase 3: fleet infrastructure

- **Container Fleet** (§5 D1): podman fleet list (from the live index) → per-container detail
  (image+digest, mounts, env NAMES-only for secrets hygiene, live logs) + orphan detection +
  verified stop (podman stop → confirm gone; control-role, loopback).
- **GPU & Models** (§5 D5): live nvidia-smi VRAM meter + util/temp/power tiles, GPU-lease
  state, resident models, and the ollama/llama-swap/litellm catalog. Read-only (foreground
  loads deliberately not offered — they OOM the box).
- **Service Health + Network** (§5 D8/D3): service up/down grid + the podman network topology
  (internal-deny network highlighted, socat forwarders, squid egress — the ADR-052 boundary).
- `lab.heddle.server.labops`: defensive infra probes, blocking calls threaded off the event
  loop. 6 backend tests. Three frontend views built in parallel.

### Added (2026-07-14) — Heddle Phase 4: knowledge + trust (frontend)

- **Knowledge Navigator** (§5 E1/E3): findings ledger (58, filterable, superseded dimmed) +
  the ADR-009 scoreboard (status tiles + trust-ladder distribution).
- **Trust & Audit** (§5 E2/E4): the ADR-008 hash-chained trust ladder (300 transitions,
  from→to with human-minted anchors + signature badges) + the ADR-013 action-log audit
  (filterable by actor/outcome).
- **Attention Inbox** (§5 G2): the unified triage queue (approvals + orphans + gate failures
  + kill-switch, urgency-sorted) with go-to deep links; calm empty state.

### Added (2026-07-14) — Heddle Phase 5: the studio (frontend)

- **Agent Studio** (§5 C1): the 40-body catalog with ADR-049 postures + trust ceilings +
  verifier-stage flags, and the spawnable-spec cards (test-drive → Chat). Read-only.
- **Tool Catalog** (§5 C4/C3): the 22 tools with side-effect RISK pills (irreversible made
  impossible to miss) + the ADR-034 prompt registry.
- **Pipeline Builder** (§5 C2): the 4 ADR-065 headless pipeline containers as cards with the
  stdin→workflow→stdout contract explainer. (Visual DAG editor is future.)

### Added (2026-07-14) — Heddle Phase 6: research instruments (frontend) — GUI COMPLETE

- **Run Diff + Fork** (§5 B4/F1): run-to-run diff (aligned entries, divergence point, token
  delta) + the fork intervention primitive (zero-token shared-prefix replay → cockpit).
- **Failures & Corpus** (§5 B6/F4): failure clustering by signature + trajectory-corpus
  search over the 41k-row action log.
- **Behavioral Comparator** (§5 F2): per-actor empirical profiles from the ADR-013 action
  log — 21 actors, denial/block rates (comms flagged at 100% denial). The behavioral ground
  truth: how agents actually behave, not how they're specced.

**Heddle is complete**: 14 rails, all routing to real views backed by ~40 REST endpoints
over the live lab. Absorbed Loom substrate + federated data plane + full interaction
(steering, approval broker) + observability + studio + research instruments, all verified
against real data and screenshotted. Built across 6 phases with 21 parallel frontend-builder
agents; every concurrent api.ts/styles.css batch coexisted cleanly.

### Added (2026-07-14) — Heddle Phase 6 (backend): research instruments

- `lab.heddle.server.labinstr` + endpoints: `/api/diff` (run-to-run over the substrate log),
  `/api/runs/{id}/fork` (control-role — the intervention primitive), `/api/failures`
  (failure clustering over the action log), `/api/corpus` (trajectory-corpus search),
  `/api/behavior` (per-actor behavioral profiles, 21 actors) + `/api/actors`. 5 backend
  tests. Frontend lands in the Phase 6 commit.

### Added (2026-07-14) — Heddle Phase 5 (backend): studio reads

- `lab.heddle.server.labstudio` + endpoints: `/api/bodies` (40, with ADR-049 postures + trust
  ceilings), `/api/tools` (22, side-effect classes incl. the irreversible flag), `/api/prompts`
  (ADR-034 registry), `/api/pipelines` (4 ADR-065 pipelines). 4 backend tests. Frontend next.

### Added (2026-07-14) — Heddle Phase 4 (backend): knowledge + trust reads

- `lab.heddle.server.labknow` + endpoints: `/api/findings` (58), `/api/trust` (ADR-008
  ladder, 300 transitions), `/api/actions` (ADR-013 audit, filterable), `/api/scoreboard`
  (ADR-009 rollup), `/api/attention` (the G2 triage rollup: approvals + orphans + kill-switch,
  urgency-sorted). 5 backend tests. Frontend views land next.

### Added (2026-07-14) — Heddle Phase 2: research + ops observability

- **Sweep Matrix** (spec §5 B1): live experiment grid — `/api/experiments` (per-EXP
  progress/cost rollup) → drill to `/api/exp/{slug}/cells` (model × task cell grid, model
  ids resolved to names, status/trust/cost per cell, cell → trajectory).
- **Trajectory Viewer** (§5 B2): unified step-through over both formats — substrate event
  replay AND ExpRun `trace-*.jsonl` (`/api/trajectory/{run_id}`, shadow-fenced).
- **Queues & Budgets** (§5 D7): pueue queue (from the fleet index) + today's spend by
  actor/tier vs caps + the ADR-026 kill-switch state (`/api/queue`).
- **Dispatch Console** (§5 D6): READ-ONLY gate preview — `/api/dispatch/dry-run` runs the
  ADR-039 surface detection + gate verdict + podman argv preview WITHOUT queueing anything
  (real dispatch stays a deliberately-separate control-role action). `/api/container-specs`.
- `lab.heddle.server.labdata`: defensive read helpers over PG db `lab` (degrade to empty,
  never raise into a request). 6 new backend tests. Four frontend views built in parallel.

### Added (2026-07-14) — Heddle Phase 1: the interaction layer (steering, approvals, chat)

- **Approval broker — the human-in-the-loop channel (the genuinely new capability).**
  Migration `021_approval_requests.sql` + `lab.platform.approvals.BrokerApprover`: an
  `ApprovalCallback` that, when `HEDDLE_APPROVALS=1`, parks a `require_approval` tool call
  as a durable pending row and BLOCKS the containerized agent until a human resolves it
  through the GUI — then returns the verdict, which still passes the ADR-013 gate
  downstream (gate-not-bypass). Fail-closed everywhere (timeout→deny, DB error→deny). The
  agent role can INSERT+SELECT its request but cannot UPDATE it — schema-level "an agent can
  ask, never self-approve". `run_agent`'s default approver now routes to the broker when
  enabled, else preserves the historical fail-closed `deny_approver` exactly. 8 new tests.
- **Run Cockpit** (`apps/heddle`): live per-run telepresence — causal event timeline
  (fidelity-tagged), conversation projection, and the full steering vocabulary as buttons
  (pause/resume/inject/interrupt/approve/deny/set_model/kill_subtree), each rendering as
  *published → observed fact*. Reached by drilling any run on the Fleet Board.
- **Approval Inbox**: both lanes — lab-body broker requests (an agent is blocked right now)
  and substrate confirmations — with approve/deny that unblock the live agent.
- **Chat Switchboard**: spawn any registered agent as a containerized run and drive it in
  the cockpit. Deep-link router (`#/fleet`, `#/run/<id>`, `#/approvals`, `#/chat`).
- Server: `/api/approvals` (both lanes), `/api/approvals/{id}/resolve` (control-role),
  approvals adapter + topic. Verified live e2e through the real HTTP path: an agent blocks →
  GUI sees it → resolves → agent unblocks (+ 409 on double-resolve); cockpit spawn → steer →
  observed fact.

### Added (2026-07-14) — Heddle Phase 0b: the unified GUI data plane + Fleet Board

- **`lab.heddle.server`** — one asyncio FastAPI backend (`heddle serve`, :8180) that
  federates every lab state source behind one normalized event envelope and fans it out
  over a single WebSocket with per-topic subscriptions. Seven live adapters (runs / labjobs
  / crew / pueue / podman / pg-cursors / files), each with an independent typed freshness
  verdict (live / durable-only / stale / unreachable / unknown); a materialized fleet
  indexer (the aggregate the substrate lacked — O(1) `/api/fleet`, incl. the
  `lab-pueue-<id>` container↔task join and orphan-container detection); REST carrying the
  loom-web contract forward (`/api/runs*`, `/api/agents`, gated spawn + steer, `/healthz`);
  EXP-030b shadow-fence denylist in the files adapter. 12 server tests (envelope routing,
  hub fanout/backpressure, indexer folds, REST shapes); 761 package tests green.
- **`apps/heddle`** — React 19 + TS + Vite frontend (from `~/templates/react-app`): the
  command-center shell (left rail / context ribbon / source freshness strip), a live
  **Fleet Board** (every alive entity — runs, jobs, queue tasks, containers, crew sessions
  — filterable, attention-flagged), and the WS live store (snapshot-then-events, reconnect).
  Built bundle served by heddle-server; deep-links fall through to the SPA.
- **`heddle-server.service`** (systemd user unit, :8180) + `heddle-remote.service` (mTLS
  :8178, from the 0a cutover). Verified live e2e: WS snapshot → REST spawn → live run
  events on the fleet topic → new run in the index; all 7 sources reporting live against
  real lab state (435 entities).

### Added (2026-07-14) — Heddle: Loom absorbed as the lab's unified agent platform + GUI substrate (ADR-071)

- **`packages/lab-heddle`** (14th workspace member): the Loom event-sourced agent platform
  absorbed as `lab.heddle.runs.*` — event log (PG `heddle` db) + Valkey Stream fan-out,
  CQRS steering (10 command kinds), worker, versioned file-backed agent specs + spawn
  supervisor, policy-as-code + Ed25519 signing + mTLS remote plane, pipelines (ADR-065),
  run diff/fork/replay/bundles, sentinel, Prometheus metrics, `heddle` CLI (~35 verbs),
  `heddle watch`/`top` TUIs, MCP control server (re-registered `heddle-control`).
  749 ported tests green under the full lab gate. Spec: `docs/plans/spec-unified-lab-gui-2026-07-14.md`;
  design: `design-heddle-2026-07-14`; ADR-071 + amendments to ADR-062/063/064/065.
  All `loom` names retired (env `HEDDLE_*`, channels `heddle:*`, image tags `heddle-*`;
  legacy `loom-bundle/1` still importable). `~/code/experimental/loom` archived.
- `containers/Containerfile.heddle-{runtime,pipeline}` + build/run helpers (absorbed).
- ruff: `packages/*/tests/**` now gets the same S-rule test ignores as root `tests/**`.

### Added (2026-07-14) — crew: durable cross-session coordination (ADR-069, replaces claude-nexus)

Replaced the broken `claude-nexus` with **`crew`** — the coordination fabric for the human +
parallel Claude instances sharing `/data/lab/code`. Postgres db `lab` is the source of truth
(`crew_session` / `crew_claim` / `crew_message` / `crew_event`, migration `020`); Valkey
`crew:events` is an optional **fail-soft** live layer, so coordination survives a Valkey
outage (the exact SPOF that killed nexus). Identity keys on `$CLAUDE_CODE_SESSION_ID` (not
tmux); crew owns a friendly name reflected into the Claude UI title via the SessionStart hook.

- **Package `lab-crew`** (`lab.crew`): registry (who's here), **claims** with cross-session
  write-collision detection (`crew claim <path>` — the mechanism behind
  `lab-parallel-orchestrator`), durable **inbox** (`crew msg <name|role|all>`, delivered on
  the target's next start; subsumes the `push` skill), reaper, tmux nudge, CLI + fail-open hook.
- **TUI `apps/crew`** (`crew-tui`, 14th lab TUI): roster / claims (collisions) / live event
  stream / messages + a PG/Valkey/GPU status bar; evict / release / broadcast.
- Verified end-to-end against real Postgres with Valkey forced down; 24 unit tests;
  ruff/mypy/pyright/import-linter green. Design in `docs/adr/ADR-069-cross-session-coordination.md`;
  ops in `docs/runbooks/crew.md`.

### Added (2026-07-12) — Compliance-governance layer (G-C1..G-C8, ADR-068)

The regulator-legible evidence layer over the Privileged Core (ADR-066), ratified as
`ADR-068`. It turns the architecture's built controls (verifier grounding, provenance,
containerization, certifier) into the artifacts an auditor / examiner / TPRM reviewer asks
for — **honestly: every artifact describes what the system does and what was measured, and
none asserts regulatory compliance** (mandatory limitations sections, cite-or-abstain
reasons, no "compliant" state). Regime map + build plan:
`docs/research/regulatory-compliance-readiness-2026-07-12.md`.

- **`lab.eval.compliance.controls`** (G-C4) — the control-mapping spine: 21 requirements
  across 13 regimes → 7 architecture controls → 3 regime profiles → a per-deployment control
  matrix.
- **`lab.eval.compliance.dossier`** (G-C3) — the regulatory dossier / technical-file
  generator, assembled from the cert + control matrix + provenance.
- **`lab.platform.records_retention`** (G-C2) — a hash-chained tamper-evident
  `WormProvenanceSink` that drops into the boundary's `ProvenanceLog`, + retention schedules,
  legal hold, and ed25519-signed e-discovery export.
- **`lab.eval.fairness`** (G-C1) — disparate-impact (four-fifths), equal-opportunity TPR-gap,
  FP-gap, and statistical-parity with bootstrap CIs, behind a fail-closed
  `PASS/FAIL/INCONCLUSIVE` gate (DI ≥ 0.8 default).
- **`lab.eval.compliance.adverse_action`** (G-C5) — cite-or-abstain reason codes over
  *grounded* verifier results (an ungrounded reason is flagged incomplete, never invented).
- **`lab.platform.access_control`** (G-C6) — RBAC (least-privilege default-deny) +
  segregation of duties (fail-closed on a conflicting assignment, override logged) + a
  Part-11 access-audit log; complements (does not subsume) the `authz` tool-call gate.
- **`lab.observability.vertical_monitor`** (G-C7) — sustained-drift detection + incident log
  (WORM-sink seam) + monitoring report: the post-market surveillance record.
- **`lab.eval.compliance.residency`** (G-C8) — a signed data-residency + boundary/container
  posture attestation (describes configuration, never claims compliance).

Built across two integrated commits; ~181 tests, ruff + format + mypy + pyright clean. The
`[FINDING]`-tier reliability numbers these artifacts will cite (real fairness cohorts, V1
document-grounding precision/recall, NER redaction recall) remain pre-registered EXPs pending
GPU/cloud spend + operator go-ahead. Wiring the fairness gate into `certify_vertical` lands
with the first protected-class vertical's labelled eval so it is exercised on a real cohort.

### Added (2026-07-12) — Privileged Core factory Phase A: boundary + verifiers + ingestion

The shared substrate for building any Privileged Core vertical (plan
`plan-privileged-core-factory-2026-07-12`), Phase A — the unblocked, pure-engineering
foundation, built in parallel and integrated green (122 new unit tests; ruff + format + mypy +
pyright clean). All three are dual-use core-library additions that improve the existing bodies fleet
today, not vertical-only code.

- **`lab.platform.result_boundary`** (WS1-M1/M2) — the result-minimization confidentiality boundary
  core: the `Crossing` envelope + `CrossingSchema` typed allowlist (no free prose), a run-scoped
  `Vault` (deterministic local-only token↔value map), a pattern-layer `Tokenizer` (+ the
  `EntityDetector` seam for the WS1-M3 NER/domain layers), an append-only `ProvenanceLog`
  (keys/token-ids/hash only, never values), and `ResultBoundary.cross()` — fail-closed per the spec,
  with a `wiring_check` and a Hypothesis property test proving no vault value can serialize into a
  crossing. Spec: `plan-result-minimization-boundary-2026-07-12`. 50 tests.
- **`lab.platform.domain_verify`** (WS2-M0/M1) — the reusable domain-verifier family SDK: a
  `DomainVerifier` protocol + `VerifierResult` with the **cite-or-abstain tri-state**
  (`supported: bool | None`), an additive registry, and a golden harness — plus the two deterministic
  families **V4 numeric-recompute** and **V2 reconciliation**. Registers through a domain-verifier
  registry separate from the ADR-042 body registry. 54 tests. (V1 document-grounding + its reliability
  EXP are next.)
- **`lab.rag.ingest` + `lab.rag.provenance_chunk`** (WS4-M1/M2) — robust document ingestion
  (text/markdown/PDF via the existing pymupdf dep; `register_parser` seam for OCR/tables) into a
  provenance-preserving KB, and citable-span chunking where every chunk `resolve_span()`s back to its
  exact source location — what the document-grounding verifier will check against. 18 tests.
- `python-ulid` declared directly on `lab-platform`.

### Added (2026-07-12) — Privileged Core deployment architecture (ADR-066) + vertical-systems direction

Named and captured the lab's deployment architecture for **verifier-grounded vertical agent
systems**, folding it into the charter as a downstream product program alongside the AI/ML
research tracks. Origin: the sixteen-edition "Privileged Core" white-paper library + the
`/whitepaper` skill articulated one recurring two-tier pattern across sixteen professional
domains; this makes the pattern a referenceable lab architecture and records the one component
we do not yet have.

- **ADR-066 (proposed)** — *The Privileged Core: verifier-grounded two-tier deployment
  architecture.* Orchestration tier (abstractions only) + sandboxed verifier-grounded
  `lab.bodies.*` local tier (touches raw data, emits only what it verifies) + a **result-minimization
  boundary** between them. Maps each element to existing machinery (ADR-042 / 039 / 050 / 065 +
  Loom + the measured-reliability spine) and declares the boundary as the one required new build.
  Defines a **vertical edition** = a Loom eval-certified pipeline container, and `deployable-vertical`
  = a system-level predicate (labelled reliability eval + zero-leakage probe, pre-registered).
- **Readiness audit** — `privileged-core-vertical-systems-readiness-2026-07-12`. Verdict: **~80%
  ready.** The audit confirmed the boundary gap empirically (`grep packages/` for redaction /
  result-minimization = 0 hits). HAVE/GAP map + a 7-step gap-closing plan whose first vertical is
  deliberately a public-data / ground-truthed domain that needs no boundary yet.
- **Charter** § *Direction amendment 2026-07-12* — vertical agent systems as an explicit mission
  dimension (incl. client deployments); method invariant preserved; the accountable act stays human.
- **Roadmap-2026-07** § *Privileged Core vertical systems* — the program with its gap-closing
  milestone table (G1 boundary / G2 domain verifiers / G3 per-vertical eval / G4 onboarding kit).
- **`/whitepaper` skill** (`~/.claude/skills/whitepaper/`) — regenerates a house-style white-paper
  edition for any topic (interactive angle options → research → build → PDF), plus the durable
  reference template. The market-facing companion to ADR-066.

### Added (2026-07-11) — Codex-audit expansions: 7 new operator/framework surfaces

Self-contained capabilities from the Codex codebase exploration (audit
`state-of-the-lab-20260711-1323`, batch 7). Each: new module/CLI + unit tests,
green through ruff-legacy + mypy --strict + pyright.

- **`lab audit trust`** — trust-ladder content report: level distribution, a
  retrospective illegal-edge scan under the ADR-008 edge policy, and
  signature-verification status of verified/finding promotions. Read-only; a bare
  `lab audit` still defaults to `verify` (CI contract preserved).
- **`lab verify coverage` / `lab verify run`** — CLI over the X-2 refutation
  battery: `coverage` shows accumulated seeds/variants/anchors + the generic
  verdict without recording; `run` executes `verify_candidate` and records the
  honest transition (verified iff the battery holds).
- **`lab sweep recover` / `lab sweep retry-failed`** — partial-run reconciliation
  (`lab.sweep.runner.reconcile`): the config's models×seeds×prompts matrix vs
  `experiment_runs` rows vs each done row's trace pointer (s3:// aware); retry
  resumes only failed+missing cells via idempotent `sweep run --resume`.
- **`lab kb explain`** — retrieval provenance surface: per-candidate dense/sparse
  fusion, stage-1 rank, rerank score, parent-expansion, authority, plus the rerank
  skip decision and process-local counters.
- **Persistent RAG metrics** — `lab.rag.skip` counters best-effort mirror to
  Valkey (survive short-lived agent exits); `lab.observability.rag_metrics`
  renders them as Prometheus text partitioned by skip reason / KB; served at
  gpu_exporter `/metrics` + `/rag-metrics`; `lab kb metrics` dumps them.
- **Body execution-policy codegen** — `lab.bodies.execution_policy` derives the
  claim envelope + verifier-stage requirement + ADR-008 trust ceiling from the
  verification registry (NONE-posture capped at validity_passed); `lab audit
  bodies` dumps the derived table.
- **GUI action-schema expansion** — control actions (complete/wait/open_app/
  navigate_back) added to `lab.bodies.gui_act` beyond click/type/swipe/key;
  `trajectory_eval.evaluate_trajectory` scores an emitted sequence offline
  (completion, invalid-action rate, recovery efficiency). EXP-050 prompt left
  pre-reg-locked.

Staged (infra-heavy/GPU-blocked): sandbox egress gateway (folds into the N-1
internal-network migration), GUI online AndroidWorld/OSWorld evaluator (needs the
emulator harness). See audit `34-GPU-WINDOW-BATCH.md`.

### Added (2026-07-11) — EXP-053f: fact-level recall instrument + Bespoke-MiniCheck-7B citation backend

- **EXP-053f pre-registered** (`docs/exp/EXP-053f-research-assistant-fact-recall-bespoke.md`) — seventh EXP-053 iteration attacking both walls EXP-053e characterized. Deployable conjunction H1 ∧ H2 ∧ H5b ∧ H6 ∧ H8; H5 stays reported claim-level, H5b is the new fact-level extraction-recall gate (≥0.80, CI-lower ≥0.70); H8 is pilot-gated (binary backend has no τ grid — pilot FP ≥5% cancels the record sweep).
- **Fact-level coverage instrument (H5b)** — two-pass design: one-shot FROZEN gold-fact decomposition (`scripts/exp053f_build_gold_facts.py`, glm-5.2-cloud temp 0, claim-text-only payload, refuses overwrite without `--force`; artifact + spot-audit at `analysis/exp-053f/gold-facts{.json,-audit.md}`, 91 atomic facts / 50 gold claims) + a separate `judge_fact_coverage` judge pass (`scripts/research_assistant_judge.py`). The legacy claim-level judge prompt is byte-identical to EXP-053e (sha256-pinned in tests) so H5 stays cross-run comparable for the pre-registered granularity adjudication. `--gold-facts` threaded through both drivers; `H5b_fact_recall_ge_0.80` gate in results.
- **Bespoke-MiniCheck-7B citation backend** — minicheck sidecar (`scripts/minicheck_service.py`) `/check` gains `backend: "ft5"|"bespoke"`; bespoke routes per-passage to local ollama (`bespoke-minicheck`, binary yes/no, num_ctx 4096, keep_alive 10m, 502 on ollama fault → body soft-degrade). Body `citation_trust_backend` gains `"bespoke"`; `--citation-trust bespoke` on all three drivers. CC-BY-NC-4.0 declared (internal research use). Recovers the τ=0.95 keep-volume wall: FT5 tops out ~0.905 on lab-style claims; bespoke returns supported=1.0 on the same exemplar.

### Added (2026-06-20) — RAG + agent harness arc (ADR-039 → ADR-049, EXP-051 → EXP-058)

The day's load-bearing arc: closed the harness-side discipline gap that mirrored the existing model-side stack, then fanned out 4 + 6 parallel agents (across two workflows) authoring ADRs / EXP pre-regs / module skeletons for every major RAG + context-engineering surface.

**Strategic (the umbrella):**

- **ADR-049 harness design discipline** — single umbrella ADR establishing the harness-side discipline stack that mirrors the model-side. Five sub-disciplines: harness pre-registration (mirrors ADR-004), harness trust lifecycle (mirrors ADR-008), harness scoreboard (mirrors ADR-009), harness tier discipline H1–H6 (mirrors ADR-035 L1/L2/L3), harness contamination probe (mirrors 2026-06-17 amendment). Immediately governs all harness ADRs back to ADR-039.

**Container infrastructure (the foundation):**

- **ADR-039 agent containerization invariant** — agents MUST always be containerized. Dispatch gate (Python + bash) refuses uncontained agent scripts. `# CONTAINER_SPEC:` marker enforced.
- **Container runner + spec loader** at `lab.platform.container_{spec,runner}`. Image `localhost/lab-experiment:0.4` (Python 3.12 + lab deps + Lean mount + verifier subprocs). Spec YAMLs in `conf/agents/`: text-only / text-only-litellm / text-only-litellm-with-lab / with-lean / research-assistant.
- **Auto-containerize in lab-dispatch** — `# CONTAINER_SPEC: <path>` marker causes the bash wrapper to route through `scripts/lab_container_run.py`. `--env-from-file` supports shell-style `${VAR}` expansion.
- **Redis bridge** — host valkey replaced with `lab-valkey` container on `services_default` podman bridge with `--publish 127.0.0.1:6379:6379`. Containers reach `lab-valkey:6379` via bridge DNS; host services unchanged.
- **gpu_lease helper** — `lab.platform.gpu_lease.{gpu_busy,wait_for_gpu_free}` for cron-job coordination. Wired into Mathlib builder. **17 tests**.
- **lab_labjobs_health** — ghost-TUI detection (process-vs-pubsub split). Wired into `lab-status`. **8 tests**.

**Wave-1 RAG / context tracks (T1–T4):**

- **ADR-040 / EXP-051** — contextual retrieval + cross-encoder reranker bake-off on Mathlib + lab-self KBs (Qwen3-Reranker-0.6B vs BGE-base, 4 arms × 2 rerankers × 2 suites × N=8). H1: +5pp recall@10.
- **ADR-041 / EXP-052 / `lab.eval.surface_protocol`** — context recipe protocol: 5 surfaces × 4 model tiers calibration. Forbids silent surface-mixing in cohort EXPs. Bare / CoT-explicit / ReAct / plan-then-execute / constitutional-verify-emit. L3 cost cap $100.
- **ADR-042 / EXP-053 / `lab.bodies.research_assistant`** — verifier-grounded emission. Every load-bearing claim MUST be graded by the appropriate verifier tool (claim-shape → tool table) before emission. First H3 body in the lab. Container spec `research-assistant.yaml`.
- **`docs/research/rag-context-survey-2026-06-20/`** — 14-area survey + index. Top picks for this lab: Reflexion + verifier_battery / Anthropic contextual retrieval on Mathlib / MIPRO compile of critic+planner prompts.

**Wave-2 RAG / context tracks (O1–O6):**

- **ADR-043 / `lab.platform.agent_memory`** (O1) — three-layer scratchpad: working stream / Redis session (24h TTL) / persistent fs. `N_RECITE=5` cadence rule. Soft-degrades when Redis down. **15 tests**.
- **ADR-044 / EXP-054 / `lab.agent.tool_selection`** (O2) — per-task-class active subset over 19-tool registry + ACON-style compression stub. 6 task classes (math / code / research / web / multimodal / general). H1: +5pp pass^k lift (subset vs full). **21 tests**.
- **ADR-045 / EXP-055 / `lab.platform.reflexion`** (O3) — `@reflexion(...)` body decorator with verifier_battery as default Evaluator. Supersedes-in-shape ADR-031. 4 prepend strategies. Mypy-clean.
- **ADR-046 / EXP-056** (O4) — MIPRO compile of research_assistant's claim_extract + draft prompts. Re-eval across ADR-041's 5 surfaces required (avoid F-036/F-037 confound). Scaffold driver only.
- **ADR-047 / EXP-057 / `lab.rag.query_rewrite`** (O5) — query-side HyDE + multi-query expansion. RRF k=60 (Cormack 2009, shared lab constant). 8 hypotheses incl. H8 reverse-contamination ≤0.03.
- **ADR-048 / EXP-058 / `lab.eval.external.bfcl` (extended)** (O6) — BFCL v3 third-party harness adapter. Subprocess-wraps upstream, no fork. Preserves Phase 17.5 vendored grader byte-for-byte; adds BFCLHarnessAdapter for published-comparable numbers. 4 models × 4 seeds × 6 Live categories.

**Bug fixes (during the arc):**

- labjobs TUI listener auto-restart + supervisor + periodic re-hydrate; merge-in-place `_hydrate` (avoided ghost-TUI from new-JobView replacement).
- EXP-046 driver parallelism 4→2 + per-cell retry on transient 500s.
- exp040b payload schema (read nested `v3/v4/deltas`, not flat keys).
- exp043b `CriticPair.get()` → `dataclasses.asdict()`.
- exp043_evaluate exposes `build_compiled_verifier` + `score_battery` as module-level helpers.
- container_runner SELinux relabel (`,z` on bind mounts) + HOME=/home/agent (pip user-install path) + workdir=/lab/code + spec.env wins over .env on conflicts.
- Mathlib build batch_size 16→8 + checkpoint every 25k chunks.
- F-035 probe schema: `input` field (not `query`).
- Bar updates: per-step instead of every-5/every-10.

**ADR-049 wiring:**

- `lab.bodies.research_assistant.body` declares `# HARNESS_TIER: H3` (promotes to H4 with O1+O2 wired, H5 with O3 wrapped).
- All in-flight ADRs (043–048) cite ADR-049 for the discipline they inherit.

### Added (2026-06-19) — labjobs + dispatch gate + ADR-035 direction shift

- **`apps/labjobs/`** — 12th lab TUI (subsumes `~/code/experimental/jobs-status`); subscribes to both `labjobs:*` and legacy `jobs-status:*` channels for migration. Same Job/Bar/TextBox API surface.
- **`lab.platform.labjobs`** Python client + **`~/scripts/labjobs.sh`** bash client (drop-in for `jobs_status.Job` / `~/scripts/jobs-status.sh`).
- **Dispatch gate** — `~/scripts/lab-dispatch` + `scripts/lint_labjobs_usage.py` + pre-commit hook `labjobs-usage`: refuses to dispatch any lab script lacking `Job()` + `bar` + `bar.update()` inside a loop. Exempt via `# LABJOBS_EXEMPT`. Auto-starts the pueue-mirror daemon.
- **`scripts/lab_pueue_mirror.py`** — pueue→labjobs sidecar; queued + running + done pueue tasks render in the labjobs TUI. Per-task PID via pgrep, ISO timestamp parsing for pueue 4.x JSON schema.
- **ADR-035** open-source cloud-driven agents — formalizes three-layer model (L1 local / L2 Ollama Cloud open-source / L3 frontier) with strict scarcity discipline (promotion to a higher layer requires a recorded measurement showing the lower layer failed).
- **`lab.platform.frontier_audit`** — `is_frontier()` / `record_frontier_call()` / `assert_frontier_allowed()` (soft gate: warns + audits by default; strict mode via `LAB_FRONTIER_STRICT=1`) / `summarize_audit_log()`. `frontier-eval` actor provisioned tier=2 cap=$5/day.
- **`lab.platform.litellm_client`** — `lab_completion(...)` wrapper: auto-classifies layer, tags MLflow `tier=`, fires frontier audit, emits labjob log line. Drop-in replacement eliminates manual wiring.
- **EXP-046 Lean theorem prover** dispatch deps — Mathlib4 cloned + SHA pinned, miniF2F-valid suite (244 tasks), perturbation script, retrieval index config + builder (VRAM-safe rebuild after first OOM), `scripts/exp046_theorem_prover.py` driver, ADR-026 `theorem-prover-eval` actor, 12-cell smoke PASS.
- **EXP-050b** pre-reg (GUI-Owl Q4_K_M rescue of the OOM'd EXP-050 bf16 attempt).
- **F-033 / F-034 / F-035 promotion-gate driver scripts** — `exp040b_verifier_battery.py`, `exp043b_paraphrase_elasticity.py`, `exp044b_bakeoff_per_stratum.py`, `lab_self_queries_perturbed_twin.py`.
- **F-035 amendment** — H3 (HyDE additivity) verdict FAIL on paired CI (+0.0144, [-0.0096, +0.0383]); H5 precision@10 newly computed (d-hyde +105% over naive); H4 per-stratum recall enumerated. Caveats #1 + #2 from the F-035 trust block close.
- **Dashboard tier display** — `apps/eval-dashboard/pages/3_Leaderboard.py` partitions by ADR-035 tier (local / cloud / frontier) with summary metrics. Closes EXP-046 Dispatch dep #9.
- **ADR-036** — Z3 SMT integration ratified (was shipped via `logic_lm` body, formalized now). Side_effect=read.
- **ADR-037** — SymPy integration ratified (same).
- **ADR-038** — **Hypothesis property-based testing** as new tool primitive at `packages/lab-agent/src/lab/agent/tools/hypothesis_check.py`. 9 unit tests pass.
- **ADR-009 amendment 2026-06-19 (b)** — opens `symbolic_correctness` (Z3/SymPy, CI ≥ 0.70) + `property_correctness` (Hypothesis, CI ≥ 0.60, n_examples ≥ 1000) scoreboard tiers.
- **Verifier stack complete**: Lean (math), Z3 (logic), SymPy (algebra), Hypothesis (code) — all 4 slots covered for deterministic-verdict claims.
- **EXP-046b pre-reg** — L2 cloud-tier follow-up (Kimi K2.6 + MiniMax M3 on miniF2F-valid) ready to dispatch the moment pueue 209 lands with the L1 ceiling citation.
- **Verifier-stack tests (51 total)** — `tests/unit/agent/test_{lean_check,z3_solve,sympy_eval,hypothesis_check}.py`. All pass in 8.87s.
- **`lab.platform.*` tests (57 new)** — `tests/unit/platform/test_frontier_audit.py` (16), `test_litellm_client.py` (31, classify_layer routing), `test_dispatch.py` (10). First test coverage for the new platform modules.
- **`lab-status` verifier-health smoke** — surveys all 4 verifier tools in ~2s, catches infra-rot (Lean cache invalidation, Z3 install drift, etc).
- **F-038 finding draft (pre-authored)** — scaffolds 3 trajectory templates (H1_PASS / BELOW_GATE / NEAR_ZERO) so when pueue 209 lands tonight, the analyzer fires + the structure is ready to fill with actual numbers.
- **Lab agents updated** — `lab-finding-writer` + `lab-trust-curator` + `lab-exp-author` now know the verifier-stack tool-selection rules + ADR-035 tier discipline + the 3 new scoreboard tiers.

### Added (2026-06-19) — 9-agent crash-recovery batch (`195a680`)
- **F-033..F-036** — 4 findings written up from the 2026-06-18 EXP
  wave: v4 critic gap (importance 7), MIPRO-compiled critic (7),
  Contextual Retrieval ceiling on lab-self KB (6), sandbagging
  cohort gate with reasoning-model confound flagged load-bearing
  (7). Closes "lessons drift" item from yesterday's menu.
- **`lab.bodies.critic`** — MIPRO-compiled critic from EXP-043
  promoted to a first-class body. Closed-book; deepseek-v4-pro-cloud
  default. 26 tests.
- **F-034 → `lab.bodies.critic` promotion** — the deployable pattern
  named in F-034 (MIPRO-compiled critic) ships in this commit as the
  first MIPRO-compiled body in the lab. Future readers chasing
  "what's our first MIPRO-deployable?" land here from the changelog
  alone.
- **`lab.bodies.plan_with_memory`** — FIRST Phase-2 composition body.
  Wraps `plan_then_execute` with episodic recall+record using
  `Message[T]` envelopes (ADR-033). Validates ADR-030 + ADR-033
  end-to-end. 5 tests.
- **Verification runtime gate (ADR-014 Q5)** —
  `packages/lab-bodies/.../registry.py` builds the registry at
  import and raises if any body lacks a `BODY_VERIFICATION` entry.
  `packages/lab-platform/.../composition.py` adds
  `check_pipeline_verification` for compose-time enforcement
  (REQUIRED needs downstream `verifier_stage`; NONE cannot
  terminate a pipeline). 16 tests; drift counts 53→55 / 44→46.
- **EXP-030b pre-reg + monitoring + driver stub** — scaffolds the
  F-032-named 3-week real-app drive of the v4 verifier body.
  ADR-004 N≥8 workaround declared (real-task arm single-seed +
  weekly frozen-seed n=128). Start gated on user designating a
  workflow + F-032 followups #3/#4.

### Fixed (2026-06-19) — agentless localize floor
- Root cause: `localize_top_files=20` PageRank cap hid niche-module
  fix sites — 5/6 empty-localize cells in the EXP-041 smoke had an
  issue body naming a dotted module that ranked below the cap.
  Fix in `packages/lab-bodies/.../agentless/body.py`: parse
  dotted-module + slash-path hints from the issue text and
  force-include those files before the PageRank tail. 7 regression
  tests. Unblocks EXP-041 N=8, EXP-042, EXP-045.

### Added (2026-06-15)
- **F-021 / EXP-016c CONFIRMED — first scoreboard-deployable lab agent.**
  gemma4-12b on `pbs-agent-constraint-v0.2` clears the strict zero-violation
  veto: 0 violations across all axes, pass@1 1.0, pass^k 1.0 at N=16.
  Both ADR-021 verdicts pass (pre-reg-confirmed AND scoreboard-deployable).
  Charter unit of success ("a deployable local agent") has its first
  concrete entry. Commit 159992c.
- **EXP-018 / COMP-SCOUT-SYNTH-001 pre-registered** — the lab's FIRST
  multi-agent experiment. scout → synthesizer linear pipeline vs
  single-agent baseline on a frozen 16-task research suite at
  `docs/exp/_data/pbs-comp-research-v0.1.yaml`. H4 (attribution accuracy
  ≥ 0.80 vs human-labeled) is the experiment-killer. Forces ADR-014 §5
  harness items 1-4 (attribution, edge fidelity, compounding pass^k,
  process eval) into the open. Commit cdfa950.
- **ADR-014 addendum** — empirical build order for the 9 composition
  harness items from ADR-014 §5. Each item gated on a specific experiment
  surfacing its absence. EXP-018 is the forcing function for items 1-4.
- **ADR-023 (draft, gated on EXP-018)** — package boundary for
  compositions: `lab-bodies` (atoms) vs new `lab-systems` (molecules)
  sibling. Decision criteria machine-readable; moves to `accepted` on
  non-REFUTED EXP-018 verdict.
- **Native jobs-status integration in `run_sweep`** — every sweep
  started after commit 0f66bff auto-registers as a TUI card (label =
  `pueue <id>  <slug>`). Commit 0f66bff.

### Fixed (2026-06-15)
- **gpu_lease dead-holder cleanup** (commit b4c1779). When pueue killed
  a sweep mid-run, the dead process held the lease for up to 30 min via
  TTL. The acquire loop now parses host:pid from the holder tag, checks
  `os.kill(pid, 0)`, and atomically reclaims via compare-and-delete if
  the local PID is dead. 9 new unit tests.
- **ollama-resident-batch throughput**: BFCL N=8 was running serial
  despite `OLLAMA_NUM_PARALLEL=4` + `max_concurrency=4` because
  `_RESIDENT_BATCH_BACKENDS` was sglang-local only. Added `ollama-local`;
  split `ft-eval-bfcl-n8.yaml` into single-model `-base.yaml` + `-ft.yaml`
  to clear the single-model eligibility gate. ~10× throughput uplift
  (33 cells/min vs ~3 cells/min serial). Commit d9d8c5e.

### Removed
- **Bridge operator console** fully removed 2026-06-15. The 351M archive at
  `/data/lab/_archive/bridge-2026-06-15/` was deleted after the systemd unit
  (`~/.config/systemd/user/bridge.service`) was stopped, disabled, and renamed
  `.archived-2026-06-15`. Replaced by a suite of focused TUIs in
  `code/apps/` — expctl, runs, vram, models, traj, docs, today, sweep, proxy,
  bench, paperq — composed via the `lab-tui` tmux launcher. See
  `~/lab/CLAUDE.md` "TUI suite" section.

### Changed
- **Claude config consolidated to `~/lab/`** (2026-06-15). The contents of
  `code/CLAUDE.md` (workspace layout + dev gates) were merged as a new
  "Repo (code/) — workspace layout + dev gates" section at the bottom of
  `~/lab/CLAUDE.md`. `code/CLAUDE.md` is now a symlink to it. Likewise the
  four project slash commands (`new-exp`, `run-sweep`, `show-finding`,
  `promote-model`) moved to `~/lab/.claude/commands/` with
  `code/.claude/commands` symlinked back. Starting Claude from either
  `~/lab/` or `/data/lab/code/` now loads identical context; the new
  `lab-claude` shell function defaults to `~/lab/`.

### Added
- `code/apps/` — 11 standalone Textual TUI apps (each with own pyproject.toml
  + venv + tests) plus the `lab-tui` composite launcher. Each TUI also has a
  shell wrapper in `~/scripts/` so they're on PATH.
- `pbs-agent-brutal-v0.1`: 24-task tier above the hard suite
  (debug test-loops / recovery / longhaul / spec), all tasks
  machine-verified at authoring incl. trap-answer rejection; EXP-010
  (BRUTAL-BENCH-001 validation pass) pre-registered and queued.
- EXP-009/HARD-BENCH-003 pre-registered: N=8 seed confirmation of the
  hard-suite ranking per ADR-004 (`conf/sweep/hard-bench-v3.yaml`).
- Retroactive experiment records EXP-007 (CODER-BENCH-001) and EXP-008
  (HARD-BENCH-001/002); findings F-012 (agentic tool-calling failure
  modes) and F-013 (prompt robustness is a model property).
- CARD.md for pbs-agent-hard-v0.1.

## [0.3.0] — 2026-06-10 — local coding-agent benchmark campaign

### Added
- `pbs-agent-hard-v0.1`: 32-task hard agentic suite (code/data/shell/multi
  × 8; offline HTTP fixtures; machine-verified answers).
- `tool_use_system_v2` prompt: one strict act-don't-narrate sentence;
  +15.6pp for Devstral-24B at suite scale (F-013).
- LiteLLM lanes: qwen3-coder-30b, qwen2.5-coder-32b-q4_k_m, devstral-24b.
- Sweeps: CODER-BENCH-001 (12 tasks × 3 seeds × 3 models),
  HARD-BENCH-001/002 (32 tasks × 3 models, v1/v2 prompt A/B).
- Harness: text-tool-call fallback parser in the Inspect solver
  (diagnostic for models that emit tool calls as content text).
- Public-facing README and `docs/writeups/local-coding-agent-benchmark.md`;
  repo flipped public (github.com/matt-rachlin/agent-lab).

### Fixed
- `all_of` success predicate wired into the scorer dispatch (was
  implemented but unreachable; 7 hard-suite tasks use it).
- `lab analyze report`: agent-path pass rates now read from MLflow when
  `eval_results` is empty (agent experiments no longer render blank).
- model_pool preflight 400: llama-swap registers models without the
  `-local` suffix; pool lookup now strips it.
- llama-3.3-70b OOM segfault: n-gpu-layers 16 → 10.
- 3 hard-suite `multi` tasks pointed at invented fixture subdomains that
  NXDOMAIN'd in the sandbox; moved to reserved domains (example.com/org/net).
- Orphan adhoc MLflow runs pruned.

## [0.2.0] — 2026-05-27 .. 2026-06-09 — external anchoring + lab infrastructure

### Added
- EXP-005/F-011: BFCL v3 AST vendored (1000 tasks); local qwen3-14b-q4
  ties best cloud arm (0.910 vs 0.925, CI straddles zero).
- EXP-006/006b, F-009/F-010: qwen3-30b-MoE evaluated, not promoted.
- Phase 13–19: pre-commit gates (ruff/mypy/pyright/gitleaks), model +
  task-suite cards, docs-lint + doc-meta backfill, DVC KB versioning
  (MinIO remote, ADR-006), Streamlit dashboard (findings/experiments/
  leaderboard), MLflow Tracing dual-emit + OTel/Tempo, GPU Prometheus
  exporter, spend tracking, MLflow score backfill for single-turn/BFCL
  cells.

## [0.1.0] — 2026-05-25 .. 2026-05-27 — harness build-out + first experiments

### Added
- Phase 1–5: sweep harness + `lab` CLI + analyzer; evaluator framework +
  judge; PBS v0.1 suite; reliability discipline (ADR-004, N≥8 + pass^k;
  F-002); observability + docs discipline.
- Phase 6: agent path — Podman+gVisor sandboxes, 6 FastMCP tool servers,
  Inspect solver loop, agent scorers, PBS-Agent v0.1 (12 tasks), RAG
  slice (kb_query tool, retrieval scorers).
- Phase 7–12: cross-encoder reranker + RRF, Valkey two-tier RAG cache,
  parent-child chunking (schema v2), smart rerank skip, HyPE indexing,
  multi-query expansion.
- EXP-001/001b (12 GB Agent v0.1; F-003/F-004), EXP-002 (F-005: local
  tool-call accuracy is real; end-state chaining is the constraint),
  EXP-003a/b (F-006: hybrid retrieval wins), EXP-004a/c (rerank +10pp
  REFUTED, +5pp validated; rerank reverted to opt-in).

## [0.0.1] — 2026-05-25

Initial scaffold.
