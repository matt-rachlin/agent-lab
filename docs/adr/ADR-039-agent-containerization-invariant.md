---
doc_id: adr-039-agent-containerization-invariant
title: 'ADR-039: agents MUST always be containerized'
zone: lab
kind: adr
status: accepted
owner: m
created: '2026-06-20'
last_updated: '2026-06-20'
last_verified: '2026-07-09'
tags:
- lab
- adr
- security
- containerization
- invariant
- agent-runtime
- nygard
depends_on:
- kind: doc
  target: adr-013-action-authorization
- kind: doc
  target: adr-035-open-source-cloud-driven-agents
- kind: code
  target: packages/lab-agent/src/lab/agent/tools/__init__.py
- kind: code
  target: packages/lab-platform/src/lab/platform/agent_runtime.py
- kind: code
  target: packages/lab-platform/src/lab/platform/dispatch.py
- kind: doc
  target: adr-009-scoreboard-objective
- kind: doc
  target: exp-019-gemma4-12b-drives-steward
- kind: doc
  target: exp-046-theorem-prover-001
- kind: doc
  target: f-035-exp-044-contextual-retrieval-ceiling
---
> **AUDIT NOTE (2026-07-13, SEC-6) — the marker trust boundary.** The runtime
> backstop keys on the env var `LAB_AGENT_CONTAINERIZED=1`. This is a SOLID
> control against the threat it targets — the untrusted *model* runs inside the
> loop and never sets host env before the pre-check, so it cannot forge the
> marker to escape containerization. It is trivially settable by a TRUSTED local
> owner (that is the intentional `allow_uncontainerized` opt-out). So the marker
> defends against a misaligned model, NOT against a malicious operator on their
> own box — which is the correct and intended boundary. Documented so the
> env-bool is not mistaken for a defense against a privileged local adversary.


# ADR-039: agents MUST always be containerized

Date: 2026-06-20
Status: accepted (invariant). Enforced at the runtime boundary (`run_agent`
refuses an uncontainerized tool surface) AND at dispatch time. A 2026-07-09
audit found the original text overstated enforcement (claimed a pre-commit hook
and a compliance test that were never written, "no exceptions" absolutism a
lexical gate cannot deliver, and a `dispatch()` that gated but did not
containerize); those gaps were closed the same day. See "Enforcement status".
One intentional caveat remains: a trusted local owner can opt out on their own
box — the guarantee is against the untrusted model, not the machine's owner.

## Context

Today's audit (2026-06-20) of the lab's agent tool surface surfaced 19
MCP-server tools in `lab.agent.tools.*`, several with arbitrary-exec
potential:

- `shell_exec` — `bash -c <command>` with a 30s timeout, `cwd=/workspace`
- `python_eval` — arbitrary Python bytecode
- `fs_write` — workspace file writes
- `fs_read` — workspace file reads (but symlinks not followed for the
  workspace-prefix check, so an attacker-controlled symlink under
  `/workspace` could exfiltrate)

`WORKSPACE_ROOT = "/workspace"` is a placeholder string — on the actual
m-box, **no `/workspace` directory exists** and **no container/gVisor/
Firejail isolation is configured**. If a body in `lab.bodies.*` had wired
these tools to a model and dispatched, the tools would have run as the
user `m` with full filesystem access to `/data`, `/home/user`, `/run`,
`/etc` (read), and arbitrary network egress.

The currently-running experiments (EXP-046, F-035 probe, exp043b) do
NOT use these tools — they are pure text-in/text-out completions calling
`lab_completion` and parsing the response. So no actual breach has
occurred. **But the gap exists, and the next person who writes a body
will not see the gap from the body's perspective.**

## Decision

**Agents MUST always be containerized.** The model is treated as untrusted
code. Enforcement is two-layer: the dispatch gate refuses a spec-less agent
script, and — the backstop that makes this real rather than convention —
`run_agent` itself refuses a tool surface at runtime unless it is inside the
approved container. An accidental or grep-evading uncontainerized agent cannot
run. This is not a claim of kernel-level unbypassability against the machine's
own trusted owner (who can opt out explicitly); see "Enforcement status".

"Agent" in this context means any process that gives a language model
access to one or more tools — i.e. any code path that calls
`lab.platform.agent_runtime.run_agent(...)` with a non-empty tools list,
or any equivalent that lets a model trigger tool execution.

"Containerized" means at minimum:

1. The process runs inside an explicit isolation boundary — Podman /
   Docker rootless container, Firejail jail, gVisor sandbox, or Linux
   namespace+seccomp wrapper. `chroot` alone is not sufficient.
2. The container's filesystem mounts are read-only by default. Writable
   mounts are an opt-in, named explicitly in the dispatch config, and
   limited to a per-run tmpfs / scratch volume that is destroyed at
   container exit.
3. Network is denied by default. Egress is an opt-in, named explicitly,
   and restricted to a host allowlist (initially: LiteLLM proxy at
   `127.0.0.1:4000` only; opt-in expansion for specific experiments via
   a documented allowlist).
4. The container runs as a non-root, non-`m` UID/GID. No access to the
   real user's `/home/user`, `~/.ssh`, `~/.gnupg`, secrets, etc.

This invariant applies to ALL agents:

- Experimental sweeps that wire tools to a model
- Production deployable agents (the "deployable" axis of ADR-009)
- One-off scripts that spawn an agent for any reason
- CI/dev/test fixtures that exercise the agent runtime

The "trust" model is: the model itself is treated as untrusted code.
Even if today's models are well-behaved, a future model with adversarial
prompting, a model with hallucinated tool calls, or a model with
emergent unsafe behavior must be contained.

## Enforcement status

An independent audit (2026-07-09) found the invariant was documented but
overstated: real on the dispatch happy path, bypassable elsewhere, with a
pre-commit hook and compliance test claimed-but-never-built. Those gaps were
then closed the same day. Current state:

**The dispatch happy path (unchanged, works):** `~/scripts/lab-dispatch` (bash)
greps the target script for `run_agent(` / `lab.platform.agent_runtime` /
dangerous `lab.agent.tools.*` imports and refuses unless a valid
`# CONTAINER_SPEC:` marker is present, then routes through
`scripts/lab_container_run.py` → `container_runner.build_podman_cmd()` — a real
gVisor (`runsc`) sandbox: readonly repo mount, writable analysis mount only,
network default-deny on the lab bridge, `cap-drop ALL`, non-root UID, resource
caps, pinned image-digest check. EXP-024's sweeps and the deployed
`steward-daily` run both go through it.

**Gaps closed 2026-07-09 (the four the audit named):**
1. **Runtime self-check (closes "no self-isolation" + the two bypasses below).**
   `run_agent()` now refuses at its own entry point: given a non-empty tool
   surface, it raises `ContainerizationError` unless the process is inside the
   approved container (`container_runner` injects `LAB_AGENT_CONTAINERIZED=1` at
   the single `build_podman_cmd` chokepoint) or the caller passes an explicit,
   audited `allow_uncontainerized=True`. This is defense-in-depth *beneath* the
   dispatch grep.
2. **`dispatch()` now routes to the container.** The Python
   `lab.platform.dispatch.dispatch()` detects an agent surface and enqueues the
   `lab_container_run.py` command (spec + `--env-from-file`), at parity with the
   bash wrapper — it no longer hands a bare `[python, script]` to `pueue add`.
3. **Raw `pueue add -- python script.py` / direct `python script.py` no longer
   yields an uncontainerized agent** — the runtime self-check (#1) fires
   regardless of how the process was launched.
4. **Grep-evading indirection** (aliasing `run_agent`, `getattr`, a renamed
   wrapper) still defeats the *dispatch-time* lexical gate, but the *runtime*
   self-check (#1) catches it anyway, because it triggers on the actual
   `run_agent` call, not on source text.

**Artifacts now built (were claimed-but-missing):**
- Pre-commit hook `adr039-containerization` (`.pre-commit-config.yaml` →
  `scripts/lint_adr039_containerization.py`): refuses a commit that adds a
  `scripts/*.py` agent surface without a valid container spec. Opt out for
  meta/lint scripts with `# ADR039_EXEMPT`.
- Compliance test `tests/unit/security/test_adr039_containerization.py` (in
  `tests/unit` so the `just test` gate runs it): asserts the runtime refuses
  uncontainerized, honors the opt-out, permits inside the container, and that
  `build_podman_cmd` injects the marker + the dispatch gate refuses a spec-less
  script.

**Remaining honest caveat (by design, not a gap):** the marker is an env var and
`allow_uncontainerized=True` is a parameter — a *trusted local owner* can set
either and run uncontainerized on their own box. That is intentional and out of
scope. The threat model is the **untrusted model**, which never runs before the
self-check and cannot set host env or pass the opt-out. The guarantee is: no
*accidental* uncontainerized agent, and no model-driven escape of the gate — not
a jail against the machine's owner.

## Consequences

### Mandatory

- `lab.platform.dispatch.dispatch()` and the `~/scripts/lab-dispatch`
  wrapper MUST refuse any script that imports
  `lab.platform.agent_runtime.run_agent` (or constructs an equivalent
  tool-exposed loop) unless the script declares a `container_id:` field
  pointing to a verified container spec.
- A container spec file (e.g.
  `conf/agents/<spec>.yaml`) MUST declare: image hash (pinned), readonly
  mounts, scratch mounts (size cap), allowed egress hosts, UID/GID,
  resource limits (memory cap, CPU shares, pids cap).
- **[BUILT 2026-07-09]** Pre-commit hook `adr039-containerization` refuses any
  commit adding a `scripts/*.py` agent surface without a valid container spec
  (`scripts/lint_adr039_containerization.py`; `# ADR039_EXEMPT` opt-out for
  meta/lint scripts). Originally claimed as done but never written; now real.
- A new MCP-server tool that wants to be reachable from a model MUST
  declare its `side_effect` class (ADR-013) AND name a default isolation
  posture (run inside the container that hosts it; cannot escape).

### Allowed (clarification)

- Plain Python scripts that call `lab_completion(...)` with text
  input/output and parse the response in Python — these are NOT agents
  in the sense of this ADR (the model has no tool surface). They run as
  the lab user without containerization. EXP-046 / F-035 probe /
  exp043b are examples.
- The verifier-stack functions (`lean_check`, `z3_solve`, `sympy_eval`,
  `hypothesis_check`) called directly from Python (not exposed to the
  model as MCP tools) — they already use `tempfile.TemporaryDirectory`
  + subprocess isolation. Continued use is allowed in non-agent scripts.

### Migration

- The **bash dispatch gate + container routing** landed with this ADR (verified
  in the 2026-07-09 audit). The **pre-commit hook, the compliance test, the
  runtime self-check, and `dispatch()` container-routing** did NOT land with the
  original ADR (which nonetheless claimed the hook + test were done); all four
  were **built 2026-07-09** after the audit. The compliance test lives at
  `tests/unit/security/` (not the originally-claimed `tests/integration/`) so the
  standard `just test` gate runs it.
- **First production agent deployed 2026-07-09**: the read-only `lab-steward`
  (EXP-024) runs daily via `scripts/steward_daily_run.sh` → `lab_container_run`
  → the gVisor sandbox, exercising this happy path in production. It has a tool
  surface (read-only tools), so it is containerized per this ADR rather than
  treated as a plain `lab_completion` script.

### Cost

- Containerization adds ~200-500 ms per agent invocation (container
  cold start). Acceptable.
- Pinning image hashes + maintaining a registry of agent containers
  adds ops overhead. Track in roadmap.
- The first body (EXP-019 class) that wants a tool surface will need a
  container spec authored before dispatch. This is the right friction.

## Alternatives considered

### A. Trust the model

Rejected. The audit was prompted by exactly this reasoning being
implicit in the current code (tools exist, no container, the model
"hasn't done anything bad yet"). Future models, adversarial prompts,
prompt injection from KB content, and emergent unsafe behavior all
make this unsafe.

### B. Allowlist-based path filtering inside fs_write/shell_exec

Rejected. Lexical path checks can be bypassed via symlinks,
race-conditions on parent directories, or tools the agent can use to
modify its own enforcement (e.g. `os.environ` patches in Python). The
correct answer is to put the agent inside a sandbox that cannot reach
the things it should not reach, not to ask each tool to police itself.

### C. Per-tool side_effect gates as the only line of defense

Rejected. ADR-013's `side_effect` classification (read / external_read /
write_local / irreversible / require_approval) is a useful policy
layer, but it operates at the tool entry point. A `shell_exec` tool
that's declared `external_read` is still able to delete files via
`bash -c 'rm -rf $HOME'`. Trust starts at the container boundary.

## Status

`accepted` (invariant). The direction is firm: agents get contained, the model
is untrusted. As of 2026-07-09 the four enforcement gaps the audit named are
closed — the decisive one being the `run_agent` runtime self-check, which makes
containment hold no matter how the process is launched. The one remaining
caveat is intentional and out of scope: a trusted local owner can opt out on
their own machine. Future ADRs that weaken the direction MUST explicitly
supersede this one; work that hardens enforcement further (e.g. a self-isolating
runtime backend) strengthens it and needs no supersession.
