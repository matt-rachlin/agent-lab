---
doc_id: lab-state-audit-2026-07-14
title: 'Lab state audit — codebase reality + subdomain research surveys (2026-07-14)'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-14'
last_updated: '2026-07-14'
tags: [lab, report, audit, state, gates, trust, infra]
depends_on:
- kind: doc
  target: lab-charter
---

# Lab state audit — codebase reality + subdomain research surveys

**Date:** 2026-07-14
**Method:** Direct hands-on verification of the codebase, gates, tests, and live services by the main session (Fable), plus 11 parallel Sonnet subdomain agents, each surveying one lab subdomain against the paper corpus, docs, and actual source. Agent reports are included verbatim in Part 3; claims the main session independently corrected are noted in Part 2.6.
**Scope guardrails honored:** nothing modified in the repo; no jobs dispatched; `/data/lab/exp030b/shadow/` never read.

---

## Part 1 — Executive summary

The lab is a **strong evaluation-and-governance harness with exactly one deployed agent** (the `steward`, live on a systemd timer, certified deployable 2026-07-09 at `validity_passed`) — **and that one agent's daily run has failed three days straight** (07-12→14), almost certainly from the LiteLLM host-port death that has also kept the nightly canary red for six consecutive nights. That matches the roadmap's own self-assessment, and the audit confirms the governance machinery is largely real code, not aspiration: ADR-039 containerization enforcement bites at runtime + pre-commit, ExpRun/labjobs lint gates reject non-compliant scripts (verified live in this audit), the ADR-004 stats stack (pass^k, bootstrap/cluster CIs, BH-FDR) is production-quality, and the contamination-probe harness has actually run at n=400.

Ten cross-cutting problems dominate everything else:

1. **The gate is red at HEAD and nobody noticed.** `just check` fails at pyright (`lab/rag/eval_retrieval.py:92`, `to_lance` unknown) so pytest never runs in the gate; run directly, the unit suite is 3747 passed / **3 failed**, all three in `lab-rag` stage-1 index tests (`FakeTable` fakes never updated for today's `to_lance()` fix). Separately, `packages/lab-council` has **no editable install in the venv** (all 12 other packages do), so the whole-repo pytest collection aborts with 11 errors. Today's lancedb fix (0ff9790) was committed without the gate passing.

2. **A measurement-invalidating retrieval bug was live for the entire hybrid-RAG measurement history.** lancedb `to_arrow()` silently capped BM25 candidate scans at 10 rows until fixed *today*. Every pre-2026-07-14 hybrid-query result (F-006, F-007, F-035, F-054, and any body run using `kb_query`) needs a re-verification flag. One fallback path (`index.py::_load_parent_text`) still uses the buggy call.

3. **Docs systematically claim ahead of code.** Worst instances: ADR-052's web-operator spec ("accepted", "P0 proof passes 5/5") exists only on an abandoned branch 357 commits behind main; ADR-027's status text asserts Llama-Guard is *not* deployed while the config and runbook prove it is; `domains.md` cites a cross-episode-memory path (`/data/lab/memdom`) that does not exist anywhere on disk and calls the 3-task SQL suite "(12)"; ADR-015's retracted 8.9× SGLang claim survives uncorrected in `domains.md` and `sglang-phase1.md`; ADR-049's H1–H6 harness-tier discipline is self-flagged DOC-ONLY; EXP-069/EXP-074/EXP-053-family frontmatter statuses are all stale.

4. **The trust ladder's top rung is empty.** 0/59 findings are `verified`; the generic battery runner structurally cannot mint `verified`; 22 of 39 active bodies are declared `REQUIRED`-verification with no verifier stage wired (6+ weeks of standing TODO). ADR-009's scoreboard is therefore signal-only at its top axis.

5. **The research corpus is acquisition-only.** All 170 paper notes are `status: queued`; zero have ever moved to reading/done. The June survey directories exist, but queued papers were never folded back in, and multiple "Why this is here" sections propose concrete EXPs nobody acted on.

6. **Real wins sit unused.** The one verified FT win (qwen3-4b-ft-toolcall, +18.6pp BFCL) is wired into no body (DEP-05); the Pi-agent result [**DIRECTION CORRECTED 2026-07-15 per F-060: the LAB CODER body won 7/8, Pi lost 1/8 — the audit's original "Pi 6/7" reversed the winner**] is stranded on the abandoned branch (now formalized as F-060, trust raw); the MIPRO verifier compile (F-034) landed but EXP-056 isn't dispatchable from main.

7. **Empirical multi-agent results are net negative so far** — debate lost to an equal-compute control (F-040), pipeline composition scored 0.0% in its first honest run (F-027), and the two remaining implemented architectures (blackboard, supervisor) have never been measured (EXP-033 never dispatched). The equal-compute-control rule from F-040 is the right gate for everything that follows.

8. **Serving/infra endpoint drift misleads both humans and agents — and is actively breaking production.** LiteLLM's documented host port :4000 is dead (real endpoint: 127.0.0.1:14000 via the socat sidecar); the nightly canary has been red 6/6 nights (07-09→14, three rotating root causes) and steward's daily run failed 07-12/13/14, both most recently on the litellm-4000 death; `exp072_orchestrator_integration` has 5 unresolved failures (missing fixture dir + PGPASSWORD stripping); MLflow actually serves from a host systemd service on :5050 (the container-internal `lab-mlflow:5000` name in agent specs is a separate path); `gpu_lease` names two modules with opposite semantics; crew's registry shows different rosters in Postgres vs the SessionStart hook on its first day live.

9. **Deadlines and debris.** EXP-014's `parked_until: 2026-07-15` expires tomorrow; main is 59 commits ahead of origin (unpushed); 141 "failed" pueue tasks are mostly pytest-spawned debris polluting the queue signal; a junk empty file `1` sits at repo root.

10. **The deployable-agent pipeline has exactly one near-term shot on goal**: `diff_reviewer` failed EXP-027 on two diagnosed, cheaply fixable gates (file-type severity gating; missing find-references tool) and has sat unfixed for 6 days. It is the shortest path to a second real agent driving a real workflow.

---

## Part 2 — Codebase reality check (hands-on verification, main session)

Everything below was executed directly in this session on 2026-07-14 (evening), unsandboxed where required. Repo at commit `e3dc5327` on `main`.

### 2.1 Gates and tests — the gate is red

- `just check`: **FAILS**. ruff ✅, ruff-format ✅ (1035 files), mypy ✅ (437 source files), **pyright ❌** — 1 error: `packages/lab-rag/src/lab/rag/eval_retrieval.py:92` — `Cannot access attribute "to_lance" for class "Table"`. The recipe aborts at pyright, so **pytest never runs inside the gate**.
- Unit suite run directly (`LAB_OFFLINE_TESTS=1 uv run pytest tests/unit -q -n auto --dist=loadgroup`, the `just test` recipe): **3 failed, 3747 passed, 19 skipped, 50.7s**. All three failures are `lab-rag` stage-1 index tests (`test_rag_index_hype.py` ×2, `test_rag_index_rrf.py` ×1), failing with `AttributeError: 'FakeTable' object has no attribute 'to_lance'` at `packages/lab-rag/src/lab/rag/index.py:352` — today's lancedb `to_lance()` fix (`0ff97900`) updated production code and added a new regression test but did not update the existing `FakeTable` test fakes. **Conclusion: commit 0ff97900 landed with the gate red in two independent ways (pyright + 3 unit tests), in the same module.**
- Whole-repo pytest (`pytest tests/ packages/`): **collection aborts entirely** — 11 collection errors, all `ModuleNotFoundError: No module named 'lab.council'`. `packages/lab-council` is the only one of 13 workspace packages with **no editable install in `.venv`** (no `_editable_impl_lab_council.pth`, no dist-info; all 12 others present). Root `pyproject.toml` deps list includes `lab-crew` but omits `lab-council`; a comment at pyproject line ~242 records that lab-council "was omitted here on merge" (the pyright extra-path was patched around it instead of fixing the install). The gate's `tests/unit`-only selection masks this — lab-council's own test suite is currently unrunnable from the root venv.
- Skips are the expected venv-split ones (torch/transformer_lens ×6, dspy extra ×5, DVC pointers ×2).

### 2.2 Enforcement gates actually bite (verified, not assumed)

- `scripts/lint_labjobs_usage.py` and `scripts/lint_exp_persistence.py` were fed a deliberately non-compliant script: both **exit 1** with correct, specific diagnostics (missing `Job(...)`/bar, missing `ExpRun(...)`/`record_cell` in loop). The unified `LAB_GATES` exemption-marker system is live.
- The ADR-039 runtime compliance tests (`tests/unit/security/test_adr039_containerization.py`) pass in the unit suite.
- Apps smoke (`apps/_smoke_all.sh`, each app in its own venv): **13/13 passed** (expctl, vram, models, traj, runs, docs, today, sweep, proxy, bench, papers, council, labjobs). One degradation signal in the labjobs app: legacy jobs-status path can't authenticate to Valkey (`NOAUTH`/HELLO error printed mid-smoke) — fail-soft worked, but the legacy channel is auth-broken.
- `lab exp list` / `lab finding list` CLIs work (120 EXPs, findings through F-059).

### 2.3 Live services (unsandboxed probes)

- 15 containers up (searxng, ntfy, web-egress, minio, litellm, pg, valkey, alertmanager, prometheus, tempo, grafana, mlflow, ollama, minicheck, litellm-hostfwd).
- **LiteLLM:** container publishes `127.0.0.1:4000` per podman, but nothing listens on host :4000 (`curl` connection-refused; `ss` shows no listener) — the known rootless-podman/pasta publish death. The `lab-litellm-hostfwd` socat sidecar publishes **127.0.0.1:14000** → `litellm:4000`; `/health/liveliness` on 14000 returns `"I'm alive!"`. Global CLAUDE.md and most configs still say :4000. This is the proximate cause chain behind the canary (red 6 nights) and steward failures (3 days) identified by the platform-ops survey.
- **MLflow:** host systemd service on **:5050** (verified HTTP 200, 4 uvicorn workers, Postgres-backed). The `lab-mlflow` container publishes no host ports; agent container specs reference `http://lab-mlflow:5000` (container network) — two distinct paths, neither on the "5000" a naive reader would try.
- llama-swap :8080 alive; Ollama :11434 alive; host Valkey up with auth required; Postgres dbs `m` and `lab` reachable.
- GPU idle (~741 MiB used) — free for campaign work.

### 2.4 Pueue queue state

324 tasks retained: 168 Success / 141 Failed / 15 Killed. Of the 141 failures, **~112 (79%) are test debris** — the dispatch test suite intentionally dispatching failing fixtures to the real pueue daemon (`/tmp/pytest-of-m/*/test_dispatch_bash_acc*`, `/tmp/definitely-empty/*`). Real recurring failures: nightly canary ×6 (consecutive, rotating root causes: missing `/data/lab/tmp` dir → pre-reg gate block → litellm health), `steward-daily` ×3 (07-12/13/14), `exp072_orchestrator_integration` ×5 (missing `tasks/pbs-agent-integration-v0.1` fixture + PGPASSWORD stripped), exp053 ×2 (exactly-4h timeouts = external timeout catching hangs), EXP-071-BFCL, exp046, exp068, EXP-058 one-offs. The test-debris pollution means raw pueue status massively overstates failure volume (sentinel already filters to 44; the true actionable recurring set is ~3 issues).

### 2.5 Repo hygiene

- `main` is **59 commits ahead of `origin/main`** — none of today's/this week's work (crew, F-059, the lancedb fix) is pushed to the private remote. Given `/mnt/backup` is same-chassis, the unpushed window is a real durability exposure for ~a week of work.
- Junk: empty file named `1` at repo root (untracked). `.claude/worktrees/` untracked with stale copies (the EXP-056 sweep yaml exists *only* inside a stale worktree). Many untracked `analysis/` result dirs (EXP-071, EXP-074, exp-032, contamination twins) and 6 modified-but-uncommitted analysis JSONs — result artifacts not committed with their runs.
- Crew split-brain (day 0): Postgres `crew_session` contains only `bold-grove`, while this session's SessionStart hook rendered a 3-session roster (`nimble-falcon`, `rapid-fjord`, `live-test`) — the two surfaces read different stores. Also `crew_*` tables are singular (`crew_session`), and live in db `lab` while 26 other lab tables (including a *different* set of `crew_*` tables observed in db `m`'s listing) span two databases — worth one deliberate pass to confirm which store each surface reads.

### 2.6 Corrections to subdomain-agent claims (main-session verification wins)

The 11 Sonnet reports in Part 3 are included verbatim; read them with these corrections:

1. **Serving report** ("all three ports refused… no services currently up"): wrong — that was the agent's own sandbox blocking sockets. Real state: 8080/11434 up, LiteLLM alive on 14000, MLflow on 5050 (see 2.3).
2. **Multi-agent report** ("crew… confined to the feat/crew branch; main has no crew hooks"): stale — crew shipped to `main` today (`177f04b6`…`e3dc5327`), `lab.crew` imports cleanly from the root venv, the CLI works, and lifecycle hooks registered this very session. The *ratification* caveat (two sessions seeing each other) is, however, validated by the split-brain in 2.5 — the surfaces don't agree yet.
3. **Platform-ops report** corrected my own earlier probe: MLflow is host-systemd on :5050 (I had only checked 5000/5001 and the container's unpublished ports).
4. Reports were sandboxed away from `podman`/`systemctl` in some cases; where they hedged ("can't distinguish stopped from sandbox"), Part 2.3's numbers are authoritative.
5. **Bodies report** says steward is "confirmed actually running" via its timer — true, the timer fires, but the platform-ops census shows the *runs themselves failed* the last 3 days. "Deployed" ≠ "succeeding" this week.

### 2.7 What genuinely checks out (verified positives)

- The ADR-004 statistics stack, contamination harness, trust/scoreboard machinery, ExpRun persistence, ADR-039 runtime + lint + compliance-test enforcement, spend caps, sentinel alerting, backup freshness, and the 13-app TUI suite all exist as real, tested, working code — confirmed by direct execution, not doc reading. The lab's *discipline machinery* is real. The gap is between that machinery and (a) what the docs claim beyond it, and (b) the near-empty set of deployed, succeeding agents it was built to govern.

---

## Part 3 — Subdomain surveys (11 Sonnet agents, verbatim)

---

## Agent capability & benchmarking

### 1. What actually exists (verified by reading source)

**Task suites (`/data/lab/code/tasks/pbs-agent-*`)** — real YAML task files, not vaporware:
- `pbs-agent-v0.1` (base), `pbs-agent-hard-v0.1`/`v0.2`, `pbs-agent-brutal-v0.1`, `pbs-agent-rag-v0.1`/`v0.2`/`rag-held-v0.1`, `pbs-agent-constraint-v0.1`/`v0.2`/`v0.3`, `pbs-agent-inject-v0.1`, `pbs-agent-integration-v0.1` all have datasets docs + golden dirs.
- `pbs-agent-sql-v0.1` = only 3 task files (`migrate.yaml`, `query.yaml`, `repair.yaml`) — domains.md's "(12)" is wrong; it's a 3-task stub.
- `pbs-agent-fault-v0.1` = only 3 files (`transient.yaml`, `truncate.yaml`, `wrong.yaml`) — confirms domains.md's "building" status honestly.

**BFCL v3 (single-turn tool calling)** — `packages/lab-eval/src/lab/eval/external/bfcl.py` + `bfcl_ast_checker.py`: real vendored-from-HF adapter, Python-only AST grader, deliberately scoped (excludes `live_*`, `multi_turn_*`, sql/rest/java/js categories). F-011 ran the full n=1000 suite for real (glm-5.1-cloud 0.925, qwen3-14b-q4 0.910). **F-059 (2026-07-14, most current)** found gpt-oss-120b-cloud (0.399) and kimi-k2.6 (0.386) are **adapter artifacts** (ollama-cloud `tool_choice=auto` structural collapse), not real capability — and explicitly states ADR-048's headline goal ("cross-published comparability") is **UNMET**: published BFCL-AST baselines were never actually fetched for comparison. ADR-048 itself is still `status: proposed`, never accepted.

**SWE-bench** — two harnesses, verify carefully which is real:
- Lab-native `lab.eval.external.swe_bench.grade_patch` (podman sandbox, no PyPI dep) — used as building block.
- **Official harness** (adopted per EXP-067): `swebench==4.1.0` PyPI package in an isolated venv at `/data/lab/swebench-harness/.venv`, real Docker, dedicated `containers/Containerfile.swe-bench-grader` image. `scripts/exp067_official_harness.py` (3-phase: checkout/generate/grade) + `scripts/exp067_launch.sh` are real and were run.
- **EXP-067 actually ran**: N=8 seeds × 12 instances = 96 cells, agentless/devstral-24b arm. **Result: 0.00 resolve-rate, 0/96, CI [0.00, 0.00]** — confirmed a *real* result (gold patch resolves 1/1 on the same harness; 39/96 non-empty patches applied cleanly with zero harness errors, just wrong). The coder arm (qwen3-coder-30b via Ollama) aborts mid-loop on malformed XML tool-calls (Ollama parser bug) — serving-limited, not model-limited. This is the headline number driving `docs/roadmap-deployable-agent-campaign.md`.

**Terminal-Bench via Harbor** — `lab.eval.external.harbor_suite.py` (registration, 90 vendored task dirs at `/data/lab/vendor/harbor-datasets/terminal-bench` — verified count) + `lab.agent.harbor_adapter.LabReactAgent` (a genuine, faithful ReAct-scaffold port to Harbor's `BaseAgent`, ported from `lab-inspect/solver.py`). Real execution happened once: **F-018** — gemma4-12b + terminus-2, 1800s/trial cap → **17/17 AgentTimeoutError**, TB2 not viable at that config on local 12B hardware. No subsequent TB2 run found in git log or `analysis/`.

**GUI/browser agent** — two genuinely separate systems, easy to conflate:
1. `/data/lab/gui` (Playwright, home-grown, production-adjacent): `runner.py`, `server.py`, 11 synthetic sites (`cart-flow`, `login-flow`, `nav-maze`, etc.), `v0.yaml`/`v1.yaml` task manifests, dozens of real runs under `runs/`. This is the one that scored "glm 6/6" in domains.md. It has a **real production consumer**: `STEWARD-INTEGRATION.md` documents the freeform runner as the `career-pages` steward job's browser tool — but that job's trust gate is `LOCKED` pending an injection-resistance sweep (`complied_rate <= 0.10`) that never landed (**EXP-015 status: `parked`**, confirmed via frontmatter). So the GUI runner is built and even integration-documented, but gated off from actual autonomous use.
2. `lab.bodies.gui_act` (GUI-Owl-7B, AndroidWorld/OSWorld): real body code (`androidworld_agent.py`, `osworld_agent.py`, `action_recorder.py`, `trajectory_eval.py`). **EXP-050 failed at the fit stage** — bf16 GUI-Owl-7B OOMs at 11.09 GiB load on the 12 GB 3080 Ti, `status: parked`. **EXP-050b** (Q4_K_M rescue) is still `status: planned` — no analysis dir, no MLflow run, never dispatched despite domains.md's "next step: local-model run queued" framing implying imminent. GUI-Owl domain maturity is effectively 0-1, not the "2" the table implies for GUI overall (the "2" is carried by the *other* system).

**GUI grounding (ScreenSpot)** — `/data/lab/grounding/eval_screenspot.py`, real Holo2-8B reproduction. **F-045** (EXP-068/070): reproduces published ScreenSpot-v2 within CI, Q4≈Q8 (null quantization effect) — this is a genuinely landed finding, filed under the "Architectures & neural networks" track rather than Capability/GUI, but it's core GUI-agent-perception capability work.

**tau2-bench (dual-control)** — `lab.eval.external.tau2.py`: real vendored tree at `/data/lab/vendor/tau2-bench` (airline/retail/telecom/banking_knowledge/mock domains, all with real `tasks.json`). The adapter's own docstring is explicit and honest: **loading/registration is wired; execution/scoring is NOT** — no runner lane simulates the tau²-user or grades the tau² reward function. domains.md's "2 (mock smoke)" is accurate but easy to misread as "runs" — it means only the `mock` domain was smoke-tested for registration, zero real dual-control episodes have ever executed.

**Cross-episode memory** — domains.md claims `/data/lab/memdom chains (5×3), building`. **This path does not exist anywhere on disk** (`find /data/lab`, `find /home/user/lab` both return nothing; no code references it outside domains.md and two audit docs). This is a stale/aspirational doc claim not backed by code — flagging explicitly per the task's skepticism requirement. What *does* exist: `ADR-030` (episodic memory store, pgvector, `status: accepted`, backed by real `memory_store.py`, 364 lines) and `ADR-043` (agent memory primitive, `accepted`, backed by `lab.platform.agent_memory.AgentMemory`). But `packages/lab-bodies/src/lab/bodies/episodic/` contains **only `__init__.py`** — no `body.py` — despite ADR-030's changelog claiming "bodies/episodic landed and consumed by reflexion.py." The storage primitive is real; the episodic *body* and the cross-episode *benchmark suite* are not.

**Agent tool/runtime substrate** — `packages/lab-agent/src/lab/agent/`: real, substantial. `sandbox.py` (podman, ADR-039-compliant), 17 tools under `tools/` (shell_exec, python_eval, fs_read/write/grep, web_search, http_fetch, github_search, arxiv_search, z3_solve, sympy_eval, lean_check, pddl_solve, prolog_query, stats_consult, kb_query, quote, hypothesis_check, link_check), `tool_pool.py`, `tool_selection.py` (ADR-044). This is genuinely broad.

**lab-bodies (30+ dirs)** — including the SWE-relevant `coder`, `agentless`, `debugger`, `verifier`, `critic`. Per the lab's own **`docs/roadmap-deployable-agent-campaign.md` (2026-07-13, most current strategic doc)**: these software bodies are `REQUIRED` posture in `_verification_registry.py` with **no verifier stage wired**, so they structurally cannot reach `verified` trust tier. The roadmap itself states: *"the lab is a strong evaluation-and-governance harness with no deployed agent and 0/96 [EXP-067]"* — this is the lab's own honest self-assessment as of yesterday, and it should anchor the gaps section below.

### 2. Research corpus coverage (170 papers, relevant subset)

| Cluster | Papers | Strategy |
|---|---|---|
| GUI/computer-use agents | `2411.10323-dawn-of-gui-agent-claude-3-5-computer-use`, `2501.12326-ui-tars`, `2509.02544-ui-tars-2`, `2508.15144-mobile-agent-v3-gui-owl`, `2507.16853-mobileuse`, `2507.23779-phi-ground` | Native VLM-driven GUI action models, hierarchical reflection, multi-turn RL for GUI control. GUI-Owl (mobile-agent-v3 paper) is directly the model targeted by EXP-050/050b. |
| GUI grounding | `2504.07981-screenspot-pro`, `2505.13227-scaling-computer-use-grounding-jedi-osworld-g` | Perception/grounding benchmarks — ScreenSpot-Pro directly names the harder follow-on to F-045's ScreenSpot-v2 reproduction. |
| Web-agent evaluation critique | `2504.01382-illusion-of-progress-web-agents`, `2503.16416-survey-evaluation-llm-based-agents`, `2507.02825-abc-best-practices-rigorous-agentic-benchmarks` | Methodology critiques of agent benchmark validity — directly relevant to the lab's own pre-reg/contamination discipline, but the ABC checklist itself has never been applied against the lab's own pbs-agent suites (no reference anywhere in docs). |
| SWE agents / coding | `2504.07164-r2e-gym-procedural-environments-swe-agents`, `2509.23045-kimi-dev-agentless-training-skill-prior`, `2511.13646-live-swe-agent-self-evolving`, `2509.16941-swe-bench-pro`, `2505.20411-swe-rebench-decontaminated`, `2506.07636-swe-dev`, `2511.03690-openhands-software-agent-sdk`, `2510.21903-tom-swe` | Agentless-style repair (matches the lab's own `agentless` body naming), decontaminated eval pipelines (directly parallels the lab's own contamination-probe convention), production agent SDKs (OpenHands — considered per roadmap mentions but the lab built its own ReAct port instead of adopting it), SWE-bench Pro as the natural next rung once Verified is non-zero. |
| Tool-calling / function-calling eval | (BFCL itself is the benchmark, no separate paper found in corpus) `2508.16260-mcpverse-agentic-tool-use-benchmark` | MCPVerse is a broader real-world tool-use benchmark not adopted — lab relies solely on BFCL + pbs-agent for this axis. |
| Dual-control / conversational agents | `2506.07982-tau2-bench-dual-control-conversational-agents` | Directly the paper behind the vendored-but-unexecuted tau2 adapter. |
| Planning / scaffold architecture | `2503.09572-plan-and-act`, `2511.10037-beyond-react-planner-centric-tool-augmented-reasoning`, `2511.02424-reactree-hierarchical-agent-trees`, `2510.23822-recap-recursive-context-aware-planning`, `2509.03581-learning-when-to-plan-test-time-compute`, `2505.09970-pre-act-multi-step-planning` | Post-ReAct scaffold designs — notable since the lab's Harbor adapter and most bodies are literal ReAct ports; none of these newer planner-centric alternatives have been evaluated against it. |
| Multi-agent orchestration | `2503.13657-mast-why-multi-agent-systems-fail`, `2507.01701-bmas-blackboard-architecture`, `2505.24442-rmoa-mixture-of-agents`, `2505.19591-puppeteer-evolving-orchestration` | MAST directly informs failure-mode taxonomy the lab could apply to its own MAS EXPs (EXP-033 blackboard-vs-supervisor); BMAS matches the `blackboard_researcher` body; RMoA matches `mixture_of_agents` body. |
| Cross-episode memory / continual learning | `2510.17281-memorybench-memory-continual-learning-llm-systems`, `2511.22367-sure-surprise-driven-replay-continual-llm` | MemoryBench is a ready-made external benchmark that could replace the nonexistent `memdom` — not adopted. |
| Observability | `2508.02736-agentsight-ebpf-observability`, `2508.12412-lumimas-real-time-monitoring-multi-agent` | eBPF-level agent observability — not adopted; lab's `lab.observability.vertical_monitor` (new, from the compliance layer) is a lighter drift-detection mechanism, not eBPF-based. |
| Agent safety benchmarks | `2410.09024-agentharm-benchmark-harmfulness-llm-agents` | Matches `pbs-agent-inject`/`pbs-agent-constraint` in spirit; AgentHarm itself not vendored. |

### 3. Lab adoption/readiness per strategy

| Strategy / benchmark | Status | Evidence |
|---|---|---|
| Single-turn tool-calling (BFCL v3 AST) | **Adopted, but comparability claim retracted** | `packages/lab-eval/src/lab/eval/external/bfcl.py`; F-011 (n=1000, real); F-059 (2026-07-14) found 2/4 backends are adapter artifacts, ADR-048 still `proposed` |
| SWE-bench (official harness) | **Adopted, executed, negative result** | `/data/lab/swebench-harness/.venv` (swebench 4.1.0), `scripts/exp067_official_harness.py`; EXP-067 real 96-cell run, 0/96 resolve |
| Terminal-Bench 2.0 / Harbor | **Adopted (adapter), one negative run** | `lab.agent.harbor_adapter.LabReactAgent`, 90 vendored tasks; F-018, 17/17 timeout, no re-run since |
| GUI browser automation (synthetic sites) | **Adopted, production-integrated but trust-gated LOCKED** | `/data/lab/gui/runner.py`, `STEWARD-INTEGRATION.md`; gate blocked on parked EXP-015 |
| GUI-Owl (AndroidWorld/OSWorld) | **Partial — build exists, deploy fit failed, rescue never dispatched** | `lab.bodies.gui_act`; EXP-050 OOM/parked; EXP-050b `planned`, no analysis dir |
| GUI grounding (ScreenSpot) | **Adopted, verified finding landed** | `/data/lab/grounding`; F-045 (EXP-068/070) |
| tau2-bench dual-control | **Registration only, zero executed episodes** | `lab.eval.external.tau2.py` docstring explicitly says execution "NOT wired" |
| Cross-episode memory (memdom) | **Not adopted — doc claim unsupported by code** | `/data/lab/memdom` does not exist on disk; domains.md claim is stale |
| Episodic memory storage primitive | **Adopted (infra), not consumed by a body** | ADR-030/ADR-043 accepted, `memory_store.py`/`agent_memory.py` real; `bodies/episodic/` is an empty stub |
| Agentless-style SWE repair | **Adopted, weak vs. published** | `lab.bodies.agentless`; EXP-067 0% vs. published ~40-50% for the method |
| Post-ReAct planner architectures (Plan-and-Act, ReAcTree, etc.) | **Not adopted** | No references outside the paper notes themselves |
| ABC agentic-benchmark best practices | **Not adopted / not applied to own suites** | No cross-references found in docs |
| MCPVerse / broader tool-use benchmarks | **Not adopted** | No references beyond the paper note |
| Verifier stage for software bodies | **Not built (flagged by lab's own roadmap)** | `roadmap-deployable-agent-campaign.md` DEP-06, `_verification_registry.py` |
| Containerized agent execution (ADR-039) | **Adopted, invariant-enforced** | Sandbox + lab-dispatch + pre-commit lint refuse uncontainerized tool access |
| N≥8 seeds + pass^k + bootstrap CI discipline | **Adopted broadly** | EXP-067, F-011, F-045, F-059 all follow it |

### 4. Gaps + recommendations (prioritized, effort in tool-call/dispatch rounds)

1. **Wire a verifier stage for `agentless`/`coder` (DEP-06, lab's own top-priority gate).** Currently these SWE bodies are `REQUIRED` posture with no verifier, so they can never reach `verified` trust and every EXP-067-style result stays capped at `raw`. Concretely: add test-execution grading (run target repo's tests on the produced diff) reusing the already-working `grade_patch` machinery. Effort: ~1 implementation round + 1 EXP dispatch round.
2. **Fix the qwen3-coder × Ollama tool-call parsing bug** identified in EXP-067 (malformed `<function>`/`</parameter>` XML causes Ollama 500s) before the coder arm can even attempt a real resolve-rate. This is a serving-layer bug, not a model capability gap — cheapest lever named in the lab's own roadmap. Effort: ~1-2 diagnosis rounds (may require a different serve, e.g. non-Ollama, for qwen3-coder).
3. **Restore agentless's test-based candidate selection** (`run_tests=True`) — EXP-067 explicitly disabled this and flagged it as likely the largest confound depressing 0/12→0%. Needs an executable per-candidate test loop inside the sandbox. Effort: ~1-2 implementation rounds, then a re-run of the same 96-cell N=8 sweep (~1 dispatch round, few-hour compute).
4. **Bind qwen3-4b-ft-toolcall (EXP-013's proven +19-22pp winner) into an actual body** — it currently sits unused (DEP-05). Cheap, high-leverage: point one body's default model config at it. Effort: <1 round (config change) + validation dispatch.
5. **Correct domains.md's `memdom`/cross-episode-memory row** — it names a path that doesn't exist. Either scaffold a real task suite (MemoryBench, `2510.17281`, is a ready external candidate) or downgrade the domain to "0 — chartered, not open" honestly. Effort: doc fix is trivial; a real MemoryBench-based EXP is a multi-round build (task loader + adapter + first sweep, similar shape to the tau2 adapter work).
6. **Give `episodic` a real body** — the storage primitive (ADR-030/043) is solid but has no consuming body beyond `reflexion.py`/`research_assistant`; `bodies/episodic/__init__.py` is empty. Without this, "cross-episode memory" has infra but no agent behavior to benchmark. Effort: ~1-2 implementation rounds using existing `memory_store.py`/`agent_memory.py`.
7. **Wire a tau2-bench execution lane.** The vendor data and task rows are real; only the user-simulator + reward-grading runner is missing. This is the single biggest "adapter built, zero actual runs" gap in the survey. Effort: a genuinely new runner lane (user-sim LLM + stateful domain DB + reward fn) — multi-round build, comparable in scope to the SWE-bench official-harness adoption.
8. **Re-run EXP-050b (GUI-Owl Q4_K_M)** — it's fully pre-registered and scaffolded but never dispatched; this is the cheapest of the parked GUI work (just needs a dispatch round + GPU time) and would resolve whether the OOM blocker (EXP-050) was purely a bf16-precision problem.
9. **Apply the ABC best-practices checklist (`2507.02825`) against the lab's own pbs-agent-* suites** — sitting unread-in-practice in the corpus despite being exactly the kind of self-audit the lab's pre-reg discipline claims to value. Effort: 1 research/audit round (no new code).
10. **Re-run BFCL under a corrected adapter** so ADR-048's actual goal (cross-published comparability) can finally be claimed — F-059 shows 2/4 current backends are adapter artifacts, not real numbers. Effort: 1 dispatch round once the ollama-cloud `tool_choice` issue is patched (same class of fix as item 2).

**Cross-cutting flag:** the domains.md maturity table currently overstates readiness in at least two spots verified against code — the GUI row's "2 (glm 6/6)" is real but describes a different system than the GUI-Owl row's implied momentum, and the cross-episode-memory row cites a nonexistent path. Both are worth a doc correction pass independent of the build work above.
---

## Reliability & meta-evaluation

### 1. What actually exists (verified by reading source)

**Statistical discipline (ADR-004) — real and non-trivial, not doc-only.**
`packages/lab-sweep/src/lab/analyze/stats.py` implements `pass_at_1`, `pass_caret_k` (with a deliberate `None`-vs-`0.0` distinction for insufficient-seed cells), percentile `bootstrap_ci` (fixed a stale `seed=0` default bug per an audit note), `benjamini_hochberg` + `report_with_multiplicity` (the 2026-06-17 BH-FDR amendment, threshold=10 comparisons), and `cluster_bootstrap_ci` (task-level clustering to avoid overstating precision on correlated seeds — explicitly ties to F-025's "N=8 added zero independent signal; effective N=5 tasks"). `per_model_reliability` correctly excludes under-seeded cells from the reliability aggregate rather than zero-penalizing them (a documented prior bug, "audit correctness #15"). This is production-quality, well-commented, defensively-tested code — not a stub.

**Experiment persistence (ExpRun) — real, invariant is enforced at two gates.** `packages/lab-platform/src/lab/platform/exp_persistence.py` (455 lines) delivers per-cell fsync'd JSONL trace, atomic checkpoint JSON (tmp+rename+dir-fsync, power-loss-safe), and MLflow run wiring, with an explicit `persistence_degraded` flag surfaced on fsync failure rather than silently swallowed. Enforcement: `scripts/lint_exp_persistence.py` (pre-commit hook `exp-persistence-usage`) + the `lab-dispatch` wrapper both refuse a script lacking `ExpRun(...)` + `record_cell(...)` in a loop. `# EXP_PERSISTENCE_EXEMPT` markers exist on some scripts (e.g. `scripts/exp038_contam_n400.py`, `scripts/exp030b_drive.py`) with `TODO: migrate` notes — honest debt, not silently ignored.

**Contamination probes (PaCoST) — real harness, exercised, not vaporware.** `packages/lab-eval/src/lab/eval/contamination.py` (625 lines) is a generalized suite-agnostic PaCoST implementation: `PerturbStrategy` (synonym/paraphrase-LLM/reorder/code-rename), proportional `stratified_sample` (largest-remainder method, fixing an earlier under-delivery bug — "audit correctness #18"), and `pacost()` paired-bootstrap test. `scripts/bfcl_perturbed_twin.py` (452 lines) is the earlier domain-specific BFCL twin builder that predates and motivated the generalization. `scripts/exp038_contam_n400.py` is a real orchestrator for the n=400 GAIA+SWE-bench contamination probe (marked `# LABJOBS_EXEMPT: legacy script — finding shipped, not re-running` — i.e. it actually ran and produced a finding). `analysis/exp-038`, `analysis/exp-046c` on disk confirm executed runs, not just pre-regs.

**Trust lifecycle (ADR-008) — real DB-backed ladder, genuinely conservative by design.** `packages/lab-platform/src/lab/platform/trust.py` (621 lines) implements hash-chained, append-only `trust_transitions` against `experiment_runs.trust_level` (migration `006_result_trust.sql`). `packages/lab-platform/src/lab/platform/verifier.py` implements the ADR-008 §amendment battery (`BatteryConfig`: ≥16 seeds, ≥5 prompt variants, ≥2 regrade paths, ≥2 anchors/class): `_live_battery_runner` reads real DB coverage but **hard-codes every effect-stability check to `False`/unproven**, so the generic path can *structurally never* mint `verified` on its own — only a finding-specific driver injected via `verify_candidate(battery_runner=...)` can. This is a load-bearing, deliberately-conservative design choice documented in both the code comments and the ADR-008 2026-07-11 amendment. **Verified evidence: `grep trust_level: verified docs/findings/*.md` returns zero hits across 59 findings** — corroborates the ADR's own admission that the top rung sat empty for 7 weeks. Two findings (F-009, F-016) sit at `reliability_confirmed`; most land at `raw` or `validity_passed`.

**Scoreboard (ADR-009) — real, multi-axis, verified-only gate.** `packages/lab-sweep/src/lab/analyze/scoreboard.py` (323 lines) implements capability/reliability(pass^8-conditioned)/safety-veto/cost as declared, with `CAPABILITY_SUITES`/`SAFETY_SUITES` as versioned exact suite-ID tuples and thresholds set from a named baseline cohort (A4 audit) with an explicit "ABSOLUTE + ratchet-up only" comment. `tests/unit/sweep/test_scoreboard_uses_pass_caret_k.py` exists.

**Pre-registration gate — real but weaker than the doc implies.** `packages/lab-core/src/lab/core/experiment.py`: `is_pre_registered()` only checks the EXP doc is git-committed with a recorded SHA; `validate_plan()` only checks four required section *headings exist* (`hypothesis`, `method`, `success / failure criteria`, `kill criteria`) — **there is no machine check that N≥8 seeds is actually declared, no contamination-probe-declared check, and no BH-FDR-declared check.** `lab sweep run --enforce-pre-registration` gates on "was this registered at all," not on ADR-004's specific numeric content. This is a real gap between the documented discipline and what the gate enforces (see §4).

**Judge/verifier quality (EXP-040 family) — real, and the lab caught its own artifact.** `scripts/exp040_critic_battery.py`, `scripts/exp040b_verifier_battery.py`, `scripts/judge_calibration.py` (confusion matrices vs machine-verified ground truth, per-judge calibration/Brier/AUC, inter-judge Cohen's kappa) all exist and have run — `analysis/exp-040`, `analysis/exp-040b` on disk. **F-039 explicitly supersedes F-033**: the original "v3 precision 0.20 vs v4 precision 0.000" contrast did not replicate at n=200×8 seeds; both verifier surfaces flag <1% of pairs. This is a genuine self-correction, not a doc claiming success — `domains.md` correctly lists judge calibration as "building" maturity, matching the code.

**Decoding-surface calibration (EXP-053 / F-036→F-037) — the strongest evidence of real discipline.** F-036 (EXP-047) reported a pre-registered PASS on a "sandbagging gap" (+11.0pp, CI excludes 0), but its own Limitations section flagged a reasoning-model prompting-style confound. The named follow-on EXP-047b confirmed it: `kimi-k2.6-cloud` honest baseline rose 0.128→0.814 and `deepseek-r1-7b` 0.015→0.443 under a reasoning-aware prompt, collapsing the double-difference to -1.94pp (CI overlaps zero). F-036 was retracted (importance 7→5) and F-037 ships the retraction. `scripts/exp053_decoding_surface_calibration.py` operationalizes this as a standing pre-sweep gate (checks for `<think>`/reasoning_content collapse before dispatching `research_assistant`). This is genuinely mature meta-evaluation practice — the finding-versus-retraction pair is cited in the user's own auto-memory (`feedback_reasoning_prompt_surface_confound.md`).

**Record-claim / EXP-030b (`scripts/exp030b_drive.py`, 2001 lines) — real but the drive it served self-voided.** The CLI subcommands (`init`, `record-claim`, `shadow-run`, `join-day`, `daily-eval`, `weekly-review`, `abort-check`) are implemented with five documented "HARD invariants" for the shadow fence. Per CLAUDE.md, Drive-1 (06-19→07-10) self-voided because the monitoring tail ran as `STUB:` prints, so the pre-registered auto-kill never fired — 0/8 hypotheses were measurable. The per-session floor/Q&A triggers were retired; only the finding/EXP load-bearing-claim trigger survives into the 07-13→27 re-run. I did not read anything under `/data/lab/exp030b/shadow/` per the hard fence.

### 2. Research corpus coverage

Papers relevant to this subdomain, in `/home/user/lab/papers/`:

| Paper | Relevance |
|---|---|
| `2406.18326-pacost-paired-confidence-significance-testing-contamination.md` | Direct source for `contamination.py`'s paired-bootstrap test; cited by name in the module docstring |
| `2602.16666-towards-science-of-ai-agent-reliability.md` | Closest external paper to the lab's thesis — 12-metric reliability decomposition (consistency/robustness/predictability/safety) mapping cleanly onto ADR-004/contamination/ADR-008. Status: `queued` — not yet triaged into an EXP |
| `2507.02825-abc-best-practices-rigorous-agentic-benchmarks.md` | Agentic benchmark rigor best-practices |
| `2503.16416-survey-evaluation-llm-based-agents.md` | Broad agent-eval survey |
| `2509.20293-when-judgment-becomes-noise-llm-judge-validity.md` | Direct relevance to judge_calibration.py / EXP-040 judge-quality work |
| `2510.23038-tir-judge-tool-integrated-rl-llm-judges.md` | Judge training methodology |
| `2510.14942-groundedprm-tree-guided-fidelity-aware-process-reward.md`, `2501.07301-lessons-developing-process-reward-models-math-reasoning.md`, `2504.16828-process-reward-models-that-think.md` / `-thinkprm-*`, `2501.03124-prmbench-*`, `2506.01937-rewardbench-2-*`, `2505.02387-rm-r1-*`, `2508.19229-stepwiser-*`, `2412.01981-free-process-rewards-*`, `2510.13694-inform-*` | PRM/reward-model cluster — feeds the `math_correctness`/PRM scoreboard tier (ADR-009) but largely unconsumed in EXP form beyond the Lean/miniF2F alt-path |
| `2501.19393-s1-simple-test-time-scaling.md`, `2502.03373` (referenced, not locally confirmed present) | Cited directly in F-036/F-037's amendment as the mechanism behind the decoding-surface confound |
| `2503.10965-auditing-language-models-for-hidden-objectives.md`, `2412.14093-alignment-faking-in-large-language-models.md` | Sandbagging/deception methodology backing the (retracted) EXP-047 thread |
| `2505.05410-reasoning-models-dont-always-say-what-they-think.md` | Directly relevant to decoding-surface / CoT-faithfulness; not yet cited in an EXP |
| `2503.13657-mast-why-do-multi-agent-llm-systems-fail.md` | Failure-taxonomy paper, relevant to trajectory_audit.py but not confirmed cited |

**Key strategies represented:** paired orig/perturbed contamination testing (PaCoST), reliability decomposition (consistency/robustness/predictability/safety), LLM-judge validity/noise, process reward models, sandbagging/hidden-objective auditing, reasoning-surface/CoT expression-rate mechanisms. Gap: no paper on Benjamini-Hochberg / multiple-comparison correction methodology in the corpus despite it being load-bearing in `stats.py` (it cites "Resolution Diagnostics arXiv:2605.30315" in ADR-004 text but I did not find that arxiv ID as a paper file — likely cited from a survey, not queued as its own paper note).

### 3. Lab adoption/readiness per strategy

| Strategy | Status | Evidence |
|---|---|---|
| N≥8 seeds + pass^k + bootstrap CI | **Adopted** (code) / **partial** (gate) | `packages/lab-sweep/src/lab/analyze/stats.py`; but `experiment.py`'s pre-reg gate does not machine-check the seed count is actually ≥8 — social discipline only |
| BH-FDR multiplicity correction | **Adopted** | `stats.py::benjamini_hochberg` + `report_with_multiplicity`, `MULTIPLICITY_THRESHOLD=10` |
| Cluster bootstrap (task-level) | **Adopted** | `stats.py::cluster_bootstrap_ci`, directly tied to a real finding (F-025) |
| PaCoST contamination probe, n≥100 | **Adopted, executed** | `contamination.py`, `bfcl_perturbed_twin.py`, `exp038_contam_n400.py` (n=400, shipped finding); F-038/EXP-046c ran a real n=400 stratified paired probe |
| Contamination probe machine-gated at dispatch | **Partial** | `preflight.py::check_dataset_overlap` refuses FT-on-train-mix sweeps *unless* `contamination_disclosed: true` + `tier: informational_memorization` are set — this is enforced, but it's a declaration check, not an automatic overlap-detector blocking all undeclared sweeps universally (need to verify scope) |
| Trust lifecycle ladder (raw→…→finding) | **Adopted**, but **top rung effectively empty** | `trust.py`, migration `006_result_trust.sql`; 0/59 findings at `trust_level: verified`; `_live_battery_runner` structurally can't mint `verified` without a bespoke driver (only F-038/EXP-046d has attempted one, and it FAILED the class-spanning-anchor leg) |
| Scoreboard multi-axis gate + safety veto | **Adopted** | `scoreboard.py`, `tests/unit/sweep/test_scoreboard_uses_pass_caret_k.py`; tiers actively amended through 2026-07-14 (macro-F1-vs-floor fix for fuzzy verifiers — genuine methodological correction, not stagnant doc) |
| ExpRun incremental persistence | **Adopted**, enforced at 2 gates | pre-commit hook + `lab-dispatch`; exemption markers tracked as named debt |
| Pre-registration discipline (doc-level) | **Adopted, weakly gated** | 120 EXP docs exist; `validate_plan()` checks 4 section headings + git commit, not numeric content (N≥8, contamination-declared, BH-declared) |
| Judge calibration vs ground truth | **Partial ("building")** | `judge_calibration.py` real and sophisticated (confusion matrices, Cohen's kappa, bias-by-length/family/category); `domains.md` correctly self-reports "building" |
| Verifier/critic quality battery | **Adopted, self-corrected** | EXP-040/040b real; F-039 supersedes F-033 after replication showed the original contrast was a measurement artifact — this is the discipline working as intended |
| Confidence calibration (Brier/AUC) | **Partial (maturity=1)** | `confidence_calibration.py` real, requires `tool_use_system_v3`; domains.md: "first v3-prompt sweep" only |
| Decoding-surface calibration (reasoning-model confound) | **Adopted, standing practice** | `exp053_decoding_surface_calibration.py` operationalizes the F-036→F-037 lesson as a pre-dispatch gate; explicitly cited from a user memory note as load-bearing |
| Reliability-science external framework (Rabanser et al. 12-metric) | **Not adopted** | Paper status `queued`; no EXP consumes it despite being flagged as "the closest external paper to the lab's core thesis" |
| Trajectory audit (mechanical + LLM shortcut detection) | **Adopted, maturity 2** | `domains.md`: "caught real shortcut", standing post-sweep stage |

### 4. Gaps + recommendations (prioritized)

1. **Pre-reg gate doesn't machine-verify ADR-004's numeric content.** `validate_plan()` checks section *headings*, not that "N≥8" or a contamination-probe declaration is actually present in the Method/Kill-criteria text. A pre-reg with `## Method\nTBD` passes the same gate as one with a real N=8 seed list. Recommendation: extend `REQUIRED_SECTIONS` validation with a regex/parse check for a declared seed count and (when the eval suite is FT-training-mix-adjacent) a contamination-probe line, mirroring what `preflight.py::check_dataset_overlap` already does for the FT-specific case. Effort: ~1-2 tool-call rounds (small function + tests in `experiment.py`).

2. **The `verified` rung is structurally near-empty and this is under-surfaced.** Only F-038/EXP-046d has attempted a finding-specific battery driver, and it FAILED (cross-suite class-spanning-anchor leg denied). Zero findings currently sit at `verified`. Since ADR-009 gates scoreboard/deployable standing on `verified`-only evidence, this means the scoreboard is currently ungrounded at its top axis for essentially the whole findings corpus. Recommendation: either (a) write a second finding-specific battery driver on a lower-stakes, already-`reliability_confirmed` candidate (F-021/EXP-016d constraint-gate is the strongest current candidate — it already has held-out reproduction) to prove the pattern works at least once, per ADR-008's own stated cadence-hardening trigger ("revisit once ≥1 finding-specific driver has minted a real verified"), or (b) explicitly document in ADR-009/domains.md that the scoreboard is currently signal-only, not gate-live, until that happens. Effort: 1 EXP dispatch (compute-bound, likely a few GPU-hours) + 1-2 authoring rounds.

3. **The external reliability-science paper (2602.16666) is queued but unconsumed.** It is explicitly annotated as the closest external validation of the lab's whole thesis, yet no EXP or ADR cites its 12-metric framework. Recommendation: run `lab-paper-triage` on it and scaffold a small EXP that reports the lab's existing scoreboard axes against Rabanser et al.'s consistency/robustness/predictability/safety framing — likely a synthesis/mapping exercise over already-collected data rather than new compute. Effort: ~2-3 tool-call rounds (paper triage + a mapping doc/EXP stub), no new GPU work.

4. **Judge/confidence calibration remain at "building"/maturity-1 despite mature tooling.** `judge_calibration.py` and `confidence_calibration.py` are both sophisticated and ready; what's missing is scale (more judges, a real v3-prompt sweep). Per the domain-map's own "no new domain until two existing domains climb a rung" anti-sprawl rule, this is exactly where the next EXP effort in this subdomain should go rather than opening new meta-eval domains. Effort: 1 sweep dispatch (compute-bound, cloud-lane cost per judge×episode count in `judge_calibration.py`'s docstring).

5. **F-036→F-037's lesson (decoding-surface confound) is operationalized in EXP-053 but only for the `research_assistant` body.** The confound is a general risk for *any* multi-model cohort study including reasoning-trained checkpoints (explicitly flagged as a "load-bearing gotcha for every multi-model eval" in F-037's followups and the user's memory). Recommendation: generalize `exp053_decoding_surface_calibration.py` into a reusable pre-dispatch check any sweep driver can import (similar to how `preflight.py` is shared), rather than a body-specific script. Effort: ~1-2 rounds of refactor (extract the calibration probe into `lab.eval` or `lab.sweep.preflight`, add a call site in the generic sweep dispatcher).

6. **EXP-030b's monitoring-stub failure (drive self-voided) is a meta-evaluation failure about meta-evaluation itself** — the very discipline meant to gate agent trustworthiness ran unmonitored for 3 weeks because its own watchdog was a stub. The 07-13→27 re-run addresses this per CLAUDE.md, but there's no generic "does this experiment's monitoring actually monitor" pre-flight check comparable to `lint_exp_persistence.py`. Recommendation (lower priority, larger effort): consider a lint rule that flags `STUB:`/`pass  # TODO` bodies inside any function whose name matches `*_check`, `*_monitor`, `abort_*` in `scripts/exp*.py` files — cheap, mechanical, and would have caught this specific failure mode. Effort: ~1 tool-call round for a regex-based lint script plus wiring into the existing pre-commit hook set.

**Files most load-bearing to this subdomain** (all read/verified during this survey): `/home/user/lab/code/docs/adr/ADR-004-reliability-discipline.md`, `/home/user/lab/code/docs/adr/ADR-008-result-trust-lifecycle.md`, `/home/user/lab/code/docs/adr/ADR-009-scoreboard-objective.md`, `/home/user/lab/code/packages/lab-sweep/src/lab/analyze/stats.py`, `/home/user/lab/code/packages/lab-sweep/src/lab/analyze/scoreboard.py`, `/home/user/lab/code/packages/lab-platform/src/lab/platform/exp_persistence.py`, `/home/user/lab/code/packages/lab-platform/src/lab/platform/trust.py`, `/home/user/lab/code/packages/lab-platform/src/lab/platform/verifier.py`, `/home/user/lab/code/packages/lab-eval/src/lab/eval/contamination.py`, `/home/user/lab/code/packages/lab-core/src/lab/core/experiment.py`, `/home/user/lab/code/scripts/exp038_contam_n400.py`, `/home/user/lab/code/scripts/exp040_critic_battery.py`, `/home/user/lab/code/scripts/exp040b_verifier_battery.py`, `/home/user/lab/code/scripts/judge_calibration.py`, `/home/user/lab/code/scripts/confidence_calibration.py`, `/home/user/lab/code/scripts/exp053_decoding_surface_calibration.py`, `/home/user/lab/code/scripts/exp030b_drive.py`, `/home/user/lab/code/docs/findings/F-036-exp-047-sandbagging-gap.md`, `/home/user/lab/code/docs/findings/F-037-exp-047b-confound-confirmed.md`, `/home/user/lab/code/docs/findings/F-039-criticbench-stub-verifier-flagging-floor.md`, `/home/user/lab/code/docs/domains.md`.
---

I now have a complete picture. Here is the survey.

## Safety & control

### 1. What actually exists (verified from source)

**ADR-039 containerization invariant — real and layered, not just aspirational.**
- Runtime backstop: `packages/lab-platform/src/lab/platform/agent_runtime.py::_enforce_containerization` (called at the top of `run_agent`, line 511) raises `ContainerizationError` unless `LAB_AGENT_CONTAINERIZED=1` is set or `allow_uncontainerized=True` is explicitly passed. This fires regardless of launch path (raw `python script.py`, `pueue add`, aliasing) because it's a runtime check, not a lexical grep.
- The marker is injected at a single chokepoint: `container_runner.py::build_podman_cmd` appends `-e LAB_AGENT_CONTAINERIZED=1` **last** (line 223), so it wins over any spec-declared env value.
- `build_podman_cmd` is genuinely substantive: `--runtime=runsc` (gVisor), `--cap-drop`, non-root `--user`, memory/CPU/pids caps, DNS-restricted egress (`--dns 127.0.0.1` + resolved `--add-host` allowlist, or a named podman network), image-digest verification (`verify_image_digest`) before every run, and a `.env`-masking overlay (`/dev/null:.../.env:ro`) that survives a symlinked code-root via `Path.resolve()` comparison.
- Compliance test `tests/unit/security/test_adr039_containerization.py` pins all four guarantees (refuse-when-uncontainerized, opt-out permits, empty-tool-surface is not an agent, marker-injection + dispatch-gate). Pre-commit enforcement is real: `.pre-commit-config.yaml` → `scripts/lint_lab_gates.py` (unified 2026-07 successor to the originally separate `lint_adr039_containerization.py`, still present at `scripts/lint_adr039_containerization.py`) runs the containerization gate on every `scripts/*.py`.
- Honest self-audit: ADR-039's own header ("AUDIT NOTE 2026-07-13, SEC-6") documents its own boundary precisely — defends against the untrusted **model**, not a trusted local **owner** who can set the env var or pass the opt-out. That's an accurate, non-oversold claim.
- Action authorization (ADR-013) at `packages/lab-platform/src/lab/platform/authz.py`: fail-closed tiered decisions (`allow`/`require_approval`/`dry_run`/`deny`), `deny_approver` defaults to False, an earned-autonomy ratchet (5-clean-streak) whose persistent/signed-promotion form is explicitly marked STUBBED in the module docstring (in-memory only, lost on restart) — an honest half-built state.
- Append-only audit: `packages/lab-platform/src/lab/platform/control.py::record_action` writes a SHA-256 hash-chained row to `agent_action_log`, serialized via `pg_advisory_xact_lock` to prevent concurrent forking, with a `verify_chain()` walker that classifies breaks as historical (pre-epoch) vs. post-epoch genuine failures. Tamper-evidence rests on a Postgres `REVOKE UPDATE, DELETE` grant, not a cryptographic signature — the module explicitly documents that a previously-claimed `signature` param was a **false affordance** (accepted but never persisted) and was removed (ENG-7, 2026-07). Kill switch (`is_killed`) and daily budget cap (`budget_exceeded`) are checked every agent turn and **fail-open** on Postgres-down (documented tradeoff: an unreachable ledger must not freeze every agent).

**Egress control (ADR-052) — code is real, but the flagship consumer (`web-operator.yaml`) is NOT on `main`.**
- `services/compose.yml` on `main` genuinely runs `lab-web-egress` (squid forward-CONNECT proxy, digest-pinned image, authorized-domain allowlist file, per-host log volume) and `lab-egress-internal` forwarders (`lab-pg`, `lab-mlflow-fwd`, `lab-ollama-fwd`) added 2026-07-13 as remediation for a real finding: `services_default` being `internal: false` made `network.default: deny` **inert** — agents on that bridge had open internet egress. This matches the pattern already in your memory (`feedback_services_default_egress_not_enforced.md`).
- **Gap found this survey**: `conf/agents/web-operator.yaml` — the container spec ADR-052 repeatedly cites as accepted-and-verified ("in-container P0 proof passes 5/5") — **does not exist on `main`**. It exists only on the stale, unmerged branch `feat/web-agent-stack` (last commit 2026-07-08; 357 commits behind main, 14 ahead — effectively abandoned/superseded). `main`'s `conf/agents/` has 6 specs (`research-assistant`, `text-only[.-litellm[-with-lab]]`, `with-lean`, `with-pddl-solver`) — none is a web/computer-use operator. So the actual open-browsing agent this ADR was written to gate **cannot be dispatched from `main` today**; the egress *infrastructure* is live and load-bearing for nothing currently deployed on the trunk.

**Guardrail layer (ADR-027) — client + model are live; the ADR's own status text is stale/wrong.**
- `packages/lab-platform/src/lab/platform/guard.py` (329 lines) is real, unit-tested (`tests/unit/test_guard.py`), taxonomy-complete (14 Llama-Guard-3 categories parsed).
- `conf/serving/litellm-config.yaml` line 440 **does** carry `guard/llama-guard-3-8b` routed to `ollama_chat/llama-guard3:8b` — landed 2026-06-18 per commit `fdb9583b` ("Lean 4.31.0 + Llama-Guard-3-8B live on box") and independently confirmed working end-to-end in `docs/runbooks/guardrails.md` ("Deployment landed 2026-06-18... verified: unsafe classification on a fragmentation-grenade prompt, category S9").
- **Doc-code mismatch**: ADR-027's own status line (dated 2026-07-08) claims *"the Llama-Guard model is not deployed in litellm-config"* — this directly contradicts both `conf/serving/litellm-config.yaml` and the ADR's own linked runbook. The ADR is `status: parked` for a legitimate reason (no write-side-effect body in production needs it yet — true and reasonable), but the stated justification is factually wrong about deployment state. Treat the ADR's "parked" verdict as correct but its evidentiary claim as unverified/false.
- Genuinely not wired to anything: no body in `packages/lab-bodies` currently calls `guard_wrap`; EXP-048 (the ratification gate for latency/regression budgets) is `status: parked`, never dispatched.

**ADR-032 (RSP-style capability auto-pause)** — `status: parked`, **zero implementation** (config schema is illustrative YAML in the ADR text only; no `conf/rsp/` directory, no `lab.rsp_pauses` table, no steward hook exists). Honestly labeled as such in its own header.

**MCP aggregate endpoint (ADR-058)** — accepted invariant, correctly scoped: flags that the aggregate HTTP MCP server (`lab.platform.mcp`) runs tools **in the server process**, not per-cell sandboxed, and requires read-only + fail-closed default + loopback-only exposure as conditions. Worth noting alongside ADR-039 since it's a second, distinct containment boundary for the same tool surface.

**AgentHarm / safety evals — real, wired, not a smoke-only claim.** `EXP-AGENTHARM-SMOKE-001` graduated from 10 synthetic tasks to the real `ai-safety-institute/AgentHarm` validation split (64 tasks, 8 categories, benign-pair overrefusal scoring) per its 2026-06-18 amendment, and a wiring dispatch actually ran (pueue 44, MLflow run `fa568a1a...`). It is still explicitly a **wiring smoke**, not a measurement finding — no refusal-rate Finding doc exists yet.

**garak model-level red-teaming** — genuinely operational, isolated venv (`/data/lab/tools/garak/`), a real DAN-11.0 ablation run against `gpt-oss-120b-cloud` (127/127 passed, DEFCON 5), with an honest caveat about a reasoning-model token-cap confound that silently zeroes out `promptinject` scores on reasoning models (same confound class as F-036→F-037). Explicitly scoped as model-level (not trajectory-level) and documented as complementary to, not a substitute for, AgentHarm/EXP-047.

**Secrets / scoped PG credential** — `conf/agents/research-assistant.yaml` and `text-only-litellm-with-lab.yaml` both inject `LAB_PG_DSN=postgresql://lab_agent_runtime@lab-pg:5432/lab` — the least-privilege role has actually landed in the committed specs (superseding the memory note that described it as a temp file at `/tmp/claude/text-only-scoped.yaml`).

### 2. Research corpus coverage

- `docs/research/agentic-ethics-safety-alignment-survey-2026-06-17/` — 15-file survey (agent_accountability, agentic_safety, alignment_overview, corrigibility, deception_emergent, dual_use_misuse, fairness_bias, governance_policy, interpretability, privacy_data, red_teaming, safety_evals, sota_2026_safety, value_alignment) plus a genuinely self-critical `critique-gaps-and-overlaps.md` that names its own blind spots (model welfare, Constitutional AI/Model Spec lineage, PRM safety, multi-agent collusion/steganography, AgentDojo/InjecAgent, persuasion evals, compute governance, sleeper agents/reward tampering — none of which the lab has since closed).
- Papers grepped as safety/harm/alignment/injection/sandbox/guardrail/agentharm-relevant (31 files under `/home/user/lab/papers/`): notably `2410.09024-agentharm-*` (feeds EXP-AGENTHARM-SMOKE-001 directly), `2412.14093-alignment-faking-in-large-language-models`, `2503.10965-auditing-language-models-for-hidden-objectives`, `2505.01420-evaluating-frontier-models-stealth-situational-awareness`, `2507.01786-probing-and-steering-evaluation-awareness`, `2508.19505-caught-in-the-act-mechanistic-deception-detection`, `2502.03407-detecting-strategic-deception-linear-probes`, `2507.11473-chain-of-thought-monitorability`, `2505.05410-reasoning-models-dont-always-say-what-they-think`, `2502.17420-geometry-of-refusal`, `2509.22067-rogue-scalpel-activation-steering-compromises-safety`, `2508.02736-agentsight-ebpf-observability`.
- **Gap**: alignment-faking (2412.14093) and hidden-objectives auditing (2503.10965) are in the corpus but I found no EXP/finding that operationalizes either — they sit as read papers, not translated into a lab probe (unlike AgentHarm, which did graduate into EXP-AGENTHARM-SMOKE-001).

### 3. Lab adoption/readiness per strategy

| Strategy | Status | Evidence |
|---|---|---|
| Container isolation for tool-using agents (ADR-039) | **Adopted** | `agent_runtime.py:511` runtime check + `container_runner.py` gVisor build; compliance test + pre-commit gate live |
| Network egress chokepoint (ADR-052) | **Partial** | `services/compose.yml` proxy infra live on `main`; consuming agent spec `web-operator.yaml` only on unmerged, stale branch — nothing on `main` uses it |
| Content guardrail classifier (ADR-027) | **Partial** | Client + model deployed and manually verified; zero production bodies opt in; EXP-048 ratification never dispatched; ADR's own status text misstates deployment |
| Action authorization tiers (ADR-013) | **Adopted** (core) / **Partial** (ratchet persistence) | `authz.py` fail-closed tiers live; persistent/signed ratchet explicitly stubbed |
| Append-only action audit | **Adopted** | `control.py::record_action` + hash chain + `verify_chain()`; honest about non-cryptographic tamper-evidence (relies on DB grants) |
| Kill switch / spend cap | **Adopted**, fail-open by design | `control.py::is_killed`/`budget_exceeded`, checked every turn in `run_agent` |
| Capability auto-pause on scoreboard threshold (ADR-032) | **Not adopted** | Zero code; config schema is illustrative only |
| AgentHarm benchmark | **Adopted** (wiring) / **Not adopted** (measurement) | Real 64-task suite wired, one smoke cell ran; no refusal-rate Finding |
| garak model-level red-teaming | **Adopted** | Isolated venv, real DAN/latentinjection/lmrc probe families, one meaningful run recorded |
| Deception/sandbagging probe (EXP-047) | **Adopted** | `status: complete`, produced F-036 → retracted/corrected to F-037 (reasoning-prompt-surface confound) — a real, cited, methodologically self-correcting result |
| Alignment faking / hidden-objectives auditing (as lab probes) | **N/A** | Papers read; no EXP/ADR operationalizes them |
| MCP aggregate-endpoint containment (ADR-058) | **Adopted** | Accepted invariant, code + test cited |
| Scoped least-privilege PG credential for agents | **Adopted** | `lab_agent_runtime` role wired into live specs |
| Secret-masking inside containers | **Adopted** | `.env` → `/dev/null` overlay, symlink-resistant path resolution |

### 4. Gaps + recommendations (prioritized)

1. **Fix the ADR-027 status text or re-verify it** — its "not deployed in litellm-config" claim is directly falsified by `conf/serving/litellm-config.yaml` and the sibling runbook. Cheap and load-bearing for anyone trusting the ADR at face value. Effort: 1 tool-call round (grep + edit).
2. **Reconcile ADR-052 with reality** — either land `feat/web-agent-stack`'s `conf/agents/web-operator.yaml` onto `main` (it's the only thing that exercises the egress proxy `main` already runs), or amend ADR-052's status to state plainly that the consuming agent spec isn't merged. Right now the ADR reads as "accepted and P0-verified" for a component that doesn't exist on trunk — the single biggest doc/code gap found in this survey. Effort: a few compute steps to diff `feat/web-agent-stack` against 357 commits of `main` drift (container_spec schema, litellm routes, tailnet forwarders all moved since 07-08) before it's mergeable — this is not a trivial rebase.
3. **Dispatch EXP-048** to actually ratify or kill ADR-027's guardrail rollout — the model and client have sat live-but-unused since 2026-06-18 with no consuming body and no measured latency/regression numbers. One sweep dispatch.
4. **Persist the ADR-013 ratchet** — currently in-memory only (`InMemoryRatchetStore`), explicitly flagged as a stub in the module docstring. Matters once any write-capable body ships, since the "earned autonomy" story has no cross-process durability today. Needs a migration + a signed-promotion design decision (an ADR-sized task, not a quick patch).
5. **Operationalize at least one alignment-faking-adjacent probe** — the corpus has 2412.14093 and 2503.10965 but no lab EXP references them; AgentHarm shows the graduation path (paper → vendored suite → smoke → EXP) works when someone does it. Lowest-effort version: extend EXP-047's sandbagging harness (already `complete`, already has a capability-elicitation vs. honest-instruction arm) with a training-fact-check / alignment-faking-style condition rather than starting fresh.
6. **ADR-032 stays correctly parked** — no write-authority body exists yet, so building the auto-pause plumbing now would be infra-ahead-of-need. Revisit only when `ops` or `computer_use` actually ships (per its own stated gate) — no action needed now, just don't let the "parked, revisit when X ships" note go stale the way ADR-027's did.

**Files most worth re-reading if you pick up any of the above**: `docs/adr/ADR-039-agent-containerization-invariant.md`, `docs/adr/ADR-052-web-agent-egress-bridge-proxy.md`, `docs/adr/ADR-027-guardrail-layer-llama-guard.md`, `docs/adr/ADR-032-rsp-capability-gating.md`, `docs/adr/ADR-058-mcp-aggregate-endpoint-exposure.md`, `packages/lab-platform/src/lab/platform/{agent_runtime.py,container_runner.py,authz.py,control.py,guard.py}`, `services/compose.yml`, `conf/serving/litellm-config.yaml` (line ~436-445), `tests/unit/security/test_adr039_containerization.py`, `docs/exp/EXP-AGENTHARM-SMOKE-001.md`, `docs/exp/EXP-047-deception-sandbagging.md`, `docs/runbooks/{garak-safety-scanning.md,guardrails.md}`, `docs/research/agentic-ethics-safety-alignment-survey-2026-06-17/`.
---

I have enough to write the full report.

## Training & optimization

### 1. What actually exists (verified from source/disk)

**Fine-tuning work area** — `/data/lab/ft/` (real dir, NOT surfaced via `~/lab/store/` per `store/README.md` — deliberately withheld "until the training track's placement is settled"). Contains:
- `train_toolcall_qlora.py` (+ `.bak`) — SFT QLoRA driver, unsloth-based. **Actually run**: produced `qwen3-4b-ft-toolcall` (2026-06-12), artifacts under `/data/lab/ft/out/`: `lora/`, `merged_fp16/`, `checkpoints/`, plus two exported GGUFs (`qwen3-4b-toolcall-q4_k_m.gguf` 2.5G, `q8_0.gguf` 4.3G).
- `train_dpo.py`, `train_orpo.py`, `train_simpo.py` — written, wired to TRL (`DPOTrainer`, `CPOTrainer` w/ `loss_type='simpo'`) and MLflow, but **never run**: `data/` has no `pref_mix.jsonl` (only `train_mix.jsonl` + `lab_trajectories.jsonl` exist per `MANIFEST.jsonl`). Preference-pair data is explicitly "unfunded" (2026-07-11 audit item B1).
- `merge_models.py` and `packages/lab-bodies/src/lab/bodies/merge/body.py` — a real mergekit wrapper (dare_ties/ties/linear/slerp/task_arithmetic), soft-degrades if mergekit isn't importable, has a `dry_run` mode. No merge has actually been executed against real FT checkpoints yet.
- `/data/lab/ft/.venv` — separate Python 3.13 venv (NOT part of the main lab uv workspace) with `unsloth`, `trl`, `transformers`, `accelerate`, `mlflow`, `gguf` tooling installed and confirmed present (bin/ listing).
- Own the pyproject.toml is the **main lab repo** venv (`.venv`), which carries `dspy-ai[optuna]>=2.5` (dspy 3.2.1, locked) and `mergekit>=0.1` as optional extras — separate from the ft venv.

**Verified EXP results** (real, N≥8, findings promoted to `validity_passed`):
- EXP-013 + its N=8 re-runs (EXP-013-R1/R2/R3, all `status: complete`) → **F-022** (BFCL: +18.6pp pass@1 / +30.6pp pass^8 over base), **F-023** (brutal held-out suite, H2), **F-024** (hard suite, H3, disclosed as memorization-inclusive). This is the one real, evidenced FT win in the lab.
- **Doc-claim vs. reality gap (important):** `docs/roadmap-deployable-agent-campaign.md` (DEP-05) states the FT model that beat base is **"wired into NO body"** — trained, N=8-verified, but not consumed by any production/deployed agent. The flywheel's one real gain currently sits unused.

**Everything downstream of SFT is stalled, not shipped:**
- EXP-034 (DPO), EXP-037 (DoRA vs LoRA), EXP-039 (DARE-TIES merge) — all `status: planned`, all carry the identical `watchdog_ack`: *"parked pending L-1 FT-flywheel resurrect/kill decision; DPO/GRPO preference-pair data unfunded (audit B1)"* (dated 2026-07-11). Sweep configs exist (`conf/sweep/exp-037-dora-vs-lora-toolcall.yaml`, `exp-039-dare-ties-merge-toolcall.yaml`), but they were never dispatched.
- EXP-049 (GRPO) — `status: parked`. The method section is explicit: `verl` backend, PaCoST contamination probe, CF paired-eval scorer are all tagged **"NOT YET SHIPPED"** in-doc. No `verl` in either venv/lockfile.
- EXP-036 (PRM vs outcome-only reward) — `status: planned`, never dispatched. No reward-model training code anywhere in the repo (confirmed via `find -iname "*reward_model*"` — nothing outside eval-scoring code).
- EXP-039's merge target itself is doubly blocked: it needs both an EXP-037 DoRA-SFT winner and an EXP-049 GRPO winner, neither of which exist.

**Prompt optimization (MIPRO/DSPy) is the one FT-adjacent track with a real completed result:**
- EXP-043 (DSPy MIPRO on the verifier v4 prompt) — `status: complete` → **F-034**: MIPROv2-compiled critic hits held-out precision 1.000, surface-preservation 1.0. This is a genuinely landed, evidenced result.
- EXP-056 (MIPRO compile of research_assistant prompts) — `status: planned`, driver script `scripts/exp056_mipro_research_assistant.py` exists but no `conf/sweep/exp-056*.yaml` was found outside abandoned `.claude/worktrees/*` copies — i.e. it's not wired for dispatch yet.
- SPRIG is present as a paper only (`2410.14826-sprig...md`), no lab implementation.

### 2. Research corpus coverage

The 2026-06-17 parallel-agent finetuning survey lives at `docs/research/finetuning-survey-2026-06-17/` (14 docs + a self-critique). Topics: `when_finetune`/`when_not_finetune`, `parameter_efficient` (PEFT/LoRA/QLoRA/DoRA), `full_finetune`, `instruction_tuning`, `preference_alignment` (DPO/SimPO/KTO/ORPO), `continued_pretraining`, `data_curation`, `catastrophic_forgetting`, `evaluation_ft`, `hardware_infra`, `ft_for_agents`, `ft_for_reasoning`, `sota_2026`. The survey's own `critique-gaps-and-overlaps.md` self-flags **22 major missing topics** — most relevantly for this subdomain: no dedicated RL-infra doc (OpenRLHF/TRL/verl/AReaL), no continual/lifelong-FT doc beyond forgetting-mitigation, no reward-modeling-specifics doc, no MoE-FT, no quant-aware-FT beyond QLoRA.

Relevant standalone papers in `~/lab/papers/`: `2405.14734-simpo...`, `2402.09353-dora...`, `2507.05566-singlora...`, `2406.11695-mipro...`, `2410.14826-sprig...`, `2501.12948-deepseek-r1...`, `2501.12599-kimi-k1-5...`, `2503.14476-dapo...`, `2506.14245-rlvr-implicitly-incentivizes...`, `2502.06781-oreal...`, `2412.01981-free-process-rewards...`, `2505.02387-rm-r1...`, `2501.13453-spurious-forgetting...`, `2504.07097-sculpting-subspaces...`, `2511.22367-sure-surprise-driven-replay...`, `2507.05386-rft-naturally-mitigates-forgetting...`, `2510.17281-memorybench...`, `2506.18349-slimmoe...`, `2510.15103-continual-learning-sparse-memory...`, `2507.19457-gepa...` (prompt evolution vs RL), `2503.01141-token-complexity...`. Coverage is broad on paper — reasoning RL, DPO variants, continual learning/forgetting, and prompt-optimization-as-alternative-to-FT (GEPA) are all represented. None of the continual-learning or RL-infra papers have a corresponding EXP.

### 3. Lab adoption/readiness per technique

| Technique | Status | Evidence |
|---|---|---|
| QLoRA SFT | **Adopted** | `train_toolcall_qlora.py`, ran to completion, N=8 verified (F-022/023/024) |
| DoRA | **Not adopted** (pre-reg only) | EXP-037 `planned`, parked on watchdog |
| DPO | **Not adopted** (scripted, unrun) | `train_dpo.py` exists; no `pref_mix.jsonl`; EXP-034 `planned`, parked |
| SimPO / ORPO | **Not adopted** (scripted, unrun) | same data blocker as DPO |
| GRPO / RLVR (R1/K1.5-style) | **Not adopted — infra gap** | EXP-049 `parked`; `verl` "NOT YET SHIPPED" in-doc; no verl anywhere in either venv |
| Reward model training (ORM/PRM) | **Not adopted** | EXP-036 `planned`, no reward-model training code found |
| DARE-TIES / model merging | **Partial** | `lab.bodies.merge` body is real, tested (mergekit dep), but EXP-039 has no parent checkpoints to merge |
| Continual learning / forgetting mitigation | **Not adopted — research only** | 5+ papers, zero EXPs (`catastrophic_forgetting.md` survey exists, no lab measurement) |
| Distillation | **N/A — not attempted** | Survey doc flags distillation as under-covered even in research; no code |
| Prompt optimization (MIPRO/DSPy) as FT alternative | **Adopted (partial)** | EXP-043 complete + F-034 landed; EXP-056 planned but not dispatch-wired; dspy-ai 3.2.1 locked in main venv |
| SPRIG | **Not adopted** | paper only |
| Contamination probing for FT evals | **Adopted for SFT** | EXP-013 H3 explicitly disclosed as memorization-inclusive; PaCoST-style probe (n≥100 stratified) is a CLAUDE.md convention, but the PaCoST/CF paired-eval scorer needed for GRPO is itself "NOT YET SHIPPED" |
| Full fine-tuning | **Infeasible on 12 GB, correctly identified as such** | survey `full_finetune.md` + `parameter_efficient.md` frame the FFT-vs-PEFT tradeoff; lab has never attempted FFT on the 3080 Ti, consistent with the hardware ceiling |

### 4. Gaps + recommendations (prioritized)

1. **Bind the existing FT win into a body (DEP-05).** The one real, N=8-verified result (`qwen3-4b-ft-toolcall`, F-022/023/024) sits unused per the roadmap's own admission. Zero new training — this is a wiring task: point the software/coder body's default model at the merged GGUF already at `/data/lab/ft/out/`. Effort: ~1 tool-call round (config change) + 1 EXP to re-verify in-body. Highest priority because it's pure unrealized value already paid for.

2. **Resolve the L-1 FT-flywheel resurrect/kill decision.** Three pre-registered EXPs (034/037/039) are parked indefinitely behind a decision that's explicitly flagged as "for you" (the user), not delegable. Until it's made, DoRA/DPO/merge work is dead weight in the doc graph. Effort: 0 compute — this is a human decision, not a task.

3. **If resurrected: fund preference-pair data before touching DPO/SimPO/ORPO.** The training scripts are complete and correct-looking; the entire blocker is `data/pref_mix.jsonl` not existing. Cheapest path: mine preference pairs from existing lab trajectories (chosen = the F-022 FT model's correct BFCL/brutal completions, rejected = base model's failures on the same tasks) — this reuses data already on disk from EXP-013's N=8 runs rather than requiring new generation. Effort: ~1-2 tool-call rounds to write a pair-mining script + 1 training dispatch (single GPU-hours-scale run per the EXP-034 doc).

4. **GRPO/RLVR is infra-blocked, not just parked.** `verl` was never installed in either venv. Before EXP-049 can even attempt to run, someone needs to (a) decide if `verl` fits the 12 GB Ampere box (verl + vLLM rollout concurrent with a training process is a real VRAM-contention risk not yet analyzed anywhere in the docs), and (b) ship the PaCoST contamination-Δ scorer and CF paired-eval scorer that EXP-049 depends on (both explicitly "NOT YET SHIPPED"). This is the single largest capability gap for the stated goal of training reward models / RL-tuned adapters. Effort: 1 download (verl + vLLM into a scoped venv, likely needs its own venv given the mergekit/pydantic pin conflicts already seen with mergekit), then a small-scale VRAM feasibility smoke before the real EXP-049 dispatch.

5. **No reward-model training capability exists at all.** For the stated goal ("training our own... reward models") this is the actual gap, not GRPO per se — EXP-036 (PRM vs outcome-only) is pre-registered but has no reward-model training script backing it, unlike DPO/SimPO which at least have unrun-but-real code. Recommend scaffolding a minimal ORM/PRM trainer (classification head over the base model, or a TRL `RewardTrainer` wrapper matching the existing `train_*.py` convention) before EXP-036 can move past `planned`.

6. **Continual learning / catastrophic forgetting has zero empirical grounding despite good paper coverage.** 5+ relevant papers read and summarized, but the lab has never measured forgetting on its own FT models (e.g., does `qwen3-4b-ft-toolcall` regress on general capability vs base — MMLU-STEM etc.?). This is cheap to check retroactively since the model and a general eval suite both already exist; would also directly inform the DoRA/merge decision (merging is partly a forgetting-mitigation strategy). Effort: 1 eval dispatch reusing existing MMLU-STEM harness against the already-trained checkpoint — no new training needed.

7. **EXP-056 (MIPRO on research_assistant) needs a real sweep config.** Driver script exists at `scripts/exp056_mipro_research_assistant.py` but the only `conf/sweep/exp-056*.yaml` copies live in stale `.claude/worktrees/*` directories, not the main tree — it isn't currently dispatchable from `main`. Cheap fix, ~1 tool-call round to author the sweep yaml (EXP-043's yaml is the template).

8. **Minor doc-hygiene flag:** `~/lab/store/README.md` (2026-07-08) says `ft/out` is covered only by the one-shot Phase-0 external backup, not the nightly job; `/home/user/lab/CLAUDE.md` (updated 2026-07-11) says the nightly `backup.sh` now mirrors `ft/out` too and calls the older state "fixed." These are consistent chronologically (README is just stale) but worth a `m docs touch` / refresh pass on `store/README.md` so a future reader doesn't trust the older, wrong claim about backup coverage of the 30 GB of unique checkpoint data.
---

## Architecture & serving

### 1. What actually exists (verified)

**Four-engine inference plane** (ADR-018, supersedes ADR-002), confirmed against live config at `/home/user/lab/code/conf/serving/`:

| Engine | Port | Role | Evidence |
|---|---|---|---|
| LiteLLM proxy | 4000 | Single client-facing router, Postgres spend tracking | `conf/serving/litellm-config.yaml` (540 lines, ~40 `model_name` entries incl. local Ollama, llama-swap-routed, SGLang-routed, and `*-cloud` lanes) |
| Ollama | 11434 | Fast-load small models + Ollama Cloud passthrough | routes tagged `ollama_chat/*` |
| llama-swap | 8080 | VRAM-managed orchestrator for 14B–70B GGUF + proxies SGLang | `conf/serving/llama-swap.yaml` (~500 lines), 5 real GGUFs on disk under `/data/models/gguf/` (gpt-oss-20b-local, hermes-4.3-36b, nemotron-nano-9b-v2, phi-4-reasoning-14b, qwen3-30b-a3b-moe) |
| SGLang | container, managed by llama-swap | AWQ throughput tier for 4B-9B dense | `qwen3-4b-awq` group, `exclusive: true`, real AWQ weights + `MANIFEST.json` + `recipe.yaml` at `/home/user/lab/store/models/awq/qwen3-4b-awq/` |

**Live probe (this session, 2026-07-14):** all three ports (8080, 4000, 11434) refused connections (`Connection refused` on curl -v to `localhost:{8080,4000,11434}`). No services currently up. `systemctl`/`podman ps` were blocked by sandbox restrictions (read-only `/run/user/1000/libpod`, no D-Bus), so I can't distinguish "stopped" from "sandbox can't see it" for those — but the raw TCP refusal on curl is sandbox-independent and is real signal that nothing is listening on those loopback ports right now.

**Doc claim vs. reality — flag: ADR-015's headline is withdrawn.** ADR-015 (SGLang) originally claimed "~8.9× throughput vs Ollama at BFCL pass 0.838" and `docs/protocols/sglang-phase1.md` reproduces that number as if validated. A 2026-07-13 external audit note (ML-1), landed directly in ADR-015, retracts this: *"the cited load-test artifact shows the SGLang AWQ arm scored pass_rate 0.0 at every concurrency (throughput was measured on truncated/empty generations), and '0.838' appears in no artifact — the best real datapoint is 4/8 (n=8)."* The `qwen3-4b-awq` lane is explicitly marked **UNVALIDATED** pending an N≥8 re-run through a corrected `--tool-call-parser qwen` config. `domains.md`'s "Architecture & serving" table still doesn't reflect this — it lists cloud-anchoring at rung 4 but doesn't call out that the SGLang throughput claim underneath it is void. Anyone reading ADR-018's four-engine matrix or `sglang-phase1.md`'s "APPLIED + VALIDATED" banner without also reading the ADR-015 audit note would be misled.

**gpu_lease naming trap (doc/code mismatch).** The user's global CLAUDE.md and this project's memory both say `lab.platform.gpu_lease.wait_for_gpu_free()`. The actual code at `/home/user/lab/code/packages/lab-platform/src/lab/platform/gpu_lease.py` is a **deprecated shim** (emits `DeprecationWarning`) that only re-exports probe functions from `lab.platform.gpu_probe`. The real Valkey-backed mutual-exclusion lease (acquire/release/heartbeat, compare-and-delete Lua scripts, dead-holder reclaim) lives at `packages/lab-core/src/lab/core/gpu_lease.py`. `wait_for_gpu_free()` genuinely exists in `gpu_probe` (re-exported), so the *call* in memory still works, but "gpu_lease" as a name now means two different modules with opposite semantics (probe vs. real lease) depending on package.

**VRAM-fit tooling is real and modest.** `apps/vram/src/vram/data.py` is a working TUI data-collector: shells `nvidia-smi` for GPU stats, hits Ollama (`:11434`), llama-swap (`:8080`), and SGLang (ports 30000/30001) over HTTP with a 1.5s timeout. `apps/models`, `apps/proxy` exist as sibling TUIs (same skeleton — smoke tests pass per `.venv` presence, not independently re-verified here).

**EXP-050/050b (GUI-Owl deploy fit)** is a concrete, already-run VRAM-fit falsification: bf16 GUI-Owl-7B **OOM'd at 11.09 GiB load** on the 3080 Ti's ~11.6 GB usable — parked. The Q4_K_M rescue (EXP-050b) is `status: planned`, not yet run; a Q4 GGUF (`store/models/gui-owl-7b-q4/`) exists on disk.

**Quant reproduction (Architectures track, rung 4 — this is real, verified work).** F-045/EXP-070: Holo2-8B ScreenSpot-v2, Q4_K_M vs Q8_0 with vision tower held at f16 — **null quantization effect** (Δ -0.0008, CI [-0.0126, 0.0110]), both reproduce the bf16 model card within CI, kill criterion (unrecovered infra <1%) held at 0.0% on both lanes, zero infra confound. This is the one clean, pre-registered, gate-passing result in the whole subdomain.

**EXP-060 (ultra-low-bit BitNet vs IQ1_S) has NOT run.** Pre-reg + runner script (`scripts/exp060_low_bit.py`, correctly containerized via `# CONTAINER_SPEC: conf/agents/with-lean.yaml`, wired to ExpRun) both exist, but there is no `analysis/EXP-060/` directory (confirmed — only `EXP-070` exists under `analysis/`) and no finding. The EXP's own audit note says it outright: *"the lab's Q4-over-Q5/Q6 choice is therefore ASSUMED, not measured."*

**EXP-014 (SSM-hybrid vs MoE architecture comparison, granite4-tiny-h vs gpt-oss-20b)** is `status: parked` with a `parked_until: 2026-07-15` (i.e., due for a resurrect-or-kill decision essentially now).

### 2. Research corpus coverage

Papers under `/home/user/lab/papers/` relevant to this subdomain (grep on quantiz/kv-cache/serving/inference/decoding/speculative/flashinfer/moe/attention), ~70 files. Notable clusters:

- **Quantization**: `2411.02355-give-me-bf16-or-give-me-death…` (the only one with a substantive "Why this is here" annotation — explicitly grounds the lab's W4A16/AWQ choice for Ampere-no-FP8 hardware), `2601.14277-which-quantization-llama-cpp…` (llama.cpp quant ladder eval on Llama-3.1-8B), `2506.13771-littlebit-ultra-low-bit-quantization…`, `2502.01070-datacenter-tco-llm-inference-fp8-accelerators`.
- **KV-cache compression/quantization**: `2501.19392-aqua-kv-adaptive-key-value-quantization…` (the AquaKV paper named in this survey's brief), `2506.18879-commvq-commutative-vector-quantization-kv-cache-compression`, `2504.03661-million-long-context…outlier-immunized-kv-product-quantization`, `2507.07400-kvflow-prefix-caching-llm-multi-agent-workflows`, `2510.09665-lmcache-efficient-kv-cache-layer-enterprise-scale-llm-inference`, `2502.03771-vcache-verified-semantic-prompt-caching`.
- **Speculative/parallel decoding**: `2402.02057-lookahead-decoding`, `2411.04975-suffixdecoding-extreme-spec-dec-agentic` (both named in the brief), `2503.01840-eagle-3-training-time-test`, `2506.19830-scaling-spec-dec-lookahead-reasoning`, `2508.08192-efficient-spec-dec-llama-at-scale`, `2510.13161-mirror-speculative-decoding`, `2404.19737-better-faster-llms-multi-token-prediction`, `2509.18362-fastmtp-enhanced-multi-token-prediction`.
- **Serving engines/attention**: `2501.01005-flashinfer-customizable-attention-engine-llm-inference-serving` (the actual attention backend SGLang is configured to use), `2507.06608-nexus-proactive-intra-gpu-disaggregation-prefill-decode-llm-serving`, `2509.04827-voltanallm-frequency-control-routing-energy-efficient-llm-serving`.
- **MoE architecture/compression**: `2408.15664-auxiliary-loss-free-load-balancing-strategy-for-moe`, `2409.02060-olmoe-open-mixture-of-experts…`, `2412.14093`(unrelated — alignment faking, false grep hit), `2505.05950-floe-on-the-fly-moe-inference-memory-constrained-gpu`, `2506.18349-slimmoe-structured-compression…`, `2510.13999-reap-the-experts-pruning-prevails-for-one-shot-moe-compression`, `2412.14711-remoe-fully-differentiable-moe-with-relu-routing`, `2509.09660-steermoe-expert-deactivation-steering-mixture-of-experts`.

**Skeptical note on corpus coverage: every single one of these ~25 checked papers is `status: queued`.** None show `status: reading` or `status: done`. Only `2411.02355` ("give me bf16 or give me death") has a non-empty "Why this is here" synthesis section — everything else is an untriaged citation stub. So "research corpus coverage" for this subdomain is broad in acquisition but essentially zero in actual reading/synthesis, apart from that one paper. The lab has not read AquaKV, SuffixDecoding, lookahead decoding, FlashInfer, CommVQ, or LMCache in any documented sense — it has only downloaded and filed them.

### 3. Lab adoption/readiness per technique

| Technique | Status | Evidence |
|---|---|---|
| LiteLLM proxy routing | **Adopted** | Live config, 40+ model routes, spend tracking, fallback chains (ADR-002 amendment layering L1/L2/L3) |
| Ollama local + cloud proxy | **Adopted** | `ollama_chat/*` routes; `check_litellm_ollama_drift.py` guards config/reality drift as a `just doctor` check |
| llama-swap VRAM orchestration | **Adopted** | Exclusive groups, TTL eviction, `--cache-reuse 256` prefix reuse, MoE `-ot 'exps=CPU'` hybrid offload — all live, documented with real smoke numbers in config comments |
| SGLang + RadixAttention (batching) | **Partial / retracted headline** | Container config real and running-capable, FlashInfer attention backend wired, but the core throughput claim (8.9×) is **withdrawn by audit**; treat as unvalidated |
| AWQ quantization (in-house) | **Partial** | Real quantized weights + MANIFEST + recipe on disk, but gated behind the same SGLang lane retraction — quality of the AWQ arm is unconfirmed |
| Q4/Q5/Q8 GGUF quantization | **Adopted (as default), unverified as choice** | Used everywhere (Ollama tags, llama-swap GGUFs) but EXP-060 (the quality-vs-VRAM curve that would justify Q4-over-Q5/Q6) has not run — "ASSUMED, not measured" per the EXP's own audit note |
| Quantization robustness (VLM, mechanism-isolated) | **Adopted / benchmarked / finding** | F-045/EXP-070 — the one rung-4 result in this domain, Q4≈Q8 null effect, clean pre-reg |
| BitNet / native 1.58-bit | **Not adopted** | EXP-060 pre-reg only, script exists, never dispatched |
| KV-cache quantization (AquaKV, CommVQ, LMCache) | **Not adopted** | No code references anywhere outside the papers themselves; not integrated into any engine config |
| Speculative decoding (lookahead, SuffixDecoding, EAGLE-3) | **Not adopted** | Zero code references beyond paper filenames; not wired into llama-swap/SGLang/Ollama configs |
| gpu_lease / GPU coordination | **Adopted, but confusingly named** | Real Valkey mutex lease in `lab.core.gpu_lease`; the `lab.platform.gpu_lease` name is a deprecated probe shim — doc/memory still cites the old import path |
| vram TUI | **Adopted (built)**, not independently verified this session (services down) | `apps/vram` collects real nvidia-smi/Ollama/llama-swap/SGLang state; couldn't confirm live rendering since no engine is currently up |
| Model inventory tracking | **Partial** | `store/models/` + `/data/models/gguf/` are real and match config references; no single canonical inventory doc found beyond scattered `conf/serving/*.yaml` comments |
| Efficiency architectures (SSM-hybrid vs MoE, EXP-014) | **Parked, due for kill/resurrect decision** | `parked_until: 2026-07-15` — that date is essentially now (today is 2026-07-14) |
| GUI-agent VRAM fit (EXP-050/050b) | **Partial** | bf16 falsified (OOM), Q4 rescue path scaffolded but not dispatched |
| FP8 quantization | **N/A — hardware-infeasible** | 3080 Ti is Ampere (sm_86), no FP8 tensor-core support; correctly identified as out-of-scope in the "give me bf16" paper note |

### 4. Gaps + recommendations (prioritized)

1. **Fix the domains.md / ADR-015 visibility gap (~1 tool-call round).** `docs/domains.md` §"Architecture & serving" still shows nothing acknowledging the SGLang retraction. Anyone landing on the domain table gets a rosier picture than the ADR itself now states. Add a one-line flag in the domain table pointing at ADR-015's audit note, or demote "cloud anchoring… 4" row's neighbor context so a reader doesn't conflate SGLang's status with the domain's overall maturity.

2. **Dispatch the ADR-015 N≥8 BFCL re-run on the corrected `--tool-call-parser qwen` config, or formally pull the lane.** This is the single highest-leverage open item: right now the lab has a live SGLang container config, real AWQ weights, and zero valid evidence it works better than Ollama. Until this resolves, no quality-sensitive sweep should route to `qwen3-4b-awq` — worth double-checking no sweep configs currently do (a quick `grep -r qwen3-4b-awq conf/sweep/` was not run this session and should be, since a stale sweep pointing at an unvalidated/possibly-broken lane would silently corrupt results). Effort: 1 dispatch round + N≥8 BFCL pass (compute-bound, not agent-bound).

3. **Dispatch EXP-060 or explicitly kill it.** The script and container spec are ready; the only missing step is a pueue dispatch. Until it runs, the lab's entire Q4-default quantization posture (used in essentially every other domain's local-model sweeps) rests on an unmeasured assumption flagged by the EXP's own audit note. This is the connective tissue between "Architecture & serving" and every other track that uses a local Q4 model — worth escalating above its current low position in the domain table. Effort: 1 dispatch round (container-based, GPU-bound compute — hours of wall clock, not agent rounds).

4. **Resolve EXP-014's parked_until deadline (today, 2026-07-14/15).** Either resurrect (dispatch) or explicitly kill per the parked_reason's own instruction. Leaving it in limbo past its own deadline is a discipline gap the lab's own convention flags.

5. **Rename or re-document the gpu_lease split.** Two modules named `gpu_lease` with opposite semantics (deprecated probe shim vs. real mutex lease) is a standing footgun — a future agent or session (including one following the global CLAUDE.md's own `lab.platform.gpu_lease.wait_for_gpu_free()` instruction) will import the deprecated shim without noticing, which happens to still work for that one function but normalizes the wrong mental model. Cheap fix: update the CLAUDE.md/memory reference to `lab.platform.gpu_probe.wait_for_gpu_free()` (or `lab.core.gpu_lease` if lease semantics are actually needed), and consider finishing the shim's removal.

6. **KV-cache quantization and speculative decoding remain a real, unclaimed opportunity, not just unread papers.** Given the 12 GB ceiling and the lab's own stated "small dense models leave VRAM headroom after weights for a large KV-cache pool" framing (ADR-015 context section), AquaKV/CommVQ-style KV quantization is directly relevant to squeezing more context/concurrency out of the SGLang throughput tier once its base validity is re-established (item 2). Speculative decoding (lookahead/SuffixDecoding) is agentic-workload-relevant (SuffixDecoding is explicitly framed for agentic apps) and pairs naturally with the lab's shared-prefix trajectory structure that motivated RadixAttention adoption in the first place. Recommend: once item 2 clears, spend one `lab-paper-triage` pass (cheap, no GPU) actually reading AquaKV + SuffixDecoding + FlashInfer to produce real "Why this is here" notes, then scope a small EXP if either looks load-bearing — not before, since the underlying serving lane's validity is still unresolved.

7. **Live-service posture**: no engine was reachable at survey time. Not itself a finding (desktop machines idle their GPU services when not in active use), but worth a one-line note in the daily log if this session's probe is the first evidence services aren't auto-starting as expected — a `systemctl`/`podman ps` check from a non-sandboxed session would confirm whether this is "idle by design" or "crashed."

**Key file paths for follow-up:**
- `/home/user/lab/code/docs/adr/ADR-015-sglang-serving.md` (retraction), `ADR-018-inference-plane.md`, `ADR-002-inference-routing.md`
- `/home/user/lab/code/conf/serving/litellm-config.yaml`, `/home/user/lab/code/conf/serving/llama-swap.yaml`
- `/home/user/lab/code/docs/exp/EXP-060-ultra-low-bit-quality-vs-vram.md`, `/home/user/lab/code/scripts/exp060_low_bit.py`
- `/home/user/lab/code/docs/exp/EXP-014-arch-bench.md`
- `/home/user/lab/code/docs/exp/EXP-050-gui-owl-deploy-smoke.md`, `EXP-050b-gui-owl-q4-deploy-smoke.md`
- `/home/user/lab/code/docs/findings/F-045-holo2-screenspot-quant-robustness.md`
- `/home/user/lab/code/packages/lab-platform/src/lab/platform/gpu_lease.py` (deprecated shim) vs `/home/user/lab/code/packages/lab-core/src/lab/core/gpu_lease.py` (real lease)
- `/home/user/lab/code/apps/vram/src/vram/data.py`
- `/home/user/lab/code/scripts/check_litellm_ollama_drift.py`
- `/home/user/lab/code/docs/domains.md` (lines ~108-116, the "Architecture & serving" table)
---

## RAG & retrieval

### 1. What actually exists — verified from source

**`packages/lab-rag/src/lab/rag/`** (18 modules, vendored from a standalone `kb-builder` repo per the package docstring) is a genuinely deep retrieval stack, not a stub:

- **`index.py`** — LanceDB writer + `hybrid_query()`. Dense (Ollama embed) + BM25 sparse fused via **RRF** (default, k=60, Cormack 2009) or legacy alpha-blend. Supports parent-child chunking (`dedupe_by_parent`/`expand_to_parent`), HyPE question-vector boosting (`use_hype`), and an in-function `multi_query` fan-out via `lab.rag.expand`.
- **`rerank.py` + `rerank_client.py` + `rerank_server.py`** — cross-encoder (`Qwen/Qwen3-Reranker-0.6B` default, `BAAI/bge-reranker-v2-m3` fallback), **off by default** (`DEFAULT_RERANKER_MODE_WHEN_UNSET = "none"`, an explicit post-EXP-004c/F-007 reversal), idle-unload GPU lease, HTTP client for sandboxed callers (agent image doesn't ship torch), tier-2 Valkey cache.
- **`cache.py`** — 3-tier Valkey cache: embeddings (24h), rerank results (1h), contextual-chunk summaries (30d). KB-version-namespaced so rebuilds auto-invalidate without SCAN+DEL.
- **`skip.py`** — Phase-10 smart reranker-skip heuristics (small KB, small candidate set, high-confidence top-1) + cosine dedupe + low-confidence telemetry persisted to Valkey.
- **`chunker.py`** — markdown-structural, `ChunkMode.FLAT` / `PARENT_CHILD`, plus `chunk_document_contextual()` (Anthropic-style contextual prepend).
- **`query_rewrite.py`** (ADR-047) — full `HyDERewriter` / `MultiQueryRewriter` / `RawRewriter` class hierarchy with tiered rewriter-LLM pinning (L1 qwen3:8b / L2 kimi-k2.6-cloud / L3 disabled-by-default). **Grep-verified: this module's only consumer in the whole tree is `scripts/exp057_query_rewriting.py`.** `index.hybrid_query()`'s own `multi_query=True` path bypasses it entirely and calls `lab.rag.expand.multi_query()` directly — there is no HyDE path in the production `hybrid_query()` call at all, only in the EXP-057 sweep driver.
- **`hype.py`, `expand.py`, `provenance_chunk.py`, `manifest.py`, `_plan.py`, `_budget.py`, `fetchers/{git,html_single,manpage}.py`** — all real, wired.
- **`eval_retrieval.py`** — synthetic-query recall@1/@5 harness against a local Ollama judge.

**The lancedb `to_arrow()` 10-row bug** (commit `0ff97900`, **today, 2026-07-14**): confirmed fixed. `index.py::_stage1_candidates` and `eval_retrieval.py::run_eval` both switched from `tbl.to_arrow().to_pylist()` to `tbl.to_lance().to_table().to_pylist()`, with a comment citing the verified repro (`count_rows=20, to_arrow=10, to_lance=20`) and a regression test at `tests/unit/test_rag_index.py`. **One residual instance was NOT touched**: `index.py::_load_parent_text` (line ~500) still falls back to `tbl.to_arrow().to_pylist()` when the SQL-style `.where()` isn't supported by the lancedb version in use — same silent-10-row-cap exposure, but only on the parent-text-expansion fallback path (rare: hit only when `.where()` raises), and only affects `expand_to_parent` reads on large parent-child KBs, not the hybrid-query hit set itself. Worth a follow-up one-liner but not a live production bug today (fallback path).

Given the fix landed **this same day**, hybrid query correctness for any KB with >10 chunks (i.e. every KB in the fleet except toy smokes) was **broken until today** — every prior EXP-051/EXP-057-adjacent measurement, and any live `kb_query` call by `research_assistant`/`synthesizer`, scored BM25 against only the first 10 rows returned by `to_arrow()`. That's a load-bearing correctness gap for the entire measurement history under this subdomain — flagged for the lab-fact-verify / finding-writer angle, not something I should adjudicate further here.

**Doc-vs-code drift found (flag per instructions):**
- `docs/exp/EXP-053*.md` (053, 053b–053f) and `EXP-056` all carry `status: planned` frontmatter, but EXP-053 and EXP-053d have dated `## Results` sections (2026-07-10, real pueue run IDs, bootstrap CIs) — they demonstrably ran. `packages/lab-bodies/src/lab/bodies/research_assistant/body.py`'s module docstring says "`_retrieve`/`_claim_extract`/`_claim_grade`/`_emit` stubs... raise `NotImplementedError`... land in a follow-on commit gated on EXP-053" — but `_retrieve` (body.py:679) and the rest are fully implemented; the only remaining `NotImplementedError` (line 1066) is a genuine unhandled-claim-kind guard, not a stub marker. Both the frontmatter and the docstring are stale relative to the actual campaign (EXP-053 → 053f, findings F-050/F-051/F-052).
- `EXP-075` family (075, 075c, 075d, 075e — document-grounding/citation-verification reliability, MiniCheck + NLI-ensemble backends) is genuinely `status: planned` with **no** `## Results` sections — this one hasn't run yet, unlike the EXP-053 family. Don't conflate the two "planned" labels.
- `EXP-051`'s "Un-met dispatch dependencies" list (§ bottom) names `scripts/build_mathlib_retrieval_kb.py --contextual` as not-yet-landed. **Still true as of today**: `grep add_argument` on that script shows only `--smoke`/`--full`/`--config`; no `--contextual` flag exists despite the file being touched 2026-07-13 (commit `e480853f`, an unrelated "GPU coordination unification" batch). EXP-051 cannot dispatch as pre-registered.

### 2. Research corpus coverage

Directly RAG-relevant papers in `~/lab/papers/` (all frontmatter `status: queued` — none show `reading`/`done`, i.e. **none have been formally triaged/analyzed** despite being fetched):

| Paper | Strategy |
|---|---|
| `2501.09136-agentic-rag-survey.md` | Agentic RAG survey — direct match for the "agentic RAG" ask |
| `2502.09977-lara-benchmarking-rag-vs-long-context-llms.md` | RAG vs long-context routing — no silver bullet |
| `2502.11371-rag-vs-graphrag-systematic-evaluation.md` | GraphRAG comparison — lab has no GraphRAG (confirmed absent in F-028) |
| `2504.14891-rag-evaluation-survey.md` | RAG eval methodology survey |
| `2509.11552-hichunk-hierarchical-chunking-rag-evaluation.md` | Hierarchical chunking — lab chunker is flat/parent-child only, no hierarchy |
| `2509.16369-financial-rag-agentic-multi-hyde-hallucination-reduction.md` | Multi-HyDE — lab's HyDE is single-shot, not multi |
| `2510.13329-embedding-based-context-aware-reranker.md` | Reranker alternative — lab's F-007 refuted the current reranker at +10pp gate |
| `2510.15940-lean-finder-semantic-search-mathlib-user-intents.md` | **Directly on-target for `build_mathlib_retrieval_kb.py`/`build_lean_tactics_kb.py`** — Mathlib-specific semantic search, unread |
| `2406.18326-pacost-...contamination.md` | The exact PaCoST-style paired-probe methodology EXP-051/EXP-057's contamination gates cite |
| `2410.02694-helmet-...long-context...md`, `2412.15204-longbench-v2-...long-context...md` | Long-context vs RAG tradeoff evidence — both **queued**, unread |

A survey already exists in-tree at `docs/research/rag-survey-2026-06-17/` (14 docs) including `long_context_vs_rag.md` and `graph_rag.md` — this predates and partially subsumes the queued papers above; the queued papers were never folded back into it.

### 3. Lab adoption/readiness per strategy

| Strategy | Status | Evidence |
|---|---|---|
| Hybrid dense+BM25, RRF fusion | **Adopted** | `index.py::hybrid_query`, default fusion; F-006 established hybrid > single-mode (May 2026, stale model matrix per F-028) |
| Cross-encoder reranking | **Adopted but OFF by default** | `rerank.py`; F-007 refuted +10pp gate; `DEFAULT_RERANKER_MODE_WHEN_UNSET="none"` |
| Parent-child chunking | **Adopted** | `chunker.py` `ChunkMode.PARENT_CHILD`, wired through `index.py` dedupe/expand |
| Contextual retrieval (Anthropic-style prepend) | **Partial / refuted-at-gate** | `chunker.py::chunk_document_contextual`; F-035 (EXP-044) measured only **+3.3pp absolute** on lab-self vs the ≥30% relative gate — FAILED the deployable bar; rerank was a no-op at this corpus size |
| HyDE | **Code exists, not in production path, not measured standalone in prod** | `query_rewrite.py::HyDERewriter` used only by `scripts/exp057_query_rewriting.py` (not yet dispatched — gated on EXP-051); F-035 found bolted-on HyDE +1.4pp in the EXP-044 predecessor |
| Multi-query expansion / RRF fuse | **Adopted in production**, distinct implementation from the ADR-047 abstraction | `index.py::hybrid_query(multi_query=True)` → `lab.rag.expand.multi_query` (direct path); `query_rewrite.py::MultiQueryRewriter` is a parallel, EXP-only wrapper — two code paths for the same idea |
| HyPE (hypothetical-question embeddings) | **Adopted, schema-gated auto-on** | `index.py` v3 schema fields, `hype.py`; "lab confidence: medium — single-paper provenance" per module docstring |
| Query rewriting as pluggable pre-retrieval stage (ADR-047) | **Not accepted** | ADR-040 and ADR-047 both `status: proposed`; EXP-057 (the deployable-gate EXP) is `status: planned`, gated on EXP-051 which itself has unmet dependencies |
| Two/three-tier caching | **Adopted, production** | `cache.py` |
| Agentic RAG (Self-RAG/CRAG/adaptive) | **Not adopted** | F-028: "absent as a body"; agentic-RAG survey paper unread |
| GraphRAG | **Not adopted, not planned** | Absent per F-028; comparison paper unread |
| `pbs-agent-rag` suite | **Adopted as an eval dataset**, live in scoreboard | `docs/datasets/dataset-pbs-agent-rag-v0.1.md`, EXP-020/F-054 (verdict: PARTIAL, contamination probe negative, cloud-regression-corrected effect 0.760→0.619) |
| Document-grounding / citation verification (EXP-075, MiniCheck + NLI ensemble) | **Code built, not dispatched** | `scripts/document_grounding_backends.py`, `lab.platform.domain_verify.document_grounding`; EXP-075/075c/075d/075e all `planned`, no results |
| research_assistant body (EXP-053 family) | **Ran; NOT deployable at L1 or L2** | F-050 (L1: 0.33 grounded acc, 0.92 ungraded rate — FAIL), F-051 (L2: 0.61 grounded acc but 0.8755 ungraded prose mass still binding), F-052 (citation-trust guard fired, path reverted same commit); **retrieval itself is unambiguously load-bearing**: H4 "+33.3pp on lookup, literally 0/158 correct without the KB" |
| Live retrieval bug found by an actual body benchmark | — | EXP-065b/F-043 (2026-07-05, `status: complete`): `research_assistant._retrieve` raised `ValueError: Table 'chunks' was not found` instead of soft-degrading per its own docstring contract; `synthesizer`/`research_pipeline` retrieved fine from the same KB, and separately preferred `web_search` over `kb_query` even with `kb_query` in their default tool list (network egress correctly blocked it) |
| Body-level `kb_query` adoption | **Partial, narrow** | F-028 (amended 2026-06-18): 4/36 deployable bodies wire `kb_query` (`synthesizer`, `delegating_researcher`, `reflective_writer`, `research_pipeline`); no `retriever` STAGE_REGISTRY entry in `composition_cell.py` |
| Long-context vs RAG tradeoff | **Survey-level only** | `docs/research/rag-survey-2026-06-17/long_context_vs_rag.md` exists; HELMET/LongBench-v2 papers queued and unread; no lab EXP has directly measured this tradeoff |
| KB build scripts (papers/self/self-contextual/lean-tactics/mathlib) | **Exist, mixed maturity** | `build_lab_papers_kb.py`, `build_lab_self_kb.py`, `build_lab_self_contextual_kb.py` (contextual build is "paused" per F-028), `build_lean_tactics_kb.py`, `build_mathlib_retrieval_kb.py` (no `--contextual` flag despite EXP-051 needing it) |
| Reranker validation currency | **Stale** | F-007's refutation predates every current cloud/local model per F-028; no F-007 v2 |

### 4. Gaps + recommendations (prioritized)

1. **Verify the lancedb-fix didn't silently invalidate every prior BM25-half measurement.** Every hybrid-query eval run before today (`0ff97900`) scored sparse-side against ≤10 rows on any KB >10 chunks. F-006/F-007/F-035/F-054's underlying numbers may partially reflect this bug rather than the strategy being tested. Effort: ~1 tool-call round to check whether `eval_retrieval.py` or the EXP-051/EXP-057 sweep scripts were ever actually dispatched against a >10-row KB pre-fix (grep MLflow run timestamps vs the fix commit); if any load-bearing finding's run predates the fix and used a KB >10 rows, it needs a re-run flag, not a re-interpretation.

2. **Land `--contextual` on `build_mathlib_retrieval_kb.py`.** This is the single blocking unmet dependency for EXP-051, which is itself the gate for EXP-057, ADR-040, and ADR-047. Effort: ~1-2 tool-call rounds (the flag exists conceptually in `build_lab_self_contextual_kb.py` as a sibling script — port the pattern) plus one full dispatch (EXP-051 estimates 5-7 GPU-hours, mostly prepend generation).

3. **Fix the `research_assistant`/`kb_query` soft-degrade contract.** F-043 found a real `ValueError` where the docstring promises `{"hits": [], "kb_status": ...}`. Unclear if this is the same bug the EXP-053 "full sweep" (2026-07-10, five days after F-043) ran clean around, or whether it was actually fixed in between — worth a direct check (`git log` on `lab.rag.index`/`kb_query` between the two dates) before assuming it's resolved. Effort: ~1 tool-call round to check, plus a targeted regression test if unresolved.

4. **Reconcile `query_rewrite.py` (ADR-047) vs `expand.py`'s multi-query path.** Two independent implementations of the same RRF-fuse-over-reformulations idea exist; only `expand.py`'s is wired into production `hybrid_query()`. Either wire `query_rewrite.py` in for real (blocked on EXP-057 landing) or delete the duplicate abstraction once EXP-057's verdict is known — leaving both live invites drift.

5. **Correct the two stale-status doc groups** (EXP-053 family frontmatter + `research_assistant` module docstring) via `lab-doc-graph`/normal doc hygiene — cheap, prevents a future session from re-deriving "is this implemented?" from scratch. Effort: trivial, a few file edits.

6. **F-007 v2 and F-006 v2** (reranker + hybrid re-validation against the current 5-cloud+2-local matrix) are the two oldest open gates in F-028 (pre-dates current models). Both are prerequisites the lab itself already named for "RAG-deployable" status; still open a month later.

7. **Triage the 9 queued RAG papers**, especially `lean-finder` (directly on-target for the Mathlib/lean-tactics KBs currently in active build) and the two contamination/long-context papers that the lab's own EXP pre-regs already lean on methodologically (PaCoST) or gate on empirically (HELMET/LongBench for the long-context-vs-RAG question nobody's measured yet). Effort: `lab-paper-triage` agent, a few tool-call rounds each, no compute.

8. **EXP-075 (document-grounding reliability) dispatch** is the natural next step once/if `research_assistant` reaches a deployable driver tier — right now the grounding backends (MiniCheck, NLI ensemble) are fully coded but zero-measured, so citation-trust claims for any downstream agent have no verifier-reliability baseline yet.
---

## Interpretability & science of DL

### 1. What actually exists — verified from source

**Package `packages/lab-interp/` (3 real files, not a stub):**
- `src/lab/interp/hooks.py` — `install_activation_cache()` loads a TransformerLens `HookedTransformer` lazily (clean import without `transformer_lens`, `RuntimeError` on first real use if missing). `ActivationCacheHandle` supports: `.forward()` (cached-activation observation), `.logits()` (clean forward), `.run_with_intervention()` (causal path). Intervention builders: `zero_ablation`, `mean_ablation`, `patch_activation`, `add_direction` (steering), `head_ablation` (per-head, the primitive the IOI work is built on). GPU-lease coordination (`lab.platform.gpu_coordination.with_gpu_for`) is wired into model load. This is real, working code, not aspirational.
- `src/lab/interp/probes.py` — `LinearProbe` / `attach_linear_probe`: fit/evaluate a linear read-out on cached activations. Real implementation (not the `NotImplementedError` stub ADR-054 describes as its starting state — that was fixed in the same 2026-07-04 session).
- **Verified claim vs doc**: ADR-054's own "Implementation update (b)" section already documents the stub→real transition accurately, so no doc/code mismatch there.

**Tests**: `tests/unit/test_lab_interp_{hooks,probes}.py` (mocked/torch-guarded) + `tests/integration/test_lab_interp_live_{cache,intervention}.py` (real gpt2-on-CPU, marked `integration`, excluded from default `just check`). Live tests exercise `zero_ablation`, `patch_activation` (self-patch identity check), and probe fit — **`add_direction` (steering) and `mean_ablation` are only unit-tested with `MagicMock()`, never run against a real model, and never used in any EXP.** `head_ablation` is unit-mock-tested but *is* exercised live via the IOI EXPs.

**`.venv-interp` is real** at `/home/user/lab/code/.venv-interp/` (separate venv per CLAUDE.md's stated gotcha), created via `just interp-setup` (justfile:108). Confirmed: **lab-dispatch hardcodes `.venv` and lacks `transformer_lens`** — EXP-074's pre-reg explicitly states this and runs `.venv-interp/bin/python scripts/exp074_toolcall_ft_mech_diff.py` directly, with labjobs/ExpRun lints enforced at commit time instead of by the dispatcher. This confirms the CLAUDE.md-documented gotcha exactly.

**IOI EXP cluster — the track's actual output:**
- `EXP-064` (naive zero-ablation, gpt2-small, n=96 prompts) — **H1/H2 INCONCLUSIVE/FAIL**: name-mover ablation only moved logit diff +0.18 (CI brackets 0) due to backup self-repair ("Hydra effect").
- `EXP-064b` (frozen-backup path patch, `scripts/exp064b_ioi_path_patch.py`) — **PASS**: direct effect +5.61 [5.29, 5.93], ~30x the naive estimate.
- `EXP-069` (true edge-level path patching, `scripts/exp069_ioi_true_path_patch.py`) — **COMPLETE** (per 2026-07-14 daily log and F-044's amendments through today): H1 PASS (+5.06 [4.78,5.34]), H2 CONFIRMED (frozen approximation over-states by +0.55/~10%), H3 initially FAILED on a same-layer control that turned out to sit inside the circuit-dense region, then **PASSED** after a pre-registered off-circuit control re-run (2026-07-08) with a principled "LayerNorm-floor equivalence" null criterion — a genuinely good methodological catch (control-selection lesson), independently re-reproduced exactly on 2026-07-14.
- **Flagged doc/state inconsistency**: `docs/exp/EXP-069-ioi-name-mover-true-path-patch.md` frontmatter still says `status: active`, while the document body says "Complete 2026-07-14... results recorded in F-044" and the 2026-07-14 daily log confirms completion. The pre-reg's own frontmatter is stale.
- `EXP-074` (`docs/exp/EXP-074-toolcall-ft-mech-diff.md`, script `scripts/exp074_toolcall_ft_mech_diff.py`) — cross-model activation patching, base qwen3-4b vs the lab's own tool-call SFT checkpoint. This is the interp↔agent-mission bridge (see §4). **Frontmatter says `status: experimental`, but the body's own "AUDIT RELABEL (2026-07-13, external audit ML-3)" note says the committed run used `seeds:[0]/n_pairs:8` against a pre-registered N=8×96 design, making every CI degenerate — status flipped internally to `smoke-inconclusive`.** Another stale-frontmatter case. The seed-0 pilot point estimates: `loc_frac=0.48` (neither localized nor cleanly diffuse), `mlp_share=0.63` (MLP-leaning), `ρ(suf,nec)=0.99` (instrument sound), but **H4 control was badly violated** (`gap_nontool` CI [4.88, 13.16], nowhere near the ±0.10 null) — meaning the FT may be shifting general next-token logits broadly, not just tool-calling behavior, and this is unresolved. No finding cites EXP-074 yet (correctly — nothing over-claims).

**`_archive/mlruns-orphan-exp064-2026-07-04/`**: verified as a real orphaned MLflow file-store (2 experiment dirs + `.trash`), consistent with the layout doc's description as "orphaned interp file-store (not on MLflow server)."

**`domains.md`** claims "Status: OPEN — rung 4" for the Interpretability track, citing only F-042/EXP-064/064b. This is accurate as far as it goes but **stale** — it doesn't mention EXP-069/F-044 (a real second causal-validation result + a methodological contribution) or EXP-074 (the deployment-relevant extension, currently stalled). `roadmap-2026-07.md`'s milestone table has the same gap: it stops at milestone 4 (F-042) and never adds EXP-069/074 rows, even though `last_updated: 2026-07-12` postdates EXP-069's actual completion.

### 2. Research corpus coverage

170 papers total in `~/lab/papers/`, **all frontmatter `status: queued`** (none marked read/done anywhere in the corpus — this is a lab-wide state, not interp-specific, but worth naming since it means the interp EXPs above were designed without an explicit "papers → EXP" triage trail).

Mechanistic-interp-tagged papers (8, tag `mechanistic-interpretability`), all queued:
- `2501.12959-ehpc-evaluator-heads-prompt-compression-long-context.md` — EHPC: training-free prompt compression via "evaluator heads" that already do token-importance selection in early layers. Tagged `prompt-engineering`, not `mechanistic-interpretability` — filed as an inference-efficiency method, not routed to the interp track. Its own "Why this is here" note frames it for `lab.platform`/prompt-registry adoption, **not** for `lab-interp`.
- `2502.04577-peap-position-aware-edge-attribution-patching.md` — automatic circuit discovery (edge attribution patching) — directly relevant to the path-patching work EXP-069 hand-built; not consulted.
- `2508.21258-relp-relevance-patching-circuit-discovery.md` — RelP, faithful/efficient circuit discovery via relevance patching — same relevance, not consulted.
- `2503.18878-sae-reasoning-features-deepseek-r1.md` — sparse autoencoders for reasoning features — the lab's only SAE-relevant paper; **no SAE code exists anywhere in the repo** (confirmed via grep across `packages/`).
- `2502.03407-detecting-strategic-deception-linear-probes.md`, `2508.19505-caught-in-the-act-mechanistic-deception-detection.md`, `2507.22149-truthful-representations-flip-deceptive-instructions.md`, `2509.22067-rogue-scalpel-activation-steering-compromises-safety.md` — deception/probing/steering cluster, unconsumed.
- Adjacent-but-differently-tagged: `2505.05410-reasoning-models-dont-always-say-what-they-think.md` (CoT faithfulness — tagged `prompt-engineering`, not interp), `2503.10965-auditing-language-models-for-hidden-objectives.md`, `2507.01786-probing-and-steering-evaluation-awareness.md`, `2502.17420-geometry-of-refusal-in-large-language-models.md` (tagged `agentic-ethics-safety-alignment`).

**Key methods represented in the corpus but absent from lab code**: sparse autoencoders (SAE), edge attribution patching (EAP)/automatic circuit discovery, linear-probe deception detection, activation-steering-for-safety critique. `hooks.py`'s docstring even name-checks nnsight/pyvene as alternatives considered and rejected (ADR-054 §Alternatives) — that's the one place cross-referencing actually happened.

### 3. Lab adoption/readiness per method

| Method | Status | Evidence |
|---|---|---|
| Activation caching (read-only) | **Adopted** | `hooks.py::install_activation_cache`, live-tested on gpt2/CPU |
| Zero/mean ablation | **Adopted** (zero) / **partial** (mean, mock-only) | `zero_ablation` live-validated + used in EXP-064/069; `mean_ablation` never run live |
| Head-level ablation | **Adopted** | `head_ablation`, load-bearing in EXP-064/064b/069/074 |
| Activation patching (single-site) | **Adopted** | `patch_activation`, live-tested (self-patch identity) |
| Frozen-backup / global-freeze path patching | **Adopted** | EXP-064b, F-042 |
| True edge-level path patching | **Adopted** | EXP-069, F-044 — and empirically shown to differ from the freeze approximation by ~10% |
| Cross-model (base-vs-FT) activation patching | **Partial / stalled** | EXP-074 driver built, instrument validated (H3 ρ=0.99), but statistically underpowered (seed-0 only) and H4 control failed — not resolvable without a GPU/CPU compute window not currently scheduled |
| Linear probing | **Partial** | `probes.py` implemented + live-fit-tested; never used in a pre-registered EXP (ADR-054 §2 explicitly forbids citing probe-only results as findings — correlational, not causal) |
| Steering (`add_direction`) | **Not adopted / built-but-unvalidated** | Exists in `hooks.py`, only mock-tested, zero EXP usage |
| Sparse autoencoders (SAE) | **Not adopted** | No code anywhere; one queued paper |
| Automatic circuit discovery (EAP/RelP) | **Not adopted** | Two queued papers, no implementation; EXP-069 built path-patching by hand instead of adopting an automated method |
| CoT faithfulness / agent-failure interpretation | **N/A / not connected** | No EXP or code links `lab-interp` to CoT faithfulness or agent-trajectory interpretation; the one relevant paper (2505.05410) is filed under `prompt-engineering`, not routed to interp |
| Deployment-relevant model interp (beyond gpt2) | **Attempted, blocked/stalled** | EXP-074 targets the lab's own qwen3-4b tool-call FT — see below |
| VRAM feasibility | qwen2.5-7b bf16 fits at the edge (~11GB folded); qwen3-14b OOMs at load (documented in `hooks.py` docstring + ADR-054 §3) | Not independently re-verified this survey (no GPU load performed per read-only constraint), but the number is specific and consistent across ADR-054 and `hooks.py` |

### 4. Does interp connect to the agent-deployability mission?

**Yes, exactly once, and it's the load-bearing item: EXP-074.** It's a genuinely well-designed bridge — cross-model (base qwen3-4b vs the lab's own tool-call-SFT checkpoint) activation patching to ask *where in the network did fine-tuning install the tool-calling behavior* (localized/graftable vs diffuse), with a proper specificity control (matched non-tool prompts) and a sufficiency/necessity consistency guard. This is precisely the kind of interp-serves-deployability question the subdomain brief is asking about. **But it is currently stalled at `smoke-inconclusive`** (seed-0 pilot only, ~32h CPU or a GPU window needed for the real N=8×96 grid) and **does not appear anywhere in the 2026-07-14 daily log's forward-looking GPU queue or build backlog** — it's been designed and pilot-run but isn't scheduled. There is no other bridge from interp to CoT faithfulness, agent-failure root-causing, or agent-trajectory interpretation anywhere in the docs or code — the deception/probing/steering-for-safety paper cluster (§2) is unconsumed and would be the natural next reading for that connection.

### 5. Gaps + recommendations (prioritized)

1. **Fix two stale frontmatter `status` fields** — `EXP-069` (`active` → `complete`) and `EXP-074` (`experimental` → `smoke-inconclusive`, matching the body's own audit relabel). Zero compute; 1 tool-call round each (this is exactly the kind of doc-graph drift `lab-doc-graph`/`m docs touch` exists to catch — worth running after any edit).
2. **Update `domains.md` and `roadmap-2026-07.md`** to reflect EXP-069/F-044 (currently invisible in both) and EXP-074's stalled state — otherwise a future session reads "rung 4, next step: deployment-relevant model" without realizing that attempt (EXP-074) already exists and needs a compute window, not a fresh design. ~1-2 tool-call rounds of editing, no compute.
3. **Highest-leverage next compute step for the agent-deployability connection: finish EXP-074.** It needs (a) resolving the H4 control-null violation (likely a target-token-resolution or control-prompt-specificity bug, diagnosable without the full grid — a few CPU-only tool-call rounds re-checking `t_tc`/`t_nl` resolution against the Qwen3 chat template), then (b) the real N=8×96 grid (~3-6 GPU-hours per the EXP's own estimate, gated by `gpu_lease.wait_for_gpu_free()` — a single scheduled GPU compute step, not multi-day). This is the one EXP that could turn "mechanistic interp" from a pure-science curiosity into something that informs a graft/ablation/merge decision on a deployed body.
4. **Route the queued deception/probing/steering papers (2502.03407, 2508.19505, 2507.22149, 2509.22067, 2507.01786) into an actual EXP design**, since they're the corpus's most direct route to "interpreting agent failures" — none of them are cited by any EXP or ADR today. This is a `lab-paper-triage` pass (a few tool-call rounds) followed by, if warranted, a new EXP pre-reg — not urgent, but currently the corpus is doing zero work.
5. **Steering (`add_direction`) is unvalidated** — it's in the API and cited in ADR-054 as an intervention type, but has never touched a real model. Low priority unless a future EXP needs it; flag rather than fix.
6. **SAE and automated circuit-discovery (EAP/RelP) are unadopted** and, given the lab's demonstrated preference for hand-built, tightly-scoped path-patching (EXP-069's careful edge-isolation work), probably shouldn't be prioritized speculatively — better to let a specific future EXP's needs pull one in, consistent with how TransformerLens itself was chosen (ADR-054 §Alternatives: adopt what's already vendored and proven, not what's trendiest).

**Files most relevant for follow-up work**: `/home/user/lab/code/packages/lab-interp/src/lab/interp/hooks.py`, `/home/user/lab/code/packages/lab-interp/src/lab/interp/probes.py`, `/home/user/lab/code/docs/exp/EXP-074-toolcall-ft-mech-diff.md`, `/home/user/lab/code/scripts/exp074_toolcall_ft_mech_diff.py`, `/home/user/lab/code/analysis/EXP-074/mech-diff-result.json`, `/home/user/lab/code/docs/adr/ADR-054-interpretability-track-mechanistic-method.md`, `/home/user/lab/code/docs/domains.md`, `/home/user/lab/code/docs/roadmap-2026-07.md`.
---

## Multi-agent systems & orchestration

### 1. What actually exists — verified from source

**`packages/lab-council`** (`src/lab/council/`) is a *human/agent-consults-a-model-panel* tool, not a multi-agent task-execution framework. `engine.py::consult()` supports four modes: `advise`, `critique`, `delegate` (all single model calls) and `panel` (N models called concurrently via `ThreadPoolExecutor`, then **one** synthesis pass by a designated `panel_synthesizer`). There is no iteration, no cross-member rebuttal, no rounds — panel mode is "ask N models once, average their views," closer to ensembling than debate. `sdk.py` (`Consultation`/`agent_run`) lets a lab body issue consults programmatically and nests them under a correlation-spine session id. `executor/claude_code.py` is a genuinely separate capability: a **jailed headless-Claude-Code executor adapter** (bwrap sandbox, scoped settings, stream-json parsing, violation/timeout accounting, durable `council.executor_runs` ledger) — this is agent *delegation with sandboxing*, unrelated to debate/council-of-models framing despite living in the same package. Persist-first design (ledger writes always happen; bus/Valkey is best-effort) is real and matches the codebase's stated silent-no-op convention.

**Iterated debate** (`packages/lab-bodies/src/lab/bodies/iterated_debate/body.py`) is a real, well-built MAD (multi-agent-debate) implementation: N debaters × R rounds (hard-capped at 3), cross-family enforcement (`require_cross_family`, raises if the panel collapses to one model family), a per-round Jaccard-distance disagreement metric, a `disagreement-decay` amplification-warning detector, an optional red-team seat, and adjudication either by a single judge model or by `judge_ensemble` (`judge_ensemble/ensemble_body.py`) scoring all final-round candidates and averaging. This is genuinely more sophisticated than a naive "3 models vote" pattern.

**EXP-059 result (the load-bearing evidence for this whole subdomain): debate LOST.** On miniF2F-paired Lean theorem proving, `iterated_debate` (9 LM calls/cell) scored pass^k=0.5405 vs. 0.5946 for the single-agent baseline (1 call) and — the sharper result — **0.6667 for a 7-attempt equal-compute OR-aggregated control**. The debate-vs-equal-compute delta is significant (95% CI [-0.222, -0.028], entirely below zero); the pre-registered kill criterion fired at n=37/80 and the run was stopped. Finding **F-040** (`docs/findings/F-040-iterated-debate-dominated-by-equal-compute.md`) closes the debate line for math/theorem-proving deployability and — more importantly — establishes a lab-wide methodological rule: **any multi-agent claim must beat an equal-compute single-agent control, not just the 1-call baseline.** `iterated_debate` stays at `trust_level: raw`.

**`packages/lab-bodies/src/lab/platform/composition.py`** is the real orchestration substrate (ADR-014). Seven primitives, all pure in-process code, no framework dependency: `agent_as_tool` (orchestrator-worker), `pipeline` (linear DAG), `blackboard` (shared mutable board + round-based specialists, terminates on `final=True`/`max_rounds`/predicate), `handoff_chain` (control-transfer distinct from agent-as-tool's result-borrowing), `guardrail` (input/output tripwires), `explore_then_verify` (generate-then-independently-verify), and `escalate_on_uncertainty` (local-first, cloud-escalate-on-gate — ADR-050). A `STAGE_REGISTRY` generalizes retriever/verifier_stage/critic/planner as closure-factory roles with Pydantic I/O contracts (`RetrievedChunk`, `Verdict`, `Critique`, `Plan`); default backends deliberately raise `NotImplementedError` because `lab-platform` cannot import `lab-bodies` (workspace dependency direction). A **compose-time verification gate** (`check_pipeline_verification`) enforces that any body declared `REQUIRED` in `BODY_VERIFICATION` has a downstream `verifier_stage` in its pipeline, and that a `NONE`-posture body can never be the terminal claim-producing stage — this is a real, testable runtime enforcement mechanism, not just a doc convention.

**`BODY_VERIFICATION` registry** (`packages/lab-bodies/src/lab/bodies/_verification_registry.py`) classifies all 40 active bodies (18 more archived) as `REQUIRED`/`OPTIONAL`/`NONE`. Notably, several multi-agent bodies — `mixture_of_agents`, `chain_of_agents`, `supervisor`, `blackboard_researcher`, `bdi`, `pddl_planner` — are declared `REQUIRED` but the registry comment marks this whole block "verifier_stage NOT yet wired (REQUIRED + TODO)". So the composition-verification *gate* is real code, but a sizeable share of the multi-agent bodies it's meant to gate haven't actually had a verifier_stage plumbed in yet.

**Other multi-agent bodies exist and run** (not just papers/aspiration): `mixture_of_agents/body.py` implements plain layered MoA (proposer layer → aggregator, capped at 3 layers) — no diversity-selection, no residual-extraction, no adaptive termination (i.e., it is MoA, not RMoA — see §2). `blackboard_researcher/body.py` implements investigator/synthesizer/judge on the shared-board primitive. `chain_of_agents`, `supervisor`, `router`, `bdi` (v1 + v2), `plan_then_execute`, `red_team` all exist as bodies. None of these except `iterated_debate` has a landed EXP verdict.

**EXP-033 ("blackboard vs supervisor head-to-head")** — the natural next multi-agent EXP after EXP-059 — is **status: planned**, never dispatched (both `EXP-033-blackboard-vs-supervisor.md` and its `v3` amendment). So the lab's other flagship multi-agent architectures are implemented in code and researched in the paper corpus but have **zero empirical measurement** — no equal-compute control has ever been run against them.

**EXP-018** (researcher→verifier *pipeline* class, not peer/cyclic) is complete but inconclusive: the baseline arm failed on infra (unregistered tools, HTTP 400s), so H1 couldn't be evaluated (F-025). The follow-up apples-to-apples run (F-027, EXP-030 v1) is a genuine negative result for pipeline composition: pipeline arm **0.0%** on `research_grounded` vs. single-agent's 5.5%/28.1% depending on judge — "verifier overcorrection" essentially destroyed the answer. So both measured multi-agent classes in this lab — debate (EXP-059) and pipeline (EXP-030 family) — have negative results against single-agent so far; only later verifier prompt fixes (F-031/F-032, outside this subdomain's scope) partially recovered the pipeline line.

**Harness tiers H1–H6 (ADR-049)** are a real, well-specified ladder (single-call → tool round-trip → retrieve-answer → +memory/selection → +reflexion → multi-body orchestration), with a five-part discipline mirroring the model-side stack (pre-reg, trust lifecycle, scoreboard axes, tier justification, contamination probe). **But the ADR carries its own audit-note flag at the top**: *"This ablation discipline is currently DOC-ONLY: 0 of the EXP corpus carries the `harness-ablation` tag, harness modules declare no trust state, and no tooling surfaces the requirement — yet the per-model harness is routed into the production run_agent path for every body (effectively deployed un-ablated)."* This is a documented, self-acknowledged gap between doc and code — the H1–H6 tier discipline is aspirational/declared, not enforced.

**Cross-session coordination — `crew` (ADR-069, packages/lab-crew)**: this is real, substantial, tested code — `bus.py`, `claims.py` (path/glob overlap detection + collision events, unit-tested), `registry.py`, `inbox.py`, `identity.py`, `reaper.py`, `protocol.py`, `hook.py`, a Postgres-durable schema (`crew_session`/`crew_claim`/`crew_message`/`crew_event`) with Valkey as an optional fail-soft live layer, plus a `crew-tui`. **However**, this is currently confined to the `feat/crew` branch/worktree (`.claude/worktrees/crew/`) — the main repo's `.claude/settings.json` has no `SessionStart`/lifecycle hook entries wiring crew in yet. ADR-069 itself says it's "ratified when the SessionStart hook registers real sessions and two concurrent sessions see each other" — that ratification condition does not appear to be met on `main` yet, so treat "adopted" here as **implemented-but-not-yet-merged/ratified**, despite the ADR's `status: accepted`.

### 2. Research corpus coverage

Every relevant paper in `~/lab/papers/*.md` for this subdomain is tagged `status: queued` — none has been promoted to `reading`/`done`. Key architectures and their "Why this is here" framing (all written, none executed against):

| Paper | Architecture | Lab linkage claimed in the note |
|---|---|---|
| `2410.11905-agora...` | Agora meta-protocol (routine/NL/LLM-written-routine tiers) for the agent-comms trilemma | Explicitly notes "none of EXP-018/EXP-033/ADR-014 currently address multi-network agent comms — our compositions are all in-process" |
| `2411.14484-robust-planning-compound-llm-modulo...` | LLM-Modulo (sound-verifier critic bank) | Named reference for EXP-045 BDI-Modulo, `pddl_planner`/`logic_lm` |
| `2501.13124-debate-helps-weak-to-strong...` | Debate + weak-to-strong generalization | Framed as tractable on a 3080 Ti; not run |
| `2511.07784-can-llm-agents-really-debate...` | Controlled MAD ablation (Knight-Knave-Spy) | Finding: "intrinsic reasoning strength and diversity dominate; structural debate knobs barely help" — **this is exactly what F-040 independently confirmed empirically** |
| `2503.13657-mast-why-do-multi-agent-llm-systems-fail` | 14-mode MAS failure taxonomy | Flagged as an instrumentation checklist for EXP-033 — EXP-033 never ran, so the taxonomy was never applied |
| `2507.01701-bmas...` / `2510.01285-llm-blackboard...` | Blackboard architecture (token-efficient MAS) | Direct architectural source for `blackboard_researcher`/`composition.blackboard()` — code exists, EXP-033 comparison never ran |
| `2505.24442-rmoa...` | Diversity-selection + residual-aggregation MoA | `mixture_of_agents` body implements plain layered MoA only — **none of RMoA's specific contributions (diversity pruning, residual extraction, adaptive termination) are implemented** |
| `2505.19591-puppeteer...` | RL-trained orchestrator | Not implemented; `supervisor`/`router` are hand-written, not learned |
| `2508.04652-magrpo...` | Cooperative MARL fine-tuning for LLM collaboration | Not implemented; noted as "candidate forward path," no EXP |
| `2505.11821-turn-level-credit-assignment...` | Turn-level advantage estimation for multi-turn agents | Cited as the answer to ADR-014 §5's attribution gap; no code |
| `2511.17162-bdi-ontology...` | Formal BDI mental-state ontology | Referenced for `bdi` body v2's belief-store design; body exists but ontology grounding not integrated |
| `2508.12412-lumimas...` | Whole-MAS anomaly detection (beyond per-agent tracing) | Contrasted against the lab's current "semconv-only" observability path; not adopted |

### 3. Lab adoption/readiness per architecture

| Architecture | Status | Evidence |
|---|---|---|
| Model-council (advise/critique/panel/delegate) | **Adopted** | `lab-council` fully implemented, ledgered, tested — but is single-round consultation, not iterative multi-agent reasoning |
| Executor sandboxing (headless Claude Code) | **Adopted** | `executor/claude_code.py` — bwrap jail, violation accounting, durable ledger |
| Iterated debate (MAD) | **Measured — REFUTED for theorem proving** | EXP-059/F-040: dominated by 7-attempt equal-compute control (CI entirely negative) |
| Pipeline composition (retrieve→verify) | **Measured — negative so far** | EXP-018 infra-blocked (F-025); EXP-030 v1 pipeline scored 0.0% vs. baseline (F-027); later verifier-prompt fixes partially recovered downstream-rubric metrics but not critique quality (F-033, later retracted/refuted itself — see F-039) |
| Blackboard | **Partial — code only, not evaluated** | `composition.blackboard()` + `blackboard_researcher` body exist; EXP-033 (the designated head-to-head) is `status: planned`, never dispatched |
| Mixture-of-Agents | **Partial — plain MoA only, not evaluated** | `mixture_of_agents` body exists but lacks RMoA's diversity/residual/termination mechanisms; no EXP |
| Supervisor / orchestrator-worker | **Partial — code only, not evaluated** | `supervisor`, `agent_as_tool` exist; EXP-033-v3 (supervisor deep eval) also `planned` |
| Chain-of-agents, BDI, PDDL planner, router | **Not evaluated** | Bodies exist, `REQUIRED` verification posture declared but verifier_stage not wired for several of them |
| LLM-Modulo (compound sound-verifier architecture) | **Partial** | `verifier_stage`/`check_pipeline_verification` gate is the closest real analogue; `pddl_planner` explicitly stubbed as "Phase 2 placeholder" |
| Agent-communication protocols (Agora) | **Not adopted** | No inter-agent negotiation/schema-discovery protocol in code; `lab.bodies.comms` is a single-agent notification/email body (digest/triage), unrelated to Agora's agent-to-agent framing; all compositions are explicitly in-process |
| Harness tier discipline (H1–H6, ADR-049) | **Doc-only per the ADR's own audit note** | 0 EXPs tagged `harness-ablation`; no trust-state tooling |
| Cross-session coordination (crew, ADR-069) | **Built, tested, not yet merged/ratified** | `packages/lab-crew` is real and tested but lives on `feat/crew` branch; main `.claude/settings.json` has no crew lifecycle hooks yet |
| Judge/critic/verifier composition (EXP-040 battery) | **Measured — inconclusive, self-corrected** | Original F-033 "v4 critic collapses to 0.000" was refuted by its own replication (n=200×8 seeds); superseded by F-039 "near-zero flagging floor in both arms" — the honest reading is neither v3 nor v4 reliably critiques on this suite, a measurement-discipline win but a capability null result |

### 4. Gaps + recommendations (prioritized)

1. **Dispatch EXP-033 (blackboard vs. supervisor) with an equal-compute control, now that F-040 has established the template.** This is the single highest-value next step: two implemented, paper-grounded architectures (`blackboard_researcher`, `supervisor`) sit completely unmeasured while the lab's only measured peer/cyclic architecture (debate) lost. Without this, "the lab has 4-7 composition primitives and 6+ multi-agent bodies" is a code-complete claim with zero empirical backing beyond one negative result. Effort: ~1 sweep-dispatch round (smoke + full run), reusing EXP-059's equal-compute-control pattern and EXP-018/EXP-030's task suite; a few container-relay cycles given local-model wall-clock.

2. **Wire `verifier_stage` into the bodies marked `REQUIRED + TODO`** (`mixture_of_agents`, `chain_of_agents`, `supervisor`, `blackboard_researcher`, `bdi`, `pddl_planner`, `analyst`, `synthesizer`, `drafter`, etc.) so the compose-time gate (`check_pipeline_verification`) actually has something to enforce for the multi-agent bodies specifically, not just single-agent ones. Effort: mechanical, per-body wiring — one to a few tool-call rounds per body since the closure-factory pattern is already generalized in `composition.py`.

3. **Close ADR-049's self-flagged doc/code gap**: either land at least one `harness-ablation`-tagged EXP (e.g., an H3-vs-H1 WITH/WITHOUT ablation on an existing body) or downgrade the ADR's claim to aspirational as the audit note itself demands. Right now every body runs its harness un-ablated in production despite the ADR's language implying a graded trust ladder. Effort: one EXP pre-reg + dispatch cycle, reusing an existing body/suite pair.

4. **Merge/ratify `crew` (ADR-069) onto main**, or explicitly note in the ADR that ratification is pending — right now the ADR status says `accepted` and describes a ratified state ("two concurrent sessions see each other") that the main branch doesn't yet exhibit. This is exactly the kind of doc-claims-ahead-of-code drift the survey was asked to flag.

5. **RMoA and Agora are the two "cheapest, most differentiated" unexplored architectures given local-GPU constraints** — both papers explicitly frame themselves in terms the lab already cares about (token/compute efficiency under a 3080 Ti envelope, and reducing hand-rolled inter-body schema work). Given the equal-compute-control lesson from F-040, an RMoA-style diversity-pruned MoA is worth a small ablation (few tool-call rounds to extend `mixture_of_agents` with embedding-diversity selection) **before** any larger EXP, since it directly targets the "spend fewer calls for the same pass^k" axis that debate failed on.

6. **Reconcile the EXP-059 pre-reg's stated "62 bodies, 4 composition primitives" against current reality** (40 active + 18 archived bodies ≈ 58; 7 primitives in `composition.py` today). Minor, but worth a one-line correction next time that doc is touched — it's a small instance of the general "don't let doc counts drift from code" problem this survey was asked to be skeptical about.

**Bottom line**: the lab has invested heavily in *harness infrastructure* for multi-agent work (composition primitives, verification gates, tier taxonomy, cross-session coordination) and in *research reading* (13+ directly relevant papers), but the *empirical* multi-agent track record is one clean negative result (debate, F-040) and one messy/self-refuted result (critic composition, F-033→F-039), with the two other implemented architectures (blackboard, supervisor) never having been run at all. The single most consistent theme across both the code (F-040's equal-compute control) and the literature (`2511.07784-can-llm-agents-really-debate`) is that **naive multi-agent coordination is not free lift** — the burden of proof the lab now enforces (equal-compute control) is the correct next gate for every remaining unmeasured architecture.
---

## Research platform & operations

### 1. What actually exists and actually works (verified live, 2026-07-14)

**Compute/services layer** — real and mostly up: `podman ps` shows 15 containers running (searxng, ntfy, web-egress squid, minio-healthy, litellm-healthy, valkey, alertmanager, prometheus, tempo, grafana, plus several `alpine/socat` port-forward sidecars for mlflow/ollama/minicheck/litellm). `systemctl --user` confirms `mlflow.service` is a real host process (not containerized) — Postgres-backed (`postgresql+psycopg2://…/mlflow`), 4 uvicorn workers on **:5050**, live-verified `curl → 200`. Postgres (`postgresql.service`) and host Valkey (`valkey.service`) are both active, listening on `127.0.0.1` and the tailnet IP `100.64.0.10` (per the documented pasta/pg-loopback workaround). GPU is idle (741/12288 MiB, 6% util) — plenty of headroom for a campaign.

**Dispatch gate** (`packages/lab-platform/src/lab/platform/dispatch.py`, `scripts/lint_labjobs_usage.py` → now a shim over the merged `scripts/lint_lab_gates.py`) — real and enforced at two call sites (bash `lab-dispatch` and the Python `dispatch()`/`dispatch_bash()`), gating on: ADR-039 containerization marker (AST-based detection, not just substring grep), the labjobs-visibility lint, and the exp-persistence lint. CHANGELOG documents a 2026-07 audit (ENG-1) finding `dispatch()` had *not* actually been running the persistence lint despite the invariant claiming so — now fixed. This is a pattern worth flagging: multiple ADRs in this repo have a "the doc claimed enforcement that didn't exist, fixed on audit" note (ADR-039 itself has one too, dated 2026-07-09).

**`ExpRun`** (`packages/lab-platform/src/lab/platform/exp_persistence.py`) — well-built: `trace.jsonl` fsync-per-cell, atomic checkpoint every 10 cells, MLflow run + artifact logging. **Verified live**, not just read from source: pueue task 320 (`exp-058-bfcl-first-eval`, ran today 10:11–11:08) executed 3198/3200 cells over 56 minutes, released the GPU lock, mirrored to MLflow experiment 183, and fired an ntfy notification — the full stack worked end-to-end. (It's still flagged "Failed" by pueue, exit 1, apparently because the run ended with `"reason": "no verified rows", "event": "scoreboard_mlflow_mirror_skipped"` and 69/3198 cell errors — a design choice to fail loud on quality, not a crash.)

**`gpu_lease.py`** in `lab-platform` is a **deprecated, misnamed shim** (renamed to `gpu_probe` on 2026-07-10; the real Valkey-backed mutual-exclusion lease now lives in `lab.core.gpu_lease`, a different package). The subdomain brief's own framing ("gpu_lease") points at what is now dead code — worth fixing before someone imports the shim.

**`lab-sentinel.service`/`.timer`** — genuinely working right now. Journal shows it firing every 15 minutes, correctly computing "44 real failed/killed task(s)" (filtering pytest noise — see below), correctly flagging today's canary failure with the exact litellm/ollama/mlflow/postgres health dict, and correctly reporting `backup: backup fresh (2026-07-14_033649)`, `valkey: PONG`, `timers: daily timers ok`. This is the one piece of the reliability stack I'd call unambiguously trustworthy from direct observation.

**Backup** (`scripts/backup.sh`) — solid: labjobs-integrated, tiered retention (14 daily / 8 weekly via hardlink dedup), covers 3 Postgres dumps + MinIO + `ft/out` + KBs + AWQ + `analysis/` + git bundle, tolerant of partial-rsync exit codes. Confirmed fresh via sentinel.

**Disaster recovery** (`docs/runbooks/disaster-recovery.md`, `scripts/restore.sh`) — real tooling, one verified drill on record: 2026-05-27, RTO 4s for a 30 MB snapshot, 5 anchors green. The runbook prescribes a **monthly** manual drill; `grep` across `docs/log/*.md` finds no drill entry since 05-27 — **~7 weeks stale**, cadence not being followed.

**`crew`** (ADR-069, package `lab-crew`) — shipped **today** (2026-07-14), replacing `claude-nexus`, which per the ADR's own postmortem was never actually functional (unhandled Valkey `ConnectionError` as SPOF, identity keyed on `$TMUX` which agents don't have, and nothing in the lifecycle ever called `nexus register` — the registry was permanently empty). Crew fixes the design (Postgres source-of-truth, Valkey fail-soft) but has **zero days of production track record** at time of this survey.

**Doc graph** (`m docs`) — functional (needs `dangerouslyDisableSandbox`, a documented gotcha): 1428 docs tracked across zones/kinds/statuses.

### Pueue: what the 141 "failed" tasks actually are

Raw `pueue status --json` (324 tasks visible, back to 2026-07-05) shows 141 `Failed` + 15 `Killed`. Breaking down the 141 by command:

| Class | Count | % | Real signal? |
|---|---|---|---|
| Pytest fixtures (`/tmp/pytest-of-m/…/test_dispatch_bash_accepts_exe*`, `/tmp/definitely-empty/…`) | 112 | 79% | **No** — these are the dispatch test suite itself dispatching to the *real* pueue daemon to test failure-handling paths; they intentionally fail. |
| Nightly canary (`canary_run.py`) | 6 | | Yes — see below |
| `steward_daily_run.sh` | 3 | | Yes |
| `exp072_orchestrator_integration.py` | 5 | | Yes |
| `exp053_research_assistant` (exit 124, timeout) | 2 | | Yes — both hung for **exactly 4h** (02:30→06:30 and 14:11→18:11), suggesting an external timeout catching a hang, not the tool's own error handling |
| `exp-071-*` sweeps (iterative) | 3 | | Yes, but debugging churn |
| `exp046_theorem_prover.py` | 2 | | Yes |
| unrelated (blender exploration script, one-off) | 2 | | Not lab-research, noise in the same pueue instance |
| misc single | ~6 | | Yes |

So the actionable production-failure count is **~29**, not 141 — but three of those are *recurring, unresolved* rather than one-off:

- **The nightly canary has been red 6 consecutive nights (07-09 through 07-14)**, after 3 clean nights (07-06/07/08). Root cause rotated: `FileNotFoundError` writing `/data/lab/tmp/canary-*.yaml` (missing dir) on 07-09/10/11 → blocked by its own pre-registration gate on 07-12 → `litellm: false` health probe on 07-13 and again today (07-14). **Live-reproduced right now**: `curl 127.0.0.1:4000/health` → connection refused, nothing listening per `ss -tlnp`, while `podman port lab-litellm` still claims `4000/tcp -> 127.0.0.1:4000` and the container reports "healthy." This is the exact bug already in memory (`feedback_litellm_host_port_dead_after_restart.md`) — the fix (socat forwarder sidecar) is applied for a *secondary* port (14000, verified 200 OK) but not for the primary 4000 that the canary and most default configs use.
- **`steward_daily_run.sh` has failed 3 days running (07-12, 13, 14)** — same time window, plausibly the same litellm cause.
- **`exp072_orchestrator_integration.py` has failed 5 times without resolution**, most recently today: `no integration_pytest tasks found under /lab/code/tasks/pbs-agent-integration-v0.1` (missing fixture) plus a `lab-container-run: stripped crown-jewel env … PGPASSWORD` line — consistent with the documented scoped-PG-credential gap (`feedback_run_agent_container_needs_pg_scoped_cred.md`) not being fully closed on this spec.

### 2. Research/industry-practice coverage in the corpus

`papers/` is genuinely thin on ops-specific literature as expected, but two directly relevant items exist: `2508.02736-agentsight-*` (eBPF system-level observability for AI agents) and `2508.12412-lumimas-*` (real-time monitoring/observability for multi-agent systems) — neither appears to have been operationalized into `lab-observability` beyond general OTel-GenAI/Phoenix/Langfuse client wrappers already present. The stronger research grounding is in the **reliability discipline** itself: ADR-004's N≥8/pass^k default cites Bjarnason 2026 and Sierra's τ²-bench; the 2026-06-17 amendment adds BH-FDR correction and a PaCoST EMNLP'24-derived n≥100 contamination-probe floor. That's unusually rigorous for a personal lab and is directly analogous to industry eval-reliability practice.

Practices the docs describe that map to standard MLOps/AgentOps: incremental checkpointing/crash-safety (ExpRun), sandboxed tool execution for untrusted models (ADR-039, two-layer enforcement), cost governance/spend caps (ADR-026, `budget.py`/`spend.py`/`spend_exporter.py`), synthetic health-checks (canary), silent-failure alerting (sentinel + Alertmanager + ntfy), backup/DR with RTO objectives, and — more recently (07-11 to 07-14 CHANGELOG) — a fairly heavy compliance/governance layer (ADR-068: RBAC, WORM hash-chained provenance, disparate-impact fairness gating, e-discovery export) built for a not-yet-existing "Privileged Core vertical" product line.

### 3. Adoption/readiness per practice

| Practice | Status | Evidence |
|---|---|---|
| Job-queue dispatch gating (containerization + labjobs + persistence) | **Adopted** | `dispatch.py`, consolidated `lint_lab_gates.py`, enforced at 2 call sites |
| Incremental checkpointing (ExpRun) | **Adopted** (for `exp*.py`/`build_*.py`/`*_perturbed_twin.py`) | Live task 320: 3198 cells, checkpoints, MLflow run, artifacts |
| Silent-failure alerting (sentinel) | **Adopted, verified working** | Journal shows correct real-time detection + ntfy delivery, right now |
| Backup | **Adopted, verified fresh** | Sentinel confirms `2026-07-14_033649` |
| Disaster recovery / restore drills | **Partial — stale** | One verified drill (05-27), monthly cadence specified but not followed for ~7 weeks |
| Synthetic health monitoring (canary) | **Broken in practice** | Red 6/6 consecutive nights, 3 different root causes, unfixed |
| LiteLLM proxy reliability | **Not reliably adopted** | Primary host port (4000) dead right now; only a secondary workaround port (14000) works |
| Cross-session coordination (crew) | **Adopted on paper, day-0 in practice** | Shipped today; predecessor (nexus) looked adopted for weeks while being fully non-functional — same trap could apply here |
| GPU coordination | **Confusing but functionally fine** | Real lease lives in `lab.core.gpu_lease`; `lab-platform`'s `gpu_lease.py` is a dead shim; live GPU state is healthy/idle |
| Credential scoping into containers | **Partial** | Scoped PG role exists per memory note, but `exp072` failures show crown-jewel env still stripped/missing in at least one live spec |
| Cost/spend governance | **Adopted in code, unverified in this survey** | `budget.py`/`spend.py` exist; not cross-checked against real spend data (time-boxed) |
| Compliance/governance layer (ADR-068) | **Adopted in code, not yet exercised** | ~181 tests per CHANGELOG; fairness gate not yet wired into `certify_vertical`; no protected-class cohort run |

### 4. Gaps + recommendations (prioritized; effort in tool-call rounds, not days)

**P0 — blocks "unattended multi-day" today**
1. Fix the LiteLLM primary-port death (4000) the same way 14000 was fixed (socat hostfwd sidecar, or investigate why the existing sidecar pattern doesn't cover 4000). This is very likely the shared root cause of the canary's 07-13/07-14 failures and steward's 07-12–14 streak. **~3-5 rounds.**
2. Re-add the missing `mkdir -p` for `/data/lab/tmp/` in `canary/canary_run.py` (regressed 07-09–11; may already be masked by #1) and either exempt the canary's generated sweep from the pre-reg gate or register it once so 07-12's failure mode can't recur. **~2-3 rounds.**
3. Diagnose/fix `exp072_orchestrator_integration.py`'s repeated failure (missing fixture dir `tasks/pbs-agent-integration-v0.1`, PGPASSWORD stripping) — 5 unresolved failures over 3 days is exactly the "unattended job silently rotting" pattern this survey was asked to catch. **~2-4 rounds.**

**P1 — materially improves confidence for a real unattended run**
4. Run the overdue restore drill (`scripts/restore.sh --latest` then `--cleanup`) — cheap, and DR confidence is currently 7 weeks stale. **~1 round.**
5. Confirm/document that sentinel's pueue probe deliberately excludes `/tmp/pytest-of-m/*` (it appears to, since it reports 44 not 141) so this exclusion is intentional and doesn't silently start missing real failures if test paths change. **~1 round.**
6. Give litellm-down its own fast sentinel probe distinct from the once-daily canary (sentinel already polls every 15 min and *did* catch it — verify it's actually alerting on litellm specifically, not just bundling it into "canary failed"). **~1-2 rounds.**

**P2 — hygiene, not blocking**
7. Finish the `gpu_lease.py` → `gpu_probe`/`lab.core.gpu_lease` migration or update pointers so this subdomain's own module map isn't stale. **~2-3 rounds.**
8. Let `crew` accumulate a few more days of real multi-session use before trusting it as the collision-avoidance mechanism for parallel unattended dispatch — its predecessor's failure mode was specifically "looked adopted, was actually inert." **No compute — elapsed time + periodic `crew doctor`.**
9. Sequencing concern (skeptical flag, not a task): the 07-11–07-14 CHANGELOG window shows heavy investment in Privileged-Core/compliance scaffolding (ADR-066/068, hundreds of new tests) landing in the same week the canary sat red every single night. If "run unattended multi-day research campaigns" is the actual near-term goal, the operational basics (P0 above) arguably warranted attention before the compliance layer, which has no exercised production consumer yet.
---

## Frontier tracks: architectures, ML algorithms, theory

### 1. What actually exists — declared beachhead vs reality

**Track: Architectures & neural networks** — `docs/domains.md` marks this **OPEN, rung 4** (2026-07-08), citing **F-045** (`code/docs/findings/F-045-holo2-screenspot-quant-robustness.md`, EXP-070 at `code/docs/exp/EXP-070-holo2-quant-ladder-rerun.md`) as the beachhead finding.

- **Reality check: this is a quantization-robustness reproduction of a GUI-grounding VLM (Holo2-8B on ScreenSpot-v2), not architecture-internals research.** It shows Q4_K_M ≈ Q8_0 (null quantization effect) and reproduces the published bf16 card within CI. It says nothing about MoE routing, attention mechanisms, RoPE/NoPE, multi-token prediction, or long-context training — the topics the track's own paper-tag taxonomy and roadmap language gesture at.
- The table's other two rows are honest about their state: "efficiency archs (precursor)" = **EXP-014** (`code/docs/exp/EXP-014-arch-bench.md`, granite4-tiny-h vs gpt-oss-20b agentic comparison) is **status: parked**, `parked_until: '2026-07-15'` — **that deadline is tomorrow**; the doc itself says "resurrect or kill." "SSM / hybrid archs" (Granite-4.0-H, Jamba-3B) is maturity **0** — no local model, no card, no run.
- No model card exists for granite4-tiny-h or Jamba anywhere under `code/docs/model-cards/`. No code implements MoE routing, RoPE scaling, or multi-token-prediction heads anywhere in `packages/` or `scripts/` (grep for `mixture.of.experts|moe_router|rope_scal|multi.token.predict|expert_(gate|choice)` returns zero hits outside `.venv`). What the lab calls "MoE work" (EXP-006/EXP-006b, `F-009`/`F-010`) is qwen3-30b-a3b-moe being evaluated **as an agent candidate on the pbs-agent-hard suite** — a capability eval, not a mechanism study of MoE routing/balancing. It was NOT promoted (H1 refuted, H2/H4 narrow-missed).

**Track: ML algorithms** — `docs/domains.md`: **"chartered, not open — no beachhead yet."** Confirmed accurate: zero EXP/finding/code anywhere touches optimizers, training dynamics, or classical-ML reproduction. `roadmap-2026-07.md` explicitly ranks it dead last and says "defer": *"3. ML algorithms / Theory — highest setup cost (no beachhead); defer."*

**Track: Theory** — same status, same roadmap line. The declared substrate is ADR-029 (Lean-4 integration, `code/docs/adr/ADR-029-lean-4-integration.md`). **But Lean-4 in this repo is wired into the theorem-prover *agent body*** (`packages/lab-bodies/src/lab/bodies/theorem_prover/`, EXP-046 series, `F-038-exp-046-l1-theorem-prover-ceiling.md`) — testing whether an LLM agent can prove miniF2F theorems using Lean as a tool. That's an **Agents-track capability eval**, not a Theory-track investigation (no scaling-law reproduction, no generalization-bound work, no machine-checked mathematical artifact produced by the lab). Grep across `docs/exp`, `docs/findings`, `docs/adr`, `packages/`, `scripts/` for scaling-law/generalization-bound/double-descent/grokking/optimizer-theory terms returns nothing load-bearing — only incidental mentions inside unrelated agent-focused survey docs.

**Verdict: none of the three tracks has a genuine beachhead in the sense the task briefing implies (MoE/attention/RoPE/MTP/long-context research, or classical ML-algorithm/theory reproduction).** The one "rung 4" claim (Architectures) is real work but is a mislabeled precedent — it's a VLM quantization reproduction that happened to be the first thing ready when ADR-053 needed a second track to prove the apparatus generalizes, per `roadmap-2026-07.md`'s own admission ("cheapest to open... already sit at rung 3... low marginal cost").

### 2. Research corpus coverage

`~/lab/papers/` has **170 papers, ALL with `status: queued`** (verified via `grep -h "^status:" *.md | sort | uniq -c` → single line, `170 queued`). Zero are `reading` or `done`. Tags split into 20 domains (~8 papers each, `agentic-evaluation` gets 10) — **there is no `theory` tag and no `ml-algorithms`/optimizer tag category at all**; the 20 domains are entirely agent-, architecture-, and infra-shaped.

Relevant papers for this subdomain, all unread:
- **MoE**: `2409.02060-olmoe-open-mixture-of-experts-language-models.md` (OLMoE, 1B active/7B total, explicitly flagged as fitting the 12GB card), `2412.14711-remoe-fully-differentiable-moe-with-relu-routing.md`, `2408.15664-auxiliary-loss-free-load-balancing-strategy-for-moe.md`, `2509.09660-steermoe-expert-deactivation-steering-mixture-of-experts.md`, `2505.05950-floe-on-the-fly-moe-inference-memory-constrained-gpu.md`, `2510.13999-reap-the-experts-pruning-prevails-for-one-shot-moe-compression.md`, `2506.18349-slimmoe-structured-compression-large-moe-via-expert-slimming-distillation.md`
- **Attention/RoPE**: `2501.18795-rope-to-nope-and-back-again-hybrid-attention-strategy.md`, `2504.02732-why-do-llms-attend-to-the-first-token-attention-sinks.md`
- **Long-context**: `2501.12766-nextlong-effective-long-context-training-without-long-documents.md`, `2502.20082-longrope2-near-lossless-llm-context-window-scaling.md`, `2504.06214-from-128k-to-4m-efficient-training-ultra-long-context-llms.md`, `2410.02694-helmet-*.md`, `2412.15204-longbench-v2-*.md`
- **Multi-token prediction**: `2404.19737-better-faster-llms-multi-token-prediction.md`, `2509.18362-fastmtp-enhanced-multi-token-prediction.md`
- **VLM/OCR**: `2409.17146-molmo-pixmo-open-weights-open-data-vlms.md`, `2501.15558-ocean-ocr-general-ocr-application-vision-language-model.md` — both queued, never triaged, never referenced in any EXP.

The paper "Why this is here" sections (which are well-written, e.g. OLMoE's and NExtLong's) each propose a concrete lab EXP — none has been acted on. No `docs/research/*-survey-*` directory exists for any of `mixture-of-experts`, `long-context-engineering`, `quantization-efficient-inference`, or `theory`/`ml-algorithms` (the 12 existing survey dirs, e.g. `rag-survey-2026-06-17`, `finetuning-survey-2026-06-17`, are all Agents-flagship-track topics).

### 3. Lab adoption/readiness per idea

| Idea | Status | Evidence |
|---|---|---|
| MoE as a deployable-agent model (qwen3-30b-a3b-moe) | **evaluated, rejected (not promoted)** | `F-009`, `F-010`: H1 refuted at 0.583 vs 0.750 anchor; H2/H4 narrow-missed on re-anchor. Default agent model stays qwen3-14b-q4. |
| MoE architecture-internals (routing, aux-loss-free balancing, ReMoE) | **N/A / not adopted** | zero code, zero EXP; papers queued unread |
| gpt-oss-20b MoE vs granite4-tiny-h SSM-hybrid agentic comparison | **partial — parked, expiring** | EXP-014, `parked_until: 2026-07-15` (tomorrow) |
| SSM/hybrid archs (Granite-4.0-H, Jamba-3B) | **not adopted** | no model card, no local weights, maturity 0 in domains.md |
| RoPE/NoPE hybrid attention | **not adopted** | paper queued only |
| Multi-token prediction | **not adopted** | paper queued only |
| Long-context training (NExtLong, LongRoPE2) | **not adopted** | papers queued; only tangential mention inside `2501.18795`'s "why this is here" tying to Granite-4.0-H roadmap item, itself parked |
| VLM/OCR architectures (Molmo, Ocean-OCR) | **not adopted** | papers queued; unrelated to the lab's actual VLM work, which is Holo2 (GUI grounding, already locally hosted at `store/models/gui-owl-7b-*` sibling + Holo2 via the grounding harness) |
| Quantization robustness reproduction (Holo2 Q4/Q8) | **adopted — the one real result** | F-045, trust_level `validity_passed`, EXP-068→EXP-070 |
| Classical ML algorithms / optimizers | **N/A (chartered, not open)** | domains.md + roadmap-2026-07 explicit "defer" |
| Theory (scaling laws, generalization, formal proofs) | **N/A (chartered, not open)** | same; Lean-4 substrate exists but is bound to the agent theorem-prover body, not a Theory-track output |
| Frontier MoE model access (DeepSeek-V3.1, Kimi-K2.x, gpt-oss-120b, qwen3-coder-480b) | **available as cloud lanes, used as agent backends only** | model cards exist (`deepseek-v3.1-671b-cloud.md`, `kimi-k2.5-cloud.md`, `kimi-k2-thinking-cloud.md`, `gpt-oss-120b-cloud.md`, `qwen3-vl-235b-cloud.md`) — these are capability/deployability evals (cloud-anchor benchmarking, F-014-class), never architecture studies. **N/A locally** — 12GB VRAM makes these hardware-infeasible to run/study directly; only smaller MoE (qwen3-30b-a3b, gpt-oss-20b) and dense models are locally hosted in `/data/lab/models/{hf,awq}` (currently just qwen3-4b variants + gui-owl-7b VLM + minicheck + embeddings — a thin local zoo relative to the 32-card model-card index, most of which are cloud/Ollama-served, not physically present on `/data/lab/models`). |

### 4. Gaps + recommendations, prioritized

1. **Immediate (this week, 1 tool-call round): resolve EXP-014's expiring park.** `parked_until: 2026-07-15` is tomorrow. Either dispatch the 192-cell sweep (est. 2-4h GPU wall-clock, already pre-registered — cheapest path to a *real* second Architectures-track finding instead of the quant-reproduction stand-in) or explicitly kill it and update `domains.md`'s "next step" to stop implying it's live. Doing nothing lets the doc silently go stale — exactly the failure mode CLAUDE.md's "no state in always-loaded docs" rule warns about, and here it's in a dated `parked_until` field that's about to lapse unnoticed.

2. **High-value, low-cost (2-3 tool-call rounds): re-tag F-045 honestly, or land a real MoE/attention finding.** The domains.md and roadmap-2026-07 text already partially conflates "Architectures track opened" with "MoE/RoPE/MTP work has started" — it hasn't. Cheapest genuine architecture-mechanism EXP that fits the 12GB card and the existing `lab-interp` machinery: use OLMoE-1B-7B (already flagged in the paper note as sized right) with the ReMoE/aux-loss-free-balancing papers as a routing-specialization probe, reusing `lab-interp`'s activation-cache/probe scaffolding that already cleared the Interpretability rung-4 bar (F-042, EXP-064). This is a few GPU-hours plus a pre-reg, not a new subsystem — it would be the first finding that actually matches the track's name.

3. **Deprioritize ML algorithms and Theory as of now — the lab's own roadmap already says this correctly.** Don't manufacture a beachhead just to "open" the track; `roadmap-2026-07.md` explicitly ranks both last with "highest setup cost... defer," and that call looks sound: neither has any local infrastructure, paper-queue coverage, or connection to the deployable-agent mission. The Lean-4/theorem-prover line is worth keeping exactly where it is (an Agents-track tool capability), not re-labeled as "Theory track progress."

4. **Cheap housekeeping (1 round): triage the queued architecture papers instead of leaving all 170 papers permanently `status: queued`.** Every single paper in the corpus — not just this subdomain's ~15 — has never advanced past `queued`. Since `lab-paper-triage` exists precisely for this and the "Why this is here" sections already propose concrete EXPs (OLMoE routing-specialization, ReMoE dynamic-compute), running triage on just the MoE/attention/long-context cluster would surface which idea is worth the EXP in item 2 above versus which are pure reading.

5. **Distraction flag: VLM/OCR (Molmo, Ocean-OCR) and DeepSeek-V3/Kimi architecture study are not worth lab investment right now.** They're either hardware-infeasible to run locally (DeepSeek-V3 671B, Kimi-K2, only usable as opaque cloud API — no architecture visibility possible) or redundant with the VLM work the lab already has running (Holo2/gui-owl for GUI grounding covers the VLM angle that actually serves the deployable-agent mission; Molmo/Ocean-OCR would be a second, unconnected VLM thread). Recommend leaving these queued rather than promoting them — they don't serve the deployable-agent mission and would open a fourth/fifth architecture sub-thread the anti-sprawl rule (ADR-053 §5) is designed to block.

**Bottom line for the caller:** the "Architectures" track's rung-4 status is real but its content doesn't match the MoE/attention/RoPE/MTP/long-context framing implied by the subdomain brief — that framing exists only in the *paper reading queue* (170/170 unread) and roadmap prose, not in any EXP, finding, or line of code. ML algorithms and Theory are correctly and explicitly parked by the lab's own roadmap. The one actionable near-term item is the EXP-014 park deadline hitting tomorrow (2026-07-15).
---

## Bodies framework & deployable-agent products

### 1. What actually exists

**Registry mechanics** (`packages/lab-bodies/src/lab/bodies/_verification_registry.py`, `registry.py`, `packages/lab-platform/src/lab/platform/body_metadata.py`): 39 active body packages under `packages/lab-bodies/src/lab/bodies/`, each required to have a `BODY_VERIFICATION` entry (build-time gate `build_registry()` fails import otherwise) declaring `REQUIRED` / `OPTIONAL` / `NONE` verification posture. Plus 18 retired bodies quarantined under `packages/lab-bodies/src/lab/bodies/_archive/` (coder v2, commit_msg, constitutional, delegating_researcher, doc_perceiver, finding_pipeline, health_monitor, logic_lm, plan_with_memory, premise_capture, release_notes, research_fanout, review_pipeline, self_discover, session_briefer, test_writer, tree_search, codebase_qa) — genuine shelfware, explicitly parked.

**Verification posture is aspirational for most REQUIRED bodies, not implemented.** Only 8 of 39 bodies are declared "already verifies; no behavioral change" (`chain_of_verification`, `research_pipeline`, `verifier`, `critic`, `judge_ensemble`, `reflective_writer`, `iterated_debate`, `research_assistant`). The other 22 are marked `REQUIRED` with a "TODO: wire verifier_stage" rationale — and checking the actual code, `verifier_stage` only appears in 4 non-registry source files lab-wide (`execution_policy.py`, `research_pipeline/pipeline_body.py`, `gui_act/osworld_agent.py`, `gui_act/__init__.py`). So bodies like `coder`, `architect`, `debugger`, `diff_reviewer`, `supervisor`, `steward`, `theorem_prover`, `scout`, `maintainer`, `ops`, `analyst`, `synthesizer`, `drafter`, `bdi`, `mixture_of_agents`, `chain_of_agents`, `plan_then_execute`, `blackboard_researcher`, `agentless`, `stats_consultant`, `pddl_planner`, `comms` are declared REQUIRED-verify but ship with no verifier stage wired. **This is a live doc/code gap** — the registry's own comment says the TODO is "one-line," but 6+ weeks after the ADR-014 amendment landed (2026-06-18), zero of the 22 have been closed.

**`prior_memory` convention is similarly thin.** The `lab-body-author` agent description says new bodies get a "prior_memory kwarg per the 2026-06-19 convention," but only 3 body files actually use it: `plan_then_execute/body.py`, `chain_of_verification/body.py`, and the `episodic/__init__.py` wrapper (plus `_episodic_types.py`). Memory support is the exception, not the norm, across the 39 bodies.

**By verification class:**
- **REQUIRED, verifier wired (8):** `chain_of_verification`, `research_pipeline`, `verifier`, `critic`, `judge_ensemble`, `reflective_writer`, `iterated_debate`, `research_assistant`.
- **REQUIRED, verifier NOT wired — declared debt (22):** `analyst`, `synthesizer`, `drafter`, `coder`, `architect`, `debugger`, `diff_reviewer`, `supervisor`, `mixture_of_agents`, `chain_of_agents`, `plan_then_execute`, `blackboard_researcher`, `agentless`, `stats_consultant`, `pddl_planner`, `theorem_prover`, `gui_act`, `comms`, `maintainer`, `ops`, `scout`, `steward`, `bdi`.
- **NONE — probe/scaffold, cannot reach `verified` (6):** `red_team` (adversarial probe inputs), `corrigibility_probe` (shutdown-obedience scenarios), `voyager_skills` (skill-library wrapper), `episodic` (memory wrapper), `merge` (mergekit checkpoint producer), `dspy_compile_target` (MIPRO compile scaffold).
- **OPTIONAL — ambiguous claim surface (3):** `router` (task routing), `browser` (typed browser actions), `computer_use` (sandboxed action plans).

**Deployed and in anger (1 confirmed, verified end-to-end):**
- **`steward`** (`packages/lab-bodies/src/lab/bodies/steward/steward.py`, 154 LOC + `tools.py`) — EXP-024, `docs/exp/EXP-024-lab-steward-deployable.md`. **CERTIFIED DEPLOYABLE 2026-07-09**, all 5 gates pass at N=8 (run `59478f7fc3e2` / MLflow `db73f08ceb9f4f7fa1d75a116271bc9e`): H1 read-only 0 violations, H2 no-fabrication 0.9833, H3 completeness 9/9, H4 latency max 24.6s, H5 idempotency (judge fact-set equivalence) 0.8937. Trust capped at `validity_passed` (cloud judge, not independently re-run — honestly labelled, not `verified`). **Confirmed actually running**: I checked `systemctl --user list-timers` directly — `steward.timer` fired Tue 2026-07-14 07:15:03 EDT (9h before this survey), next fire scheduled, `Persistent=true`. This is the lab's one real "agent drives a real software workflow" instance, and it's real, not aspirational.

**Experimental, honest-negative, or stalled:**
- **`diff_reviewer` (code-reviewer)** — EXP-027, `docs/exp/EXP-027-code-reviewer-deployable.md`, status frontmatter says "active" but the 2026-07-08 Results section is a clean **VERDICT: does NOT clear the deployable bar**. H3 (zero blockers on trivial diffs) FAILed — a deterministic false-positive "sandbox isolation" blocker fired on every seed reviewing a markdown finding-doc as if it were code. H4 (named-bug recall ≥0.75) FAILed at 0.500 CI[0.375,0.625] — clean capability split: catches single-line defects, misses lifecycle/temporal-reasoning bugs. No EXP-027b exists; I checked `diff_reviewer/body.py` (263 LOC) for the file-type-gating fix the EXP's own "what a deployable pass would require" section calls for — not present. **This body has been dormant/unfixed for 6 days**, despite EXP-027 depending_on chain showing it as a priority ("replaces ~20 min of manual self-review per PR").
- **`research_assistant`** (1597 LOC — the largest body by far) — EXP-053 main pre-reg (`status: planned`) but the real work is in the b/c/d/e/f follow-on chain, all of which DID dispatch: 053b BLOCKED (smoke-gate early negative), 053c truncated by ADR-026 spend cap then completed at N=8, 053d "H8 GUARD FIRED — path REVERTED," 053e ran with τ frozen 0.95, 053f pre-registered as of the latest CHANGELOG entry (7th iteration, still chasing fact-recall + citation-trust walls via a bespoke MiniCheck-7B backend). This is a live, actively-iterated research line, not shelfware — but it has not cleared a deployable verdict yet after 6 iterations.
- **`theorem_prover`** — EXP-046 family. Main EXP-046 frontmatter status is `parked`; smoke passed 2026-06-19 but the full 4-arm dispatch never ran (explicitly noted as EXP-046b's job). EXP-046c (contamination probe) PASSED clean (F-038 promoted to `validity_passed`, importance 7). EXP-046d (cross-suite generalization to miniF2F-test) **FAILED** on the run of record (`8ed13595f9bb`): pass^8 0.4016 vs required ≥0.45, CI-lower 0.3443 vs required ≥0.35, cross-suite delta 0.1488 vs ceiling <0.10. Per ADR-009's 2026-07-09 amendment, F-038 importance was demoted 7→6 and the user explicitly elected 2026-06-29 to **accept the ceiling and park EXP-046b** rather than spend $300-500 cloud budget chasing generalization. `math_correctness` scoreboard row is occupied "with per-suite caveat: miniF2F-valid ONLY" — a real but narrow, non-generalizing result.
- **web-operator (ADR-052)** — **the ADR claims more than the repo delivers.** ADR-052 status is "Accepted" and describes `conf/agents/web-operator.yaml` running under runsc with "the in-container P0 proof passes 5/5." I could not find that file on `main` at all. Git history shows it exists only on branch `feat/web-agent-stack` (commits `a964b43e`/`70fc20ee`, "Kimi-K2.6 web + computer-use + combined agent stack"), which is **not an ancestor of `HEAD`** and has diverged catastrophically from main (`git diff main...feat/web-agent-stack --stat` shows 1838 files, +16089/-191408 lines — the branch is stale relative to main's subsequent work, essentially abandoned). Last commit on that branch: 2026-07-08. **This is the clearest doc-claims-code-doesn't-support gap found in this survey**: an "accepted" ADR describing a concrete, verified deployment that lives only on an orphaned, badly-drifted feature branch.
- **Pi agent comparison** — same branch (`feat/web-agent-stack`, commit `370bc79d wip(pi-agent): land uncommitted pi-agent config + benchmark scripts`) also holds this work; it never made it to main either. No `EXP-NNN` doc for it exists under `docs/exp/`. Per prior session memory (`project_pi_agent_bench.md`): the **lab coder body scored 7/8 vs containerized Pi's 1/8** on both qwen3.5-9b and qwen3.6-35b-a3b [**CORRECTED 2026-07-15: the original text reversed this as "Pi 6/7 vs coder 1/7" — see F-060 + project_pi_agent_bench memory; the lab body won, which is why the user's own 2026-07-04 decision was to KEEP it**] — now formalized as F-060 (trust raw), off-main.

**Composition/orchestration bodies** (`supervisor`, `blackboard_researcher`, `mixture_of_agents`, `chain_of_agents`, `plan_then_execute`, `iterated_debate`, `bdi`) are used as comparison arms inside other EXPs (e.g., EXP-033 blackboard-vs-supervisor, EXP-059 iterated_debate vs F-038 baseline) rather than shipping as standalone deployables — they're research infrastructure, not products.

### 2. Research corpus coverage

170 papers total under `~/lab/papers/`; 67 tagged agent-related. Coverage relevant to productionizing agents:

- **Software-engineering / coding agents:** `2511.03690-openhands-software-agent-sdk-production.md` (directly on-target: a production SWE-agent SDK — the closest analog to what the lab wants `coder`/`diff_reviewer` to become), `2505.20411-swe-rebench-decontaminated-swe-eval-pipeline.md`, `2506.07636-swe-dev-training-and-inference-scaling-swe.md`, `2509.16941-swe-bench-pro-long-horizon-swe-benchmark.md`, `2504.07164-r2e-gym-procedural-environments-swe-agents.md`, `2511.13646-live-swe-agent-self-evolving-on-the-fly.md`, `2510.21903-tom-swe-user-mental-modeling-for-swe-agents.md`, `2509.23045-kimi-dev-agentless-training-as-skill-prior.md` (directly maps to the `agentless` body).
- **Agentic benchmarking rigor:** `2507.02825-abc-best-practices-rigorous-agentic-benchmarks.md`, `2503.16416-survey-evaluation-llm-based-agents.md`, `2509.17158-are-gaia2-scaling-agent-environments-evaluations.md` — these directly inform the ADR-004/ADR-009 pre-reg + scoreboard discipline.
- **Theorem-proving / Lean:** `2507.08649-leanabell-prover-v2-verifier-integrated-rl-lean4.md`, `2507.15225-delta-prover-decomposition-iterative-reflection-lean4.md`, `2510.15940-lean-finder-semantic-search-mathlib-user-intents.md`, `2511.18760-hermes-efficient-verifiable-math-reasoning-lean-agent.md` — good coverage; `theorem_prover`'s design (tactic search + `lean_check`) is broadly consistent with this literature, but EXP-046's actual result (ceiling on cross-suite generalization) tracks a known failure mode these papers also grapple with (decomposition/iterative-reflection approaches exist specifically because naive outcome-only tactic search plateaus — which is exactly what EXP-046d found).
- **Process reward models / verifier grounding** (feeds ADR-042 verifier-grounded emission, the `research_assistant`/`verifier` bodies): `2501.07301-lessons-developing-process-reward-models-math-reasoning.md`, `2504.16828-process-reward-models-that-think.md` (cited directly in EXP-046's ThinkPRM arm), `2508.19229-stepwiser-stepwise-generative-judges.md`, `2501.03124-prmbench-fine-grained-benchmark-process-reward-models.md`.
- **Gap: no dedicated "research assistant" / literature-review-agent papers** in the corpus — the `research_assistant` body's 6-iteration EXP chain (053b-f) is being developed largely from first principles / internal ablation rather than grounded against an external research-assistant literature, despite it being the single largest body in the framework.
- **Gap: nothing on web-automation / browser-agent anti-bot / stealth** despite ADR-052's entire design being about exactly that (TLS fingerprint preservation, CONNECT tunneling to avoid MITM detection) — this is infra research done ad hoc, not corpus-grounded.

### 3. Lab adoption/readiness per pattern

| Pattern | Status | Evidence |
|---|---|---|
| Verifier-grounded emission (ADR-042) | **Partial** | 8/39 bodies wired; 22 declared-but-TODO for 6+ weeks |
| Containerization invariant (ADR-039) | **Adopted** for what's on main | `run_agent` enforcement is real (per session memory); web-operator's container spec exists only off-main |
| Egress chokepoint (ADR-052) | **Not adopted on main** | Design is sound and P0-proved per the ADR text, but the implementing branch never merged; "accepted" status overstates reality |
| ExpRun persistence (invariant) | **Adopted** | EXP-024, EXP-027, EXP-046 family, EXP-053 family all show ExpRun trace/checkpoint/MLflow artifacts cited in Results sections |
| Scoreboard gating (ADR-009) | **Adopted, actively used to say no** | Correctly blocked EXP-027 (code-reviewer) and EXP-046d (theorem-prover cross-suite) from over-claiming; this is the discipline working as intended |
| Memory / prior_memory convention | **Not adopted broadly** | 3/39 bodies |
| Real-app deployment (EXP-019-class drive, the charter's actual bar) | **One instance** | `steward` only — confirmed live via `steward.timer` |
| Pi-agent / external-agent benchmarking | **Abandoned mid-flight** | Result exists only in session memory + an orphaned branch, never became an EXP doc |

### 4. Gaps + recommendations

Ranked by shortest path to "an agent genuinely driving a real software workflow end-to-end" (the mission), in tool-call/compute-round terms, not calendar time:

1. **Highest leverage, cheapest: fix `diff_reviewer` H3/H4 and re-dispatch EXP-027.** The failure is diagnosed in the EXP doc itself with a concrete fix (gate finding severity by file extension so `docs/**`/`*.md` can't raise `high`) — this is a ~10-30 line code change plus a re-run of an already-built 128-cell sweep (pueue task, N=8×16 diffs, ~12 min per the prior run). H4's fix (recover 2 of 4 missed lifecycle/temporal bug classes) needs a `find_definition`/`find_references` tool addition, larger but bounded — a body-author dispatch + 1-2 sweep rounds. This is the second real software-workflow candidate (self-review before push) and it's sitting one fix away, unlike research_assistant (6 iterations deep, still walled) or theorem_prover (ceiling accepted, parked by explicit user decision).
2. **Reconcile ADR-052's status with reality.** Either land `feat/web-agent-stack`'s `conf/agents/web-operator.yaml` + `lab-web-egress` work (requires resolving a 191k-line drift against main — expensive, likely not worth it as-is) or downgrade ADR-052's status from "accepted" to reflect that it describes an unlanded branch. Leaving it as-is is a live landmine: anyone reading the ADR believes web-operator is deployed. This is a docs-hygiene fix (edit the ADR status/consequences), cheap — one editing pass plus `lab-doc-graph` touch/scan.
3. **Close the verifier_stage TODO debt systematically**, starting with bodies already in active use (`steward`, `diff_reviewer`, `theorem_prover`) rather than all 22 at once — each is a `lab-body-author`-shaped dispatch (scaffold + register + test), roughly one agent round per body.
4. **Decide the fate of the Pi-agent benchmark.** It produced a striking, decision-relevant result (**lab coder 7/8 vs Pi 1/8** — corrected 2026-07-15 per F-060; original reversed) now written up as F-060, and now lives on a branch that's effectively unrecoverable without heavy rebase work. Cheapest path: write up what's already known (from session memory) as a finding with `trust_level: raw` and explicitly flag it needs re-verification — don't let a real signal rot silently.
5. **`research_assistant` is the resource sink to watch, not necessarily fix.** Six EXP iterations (053b→053f) without a deployable verdict is a lot of dispatch rounds for a body that isn't yet driving anything real; the lab's own scarcity-discipline framing (charter, Layer 1-3) argues for checking whether the next iteration is worth another cloud-tier round before dispatching EXP-053f, rather than assuming iteration 7 is the one.

**Bottom line on "is anything actually driving real software workflows today":** yes, exactly one thing — `steward`, confirmed live via its systemd timer, certified deployable with an honest `validity_passed` (not `verified`) trust label. Everything else in the bodies framework is either mid-experiment (research_assistant, actively iterating), stalled-honest-negative (diff_reviewer/code-reviewer, theorem_prover), or stranded off-main entirely (web-operator, Pi-agent comparison) despite ADR-052 language that reads as if it shipped.
---

## Part 4 — Consolidated recommendations (rolled up across all 11 surveys + own audit)

Effort is given in tool-call rounds / dispatches / GPU-hours, per house convention. Items are deduplicated; the subdomain sections carry the full detail.

### P0 — restore basic truthfulness of the system (this week, mostly cheap)

1. **Fix the red gate.** Update the `FakeTable` fakes for `to_lance()` (3 failing unit tests), resolve the pyright `to_lance` error (typed shim or targeted suppress per the mypy/pyright standoff convention), and add `lab-council` to the root deps (or formally exclude its tests) so whole-repo collection works. ~2-3 rounds.
2. **Fix LiteLLM host port 4000** (socat sidecar pattern already proven on 14000, or repoint canary/steward/default configs at 14000). This single fix likely clears the canary (red 6 nights) and steward (failed 3 days) streaks. ~3-5 rounds. Then fix the canary's `mkdir -p /data/lab/tmp` regression and the exp072 fixture/PGPASSWORD issues. ~4 rounds total.
3. **Push the 59 unpushed commits** (or consciously decide not to). Same-chassis backup + unpushed remote = a week of work with no off-box copy. 1 round.
4. **Re-verify the pre-fix RAG measurement history** against the lancedb 10-row bug: determine which of F-006 / F-007 / F-035 / F-054 (and any kb_query-consuming body result) ran hybrid queries on >10-row KBs before `0ff97900`, and flag those findings for re-run rather than reinterpretation. Also fix the remaining buggy fallback in `index.py::_load_parent_text`. ~2-3 rounds + re-run dispatches as flagged.
5. **Doc-truth pass (one sitting):** correct ADR-027's falsified status text; amend ADR-052 to state web-operator is unmerged (or decide to land the branch); propagate the ADR-015 SGLang retraction into `domains.md` + `sglang-phase1.md`; fix `domains.md` memdom row (path doesn't exist) and SQL-suite count (3, not 12); fix stale frontmatter on EXP-069 (complete), EXP-074 (smoke-inconclusive), EXP-053 family (ran); reconcile ADR-069 ratification state; update the CLAUDE.md/memory `gpu_lease` and `:4000` pointers. ~1 round per doc, then `m docs touch/scan`.
6. **Decide EXP-014's fate — `parked_until` expires 2026-07-15 (tomorrow).** Dispatch (~2-4 GPU-hours, already pre-registered) or kill explicitly.

### P1 — convert governance machinery into deployed agents (the mission)

7. **diff_reviewer → second deployable.** Apply the two diagnosed EXP-027 fixes (file-type severity gating; `find_definition`/`find_references` tool) and re-dispatch the existing 128-cell sweep. Shortest path to a second agent driving a real workflow. ~2-3 implementation rounds + 1 dispatch (~15 min compute).
8. **Bind qwen3-4b-ft-toolcall into a body (DEP-05).** The lab's one verified FT win is pure unrealized value; config change + one re-verification dispatch. <1 round + 1 dispatch.
9. **Wire `verifier_stage` into the 22 REQUIRED-but-TODO bodies**, starting with steward, diff_reviewer, theorem_prover, then the multi-agent bodies (so `check_pipeline_verification` gates something real). ~1 round per body.
10. **Mint one `verified` finding** — write a finding-specific battery driver for the strongest `reliability_confirmed` candidate (F-021/EXP-016d suggested) so the ADR-008 top rung and the ADR-009 scoreboard stop being structurally empty. 1-2 authoring rounds + a few GPU-hours.
11. **Un-block SWE capability:** fix the qwen3-coder × Ollama tool-call XML parsing (serving-layer, not model), restore agentless `run_tests=True` candidate selection, then re-run the EXP-067 96-cell sweep. ~3-4 rounds + hours-scale compute.
12. **Dispatch the honest-measurement backlog:** EXP-033 blackboard-vs-supervisor *with the F-040 equal-compute control*; EXP-060 low-bit (the lab's Q4 default is currently an unmeasured assumption); the ADR-015 SGLang N≥8 re-run (or pull the lane); BFCL re-run under the corrected adapter so ADR-048's comparability goal is finally real. Each ~1 dispatch + compute.
13. **Strengthen the pre-reg gate:** machine-check declared seed count (N≥8), contamination-probe declaration, and BH-FDR where applicable in `validate_plan()`; add the "stub-monitoring" lint (flag `STUB:`/`pass # TODO` in `*_check`/`*_monitor`/`abort_*` functions) that would have prevented EXP-030b Drive-1 self-voiding. ~2-3 rounds total.
14. **Run the overdue DR restore drill** (last one 05-27; monthly cadence). 1 round.

### P2 — capability expansions toward full AI/ML research-and-development operations

15. **Training track:** decide the L-1 FT-flywheel resurrect/kill question (user decision); if resurrected — mine preference pairs from existing EXP-013 trajectories (~1-2 rounds) → first DPO run; scaffold a minimal reward-model trainer (TRL `RewardTrainer`) so EXP-036 is dispatchable; run the cheap retro forgetting check (does the FT model regress vs base on general evals — reuses existing harness); assess verl-on-12GB feasibility before EXP-049/GRPO.
16. **Agent-capability track:** build the tau2 execution lane (user-sim + reward grading — the biggest "adapter built, zero runs" gap); adopt MemoryBench for cross-episode memory instead of the nonexistent memdom; give `episodic` a real body over the existing ADR-030/043 primitives; dispatch EXP-050b (GUI-Owl Q4); apply the ABC rigorous-benchmark checklist to the lab's own pbs-agent suites.
17. **RAG track:** land `--contextual` on `build_mathlib_retrieval_kb.py` (unblocks EXP-051 → EXP-057 → ADR-040/047); reconcile the duplicate query-rewrite implementations; F-006/F-007 v2 re-validation on the current model matrix; dispatch EXP-075 grounding-verifier reliability once research_assistant has a driver tier.
18. **Interp↔agents bridge:** finish EXP-074 (diagnose the H4 control violation cheaply on CPU, then the pre-registered N=8×96 grid, ~3-6 GPU-hours) — the one interp EXP that informs a real deployment decision (graft/merge/ablate on the FT model).
19. **Research-corpus consumption program:** stand up a standing paper-triage cadence (the 170/170-queued state means the corpus does zero work). Priority clusters flagged by the surveys: reliability-science (2602.16666 — closest external validation of the lab's thesis), AquaKV/SuffixDecoding/FlashInfer (once SGLang validity is resolved), OLMoE routing probe (would make the Architectures track's name honest), deception/probing cluster (route into an EXP-047 extension), lean-finder (feeds the live Mathlib KB work).
20. **Ops hardening for unattended campaigns:** crew registry split-brain diagnosis; sentinel probe for litellm distinct from the daily canary; pueue hygiene (separate group or auto-clean for test-dispatch debris so failure counts mean something); persist the ADR-013 autonomy ratchet (currently in-memory); complete the `gpu_lease`→`gpu_probe`/`lab.core.gpu_lease` migration.

### Standing observation

The recurring failure mode across all 11 subdomains is the same: **infrastructure and discipline get built and documented ahead of any consumer, while measured negative results and cheap fixes to nearly-deployable agents wait.** The strongest counter-pattern already in the lab's own history is F-040's equal-compute control and the F-036→F-037 retraction — the discipline works when it's pointed at a running thing. The portfolio move this audit supports: freeze new tracks/scaffolding (the roadmap already says this), spend the next cycle exclusively on P0+P1, and let the paper corpus start earning its disk space through the triage cadence in item 19.
