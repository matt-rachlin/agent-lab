---
doc_id: adr-022-lab-bodies-package
title: 'ADR-022: lab-bodies package boundary'
zone: lab
kind: adr
status: active
owner: m
created: '2026-06-15'
last_updated: '2026-06-15'
last_verified: '2026-06-15'
tags: [lab, adr, architecture, packages, bodies, workspace]
depends_on:
- kind: doc
  target: adr-016-lab-agent-platform
- kind: doc
  target: adr-017-workspace-package-boundaries
- kind: doc
  target: adr-012-agent-runtime-deployment
---
# ADR-022: lab-bodies package boundary

Status: accepted
Date: 2026-06-15
Deciders: Matt Rachlin

## Context

Wave-1 architecture review (2026-06-14) found that `lab-cli` had become a
kitchen drawer: it bundled the actual CLI (Typer entry + experiment/finding
management) **and** six "body" agents (scout, analyst, maintainer, comms, ops,
synthesizer) **and** all their `*_tools` modules. ADR-016 §6 retroactively named
these six modules "bodies" and noted that "body templates live under
`lab-bodies/<pattern>`," but that annotation was doctrinal — the files still
lived under `packages/lab-cli/src/lab/`. ADR-017 codified the workspace
dependency DAG; `lab-cli` sits at the top of that DAG and may import from every
package below it. That is correct for a CLI entrypoint, but wrong for a body: a
body only needs `lab-core`, `lab-platform`, and `lab-observability` (plus
`lab-agent` for the sandbox tool backend when needed). Bundling bodies in
`lab-cli` means every body implicitly inherits CLI deps (typer, rich, duckdb,
…) it does not need and cannot be imported independently of the CLI.

The six bodies are thin Lab Agent Runtime callers (ADR-012): they each supply a
system prompt, a tool list, and a return shape, and delegate the bounded
tool-use loop, audit, and side-effect gate to `run_agent`. They have no
structural dependency on the CLI, on `lab-eval`, on `lab-sweep`, or on
`lab-inspect`. Making the boundary real shrinks their transitive dependency cone
to the platform tier, matches ADR-016's intent, and lets bodies be imported
independently of the CLI.

## Decision

Bodies are extracted into a new workspace member: `packages/lab-bodies/`.

### Namespace

The namespace is `lab.bodies.<name>` (PEP 420 namespace package, matching the
`lab.<pkg>` two-level convention established by ADR-017). The mapping is:

| Body | Former location | New location |
|------|----------------|--------------|
| scout | `lab.scout`, `lab.scout_tools`, `lab.scout_scan` | `lab.bodies.scout` |
| analyst | `lab.analyst` | `lab.bodies.analyst` |
| maintainer | `lab.maintainer`, `lab.maintainer_tools` | `lab.bodies.maintainer` |
| comms | `lab.comms`, `lab.comms_tools` | `lab.bodies.comms` |
| ops | `lab.ops`, `lab.ops_tools` | `lab.bodies.ops` |
| synthesizer | `lab.synthesizer` | `lab.bodies.synthesizer` |

### Per-body sub-module structure

Each body lives under `lab/bodies/<name>/`:

```
lab/bodies/<name>/
├── __init__.py    re-exports the public surface (so `from lab.bodies.scout import ...` works)
├── <name>.py      entry function(s) (e.g. run_scan, analyze_experiment, maintain, ...)
└── tools.py       tool implementations, if any (was <name>_tools.py)
```

Scout additionally has `scan.py` (was `scout_scan.py`), which holds the LAR
driver that merges the system prompt with a live context bundle.

### Dependency slot (ADR-017 DAG)

`lab-bodies` slots between `lab-platform` and `lab-cli` in the ADR-017 DAG:

```
lab-core
  └── lab-platform
        └── lab-bodies    <-- new; may import core + platform + observability + agent
              └── lab-cli  (CLI imports lab-bodies for the body commands)
```

`lab-bodies` depends on: `lab-core`, `lab-platform`, `lab-observability`,
`lab-agent`. It does NOT import from `lab-eval`, `lab-inspect`, `lab-sweep`, or
`lab-cli` (no upward imports per ADR-017).

`lab-cli` depends on `lab-bodies` (the CLI registers the body commands). This
replaces the previous arrangement where the body source lived inside `lab-cli`.

### Import rewrite rules

All callers rewrite their body imports:

| Old import | New import |
|-----------|------------|
| `from lab.scout import X` | `from lab.bodies.scout import X` |
| `from lab.scout_tools import X` | `from lab.bodies.scout.tools import X` |
| `from lab.scout_scan import X` | `from lab.bodies.scout.scan import X` |
| `from lab.analyst import X` | `from lab.bodies.analyst import X` |
| `from lab.maintainer import X` | `from lab.bodies.maintainer import X` |
| `from lab.maintainer_tools import X` | `from lab.bodies.maintainer.tools import X` |
| `from lab.comms import X` | `from lab.bodies.comms import X` |
| `from lab.comms_tools import X` | `from lab.bodies.comms.tools import X` |
| `from lab.ops import X` | `from lab.bodies.ops import X` |
| `from lab.ops_tools import X` | `from lab.bodies.ops.tools import X` |
| `from lab.synthesizer import X` | `from lab.bodies.synthesizer import X` |

Callers include: `packages/lab-cli/src/lab/cli.py`, `tests/unit/test_*.py`,
`apps/eval-dashboard/pages/06_Ask_The_Lab.py`, and internal cross-body imports
(e.g. `lab.synthesizer` imports from `lab.scout_tools`; after the move both are
`lab.bodies.*`).

### Tests

Per-body tests remain under `tests/unit/test_<body>_*.py` (existing convention).
Only the import paths change.

## Consequences

- Bodies are independently importable without the CLI's dep cone.
- The CLI still registers all body Typer commands (importing from `lab.bodies.*`
  instead of `lab.*`).
- No existing test changes behaviour; only imports are rewritten.
- `lab-bodies` is a new `uv` workspace member (10th package); the root
  `pyproject.toml`, `mypy.ini`, pyright `extraPaths`, and coverage `source`
  all need one-line additions.
- Old `lab.scout`, `lab.analyst`, etc. module paths disappear. If a caller is
  missed, it gets an `ImportError` at runtime (loudly, not silently).

## Considered alternatives

- **Keep bodies in lab-cli** — current state; `lab-cli` stays a kitchen drawer.
  Rejected: breaks ADR-017 single-responsibility test and couples bodies to
  unneeded deps.
- **One `lab.bodies` flat module** — all six bodies in one file. Rejected:
  violates the 500-LOC module cap (hard cap per CLAUDE.md) and makes
  per-body testing harder.
- **Bodies in lab-platform** — platform already has the runtime primitives;
  adding bodies there conflates the platform's generic runtime with the
  lab-specific agents that use it. Rejected: same layering argument as
  ADR-016 §6 rejecting the "fold into lab-agent" option.

## Relationships

Companion to **ADR-016** (which named the bodies) and **ADR-017** (which
codifies the DAG). ADR-017's package table is amended in this commit to add the
`lab-bodies` row (status: see ADR-022). No ADR-017 decisions are changed; the
DAG structure is extended, not revised.
