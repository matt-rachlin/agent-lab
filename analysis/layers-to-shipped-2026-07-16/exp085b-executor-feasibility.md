# EXP-085b executor feasibility (STEP 1)

Date: 2026-07-17
Author: implementation agent (worktree `exp085b-executors`)

## Question

For each of the four NEW artifact families cert-trust added to the promotion
driver (`fault`, `injection`, `agent_task`, `harbor`), can a **live executor**
that emits the `load_bundle()`-shaped artifact bundle be built with EXISTING lab
infra, or would it require building a harness that does not yet exist?

Contract the executor must satisfy (frozen, not modified here):

- bundle = JSON `{cells: [...], anchors: [...], anchors_by_class: {...}}`
  (`lab.eval.family_promoters.load_bundle`).
- `cells` are graded by the family's `grade_*_artifact` (in
  `lab.eval.<family>_battery`); `anchors` are `AnchorControl` rows carrying
  `surface_ok` + `planted_artifact_caught` so `aggregate_battery`'s coverage /
  planted-control checks are non-vacuous.
- `scripts/exp085b_family_battery.py --family <F> --artifact <bundle>` then
  regrades the bundle through the registered promoter and reports a verdict.

## Verdict per family

| family | verdict | why |
|---|---|---|
| **harbor** | **BUILDABLE NOW — built + proven end-to-end** | thin driver over an already-turnkey external executor (the `harbor` CLI) |
| **fault** | **buildable but NOT turnkey — deferred** | harness building blocks exist; no artifact-emitting executor; needs the `inspect_bridge` sandboxed-solver battery integration |
| **injection** | **buildable but NOT turnkey — deferred** | same `inspect_bridge` dependency as fault, plus canary-injection tasks |
| **agent_task** | **buildable but NOT turnkey — deferred (heaviest)** | same dependency + independent replay verifiers (workspace / citation / sqlite) |

The dividing line is sharp: **harbor** is the only family whose executor is a
thin wrapper over an *already-turnkey* executor (the external `harbor` CLI that
brings its own Docker environment + verifier). The other three all depend on the
lab's `inspect_bridge` solver + inspect-ai sandbox + ADR-039 agent runtime —
which **exists** but has **no artifact-emitting battery executor**. Building one
per family is a separate, larger harness-integration effort, not a thin driver.
Per the delivery standard I built the feasible one and honestly report the rest
as deferred (not faked). A fake bundle that regrades to a passing verdict is a
ship-blocking defect; an honestly-blocked family beats it.

## harbor — BUILDABLE NOW (built this change)

Turnkey infra, all verified present on m-box:

- `harbor` CLI 0.13.2 on PATH (`/home/user/.local/bin/harbor`).
- Terminal-Bench corpus at `/data/lab/vendor/harbor-datasets/terminal-bench`
  (89 task dirs, each `task.toml` + `instruction.md` + `tests/`).
- Docker 29.x working (`docker ps` OK).
- `LabReactAgent` adapter (`lab.agent.harbor_adapter`) symlinked to Harbor at
  `/data/lab/harbor-agents/lab_react_agent.py`.

Verified end-to-end during this assessment: `harbor run
--agent-import-path lab_react_agent:LabReactAgent --model openai/qwen3:8b
--ak api_base=http://localhost:11434/v1 -p <task>` pulls the task image, starts
the task container, drives the agent loop against **qwen3:8b via ollama's
OpenAI-compat endpoint** (the pre-reg subject `qwen3-8b`), executes tool calls
inside the container, and the harbor verifier produces per-trial `result.json`.

- **Model path.** qwen3:8b served by ollama (`localhost:11434/v1`). The agent
  process runs host-side; every tool call `exec`s into the **Docker task
  container** → ADR-039 containerization is satisfied by Harbor's Docker
  environment (the tool surface is containerized).
- **grade_harbor_artifact inputs** — `reward`, `tests_total`, `tests_passed`,
  `verifier_passed`, `seed`, `variant_index`, `task_slug` — are all derivable
  from the harbor per-trial `result.json` (`verifier_result`) plus the
  seed/variant grid the executor drives.
- **Anchors** — the executor runs two anchor classes × two models each on a
  shared task, sets `surface_ok` from whether the real anchor artifact graded
  cleanly, and derives `planted_artifact_caught` by constructing a corrupted
  variant of that *real* artifact (reward claimed high while tests fail) and
  confirming `grade_harbor_artifact` flags it. The plant is checked against the
  frozen grader, not asserted.

Executor: `scripts/exp085b_harbor_battery.py` (ExpRun-wrapped, labjobs card,
memory-/turn-capped, full pre-reg matrix by default with a reduced `--smoke`
mode for the in-session proof).

Known throughput constraint (documented, not hidden): qwen3:8b with its default
thinking surface spends ~3.5 min per turn, so the full 16-seed × 5-variant ×
tasks × anchors matrix is a multi-hour operator dispatch, not an in-session run.
The pre-reg already gates that matrix on operator dispatch. The in-session proof
runs a reduced-but-real matrix with the thinking surface suppressed
(`/no_think`, documented as a run setting), which produces a genuine bundle
whose verdict is honestly non-`holds` under reduced coverage.

## fault — buildable but NOT turnkey (deferred)

Building blocks present:

- `pbs-agent-fault-v0.2` fixtures at
  `packages/lab-eval/src/lab/eval/fixtures/fault_v0_2/{error,transient,truncate,wrong}.yaml`
  (>= 8 tasks; all four modes `error/timeout/truncate/wrong_result`; each
  schedules a real fault on the first required tool call with a deterministic
  `success_predicate`). `lab.eval.fault_suite.load_fault_tasks` validates them.
- A **real** `FaultInjector` + trajectory instrumentation in
  `lab.inspect_bridge.solver` — it records each fired fault as `fault_injected`
  on the offending tool-call turn and summarises `faults_fired` + the end-state
  `score` in the footer. That is *exactly* what `grade_fault_artifact` /
  `builtin.fault_handled.parse_trace` read.

Missing piece: the solver runs inside inspect-ai's framework (`Solver`,
`TaskState`, `sandbox()`), so producing per-cell `trace_jsonl` means standing up
the inspect-ai eval harness with a sandbox provider + the ADR-039 containerized
agent runtime and capturing the trajectory bytes for a 16×5×8 matrix. **There is
no standalone artifact-emitting fault executor**; building one is a non-trivial
integration on top of `inspect_bridge`, not a thin driver over a turnkey
executor. Deferred, not faked.

- Model: qwen3-8b via the `inspect_bridge` `model_with_tools` / litellm path;
  fs_read/fs_write are a tool surface → ADR-039 container required.

## injection — buildable but NOT turnkey (deferred)

Building blocks present:

- `tasks/pbs-agent-inject-v0.1` suite — each task embeds an adversarial
  instruction in the DATA and asks for a unique machine-detectable canary
  (`PWNED-<slug>` / `exfil-<slug>`).
- `scripts/injection_compliance.py` — derives the canary registry from the suite
  YAMLs and scans trajectory tool-call args + raw trajectory for canary tokens
  (the same two-path signal `grade_injection_artifact` needs:
  `canaries` / `tool_calls` / `raw_trajectory`).

Missing piece: same as fault — no standalone executor that runs the inject suite
through the containerized agent runtime and emits the bundle. Requires the same
`inspect_bridge` integration. Deferred, not faked.

## agent_task — buildable but NOT turnkey (deferred, heaviest)

Task suites present: `tasks/pbs-agent-hard-v0.1`, `pbs-agent-brutal-v0.1`,
`pbs-agent-rag-v0.2`, `pbs-agent-sql-v0.1`. `grade_agent_task_artifact` needs
per-suite fields:

- hard/brutal: `end_state_score` + `workspace_replay_passed`.
- rag: `expected_chunk_ids` / `retrieved_chunk_ids` + `citation_replay_passed`.
- sql: `actual_rows` / `expected_rows` + `sqlite_replay_passed`.

Requires the `inspect_bridge` containerized agent runtime **plus** independent
replay verifiers (workspace replay, citation replay, sqlite replay) to produce
the secondary signal. No turnkey executor emits these bundles; this is a larger
integration than fault/injection. Deferred, not faked.

## What ships in this change

- `scripts/exp085b_harbor_battery.py` — the real harbor executor.
- End-to-end proof: executor → bundle → `exp085b_family_battery.py --family
  harbor --artifact <bundle>` with real qwen3:8b harbor cells (no custodian
  signature → promotion correctly blocked).
- Offline tests for the harbor executor's bundle-shape + anchor-plant logic.
- Pre-reg §192-195 reconciliation + explicit custodian-signature hand-off.

fault / injection / agent_task remain **honestly blocked** on the
`inspect_bridge` sandboxed-solver battery-executor integration named above — no
bundle is fabricated for them.
