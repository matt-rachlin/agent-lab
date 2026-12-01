---
doc_id: lab-session-start
title: Runbook — lab SessionStart hook
zone: lab
kind: runbook
status: active
owner: m
created: '2026-05-26'
last_updated: '2026-06-15'
last_verified: '2026-06-15'
tags:
- lab
- runbook
- runbooks
depends_on:
- kind: doc
  target: f-015-judge-calibration
- kind: doc
  target: f-016-multiseed-hard-suite
- kind: doc
  target: f-017-bfcl-tool-choice-artefact
- kind: code
  target: scripts/lab-session-start.sh
---
# Runbook — lab SessionStart hook

This runbook documents the lab-specific Claude Code SessionStart hook
that prints a one-screen status summary when a session opens under
`~/lab/` or `/data/lab/`.

## What it does

Up to 8 lines, each prefixed `[lab]`, derived directly from live state:

1. Active experiment — most recent `experiments` row in Postgres with
   `status='running'`.
2. Last 3 findings — `findings` rows, `ORDER BY finding_id DESC LIMIT 3`
   (no `importance` column in the schema yet; see script comment for
   the future shape).
3. Running sweep PIDs — basename of each `*.pid` file in
   `/data/lab/services/sweep-pids/`.
4. GPU lease state — Valkey key `lab:gpu:lease:0` value + TTL.
5. Rerank service health — `curl /healthz` against the configured URL.
6. Doc-graph status — `m docs` style summary (active / draft / archived
   counts) from the SQLite DB at `$LAB_DOCS_DB`.
7. Doc-graph gap — count of docs with `last_verified IS NULL` or
   older than 30 days.
8. Doc-graph orphans — count of docs with no incoming or outgoing
   `doc_deps` edges.

Each section degrades gracefully if its backing service or file is
missing — the line still appears, with a clear "(unreachable)" /
"(none)" / "(free)" marker rather than a stack trace.

The hook is silent (exit 0, no output) for any cwd outside `~/lab/`
or `/data/lab/`, so it doesn't pollute non-lab sessions.

## Where it lives

Script: `/data/lab/code/scripts/lab-session-start.sh` (in this repo).

Install location (NOT in this repo): the Claude Code user settings file
at `~/.claude/settings.json`, under `hooks.SessionStart`, as a new
entry alongside the existing color/rename hooks. The entry looks like:

```json
{
  "hooks": [
    {
      "type": "command",
      "command": "/data/lab/code/scripts/lab-session-start.sh 2>&1 | awk 'NF{print}' | head -10",
      "statusMessage": "lab session start"
    }
  ]
}
```

## Install (one-time)

The hook was installed on 2026-05-26 by Phase 13.7. To re-install on a
fresh box, append the above JSON object to the
`hooks.SessionStart` array in `~/.claude/settings.json`. Example
idempotent installer:

```bash
python3 - << 'PY'
import json
p = '/home/user/.claude/settings.json'
with open(p) as f: d = json.load(f)
ss = d.setdefault('hooks', {}).setdefault('SessionStart', [])
already = any(
    'lab-session-start.sh' in h.get('command', '')
    for entry in ss for h in entry.get('hooks', [])
)
if not already:
    ss.append({"hooks": [{
        "type": "command",
        "command": "/data/lab/code/scripts/lab-session-start.sh 2>&1 | awk 'NF{print}' | head -10",
        "statusMessage": "lab session start"
    }]})
    with open(p, 'w') as f: json.dump(d, f, indent=2)
    print("installed")
else:
    print("already installed")
PY
```

## Environment variables

The script honours these overrides (default in parentheses):

- `LAB_PG_DSN` (`postgresql://m@/lab`)
- `LAB_RERANK_URL` (`http://127.0.0.1:8401`)
- `LAB_SWEEP_PIDS_DIR` (`/data/lab/services/sweep-pids`)
- `LAB_REDIS_URL` (`redis://localhost:6379/0`)
- `LAB_HOOK_TIMEOUT` (`1` — per-subcommand timeout in seconds)
- `LAB_DOCS_DB` (`$HOME/db/m/docs.db` — Phase 14.4 doc-graph SQLite path)

The Valkey key for the GPU lease (`lab:gpu:lease:0`) is hardcoded — if
that key namespace changes, both the script and `lab.core.gpu_lease`
need to move in lockstep.

## Verifying

```bash
cd /data/lab/code
./scripts/lab-session-start.sh
```

Expected output (8-line sample, from 2026-06-15):

```
[lab] active experiment: (none running)
[lab] last 3 findings: F-017|... F-016|... F-015|...
[lab] sweeps running: (none)
[lab] gpu lease: (free)
[lab] rerank service: up (http://127.0.0.1:8401)
[lab] doc-graph status: active: ..., draft: ..., archived: ...
[lab] doc-graph gap (>30d): ...
[lab] doc-graph orphans: ...
```

From a non-lab cwd:

```bash
cd ~/workspace && /data/lab/code/scripts/lab-session-start.sh
# (no output, exit 0)
```

## Verified state — 2026-06-15

- Script source: `/data/lab/code/scripts/lab-session-start.sh` — present,
  executable, 8-line output contract matches.
- Valkey key `lab:gpu:lease:0` — still the canonical lease key
  (consistent with `lab.core.gpu_lease`).
- Sweep pidfile dir `/data/lab/services/sweep-pids/` — still the
  documented location.
- Doc-graph DB at `~/db/m/docs.db` — present, 1.6 MB, owned by `m`.
- `m docs status` — works in the user's normal shell (see
  `_audit/20260615T164700Z/observed/m-docs-after-repair.txt`). The
  audit's F6 crash was a Claude Code sandbox artefact (parent dir not
  in writable allowlist → WAL cannot create sidecars); real shells are
  unaffected.

## Future migration

Phase 14 lands a `~/system/configs/claude/workspaces.json` manifest
that the workspace-level SessionStart hook walks. When that lands,
this hook's install location moves into the manifest and the entry in
`~/.claude/settings.json` is removed.
