---
doc_id: nemo-agent-toolkit
title: Runbook — agent observability + MCP, build-vs-adopt (NeMo Agent Toolkit reference)
zone: lab
kind: runbook
status: active
owner: m
created: '2026-07-08'
last_updated: '2026-07-08'
last_verified: '2026-07-08'
tags:
- lab
- runbook
- runbooks
- mcp
- observability
- profiling
- build-vs-adopt
---

# Runbook — agent observability + MCP: build-vs-adopt

Scope: evaluate NVIDIA **NeMo Agent Toolkit** (`nvidia-nat`, formerly
AgentIQ/AIQ, Apache-2.0) as a *reference* for two capabilities the lab wants —
(a) publishing the lab tool registry over **MCP** and (b) **token/latency/cost
profiling** of agent workflows — and decide whether to adopt it or build
lab-native equivalents.

**Verdict: BUILD lab-native (lean, owned), keep `nvidia-nat` installed only as
a working reference.** Reasoning + module plan below. The nvidia-nat smokes in
§1 are real runs, not doc-reads; they are the evidence for "why not just adopt."

The reference install is isolated and **outside** the lab uv workspace:

```
/data/lab/tools/nemo-agent-toolkit/
├── .venv/                 # uv-managed Python 3.12.12, nvidia-nat 1.8.0 (NOT the lab venv)
└── example/
    ├── lab_nat_example/register.py   # a lab-style pure tool (text_stats) wrapped as a NAT function
    ├── pyproject.toml                # nat.components entry point (editable-installed into .venv)
    ├── config_mcp.yml                # publish text_stats over MCP (plain-function workflow)
    ├── config_agent.yml              # ReAct agent + text_stats, driven via the LiteLLM cloud lane
    ├── config_profile.yml            # same agent + NAT profiler enabled
    └── profile_dataset.json          # 3-row dataset used only to drive the profiler
```

The lab `pyproject.toml` / `uv.lock` / `.venv` are untouched (breaking them
would break the running sweeps' containers — see the
`uv_sync_venv_perms_break_containers` memory). Nothing under this runbook lives
in the git repo except the runbook itself; the venv + example are in
`/data/lab/tools/` (a sibling of `code/`, untracked).

---

## 1. Reference read — what nvidia-nat actually provides (and its weight)

**Version:** `nvidia-nat 1.8.0` (framework-agnostic core). Installed with the
`[mcp,profiler,langchain]` extras. The `langchain` extra is *required* to run
any agent workflow: the only agent implementations that ship (`react_agent`,
`tool_calling_agent`, `react_agent`…) are LangChain/LangGraph graphs
(`nat.plugins.langchain.agent.react_agent` calls
`builder.get_llm(..., wrapper_type=LLMFrameworkEnum.LANGCHAIN)`). "Framework
agnostic" means it can *adapt* LangChain / CrewAI / LlamaIndex / Agno / Semantic
Kernel / Strands — not that it has a framework-free agent.

**Dep weight (the "why not adopt" evidence):** the isolated venv has **179
packages, ~970 MB**. Installing `mcp+profiler+langchain` drags in the entire
LangChain stack (`langchain`, `langchain-core`, `langgraph`,
`langgraph-checkpoint/-prebuilt/-sdk`, plus `langchain-aws/-community/-milvus/-nvidia-ai-endpoints/-oci/-openai/-huggingface`),
OpenTelemetry (7 `opentelemetry-*` packages), `pymilvus`, `scikit-learn`,
`scipy`, `pandas`, `matplotlib`, and a second `litellm`. **None of the
LangChain/LangGraph/OTel/milvus surface is used by the lab** — the lab runs its
own bodies (`lab.bodies`) and its own `composition.py`, not LangChain graphs.
Adopting nvidia-nat into any lab-adjacent env means carrying ~170 transitive
deps to use two features.

**MCP server** (`nat start mcp`, from `nvidia-nat-mcp`): stands up a FastMCP
server (streamable-http or sse transport) at `http://host:port/mcp` that
publishes every function in a workflow config as an MCP tool, with input JSON
schema auto-derived from the function's type hints. Proven working — §2.

**MCP client** (also `nvidia-nat-mcp`): a `mcp_tool_wrapper` /
`mcp_client` function type that consumes a remote MCP server's tools as NAT
functions. (Not smoke-tested here; the lab-native need is symmetric — see §3.)

**Profiler** (`nvidia-nat-profiler`): during a run it collects per-step
`IntermediateStep` events (LLM calls + tool calls) and, on `nat eval`, writes
per-operation rollups: usage counts, avg / p95 / p99 duration, max concurrency,
a bottleneck score (`avg_duration * max_concurrency`), a concurrency-spike
timeline, and per-call `prompt_tokens/completion_tokens/total_tokens` with
`parent_function_name/parent_function_id` attribution. Proven working — §2.

Non-goal, confirmed: nvidia-nat's **eval** suite overlaps the lab's
pre-registration harness (ADR-004, contamination probe, scoreboard) and is
**not** adopted. `nat eval` is used in §2 *only* as the driver that triggers the
profiler; the evaluators dict is empty.

---

## 2. Reference recipes (verified 2026-07-08)

All commands run from `/data/lab/tools/nemo-agent-toolkit`. The isolated venv's
`nat` is at `.venv/bin/nat`. Model calls go to the lab **LiteLLM proxy cloud
lane** (`http://127.0.0.1:14000`, master key at
`/data/lab/services/litellm-master-key`) — no local GPU load, because the GPU
is busy with sweeps. (Host port canonicalized 2026-07-14; container-internal
stays `lab-litellm:4000`.)

> Note: `nat` prints a harmless startup warning — `Failed to import plugin
> 'nat_tools' … No module named 'langchain_core'` for the bundled `nvidia_rag`
> tool — because we did not install the `rag` extra. It does not affect MCP or
> profiling.

### 2a. Publish a lab-style tool over MCP — **WORKS**

`example/lab_nat_example/register.py` defines `text_stats`, a pure
side-effect-free tool (char/word/line counts) modelled on the lab's own FastMCP
tools (`packages/lab-agent/src/lab/agent/tools/sympy_eval.py`). It is registered
via a `nat.components` entry point and editable-installed into the venv.

```bash
export NAT_LLM_API_KEY=$(cat /data/lab/services/litellm-master-key)
.venv/bin/nat start mcp --config_file example/config_agent.yml \
    --host 127.0.0.1 --port 9931 --tool_names text_stats
# → "Registering function text_stats with MCP"
# → "MCP server URL: http://127.0.0.1:9931/mcp"
```

A real MCP client (`mcp.client.streamable_http`) lists and calls it:

```
TOOLS: [('text_stats', 'Return character, word, and line counts for a bloc')]
SCHEMA: {"properties": {"text": {"type": "string"}}, "required": ["text"], ...}
CALL RESULT: chars=51 words=8 lines=2 error=None
```

**Rough edge found:** the MCP front end assumes the workflow config exposes a
`workflow_alias` attribute (`front_end_plugin_worker.py:218`). That field only
exists on *agent* configs (`AgentBaseConfig`), so a bare-function workflow
(`config_mcp.yml`) crashes with `'…Config' object has no attribute
'workflow_alias'`. Workaround: make the workflow a `react_agent` (which has the
field) and expose the tool via `--tool_names`, as in `config_agent.yml`. Minor,
but indicative of maturity.

### 2b. Profile an agent workflow — **WORKS**

`config_agent.yml` is a `react_agent` (native tool-calling; `use_native_tool_calling: true`
avoids the strict ReAct text parser rejecting strong models that emit a whole
trajectory at once) that calls `text_stats`, LLM = `qwen3-coder-480b-cloud` via
the proxy. `config_profile.yml` adds `eval.general.profiler`.

```bash
export NAT_LLM_API_KEY=$(cat /data/lab/services/litellm-master-key)
.venv/bin/nat run  --config_file example/config_agent.yml   --input "How many words and lines are in this text: '...'"
#   → Workflow Result: The text contains 9 words and 2 lines.   (tool executed, cloud lane)
.venv/bin/nat eval --config_file example/config_profile.yml
#   → Workflow Runtime (p95): 5.39s ; LLM Latency (p95): 3.22s
#   → writes .tmp/profile_out/{workflow_profiling_metrics.json, workflow_profiling_report.txt,
#            inference_optimization.json, standardized_data_all.csv, all_requests_profiler_traces.json}
```

Sample of the per-operation rollup (`workflow_profiling_metrics.json`):

```json
"LLM:openai/qwen3-coder-480b-cloud": {"usage_count": 6, "avg_duration": 1.89,
    "p95_duration": 3.22, "max_concurrency": 2, "bottleneck_score": 3.78},
"TOOL:text_stats":                   {"usage_count": 2, "avg_duration": 0.00055,
    "p95_duration": 0.00072, "max_concurrency": 1, "bottleneck_score": 0.00055}
```

The `standardized_data_all.csv` carries per-call
`prompt_tokens,completion_tokens,total_tokens` **plus**
`function_name,parent_function_name,parent_function_id` — i.e. token spend
attributed to the calling agent node. That per-node attribution is the one
genuinely additive thing (see §4).

---

## 3. What the lab ALREADY has

### 3a. MCP — the lab already speaks MCP on both sides

- **Tool registry ("19-tool registry"):**
  `packages/lab-agent/src/lab/agent/tools/` — 20 tool modules
  (`sympy_eval`, `z3_solve`, `prolog_query`, `pddl_solve`, `lean_check`,
  `python_eval`, `shell_exec`, `fs_read/write/grep`, `web_search`,
  `arxiv_search`, `github_search`, `kb_query`, `http_fetch`, `fetch_url`,
  `link_check`, `hypothesis_check`, `stats_consult`, `quote`). The authoritative
  map is `TOOL_SERVERS` in `tools/__init__.py`.
- **Each tool is already a FastMCP server.** 20/20 tool modules do
  `from mcp.server.fastmcp import FastMCP; mcp = FastMCP(...)` and expose
  `python -m lab.agent.tools.<tool>` as an MCP **stdio** server (see the module
  docstring in `sympy_eval.py`).
- **The lab already has an MCP client.**
  `packages/lab-agent/src/lab/agent/tool_pool.py` is a long-lived MCP stdio
  client: it speaks JSON-RPC `initialize` / `notifications/initialized` /
  `tools/call` directly over a `podman exec` stdio pipe, one server per
  `(sandbox, module)`.

  **Gap (MCP):** the lab serves tools over **stdio, one process per tool**, and
  only consumes its *own* tools. It has no single endpoint publishing the whole
  registry over **HTTP (streamable-http)**, and no client for **external /
  third-party** MCP servers. That is the only MCP delta worth building.

### 3b. Profiling — per-call token/latency/cost is already captured

- **`packages/lab-platform/src/lab/platform/litellm_client.py`
  (`lab_completion` / `call_via_harness`)** already records, per call: `elapsed`
  (latency), `cost_usd` and `usage` (tokens) from the response, the `actor`, and
  the ADR-035 `layer`/tier — and tags the active MLflow run with `tier`. Frontier
  calls additionally hit the frontier ledger (`record_frontier_call`).
- **`packages/lab-platform/src/lab/platform/exp_persistence.py`
  (`ExpRun.record_cell`)** persists a freeform per-cell record (incl `elapsed_ms`)
  to an fsync'd `trace-<run_id>.jsonl`, checkpoints atomically, and logs a
  running metric + artifacts to MLflow. Per-cell trace + MLflow run are the
  ADR-guaranteed properties.
- **`packages/lab-platform/src/lab/platform/composition.py`** — `pipeline()`
  already records **per-stage outputs** for attribution (`PipelineResult.stage_outputs`,
  ADR-014 §5), and `agent_as_tool` threads a per-agent `actor` (`agent:<name>`)
  into every `lab_completion` call.
- **`packages/lab-platform/src/lab/platform/messaging.py` + migration
  `packages/lab-core/src/lab/migrations/013_message_trace.sql`** — an opt-in
  Postgres `message_trace` table keyed by `trace_id` / `parent_id` / `stage`
  (ADR-033) for composition replay.
- **labjobs** surfaces the per-call cost/latency log line live.

  **Gap (profiling):** the ingredients are all captured, but there is **no
  rollup that aggregates per-call token/cost/latency by `actor` (agent node) or
  by composition `stage`.** `message_trace` stores stage lineage but *not* token
  spend; `lab_completion` knows the tokens/cost/actor but only emits them to a
  log line + returns them. So the missing view is exactly nvidia-nat's
  `parent_function`-attributed rollup — for the lab's *own* composition stages.

---

## 4. Build scoping for a lab-native version

Sizing is agent-native (code-loop rounds + LOC), not human-days.

### 4a. `lab.platform.mcp` — HTTP MCP server + external MCP client

- **Server (MVP):** one FastMCP (or official `mcp` SDK) app that iterates
  `TOOL_SERVERS` and re-exports each existing tool's `@mcp.tool` function over
  **streamable-http** at a single endpoint. The lab already depends on `mcp`
  (it's imported in every tool), so **no new heavyweight dep** — this is the
  decisive contrast with dragging in nvidia-nat's 170-dep tree. ~120–180 LOC,
  **2 code-loop rounds** (server + a client-probe test that lists/calls a tool,
  mirroring the §2a smoke).
- **Client (MVP):** a thin wrapper that connects to an *external* MCP server
  (streamable-http/stdio), lists its tools, and adapts each into the lab's
  `Tool` shape so bodies can call third-party tools. ~100–150 LOC,
  **2 rounds** (wrapper + a test against a local reference server).
- **Risk:** the existing tools run **inside the per-cell sandbox over stdio**
  under gVisor for isolation (ADR-039). An always-on HTTP endpoint publishing
  the registry must not become an *un*sandboxed path to `shell_exec` /
  `fs_write` / `python_eval`. MVP must either expose read-only tools only, or
  run the HTTP server itself inside the container network with the same egress
  fence — do **not** ship a host-side HTTP server exposing the mutating tools.

### 4b. Token/trace profiler — a rollup over already-persisted usage

- **MVP:** (1) ensure `lab_completion` writes each call's
  `{actor, layer, model, prompt_tokens, completion_tokens, total_tokens,
  cost_usd, elapsed}` to a persistent sink — either a new column-set on
  `message_trace` (or a sibling `llm_call_trace` table) or as MLflow per-call
  metrics tagged with `actor`/`stage`; (2) a query/view that rolls those up by
  `actor` and `stage` into the same shape nvidia-nat emits (count, avg/p95
  latency, total tokens, total cost, per-stage share). Most of this is a
  migration + a SQL view + a small aggregation function — **not new capture**,
  since the numbers already exist at the call site. ~150–200 LOC + one
  migration, **2–3 rounds**.
- **Risk:** the honest work is the *capture wiring*, not the rollup. Today the
  per-call tokens/cost are computed in `lab_completion` but only logged +
  returned; threading them into a persistent, `actor`/`stage`-tagged sink for
  every body (not just frontier calls, which already hit the ledger) is the real
  change. If a body bypasses `lab_completion` (calls litellm directly) it won't
  be captured — audit the bodies before claiming coverage.

---

## 5. Verdict — **BUILD** (lab-native, lean, owned)

- **MCP: build.** The lab already *is* an MCP server (20 FastMCP tools) and an
  MCP client (`tool_pool.py`). The only delta — one HTTP endpoint over the
  registry + an external-server client — is ~2+2 code-loop rounds on the `mcp`
  dep the lab **already has**. Adopting `nvidia-nat` for this would add ~170
  transitive deps (LangChain/LangGraph/OTel/milvus/pandas/scipy) to re-wrap
  tools the lab already serves. Not worth it.
- **Profiling: build.** Per-call token/latency/cost is *already captured* by
  `lab_completion`; per-cell trace + MLflow by `ExpRun`; per-stage lineage by
  `composition.py` + `message_trace`. The single genuinely-additive nvidia-nat
  feature — token spend **attributed per agent node / stage** — is a
  rollup/view over data the lab already has, not a new subsystem. Building it
  keeps the numbers inside the lab's MLflow/Postgres scoreboard (ADR-009) rather
  than in nvidia-nat's separate `.tmp/profile_out` artifacts.
- **Why not PARTIAL (adopt MCP only):** nvidia-nat's MCP server can't publish
  the lab's stdio tools without re-registering each as a NAT function inside a
  LangChain-flavored workflow, and it still pulls the full dep tree. The lab's
  own `mcp` dependency gives a leaner path. PARTIAL would only make sense if the
  lab wanted nvidia-nat's *agent* runtime too — which it explicitly does not
  (it runs `lab.bodies` + `composition.py`, not LangChain graphs).

Keep the isolated `/data/lab/tools/nemo-agent-toolkit/.venv` as a **reference
implementation** to consult while building `lab.platform.mcp` and the profiler
rollup (its `parent_function` attribution + bottleneck-score shape are a good
target output format). Do not add nvidia-nat to any lab workspace env.

### Reproduce / tear down

```bash
# reference smokes
cd /data/lab/tools/nemo-agent-toolkit
export NAT_LLM_API_KEY=$(cat /data/lab/services/litellm-master-key)
.venv/bin/nat validate --config_file example/config_agent.yml
.venv/bin/nat run      --config_file example/config_agent.yml --input "count words in 'a b c'"
.venv/bin/nat eval     --config_file example/config_profile.yml   # profiler → .tmp/profile_out/

# remove the whole reference (it's outside the repo)
rm -rf /data/lab/tools/nemo-agent-toolkit
```
