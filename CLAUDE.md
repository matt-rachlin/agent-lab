---
doc_id: lab-claude
title: '`~/lab/` — AI/ML Research Lab'
zone: lab
kind: claude
status: active
owner: m
created: '2026-05-27'
last_updated: '2026-06-17'
last_verified: '2026-06-17'
tags: [lab, claude]
depends_on:
- kind: doc
  target: code-readme
  mode: reference
---

# `~/lab/` — AI/ML Research Lab

## Identity

This zone is the spine of m-box. Mission: build **deployable** local agents — capable, reliable, safe — that drive real software workflows. The unit of success is a deployable local agent, not a benchmark score. Hardware frame: one RTX 3080 Ti (12 GB, Ampere — bf16 yes, FP8 no), 64 GB RAM, local-first stack.

**Stable orientation only.** Not a state snapshot. If you find yourself updating this file to say "the latest is X", update the daily log or the relevant doc index instead.

## Quick start

```bash
lab today                  # open today's daily log
lab exp list               # all experiments + pre-registration status
lab finding list           # newest first
lab docs serve             # local mkdocs at :8001
vram                       # GPU + loaded models TUI
```

Prefer the lab TUIs over raw CLI/SQL for state inspection. Inventory: `code/apps/README.md`. Composite launcher: `code/docs/runbooks/lab-tui.md`.

## Session protocol

On opening a session in this zone:

1. Read `code/docs/charter.md` + latest `code/docs/roadmap-*.md` if unfamiliar.
2. Read today's `code/docs/log/YYYY-MM-DD.md` (or the most recent). Daily logs transfer state across sessions.
3. Skim `code/CHANGELOG.md` `[Unreleased]`.
4. If picking up an experiment: read `code/docs/exp/EXP-NNN*.md` + any log entries that touched it.
5. Check live state via tools, not this file: `pueue status`, `nvidia-smi` or `vram`, `m docs status`.

## Where state lives

| For… | Read… |
|---|---|
| Charter + what "deployable" means | `code/docs/charter.md` |
| Current direction + active campaigns | `code/docs/roadmap-*.md` (latest) |
| This week / today | `code/docs/log/YYYY-MM-DD.md` |
| Shipped on `main` | `code/CHANGELOG.md` `[Unreleased]` |
| Experiments + status | `code/docs/exp/index.md`, `lab exp list` |
| Findings | `code/docs/findings/index.md`, `lab finding list` |
| ADRs + status | `code/docs/adr/index.md` |
| Live MLflow / sweeps | `runs` / `sweep` TUIs / MLflow UI |

## Layout

`~/lab` is a **navigational spine on the durable `/home` disk**; the bulk physical
store lives on RAID0 `/data/lab` and is surfaced here via symlinks (`code/`, `store/*`).
A physical move would break ~180 hardcoded `/data/lab` paths (conf mounts, backup.sh,
settings.py defaults) and defeat the RAID0-vs-durable split — so the spine stays a
symlink overlay by design (est. 2026-05-25 home-reorg Phase 5; finished 2026-07-08).

```
~/lab/
├── CLAUDE.md             [→ code/CLAUDE.md] symlink; the canonical file is in the repo
├── code/                 [→ /data/lab/code/] the lab repo
│   ├── CLAUDE.md         real file (canonical); ~/lab/CLAUDE.md symlinks here
│   ├── packages/         uv workspace members (see Repo section)
│   ├── apps/             TUI suite (each its own venv)
│   ├── conf/             Hydra sweep configs
│   ├── docs/             mkdocs site
│   └── tests/
├── store/                [→ /data/lab/*] live data siblings on RAID0; see store/README.md
│   ├── models/ datasets/ containers/ tools/ vendor/ services/ runs/
│   └── swebench-harness/ grounding/ gui/ canary/ logs/ harbor-agents/
├── papers/               reading queue + reviews (paperq TUI reads from here)
└── _archive/             quarantined historical content (see _archive/README if added)
    ├── home-reorg-2026-05/       personal-OS reorg (DONE 2026-05-25); m-cli snapshot is
    │                             stale — canonical m-cli is ~/code/staging/m
    ├── mlruns-orphan-exp064-2026-07-04/  orphaned interp file-store (not on MLflow server)
    ├── pre-spine-2026-05/        pre-Phase-15 bootstrap
    ├── audit-2026-06-15-164328/  ) timestamped audit dirs
    ├── audit-2026-06-15-164700/  ) (DELIVERY.md lives in -164700)
    ├── docs-architecture-pre-spine/  superseded by code/docs/charter + roadmap + adr/
    ├── binder-2026-06/           tab booklet build (drift snapshot)
    ├── syst-2026-06-17/          earlier syst-workspace identity (CLAUDE.md was deleted; content lives at ~/docs/runbooks/lab-syst-public-repo-extraction.md)
    └── assets/                   mprlab-logo.png
```

The root also carries deliberate 0-byte **barrier files** (`.bashrc`, `.gitconfig`,
`.mcp.json`, `.ripgreprc`, `.idea`, `.vscode`, …) that stop editors/tools walking up to
`$HOME` configs while working in the spine — intentional, not cruft. Real config lives in
`.claude/` (hooks + slash commands) and `.obsidian/` (the spine is an Obsidian vault).
`store/*` targets and the un-surfaced `/data/lab` siblings `ft/`, `exp030b/` are NOT
git-tracked; unique work under them (`ft/out`, `runs`, `_archive`, `exp030b`) is backed
up to the external drive **by the nightly `lab-backup` job** (`scripts/backup.sh` — `ft/out`,
`_archive`, `exp030b`, `runs`, `gui`, `grounding` are all mirrored to `/mnt/backup/lab/daily/`
as of the 2026-07-11 audit; the earlier "one-shot snapshot only" state is fixed). Note
`/mnt/backup` is same-chassis: no off-site copy yet (see `~/docs/runbooks/laptop-on-fire.md`).

## Conventions

- **Agents MUST always be containerized (ADR-039, 2026-06-20, INVARIANT).** Any code that gives a model access to tools (via `lab.platform.agent_runtime.run_agent` or imports of `lab.agent.tools.shell_exec` / `python_eval` / `fs_write`) MUST declare `# CONTAINER_SPEC: conf/agents/<spec>.yaml` AND the spec file must exist. The lab-dispatch wrapper + `lab.platform.dispatch` both refuse without it. This is non-negotiable, applies to experiments and prod, and is intentionally absolute. See `docs/adr/ADR-039-agent-containerization-invariant.md`.
- **Experiments MUST use `ExpRun` (2026-06-20, INVARIANT).** Every sweep driver (`scripts/exp*.py`, `scripts/build_*.py`, `scripts/*_perturbed_twin.py`) MUST wrap its cell loop in `lab.platform.exp_persistence.ExpRun`, which delivers incremental trace.jsonl (flushed per cell), atomic checkpoint JSON, and an MLflow run. Without these, a single `pueue kill` / OOM / container restart destroys every cell that ran. The lab-dispatch wrapper + the pre-commit hook `exp-persistence-usage` both refuse a script that lacks `ExpRun(...)` + a `record_cell(...)` call inside a loop. Exempt via `# EXP_PERSISTENCE_EXEMPT` (analyzers + one-shot smokes only; the marker is a debt indicator carrying a `TODO: migrate to ExpRun` note). The three properties this invariant guarantees: (1) **incremental persistence** — survive crash; (2) **per-cell trace** — inspect what the model actually produced; (3) **MLflow run** — scoreboard + tier tags + cross-link from findings.
- **Pre-registration is the discipline.** ADR-004: N≥8 seeds + pass^k with bootstrap CIs. Single-seed runs need written justification.
- **Contamination probe** (2026-06-17 amendment): any FT EXP whose eval suite may overlap training mix must declare a contamination-check criterion. Paired orig/perturbed eval at **n≥100 stratified by category** (raised from n≥50 per PaCoST EMNLP'24; n=400 ideal). Without it, EXP can't ground a finding above importance 5.
- ADRs follow Michael Nygard's template at `code/docs/adr/`. Status: `proposed` → `accepted` / `parked` / `superseded`.
- Daily log entries: intent / did / stuck / notes / tomorrow.
- Trust lifecycle (ADR-008): `result_trust` gates findings — only verified runs can be cited.
- Scoreboard (ADR-009) gates "deployable."
- Findings with importance ≥7 require ≥1 evidence link (EXP slug + MLflow run ids).
- **Lab agent fleet (16 agents at `.claude/agents/lab-*.md`; git-tracked in the repo, surfaced to the spine via per-file symlinks — a dir-level symlink breaks the sandbox)**. The fleet wraps the lab's implicit and explicit work as Claude Code subagents — the main loop picks them by description match. Implicit-work agents: **`lab-diagnose`** (when a tool / sweep / gate fails — structured root-cause + fix suggestion), **`lab-parallel-orchestrator`** (before dispatching >2 parallel agents — collision check + worktree/single-committer recommendation), **`lab-session-handoff`** ("wrap up" / session end — drafts the daily log entry), **`lab-fact-verify`** (before dispatch on a factual claim — verifies vs the artifact, gates dispatch on the verdict), **`lab-memory-scribe`** (when a discovery happens — drafts a memory note in the right format). Explicit-workflow agents: **`lab-session-start`** (orientation brief; also via `/brief`), **`lab-doc-graph`** (contracts review queue + docs-gate triage — flagging is hook-automatic, `m docs touch` retired), **`lab-shadow-claim`** (record-claim, now scoped to the finding/EXP load-bearing-claim trigger only — session floor + Q&A/pre-dispatch triggers retired 2026-07-11; see the record-claim convention below). Each agent references its load-bearing runbooks/ADRs by path rather than duplicating procedure — drift-resistance. Phase 2 (finding-writer, exp-author, exp-analyzer, sweep-dispatcher, adr-author, body-author, paper-triage, trust-curator) shipped after Phase 1 validated; Phase 3 ships if usage warrants. Per the convention-+-subagent framing: agents do the framing/structuring work; the model + user retain judgment.
- **Cross-session coordination — `crew` (ADR-069, replaces nexus).** The lab is worked by the human + parallel Claude instances on one `/data/lab/code` tree. `crew` is the durable fabric that makes them legible to each other: **Postgres db `lab` is the source of truth** (tables `crew_*`, migration `020`), **Valkey `crew:events` is an optional fail-soft live layer** (a down Valkey is degraded, never fatal — `crew doctor` shows it). Identity keys on `$CLAUDE_CODE_SESSION_ID` (not tmux); crew owns the friendly name and reflects it into the Claude UI title. Three surfaces: **registry** (`crew list` — who's here), **claims** (`crew claim <path>` before writing — cross-session write-collisions are surfaced, the mechanism behind `lab-parallel-orchestrator`'s advice), and a **durable inbox** (`crew msg <name|role|all>` — delivered on the target's next start; subsumes the `push` skill). TUI: `crew tui` (`apps/crew`, the `crew` window in `lab-tui`). Registration is auto (lab `.claude/settings.json` lifecycle hooks); a systemd `crew-reaper.timer` sweeps dead sessions. Runbook: `docs/runbooks/crew.md`.
- **EXP-030b shadow fence (active during the drive)**: `/data/lab/exp030b/shadow/*` is write-only for the shadow runner. **Claude does not read from `shadow/` during any session.** Even if the user pastes a shadow record into chat, do not use it as input to the next decision — instead, name it as a contamination event and reject. The reverse-contamination rule from EXP-030b §"Shadow execution invariant" §5 invalidates the calendar day's pairs.

### EXP-030b record-claim convention (session floor RETIRED 2026-07-11; finding-claim trigger kept)

**Status (2026-07-11 decision).** Drive-1 (2026-06-19→07-10) self-voided at its week-3
readout — the monitoring tail (`daily-eval` / `abort-check` / `weekly-review`) ran as
`STUB:` prints the entire window, so 0/8 hypotheses were measurable and the pre-registered
auto-kill never fired. The per-session **volume floor and the Q&A / pre-dispatch triggers
are RETIRED** (they taxed every session and measured nothing usable). A clean re-run is
armed for **2026-07-13→27** with the real monitoring (landed in `b113f7b`); it re-evaluates
whether record-claim earns permanent status.

**Kept (permanent):** record-claim for **finding / EXP load-bearing claims** only — before
`git add` on any new or amended `docs/findings/F-NNN-*.md` or `docs/exp/EXP-NNN-*.md`,
record each load-bearing claim (the 2-5 the importance score depends on) via
`scripts/exp030b_drive.py --action record-claim --kind finding-draft-claim`. This overlaps
the importance-≥7 evidence-link rule and adds the shadow grounding check; it is cheap and
tied to a real artifact gate, so it stays. A "load-bearing" claim = a specific factual claim
about EXP results / finding contents / file-or-commit contents / system state, that a
next-few-steps decision rests on, with a citable artifact.

**Retired (no longer required):** the ≥3-invocations-per-session floor; recording Q&A
answers over the docs; recording pre-dispatch fact assertions. Grounding load-bearing claims
against their artifact stays the discipline — just don't `record-claim` those two kinds.

**Shadow fence stays active for the 07-13→27 re-run** (see the shadow-fence bullet above):
Claude never reads `/data/lab/exp030b/shadow/`.

## Experiment + finding format

- Experiments at `code/docs/exp/EXP-NNN-<slug>.md` (commit = pre-registration). Findings at `code/docs/findings/F-NNN-<claim>.md`.

## Relationship to other zones

Agent-based, not filesystem-based — no sibling repos under `~/workspaces/`. `medivh` subagent feeds research specs; `zur` subagent receives app-build specs; `~/code/` is where lab tools graduate. **Canonical remote (`origin`): `github.com/matt-rachlin/agent-lab` — PRIVATE** (personal account; origin moved back here from the Diatom-Labs org on 2026-07-09). The `github.com/Diatom-Labs/agent-lab` org repo (also private) is kept as the `diatom` remote. Both private; do not make either public without explicit authorization. `code/CLAUDE.md` is the real in-repo file (self-contained clone); `~/lab/CLAUDE.md` symlinks to it, so the spine root and the repo share one canonical CLAUDE.md.

## Gotchas — sandbox carve-outs (lab-specific)

- `m docs status` from inside the sandbox errors with `sqlite3.OperationalError` because `/home/user/db/m/` isn't in the writable allowlist and SQLite WAL can't create sidecars. Use `dangerouslyDisableSandbox: true` from a Claude session.
- Pueue socket at `/run/user/1000/pueue_m.socket` is outside the sandbox — `pueue` commands need `dangerouslyDisableSandbox: true`.
- `/data/lab/` is outside the writable allowlist; anything writing there needs the sandbox-disable flag.

---

# Repo (code/) — workspace layout + dev gates

Same content reachable from `~/lab/CLAUDE.md` and `/data/lab/code/CLAUDE.md` (symlink).

## Workspace layout

12 uv workspace packages under `lab.*` (PEP 420) at `/data/lab/code/packages/`: `lab-core`, `lab-platform`, `lab-bodies`, `lab-rag`, `lab-agent`, `lab-eval`, `lab-inspect`, `lab-sweep`, `lab-interp`, `lab-council`, `lab-observability`, `lab-cli`. Dep-order + cross-package import rules in ADR-017 + ADR-022. Per-package responsibilities in each package's README.

## Gates

```bash
just check                          # full lab gate — ruff + format + mypy + pyright + pytest + pre-commit
uv run pre-commit run --all-files   # everything above + docs-lint, gitleaks
```

## Adding a new module — `packages/lab-<name>/src/lab/<name>/<module>.py`, import via canonical `lab.<name>.X`, no `src/lab/__init__.py` (PEP 420).
