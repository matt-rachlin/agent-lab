# Heddle · operate (substrate) — gap to SHIPPED

Scope is Decision H: Heddle's substrate and full execution parity, not a final operator UI. The governing plan explicitly excludes the final interface and fixes the substrate exit criteria used below (`docs/plans/plan-layers-to-shipped-2026-07-16.md:109-115`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:313-324`). Decision O keeps the failed general orchestrator killed, and Decision K keeps the per-agent KB in the later Bundle campaign (`docs/plans/plan-layers-to-shipped-2026-07-16.md:116-126`).

## 1. Current contract

- **Event backbone.** `Event` is a frozen envelope with a fixed vocabulary, request hashes, and a raw JSON payload; `EventStore.append_event` serializes writers per run, assigns gap-free sequence numbers, commits Postgres first, and only then publishes to Valkey (`packages/lab-heddle/src/lab/heddle/runs/events.py:1-14`, `packages/lab-heddle/src/lab/heddle/runs/events.py:90-144`, `packages/lab-heddle/src/lab/heddle/runs/store.py:205-257`). Replay and projection are the durable/read interface; Valkey is explicitly the live, fail-soft layer (`packages/lab-heddle/src/lab/heddle/runs/store.py:1-11`, `packages/lab-heddle/src/lab/heddle/runs/bus.py:87-107`). This implements most of ADR-062's Postgres-truth, post-commit-fanout, replayable CQRS design (`docs/adr/ADR-062-loom-event-sourced-backbone.md:37-60`).

- **Native Heddle workers.** `AgentSpec` currently carries `name`, `system_prompt`, `tools`, `model_id`, `confirm_tools`, and `max_turns`; it is not the complete seven-field ADR-063 callable contract (`packages/lab-heddle/src/lab/heddle/runs/worker.py:95-160`, `docs/adr/ADR-063-loom-callable-agent-contract.md:38-46`). `run_worker` accepts a `Steering`, drains at turn and tool-call boundaries, applies edits before hooks/confirmation/dispatch, defaults unattended confirmation to deny, and performs the declared-tool check after any edit (`packages/lab-heddle/src/lab/heddle/runs/worker.py:545-576`, `packages/lab-heddle/src/lab/heddle/runs/worker.py:1032-1063`, `packages/lab-heddle/src/lab/heddle/runs/worker.py:1091-1155`). Regression tests already prove that a native edit cannot bypass confirmation or declared-tool authorization (`packages/lab-heddle/tests/test_steering_effects.py:230-287`).

- **Control protocol.** The public command vocabulary is `pause`, `resume`, `inject`, `interrupt`, `approve`, `deny`, `query`, `edit`, `set_model`, and `kill_subtree`; commands go through `CommandHandler`, policy/signature checks, and command-to-fact translation before `Steering` folds allowed effects into worker state (`packages/lab-heddle/src/lab/heddle/runs/commands.py:1-20`, `packages/lab-heddle/src/lab/heddle/runs/commands.py:97-110`, `packages/lab-heddle/src/lab/heddle/runs/commands.py:264-375`, `packages/lab-heddle/src/lab/heddle/runs/commands.py:480-524`). This is the ADR-064 rule that injection remains untrusted input upstream of the tool/spend gate (`docs/adr/ADR-064-loom-control-plane-protocol.md:35-67`).

- **Approval broker.** `run_agent` resolves `require_approval` through an approver callback before dispatch and otherwise defaults to `deny_approver`; `BrokerApprover` can persist a pending row, wait for a human decision, and returns false on insertion failure or timeout (`packages/lab-platform/src/lab/platform/agent_runtime.py:348-420`, `packages/lab-platform/src/lab/platform/approvals.py:51-83`, `packages/lab-platform/src/lab/platform/approvals.py:124-164`). The database grants the container role INSERT/SELECT but withholds UPDATE, so an agent cannot resolve its own request (`packages/lab-core/src/lab/migrations/021_approval_requests.sql:46-57`). The broker is opt-in through `HEDDLE_APPROVALS=1`, not an automatically wired dispatch invariant (`packages/lab-platform/src/lab/platform/approvals.py:51-73`).

- **Lab-body bridge.** `CallableAgentSpec` currently contains an entrypoint, verification posture, adapters, tools, and description, while omitting `system_prompt`, `model_id`, `tier`, and `container_spec` from ADR-063 (`packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py:230-267`, `docs/adr/ADR-063-loom-callable-agent-contract.md:43-46`). The adapter table exposes exactly `critic`, `coder`, `steward`, and `drafter`; `build_from_lab` returns only the intersection of that table and the body posture map (`packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py:338-417`). The authoritative body registry discovers every non-underscore body directory and fails on missing or stale declarations; the live inventory records 41 active bodies (`packages/lab-bodies/src/lab/bodies/registry.py:83-100`, `packages/lab-bodies/src/lab/bodies/registry.py:145-212`, `analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:5-13`).

- **Bridged control and telemetry.** A bridged body receives live action events from the post-audit action sink, but not raw LLM turns or live tool observations; observations are reconstructed from the final result (`packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py:9-25`). Bridged control presently accepts only interrupt, matching kill-subtree, and query; pause/resume/inject/approve/deny/edit/set-model are explicitly denied because `run_agent` has no general mid-run yield seam (`packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py:41-77`, `packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py:424-455`). The current relay maps a run-local interrupt onto a box-global kill switch, then conditionally clears only its own reason (`packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py:466-532`).

- **Headless pipelines.** `PipelineSpec` is a frozen, versioned, typed-IO workflow declaration with agents, models, resources, and a trust ceiling; four modules register context-package, code-review, survey, and deep-research pipelines and eval suites (`packages/lab-heddle/src/lab/heddle/runs/pipeline.py:173-194`, `packages/lab-heddle/src/lab/heddle/runs/pipelines/__init__.py:1-30`). `run_pipeline` validates input/output, emits a parent run, executes a hand-scripted recipe, persists artifacts, and returns status/cost/run/trust (`packages/lab-heddle/src/lab/heddle/runs/pipeline_run.py:101-197`). It accepts a bus but creates no `Steering`; child workers are invoked without one, despite the module and ADR claiming a headless run is steerable (`packages/lab-heddle/src/lab/heddle/runs/pipeline_run.py:1-9`, `packages/lab-heddle/src/lab/heddle/runs/pipeline.py:315-363`, `docs/adr/ADR-065-loom-pipeline-container-mode.md:47-58`).

- **Pipeline evaluation.** `run_eval` runs each frozen case across seeds, computes bootstrap intervals and pass^k, and grades gates into a verdict (`packages/lab-heddle/src/lab/heddle/runs/eval.py:807-918`). The CLI labels stub mode non-certification-grade but currently prints the returned report and exits successfully whenever its verdict is `CERTIFIED` (`packages/lab-heddle/src/lab/heddle/cli.py:846-869`, `packages/lab-heddle/src/lab/heddle/cli.py:925-984`). The roadmap accurately records that `context-package-gen` has only a stub certification and that the live spend job remains pending (`docs/roadmap-2026-07.md:128-143`).

The inventory is therefore useful but stale in two material places: it calls the event backbone append-only/SHIPPED even though the live DDL does not enforce immutability, and it describes the approval broker as shipped even though the contemporaneous build log leaves container-dispatch promotion as the next task (`analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:35-40`, `packages/lab-heddle/src/lab/heddle/runs/store.py:37-53`, `docs/log/2026-07-14.md:524-527`).

## 2. The SHIPPED bar for this layer

The universal bar requires a complete public contract, mechanical rather than opt-in invariant enforcement, real-path tests, no known correctness bug, adequate promised-case coverage, a real certification artifact where trust claims apply, and contract-level documentation (`docs/plans/plan-layers-to-shipped-2026-07-16.md:53-74`). For Heddle substrate specifically:

1. The event backbone, control protocol, and approval broker are complete and mechanically enforced; steering cannot bypass the tool-permission gate and approvals fail closed (`docs/plans/plan-layers-to-shipped-2026-07-16.md:313-317`).
2. `run_agent` exposes a general yield/resume protocol through which bridged bodies honor the full pause/resume/inject/edit/kill set, rather than the current subset (`docs/plans/plan-layers-to-shipped-2026-07-16.md:316-318`). Because the public command enum also includes interrupt, approve/deny, query, and set-model, unsupported verbs must remain explicit rejections unless the contract is deliberately narrowed; silent or fact-only acceptance is not parity (`packages/lab-heddle/src/lab/heddle/runs/commands.py:97-110`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:57-64`).
3. Every active body is bridged and callable, and every callable carries all seven ADR-063 fields: `name`, `system_prompt`, `tools`, `model_id`, `tier`, `verification_posture`, and `container_spec` (`docs/plans/plan-layers-to-shipped-2026-07-16.md:318-319`, `docs/adr/ADR-063-loom-callable-agent-contract.md:38-46`).
4. Headless pipeline certification runs on the real model/container/DB path for the pending spend job, and pipeline-calls-pipeline is either delivered or deferred to a named successor now that EXP-072 is a killed gate (`docs/plans/plan-layers-to-shipped-2026-07-16.md:319-324`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:116-120`).
5. No UI completion or visual-authoring work is part of this exit; the current web application remains a directional prototype on a separate design track (`docs/plans/plan-layers-to-shipped-2026-07-16.md:109-115`, `docs/charter.md:204-216`).

## 3. Gap list

`blocks` below means “this gap must be closed before the named successor gap/layer can be closed,” matching the governing schema's precedence meaning (`docs/plans/plan-layers-to-shipped-2026-07-16.md:144-153`).

### HEDDLE-01

`{id: HEDDLE-01, title: Enforce the durable fact boundary, class: enforcement, size: M (2-3 code-loop rounds), executor: claude}`

- **Evidence.** ADR-062 requires immutable, typed events, restricts fact appends to runtime/workers, and makes Postgres append-only truth (`docs/adr/ADR-062-loom-event-sourced-backbone.md:39-56`). The Python envelope is frozen, but `source` is an unrestricted string and `payload` is a raw dictionary; the code explicitly says payloads are never validated on append (`packages/lab-heddle/src/lab/heddle/runs/events.py:90-108`, `packages/lab-heddle/src/lab/heddle/runs/events.py:147-164`). The database DDL contains a table, PK, and indexes but no UPDATE/DELETE prohibition or writer-role restriction, while the public append method accepts any constructed `Event` (`packages/lab-heddle/src/lab/heddle/runs/store.py:37-53`, `packages/lab-heddle/src/lab/heddle/runs/store.py:217-257`). Therefore “append-only” is presently a convention at the owner connection, not a mechanically enforced durable invariant.
- **Risk.** A compromised or accidental writer can mutate/delete history or insert malformed/forged-source facts, invalidating replay, approvals, command audit, and every certification that treats the log as truth.
- **Blocks.** `HEDDLE-12`; Trust Spine certification consumption.

### HEDDLE-02

`{id: HEDDLE-02, title: Make command ingress fail-secure by default, class: enforcement, size: M (2 code-loop rounds), executor: claude}`

- **Evidence.** ADR-064 requires split observe/control authority and says every injected command remains untrusted through the handler (`docs/adr/ADR-064-loom-control-plane-protocol.md:37-67`). The handler does verify signatures when configured and fails closed if a required trust store is absent (`packages/lab-heddle/src/lab/heddle/runs/commands.py:264-300`), but `Policy` defaults to allow with no token and no signature, `active_policy` selects that open default when no file is set, and the command module leaves loopback/AUTH as a deployment requirement rather than a startup assertion (`packages/lab-heddle/src/lab/heddle/runs/policy.py:123-149`, `packages/lab-heddle/src/lab/heddle/runs/policy.py:250-285`, `packages/lab-heddle/src/lab/heddle/runs/commands.py:61-69`). The bus defaults to loopback but permits a passwordless configured URL (`packages/lab-heddle/src/lab/heddle/runs/bus.py:47-84`).
- **Risk.** A deployment typo or exposed Valkey can turn raw `XADD` access into accepted steering, approvals, model changes, or subtree kills without a cryptographic/control-token boundary.
- **Blocks.** `HEDDLE-04`, `HEDDLE-08`, `HEDDLE-09`, `HEDDLE-12`.

### HEDDLE-03

`{id: HEDDLE-03, title: Fix REST inject's fact/effect split, class: correctness, size: S (1 code-loop round), executor: codex}`

- **Evidence.** REST converts its convenience `message` field to payload key `text`; the command handler correctly emits that text as a fact, but `Steering._apply` queues only payload key `message` for delivery to the model (`packages/lab-heddle/src/lab/heddle/server/rest.py:214-225`, `packages/lab-heddle/src/lab/heddle/runs/commands.py:313-318`, `packages/lab-heddle/src/lab/heddle/runs/commands.py:499-508`). The existing regression test checks only the handler fact, not the worker-consumed injection, so it passes while the live GUI path injects an empty string (`packages/lab-heddle/tests/test_commands.py:102-111`).
- **Risk.** The audit log says a steer happened while the controlled run receives no content, violating command receipt semantics and making operators trust a false success.
- **Blocks.** `HEDDLE-09`, `HEDDLE-12`.

### HEDDLE-04

`{id: HEDDLE-04, title: Promote the approval broker into the container dispatch path, class: contract-completion, size: M (3 code-loop rounds), executor: claude}`

- **Evidence.** The broker itself denies on insert failure/timeout and prevents agent-role self-resolution (`packages/lab-platform/src/lab/platform/approvals.py:75-83`, `packages/lab-platform/src/lab/platform/approvals.py:124-164`, `packages/lab-core/src/lab/migrations/021_approval_requests.sql:46-57`). Activation nevertheless depends on the ambient `HEDDLE_APPROVALS` variable (`packages/lab-platform/src/lab/platform/agent_runtime.py:348-364`, `packages/lab-platform/src/lab/platform/approvals.py:51-73`). The build log explicitly says the remaining promotion is to pass that setting and a scoped resolver path into real container dispatch (`docs/log/2026-07-14.md:524-527`).
- **Risk.** A deployed `require_approval` tool silently uses default denial instead of reaching a human, or an ad hoc environment arrangement uses an overprivileged DSN; either makes the advertised approval broker incomplete.
- **Blocks.** `HEDDLE-08`, `HEDDLE-12`; Runtime Spine re-verification.

### HEDDLE-05

`{id: HEDDLE-05, title: Add a general run_agent YIELD/RESUME control port, class: contract-completion, size: L (5-7 code-loop rounds), executor: claude}`

- **Evidence.** `run_agent` has no control/yield argument; it checks only the global kill/budget state once per turn and dispatches each tool directly through `_execute_tool` (`packages/lab-platform/src/lab/platform/agent_runtime.py:480-532`, `packages/lab-platform/src/lab/platform/agent_runtime.py:554-647`). Consequently the bridge rejects pause/resume/inject/approve/deny/edit/set-model and maps run-local interrupt onto a box-global kill (`packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py:61-73`, `packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py:424-455`). The governing exit criterion expressly requires a general yield/resume protocol with full pause/resume/inject/edit/kill support (`docs/plans/plan-layers-to-shipped-2026-07-16.md:316-318`).
- **Required contract.** Define a platform-owned, Heddle-agnostic control port with deterministic yields before each model call and before every tool authorization/dispatch; resume effects must include pause/resume, attributed message injection, edited action, targeted interrupt/kill, approval resolution, and (if retained in the public enum) model override. Edits and injections remain data upstream of `_execute_tool`; no resume token may encode an “already authorized” tool decision (`docs/adr/ADR-064-loom-control-plane-protocol.md:53-67`, `packages/lab-platform/src/lab/platform/agent_runtime.py:367-420`).
- **Risk.** A badly placed edit/approval seam can bypass ADR-013 authorization; a global-kill implementation can stop unrelated runs; a blocked yield can deadlock a container or spend another model turn after pause/kill.
- **Blocks.** `HEDDLE-06`, `HEDDLE-08`, `HEDDLE-09`, `HEDDLE-12`; **Runtime Spine layer re-verification**. This is the explicit Runtime Spine file/semantic collision.

### HEDDLE-06

`{id: HEDDLE-06, title: Complete bridged-body event and control parity, class: coverage, size: M (3-4 code-loop rounds), executor: claude}`

- **Evidence.** ADR-063's amendment records raw `LLMRequested`/`LLMResponded` parity as a known partial (`docs/adr/ADR-063-loom-callable-agent-contract.md:53-66`). The current bridge sees audited actions but reconstructs observations only after the body returns and never sees raw turns (`packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py:16-25`). Its current policy denies seven public command kinds (`packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py:424-455`).
- **Risk.** Native and bridged runs with the same public label expose different replay, live-observation, and steering semantics; a reviewer cannot prove “one substrate” or diagnose a mid-run failure from the event log.
- **Blocks.** `HEDDLE-08`, `HEDDLE-12`.

### HEDDLE-07

`{id: HEDDLE-07, title: Complete and validate the seven-field callable-agent spec, class: contract-completion, size: M (2 code-loop rounds), executor: codex}`

- **Evidence.** ADR-063 fixes the declarative field set as `name`, `system_prompt`, `tools`, `model_id`, `tier`, `verification_posture`, and `container_spec` (`docs/adr/ADR-063-loom-callable-agent-contract.md:38-46`). `CallableAgentSpec` lacks four of those fields and substitutes bridge-specific adapter fields; the minimal native spec also lacks tier, posture, and container (`packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py:243-264`, `packages/lab-heddle/src/lab/heddle/runs/worker.py:104-138`).
- **Risk.** Heddle can call a body without knowing the execution tier, trust posture, or required sandbox, allowing trust laundering, wrong model routing, or host execution of a tool-bearing body.
- **Blocks.** `HEDDLE-08`, `HEDDLE-10`, `HEDDLE-12`; Bodies layer re-verification.

### HEDDLE-08

`{id: HEDDLE-08, title: Bridge and call every one of the 41 active bodies, class: coverage, size: L (10-14 code-loop rounds), executor: claude}`

- **Evidence.** The live registry is a fail-fast one-to-one map over body directories, and the inventory records 41 active bodies (`packages/lab-bodies/src/lab/bodies/registry.py:145-212`, `analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:5-13`). The bridge exposes four explicit adapters and deliberately refuses wildcard discovery (`packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py:338-417`). The inventory's concise conclusion is “four adapters and a reduced steering subset do not cover the 41-body portfolio” (`analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:78-82`).
- **Required coverage.** The parity gate must compare bridge names against `lab.bodies.registry.REGISTRY`, fail on every missing/stale descriptor, validate all seven ADR fields, resolve each entrypoint, validate input/result adapters, and exercise every body with a deterministic fixture in its declared container class; a live model/container canary is additionally required for each materially distinct tool/container family because stub-only coverage cannot certify the real route (`packages/lab-bodies/src/lab/bodies/registry.py:145-204`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:62-69`).
- **Risk.** A supposedly universal execution plane works only for selected text bodies, while action/media/formal/multi-agent bodies fail at import, adapter, container, or result serialization time.
- **Blocks.** `HEDDLE-12`; Bodies and Media Toolchain layer parity claims.

### HEDDLE-09

`{id: HEDDLE-09, title: Make headless pipeline runs actually steerable, class: correctness, size: M (3 code-loop rounds), executor: codex}`

- **Evidence.** ADR-065 requires each headless job to be fully observable and steerable on the same control plane (`docs/adr/ADR-065-loom-pipeline-container-mode.md:47-52`). `run_pipeline` accepts a bus but no policy/steering object, and `PipelineContext.run_child` invokes `run_worker` without steering (`packages/lab-heddle/src/lab/heddle/runs/pipeline_run.py:101-112`, `packages/lab-heddle/src/lab/heddle/runs/pipeline.py:315-363`). The module nevertheless claims exact steerability (`packages/lab-heddle/src/lab/heddle/runs/pipeline_run.py:1-9`).
- **Risk.** Operators see successful command facts against a batch job that neither pauses nor changes its active child, while kill/inject/edit may target the wrong run id or have no execution effect.
- **Blocks.** `HEDDLE-12`; Compositions pipeline certification.

### HEDDLE-10

`{id: HEDDLE-10, title: Route pipeline model work through the governed completion/spend path, class: enforcement, size: M (3-4 code-loop rounds), executor: claude}`

- **Evidence.** ADR-065 requires inherited authz, confirmation, hard budgets, and trust governance (`docs/adr/ADR-065-loom-pipeline-container-mode.md:53-61`). Heddle's worker and eval judge both carry explicit completion-gate exemptions and issue direct HTTP calls to LiteLLM (`packages/lab-heddle/src/lab/heddle/runs/worker.py:45-52`, `packages/lab-heddle/src/lab/heddle/runs/worker.py:420-445`, `packages/lab-heddle/src/lab/heddle/runs/eval.py:43-44`, `packages/lab-heddle/src/lab/heddle/runs/eval.py:427-479`). Pipeline accounting marks any non-stub/non-`StubLLM` child as cloud, estimates tokens from text, and charges no observed dollars (`packages/lab-heddle/src/lab/heddle/runs/pipeline.py:342-363`).
- **Risk.** A pipeline can bypass the canonical pre-call spend/tier gate, mislabel local work as cloud, undercount tokens/dollars, and mint an incorrect trust ceiling; its eventual “real-path” certificate would certify the wrong path.
- **Blocks.** `HEDDLE-11`, `HEDDLE-12`; **Execution Fabric and Trust Spine** completion-path ownership.

### HEDDLE-11

`{id: HEDDLE-11, title: Make pipeline certification fail closed and persist its evidence, class: correctness, size: M (2-3 code-loop rounds), executor: codex}`

- **Evidence.** `cross_family_note` labels a stub judge non-certification-grade and a same-family judge a violation, but `run_eval` does not feed that condition into `_grade` (`packages/lab-heddle/src/lab/heddle/runs/eval.py:584-611`, `packages/lab-heddle/src/lab/heddle/runs/eval.py:830-918`). A test explicitly expects a healthy stub suite to return `CERTIFIED`, contrary to the CLI's stated contract (`packages/lab-heddle/tests/test_eval.py:290-318`, `packages/lab-heddle/src/lab/heddle/cli.py:856-869`). The CLI prints the report and returns solely from the verdict; it does not persist the report as a certification artifact (`packages/lab-heddle/src/lab/heddle/cli.py:925-984`).
- **Required behavior.** Stub, missing-judge, same-family judge, insufficient seeds, incomplete cells, or missing provenance must be structurally unable to return `CERTIFIED`; a real report must persist frozen suite/version/model/container/run ids, per-cell trace/evidence links, gates, cost, and trust state. The persistence path must satisfy the repository's incremental `ExpRun` invariant for a multi-cell experiment (`CLAUDE.md:109-117`).
- **Risk.** The system can currently produce a green certification word for a smoke/stub run and lose its only report after terminal output, directly violating the universal certification bar.
- **Blocks.** `HEDDLE-12`; Trust Spine acceptance of pipeline claims.

### HEDDLE-12

`{id: HEDDLE-12, title: Run and record real-path Heddle pipeline certification, class: certification, size: M (2-5 code-loop rounds including failed-gate reruns), executor: human}`

- **Evidence.** The roadmap calls the existing `context-package-gen` result “stub-certified” and the live certification a pending spend job (`docs/roadmap-2026-07.md:128-138`). ADR-065 requires eval → gates → real-job-drive evidence for any deployable pipeline (`docs/adr/ADR-065-loom-pipeline-container-mode.md:59-61`), and the universal bar requires a real verification driver and recorded trust state (`docs/plans/plan-layers-to-shipped-2026-07-16.md:62-72`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:177-182`).
- **Required evidence.** After HEDDLE-01 through HEDDLE-11, run the frozen `context-package-gen` suite with at least the pre-registered seed count, a genuinely cross-family live judge, real model routing, the pipeline container, Postgres/Valkey, control/approval bypass attempts, and persisted per-cell traces; record the verdict, trust ceiling, cost, run ids, and exact commit. The other three advertised “deployable automators” must either receive the same real certificate or be reclassified as uncertified candidates, because the package currently calls all four deployable (`packages/lab-heddle/src/lab/heddle/runs/pipelines/__init__.py:1-8`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:68-74`).
- **Risk.** A premature SHIPPED label rests on a stub, an ungoverned direct-completion route, or a single happy-path job that does not exercise control and failure boundaries.
- **Blocks.** Heddle maturity flip; Bundle campaign opening.

### HEDDLE-13

`{id: HEDDLE-13, title: Replace the dead EXP-072 pipeline-nesting gate with an explicit successor disposition, class: cleanup, size: S (1 code-loop round), executor: claude}`

- **Evidence.** ADR-065 and the live `Recipe` protocol still defer pipeline-calls-pipeline behind the general orchestrator/EXP-072 (`docs/adr/ADR-065-loom-pipeline-container-mode.md:62-64`, `packages/lab-heddle/src/lab/heddle/runs/pipeline.py:220-230`, `docs/roadmap-2026-07.md:139-143`). Decision O records that EXP-072 failed and the general orchestrator stays killed (`docs/plans/plan-layers-to-shipped-2026-07-16.md:116-120`). The current deferral therefore has no live successor.
- **Required disposition.** Recommend **defer** acyclic pipeline-calls-pipeline to a named `Compositions / nested-pipeline evidence-envelope` successor after that layer's common evidence envelope ships; explicitly exclude peer/cyclic/general orchestration. This is not a license to rebuild the killed orchestrator (`analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:60-64`, `analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:81-83`).
- **Risk.** Leaving a killed EXP as the gate silently drops the capability forever or invites accidental resurrection of an empirically rejected general orchestrator.
- **Blocks.** Compositions disposition; Heddle maturity flip.

### HEDDLE-14

`{id: HEDDLE-14, title: Document the substrate-only SHIPPED boundary and correct governing references, class: cleanup, size: S (1 code-loop round), executor: codex}`

- **Evidence.** The universal bar requires a contract-level document stating SHIPPED and deliberate exclusions (`docs/plans/plan-layers-to-shipped-2026-07-16.md:70-74`). Package metadata currently describes Heddle as the unified platform plus GUI and cites ADR-070, although ADR-071 is the absorption decision; the inventory flags this exact mismatch (`packages/lab-heddle/pyproject.toml:1-4`, `analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:100-101`). The current charter correctly calls the web app a directional prototype, not the final interface (`docs/charter.md:204-216`).
- **Risk.** Future reviewers conflate substrate certification with UI completion, propagate the wrong ADR, or reopen excluded UI/general-orchestrator scope during maintenance.
- **Blocks.** Heddle maturity flip and campaign disposition table.

## 4. Pending-credit reconciliation

No listed unmerged branch closes a Heddle gap:

- `c3-batch-F` commit `05b80ddf48bead0feb106ac85fb84d486c1120f0` persists the authz ratchet in Postgres. It is adjacent to HEDDLE-05/HEDDLE-10 because the completed control port must preserve that authorization path, but its diff contains only migration 027, `authz.py`, and authz persistence tests; it does not add yield/resume, bridge parity, approval dispatch, or pipeline certification (commit `05b80ddf48bead0feb106ac85fb84d486c1120f0`). **Credit: none; sequence/semantic re-verification required before HEDDLE-05.**
- `c3-batch-D` commit `a2ac2678df52bd571cbf316cb89f035c92158d51` adds EXP-051 retrieval scaffolding and no Heddle/runtime files (commit `a2ac2678df52bd571cbf316cb89f035c92158d51`). **Credit: none.**
- `c3-batch-G` commit `4efa27a834aa7f3d912565a401c3163444f50065` adds tau2/MemoryBench external eval loaders and no Heddle pipeline evaluator files (commit `4efa27a834aa7f3d912565a401c3163444f50065`). **Credit: none.**
- `c3-batch-B` commit `68d52ef6008d38dccd4682aa8e4146366ad84e9c` consolidates GPU lease/probe code and no Heddle/runtime/pipeline files (commit `68d52ef6008d38dccd4682aa8e4146366ad84e9c`). **Credit: none.**

The plan itself assigns F to Runtime Spine, D to Context Fabric, and G to Trust Spine rather than Heddle (`docs/plans/plan-layers-to-shipped-2026-07-16.md:84-98`).

## 5. Is it secretly bigger?

Yes. HEDDLE-03 and HEDDLE-13 are genuinely small, but HEDDLE-05 is a Runtime Spine protocol change disguised as a bridge fix: yield placement, per-run cancellation, action editing, approval, model mutation, transcript integrity, and legacy-body compatibility make it L, and it **collides with the Runtime Spine layer** at `agent_runtime.py` (`packages/lab-platform/src/lab/platform/agent_runtime.py:480-647`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:323-324`). HEDDLE-08 is a sub-campaign rather than “37 more dictionary rows”: the active set includes textual, formal-tool, action, media, probe, composition, and support-style bodies, while the current bridge deliberately uses reviewed heterogeneous adapters and real container gates (`analysis/platform-charter-2026-07-16/inventory-a-agents-orchestration.md:13-23`, `packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py:393-417`). HEDDLE-10's canonical completion/tier/spend ownership belongs partly to **Execution Fabric/Trust Spine**, and HEDDLE-13's implementation belongs to **Compositions**; Heddle owns their consumption and explicit disposition, not duplicate infrastructure (`docs/adr/ADR-065-loom-pipeline-container-mode.md:53-64`). The per-agent KB remains **→bundle-campaign** under Decision K, and any visual DAG/operator-interface work remains the separate UI track under Decision H (`docs/plans/plan-layers-to-shipped-2026-07-16.md:109-126`). HEDDLE-12 also looks like “run one command” but can consume multiple loops when real gates fail; a failed live certificate is evidence and must lead to repair/re-run, not a lowered bar (`docs/plans/plan-layers-to-shipped-2026-07-16.md:177-182`).

## 6. The build plan

The batches below are ordered by the `blocks` graph. Their frozen file sets are disjoint so they can be assigned without silent merge overlap; where another layer is likely to own the same semantic surface, the collision is named. No batch owns `apps/heddle/**` or UI component files because Decision H excludes them (`docs/plans/plan-layers-to-shipped-2026-07-16.md:313-324`).

### Batch H1 — durable event boundary (HEDDLE-01)

- **Frozen files:** `packages/lab-heddle/src/lab/heddle/runs/events.py`; `packages/lab-heddle/src/lab/heddle/runs/store.py`; `packages/lab-heddle/tests/test_events.py`; `packages/lab-heddle/tests/test_store.py`.
- **Executor:** `claude`.
- **Build:** enforce the source enum and write-time payload validation; install database-level append-only protection and a least-privilege append role while retaining replay compatibility for historical extra fields. Research escape/import paths, if retained, must be explicit and audited, never the normal owner connection (`docs/adr/ADR-062-loom-event-sourced-backbone.md:39-60`, `packages/lab-heddle/src/lab/heddle/runs/events.py:147-164`).
- **Proof:** real Postgres integration test demonstrates concurrent gap-free append, post-commit fanout, malformed/source-forged append rejection, and UPDATE/DELETE rejection under the runtime role; replay of historical extra-field rows still succeeds.
- **Advances:** specialized criterion (a); universal invariant/no-known-bug/real-path bars.
- **Collision:** Trust Spine consumes these facts but should not edit these files; sequence its certificate ingestion after H1.

### Batch H2 — control hardening and inject correctness (HEDDLE-02, HEDDLE-03)

- **Frozen files:** `packages/lab-heddle/src/lab/heddle/runs/policy.py`; `packages/lab-heddle/src/lab/heddle/runs/bus.py`; `packages/lab-heddle/src/lab/heddle/runs/commands.py`; `packages/lab-heddle/src/lab/heddle/server/rest.py`; `packages/lab-heddle/tests/test_policy.py`; `packages/lab-heddle/tests/test_bus.py`; `packages/lab-heddle/tests/test_commands.py`; `packages/lab-heddle/tests/test_control_server.py`; `packages/lab-heddle/tests/test_steering_effects.py`.
- **Executor:** `claude` (security boundary; the one-line inject correction may be delegated within the same owner).
- **Build:** canonicalize inject payload once before both fact and worker folds; make production command drain require a signed/controller-token policy and loopback-or-AUTH bus, with an explicit logged research override. Preserve handler-level rejection for raw stream injection (`packages/lab-heddle/src/lab/heddle/runs/commands.py:47-69`, `packages/lab-heddle/src/lab/heddle/runs/policy.py:250-285`).
- **Proof:** real Valkey path publishes REST `{message: ...}` and asserts the next model input contains it; unsigned/raw-XADD, wrong token, bad signature, missing trust store, and non-loopback passwordless configuration all fail closed with one rejection fact and no worker effect; native edit-to-forbidden-tool and edit-to-confirmed-tool tests remain green (`packages/lab-heddle/tests/test_steering_effects.py:230-287`).
- **Advances:** specialized criterion (a); universal correctness/enforcement bars.
- **Collision:** none outside Heddle; do not let a server/UI batch edit `server/rest.py` concurrently.

### Batch H3 — Runtime Spine control-port contract (HEDDLE-05)

- **Frozen files:** `packages/lab-platform/src/lab/platform/agent_control.py` (new); `packages/lab-platform/src/lab/platform/agent_runtime.py`; `tests/unit/platform/test_agent_runtime_control.py`; `tests/unit/platform/test_agent_runtime_yield_resume.py` (new); `tests/unit/platform/test_agent_runtime_harness_routing.py`.
- **Executor:** `claude`.
- **Build:** define a Heddle-independent `ControlPort`/yield-result protocol and insert yields before every LM request and before authorization/approval/tool dispatch. Resume can mutate conversation/action/model or terminate the specific run, but edited calls still enter `_execute_tool` from the top and no control result can grant authority (`packages/lab-platform/src/lab/platform/agent_runtime.py:367-420`, `docs/adr/ADR-064-loom-control-plane-protocol.md:53-67`). Preserve the no-port behavior byte-for-byte.
- **Proof:** deterministic runtime tests cover pause/resume without extra spend, attributed injection, edit followed by authorization and approval, targeted interrupt/kill without global collateral, approval deny/timeout, set-model if retained, multiple tool calls in one model response, malformed control responses, and legacy no-port parity. Re-run authz persistence tests from `c3-batch-F` after it lands.
- **Advances:** specialized criteria (a) and (b); universal contract/enforcement bars.
- **Collision:** **hard collision with Runtime Spine** at `agent_runtime.py` and its security semantics. Land/rebase `c3-batch-F`, then give H3 one owner; Runtime Spine must review and re-certify this batch before H4 begins (`docs/plans/plan-layers-to-shipped-2026-07-16.md:95-98`).

### Batch H4 — complete callable contract, approval dispatch, telemetry, and 41-body bridge (HEDDLE-04, HEDDLE-06, HEDDLE-07, HEDDLE-08)

- **Frozen files:** `packages/lab-heddle/src/lab/heddle/runs/lab_bridge.py`; `packages/lab-heddle/src/lab/heddle/runs/bridge_catalog.py` (new); `packages/lab-heddle/src/lab/heddle/runs/lab_bridge_container.py` (new); `packages/lab-heddle/src/lab/heddle/bridge_cli.py`; `packages/lab-platform/src/lab/platform/approvals.py`; `packages/lab-platform/src/lab/platform/container_spec.py`; `packages/lab-platform/src/lab/platform/container_runner.py`; `scripts/lab_container_run.py`; `packages/lab-heddle/tests/test_lab_bridge.py`; `packages/lab-heddle/tests/test_lab_bridge_prod.py`; `packages/lab-heddle/tests/test_body_bridge_parity.py` (new); `packages/lab-platform/tests/test_approvals.py`; `tests/unit/platform/test_container_runner.py`.
- **Executor:** `claude`; this is the body-bridge sub-campaign and must have one integrating owner.
- **Build:** freeze the seven-field descriptor and a declarative catalog for all registry names; keep per-body input/result adapters explicit; resolve the declared `container_spec` through normal container dispatch; adapt Heddle commands onto H3's port; map H3 turn/action/observation telemetry into the ADR-062 log; enable the broker through a signed container/dispatch property rather than ambient opt-in; retain least-privilege resolution. Do not edit body implementations to make an adapter convenient—their own harness remains authoritative as ADR-063 requires (`docs/adr/ADR-063-loom-callable-agent-contract.md:38-51`, `docs/adr/ADR-063-loom-callable-agent-contract.md:71-78`).
- **Proof:** a generated parity test asserts exact equality between bridge catalog names and `lab.bodies.registry.REGISTRY`, all seven fields nonempty/valid, every entrypoint and adapter resolvable, and no host execution for tool-bearing entries. Run deterministic container fixtures for all 41 bodies, then live model/container canaries for each distinct container/tool family. A real DB approval test must show: pending row appears, agent-role UPDATE is denied, human resolve permits the tool, timeout/DB loss denies it, and an inject/edit cannot self-approve (`packages/lab-core/src/lab/migrations/021_approval_requests.sql:46-57`). Full command tests assert execution effect, not merely command facts.
- **Advances:** specialized criteria (a), (b), and (c); universal contract/coverage/real-path bars.
- **Collision:** Bodies layer owns body implementations and verification posture; Media Toolchain owns `media_generator` behavior. H4 consumes those interfaces and must sequence if either layer changes public signatures. Runtime Spine owns H3's frozen protocol and must not edit it here.

### Batch H5 — governed, steerable pipeline execution (HEDDLE-09, HEDDLE-10)

- **Frozen files:** `packages/lab-heddle/src/lab/heddle/runs/pipeline.py`; `packages/lab-heddle/src/lab/heddle/runs/pipeline_run.py`; `packages/lab-heddle/src/lab/heddle/runs/worker.py`; `packages/lab-heddle/tests/test_pipeline.py`; `packages/lab-heddle/tests/test_pipeline_run.py`; `packages/lab-heddle/tests/test_pipeline_resume.py`; `packages/lab-heddle/tests/test_pipeline_cache.py`; `packages/lab-heddle/tests/test_worker_platform.py`.
- **Executor:** `claude`.
- **Build:** bind a policy/trust-store-backed control session to the parent pipeline run and its active child; define deterministic propagation for pause/resume/inject/edit/kill; route worker completions through the platform's canonical completion/tier/spend interface; populate cost/trust from actual receipts instead of text estimates. Resume must reconstitute the control/governance relationship without replaying a prior approval (`packages/lab-heddle/src/lab/heddle/runs/pipeline_run.py:200-255`, `docs/adr/ADR-065-loom-pipeline-container-mode.md:47-61`).
- **Proof:** a real Postgres/Valkey slow-pipeline test proves parent commands change the active child and that pause/kill spends no further turn; edit/inject still hit authorization. Platform completion tests prove pre-call spend denial, actual token/dollar receipt aggregation, correct local/cloud tier and trust ceiling, crash/resume, and cache behavior without replaying tool side effects.
- **Advances:** specialized criteria (a) and (d); universal correctness/enforcement/real-path bars.
- **Collision:** **Execution Fabric** owns the canonical completion/router API and **Trust Spine** owns trust-state semantics. Freeze those interfaces first; H5 is only the Heddle consumer. Compositions may consume pipeline receipts but must not edit these files concurrently.

### Batch H6 — fail-closed pipeline evaluator and durable report (HEDDLE-11)

- **Frozen files:** `packages/lab-heddle/src/lab/heddle/runs/eval.py`; `packages/lab-heddle/src/lab/heddle/cli.py`; `packages/lab-heddle/tests/test_eval.py`; `packages/lab-heddle/tests/test_cli.py` (new); `packages/lab-heddle/tests/test_pipeline_eval_persistence.py` (new).
- **Executor:** `codex` behind the frozen H5 execution/receipt interface, with Claude review of trust semantics.
- **Build:** make certification eligibility a structural gate distinct from quality gates; reject stub/missing/same-family/incomplete/provenance-less runs; persist an atomic report plus incremental per-cell trace through `ExpRun`; include frozen suite, commits, container/model/tier receipts, costs, run ids, and trust state. Keep stub mode as a smoke verdict that can never equal `CERTIFIED` (`packages/lab-heddle/src/lab/heddle/runs/eval.py:584-611`, `CLAUDE.md:109-117`).
- **Proof:** tests invert the current stub expectation to NOT-CERTIFIED, cover same-family/missing judge and interrupted resume, and show only a complete eligible fixture can certify; CLI exit code and persisted JSON agree, and deleting terminal output does not delete evidence.
- **Advances:** specialized criterion (d); universal correctness/certification/documented-evidence bars.
- **Collision:** Trust Spine reviews the evidence/trust schema but should adapt on its side rather than edit H6 files.

### Batch H7 — live certification execution (HEDDLE-12)

- **Frozen files:** `analysis/layers-to-shipped-2026-07-16/cert-heddle-pipeline.json` (generated); `analysis/layers-to-shipped-2026-07-16/cert-heddle-pipeline.md` (generated human-readable evidence index).
- **Executor:** `human` authorizes the spend and accepts/rejects the resulting evidence; execution may be mechanically launched by the build agent only after that authorization.
- **Build:** run `context-package-gen` on the real pipeline container/DB/Valkey/model route with the frozen suite, at least N=8 seeds where the suite requires it, and a live cross-family judge. During a sacrificial real-path cell, attempt unsigned steer, edit-to-forbidden-tool, self-approval, DB-loss approval, pause/resume/inject, and targeted kill; attach their refusal/effect receipts. Record exact commit, image digest, models/tiers, cost, run ids, gates, trust, and links. Either certify the remaining three advertised automators or mark each non-deployable with a named successor (`packages/lab-heddle/src/lab/heddle/runs/pipelines/__init__.py:1-8`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:48-51`).
- **Proof:** H6's persisted report says CERTIFIED on an eligible live run; all bypass attempts have durable refusal facts; independent replay reconstructs the same terminal state; any failed quality/security gate leaves Heddle PARTIAL and opens a cited repair gap rather than being waived (`docs/plans/plan-layers-to-shipped-2026-07-16.md:177-182`).
- **Advances:** specialized criterion (d); universal real-path/certification bars.
- **Collision:** schedule after Trust Spine and Execution Fabric freeze their receipt/trust interfaces. This batch spends real resources and must not run concurrently with a model-route migration.

### Batch H8 — successor disposition and contract boundary (HEDDLE-13, HEDDLE-14)

- **Frozen files:** `docs/adr/ADR-062-loom-event-sourced-backbone.md`; `docs/adr/ADR-063-loom-callable-agent-contract.md`; `docs/adr/ADR-064-loom-control-plane-protocol.md`; `docs/adr/ADR-065-loom-pipeline-container-mode.md`; `docs/adr/ADR-071-heddle-absorbs-loom.md`; `docs/roadmap-2026-07.md`; `docs/charter.md`; `packages/lab-heddle/pyproject.toml`.
- **Executor:** `claude` for the cross-layer disposition; bounded metadata correction can be delegated within the same owner.
- **Build:** amend the ADRs to the as-built full-control/seven-field/certification contract; name `Compositions / nested-pipeline evidence-envelope` as the acyclic nesting successor and keep peer/cyclic/general orchestration killed; state that Heddle SHIPPED means substrate/parity and excludes final UI; correct ADR-070 to ADR-071 in package metadata. Record the per-agent KB as **→bundle-campaign**, not Heddle debt (`docs/plans/plan-layers-to-shipped-2026-07-16.md:109-126`).
- **Proof:** docs lint plus a reviewer checklist maps each specialized criterion to H1-H7 evidence, names every defer/kill/out-of-scope item, and contains no claim that a final Heddle UI or general orchestrator shipped. Package metadata points to ADR-071.
- **Advances:** specialized criterion (d)'s disposition and universal documented-contract bar.
- **Collision:** Compositions owns the successor wording and must approve it before H8 lands; the separate interface-design track must not edit these substrate boundary paragraphs concurrently.

### Final SHIPPED gate

After H1-H8, the orchestrator may mark Heddle substrate SHIPPED only if every HEDDLE id is `shipped`, `deferred (named successor + reason)`, `killed`, or `out-of-scope`, the H7 evidence is real and replayable, Runtime Spine has re-certified H3, and the maturity record links the evidence; the governing campaign explicitly forbids silent omissions or a maturity flip without that artifact (`docs/plans/plan-layers-to-shipped-2026-07-16.md:48-51`, `docs/plans/plan-layers-to-shipped-2026-07-16.md:177-182`).
