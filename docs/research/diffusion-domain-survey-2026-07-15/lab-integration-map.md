---
doc_id: diffusion-domain-survey-2026-07-15-lab-integration-map
title: 'Recon: lab codebase integration map'
zone: lab
kind: guide
status: active
owner: m
created: '2026-07-15'
last_updated: '2026-07-15'
last_verified: '2026-07-15'
tags:
- lab
- research
- survey
- diffusion
---

# agent-lab integration map — where a diffusion-models domain plugs in

Read-only survey of `/home/user/lab/code` (symlink → `/data/lab/code`) to plan a new
image/video diffusion capability. Nothing was modified. Every fact below is
grounded in a file read during the survey; paths are absolute-repo-relative.

## 1. Workspace packages (uv/PEP-420, `lab.*`)

The DAG is defined in `docs/adr/ADR-017-workspace-package-boundaries.md`. **CLAUDE.md
and ADR-017 both say "12 packages", but the tree now has 14** — `lab-crew` (ADR-069)
and `lab-heddle` (ADR-071) were added after ADR-017 was written and are not yet slotted
into its DAG text. Live members under `packages/`:

`lab-core`, `lab-platform`, `lab-bodies`, `lab-rag`, `lab-agent`, `lab-eval`,
`lab-inspect`, `lab-sweep`, `lab-interp`, `lab-council`, `lab-observability`, `lab-cli`,
plus `lab-crew`, `lab-heddle`.

Strict dependency DAG (ADR-017, verbatim), no upward imports:

```
lab-core
  └── lab-rag / lab-agent / lab-observability
        └── lab-eval └── lab-inspect / lab-sweep └── lab-cli
```

- `lab-platform` slots between `lab-agent` and `lab-eval`: may import core/rag/agent; may NOT import eval/inspect/sweep/cli.
- `lab-bodies` slots between `lab-platform` and `lab-eval`: may import core/platform/observability/agent.
- Namespace contract: public symbols at `lab.<pkg>.<module>` where `<pkg>` = member name minus `lab-` prefix. Cross-package imports use the public namespace; never import `_`-prefixed modules across boundaries. **No `src/lab/__init__.py`** (PEP 420).
- Package roles (from READMEs / pyproject `description`):
  - `lab-core` — settings, manifest, notify, `gpu_lease`, llm/litellm wrapper, minio_io, daily_log, SQL migrations. Zero internal deps; consumed by all.
  - `lab-platform` — the Agent Platform (LAP): `agent_runtime`, `authz`, `composition`, `container_runner`/`container_spec`, `control`, `dispatch`, `exp_persistence` (ExpRun), `gpu_probe`/`gpu_lease`, `labjobs/`, `litellm_client`, `model_pool`, `model_harness/`, `trust`, `verifier`.
  - `lab-bodies` — the agent "bodies" (scout, analyst, verifier, coder, theorem_prover, …); thin `run_agent` callers + a verification-posture registry.
  - `lab-eval` — `@evaluator` registry, `RunRow`/`TaskRow`/`EvalResult`, judge wrapper, scorers, task registry (`lab.eval.*`, `lab.tasks.*`).
  - `lab-rag`, `lab-inspect` (Inspect-AI bridge), `lab-sweep` (Hydra sweep runner + analysis), `lab-interp` (mech-interp, **lazy torch**), `lab-observability` (Prometheus GPU exporter, spend, quota, `mlflow_mirror`), `lab-council` (model-card registry + consult), `lab-crew` (cross-session coordination), `lab-heddle` (event-sourced run backbone + operator GUI), `lab-cli` (the `lab` Typer entry; depends on every package).

**Test for adding a package (ADR-017):** (a) single coherent responsibility not fitting an existing member; (b) dependency set is a strict subset of members below its slot; (c) no new cycle. A diffusion package satisfies (a) — image/video generation is a distinct capability with a heavy dependency cone (torch + diffusers) that nothing else needs.

## 2. lab.platform invariants that bind generation jobs

### labjobs (visibility, applies to ALL jobs >2s)
`from lab.platform.labjobs import Job` (`packages/lab-platform/src/lab/platform/labjobs/__init__.py`). Drop-in for the old `jobs_status`. Transport is Valkey/Redis at `LABJOBS_REDIS_URL` (default `redis://127.0.0.1:6379/0`), namespace `labjobs:*`; silent no-op when the TUI is down. Canonical shape:

```python
with Job("diffusion sweep") as job:
    bar = job.bar("images", total=N)
    for i, cell in enumerate(cells):
        gen(cell); bar.update(i + 1, message=cell.slug)
```

The lab-dispatch lint (`scripts/lint_labjobs_usage.py`) refuses a dispatched script lacking `Job(...)` + `bar` + `bar.update(...)` in a loop. **A diffusion batch driver must wire labjobs.**

### ExpRun (persistence, applies to any generation SWEEP that is an experiment)
`from lab.platform.exp_persistence import ExpRun` (INVARIANT per CLAUDE.md). Context manager giving (1) append-only `trace-<run_id>.jsonl` fsync'd per cell, (2) atomic `checkpoint-<run_id>.json`, (3) an MLflow run tagged `exp_slug` + `run_id`. API: `record_cell(mapping)` inside the loop, `write_final(payload)`, `log_metric`, `set_tag`. If MLflow is unreachable it degrades (disk persistence is non-negotiable, MLflow best-effort). The pre-commit hook `exp-persistence-usage` + lab-dispatch both refuse an `exp*.py`/`build_*.py` sweep lacking `ExpRun(...)` + `record_cell(...)`. Exempt via `# EXP_PERSISTENCE_EXEMPT` (analyzers/one-shot smokes only). **A pre-registered "does model X's images pass metric Y at N seeds" sweep MUST use ExpRun; a one-off `generate one picture` script is exempt.**

### ADR-039 containerization — DOES IT BIND PURE INFERENCE? **No.**
`docs/adr/ADR-039-agent-containerization-invariant.md`, operative definition (verbatim):

> "Agent" in this context means any process that gives a language model access to one or more tools — i.e. any code path that calls `lab.platform.agent_runtime.run_agent(...)` with a non-empty tools list, or any equivalent that lets a model trigger tool execution.

And `conf/agents/text-only.yaml` header (verbatim):

> Per ADR-039: scripts that do NOT wire run_agent / lab.agent.tools.* don't strictly need a container, but this profile lets us run them under containment anyway for defense-in-depth.

`dispatch.py` detects the agent surface by grep **and** AST for `run_agent(` / `lab.platform.agent_runtime` / `lab.agent.tools.{shell_exec,python_eval,fs_write}` and refuses those without a `# CONTAINER_SPEC:` marker. **A diffusion pipeline is text/image → image bytes; it wires no model-driven tools, so ADR-039 does not mandate a container.** Containment stays *optional* defense-in-depth. The moment a body lets an LLM *call* a diffusion tool (e.g. "generate an image" tool in a `run_agent` loop), ADR-039 binds that body.

### GPU coordination (the real constraint on 12 GB)
- `lab.platform.gpu_probe`: `gpu_busy(threshold_mb=…, respect_lease=True)`, `wait_for_gpu_free(...)`, `available_gpu_mb()`, `ollama_loaded_models()`, `unload_ollama_model()`, `gpu_state_summary()`.
- `lab.core.gpu_lease`: `gpu_lease(...)` context manager (Valkey mutex + heartbeat), `current_lease()`, `status()`, `force_release()`. Memory note: platform `gpu_lease` is a deprecated shim; the real mutex is `lab.core.gpu_lease`.
- Discipline (memory `feedback_gpu_coordination_cron_jobs`): the 12 GB card can't host a resident LLM + a diffusion model at once — call `wait_for_gpu_free()` / take the lease before loading; cron tasks YIELD on `gpu_busy()`. Big model loads run **detached + memory-capped** via `systemd-run --user -p MemoryMax=40G -p MemorySwapMax=0 --collect` (memory `feedback_gpu_loads_detached_memcapped` — foreground load OOM-killed the box twice).

## 3. lab-bodies structure + verification posture

Each body is a directory `packages/lab-bodies/src/lab/bodies/<name>/` with `__init__.py`, `<name>.py` (or `body.py`), and optional `tools.py`. A body is "a thin Lab Agent Runtime caller" (`from lab.platform.agent_runtime import Tool, run_agent`) supplying a system prompt, a tool list, and a return shape (see `analyst/analyst.py`). Registration is by **directory presence + a mandatory entry** in `_verification_registry.py`:

`BODY_VERIFICATION: dict[str, BodyMetadata]` maps every body dir to `REQUIRED` / `OPTIONAL` / `NONE` verification posture (ADR-014 amendment / ADR-042). `registry.build_registry()` walks the dir at import time and raises `BodyDeclarationMissing`/`BodyDeclarationStale` if a body dir has no entry (fail fast + loud). `posture_map()` feeds `lab.platform.composition.check_pipeline_verification` (platform takes the map as input so it doesn't import bodies — respecting the DAG). **Any generation body would need a `BODY_VERIFICATION` entry** — likely `NONE` (a raw image generator emits pixels, not a claim reaching `result_trust=verified`), or `REQUIRED` if it emits a captioned/graded claim.

## 4. lab-eval suite shape

`lab-eval` exposes an `@evaluator` registry with `RunRow`/`TaskRow`/`EvalResult` dataclasses, an LLM-judge wrapper, and built-in scorers under `lab.eval.*` / tasks under `lab.tasks.*`. A diffusion eval (CLIPScore, FID, aesthetic score, prompt-adherence via a VLM judge) would register a scorer/evaluator here and a task set under `lab.tasks.*`. Third-party harnesses attach via ADR-048/`lab-inspect`.

## 5. Adding a `lab` CLI verb

`lab-cli` is a Typer app; entrypoint `lab = "lab.cli:app"` (`pyproject.toml [project.scripts]`). Each verb group is a module under `packages/lab-cli/src/lab/cli/*.py` (e.g. `exp.py`, `sweep.py`, `models.py`) using `@app.command(...)` decorated functions (`exp.py` shows `exp_validate`, `exp_register`, `exp_list`, `exp_show`, `exp_watchdog`). A `lab diffusion …` verb = a new `cli/diffusion.py` registered on the root app. `lab-cli` may import from every package, so it can drive a `lab-diffusion` package directly.

## 6. Container spec shape (representative)

`conf/agents/text-only.yaml` (minimum-privilege, verbatim skeleton):

```yaml
apiVersion: lab/v1
kind: ContainerSpec
metadata: { name: text-only, description: … }
image: { name: localhost/lab-experiment, tag: "0.5", digest_file: conf/lab-experiment-image.sha }
runtime: { name: runsc, flags: [ignore-cgroups], security_opts: [label=disable, no-new-privileges] }
user: "10001:10001"
workdir: /workspace
network: { default: deny, podman_network: lab-egress-internal, allowed_hosts: [localhost, 127.0.0.1, lab-litellm] }
mounts: [ {type: tmpfs, target: /workspace, size_mb: 256, options: [noexec,nosuid,nodev]}, … ]
resources: { memory_mb: 2048, cpu_shares: 512, pids_max: 64, time_limit_sec: 300 }
capabilities: { drop: [ALL], add: [] }
```

`with-lean.yaml` is the heavier pattern: read-only bind of `/data/lab/code` at `/lab/code`, a **writable** `analysis/` bind, read-only `/data/lab/models` bind at its canonical host path, an explicit `PYTHONPATH` composed of each package's `src` + the host `.venv` site-packages, and service hostnames on the internal bridge (`lab-litellm`, `lab-valkey`, `lab-pg`, `lab-mlflow`, `lab-ollama`). **If a diffusion body ever becomes tool-callable, its spec would mirror `with-lean.yaml`** but bind the diffusion model dir read-only and give it a GPU device — note the current image runs gVisor (`runsc`), which complicates GPU passthrough; a GPU-agent spec is not yet a solved pattern in this repo.

## 7. TUI app shape

`apps/<name>/` — self-contained, own venv (`apps/README.md`). Example `apps/vram/`: `pyproject.toml` (`name`, `[project.scripts] vram = "vram.app:main"`, Textual `>=8,<9`, hatchling build, `[tool.hatch.build.targets.wheel] packages=["src/vram"]`), `src/vram/`, `tests/`, `uv.lock`, gitignored `.venv`. Version islands are pinned per-app so one dep bump can't cascade. A diffusion-gallery/queue TUI would be a new `apps/<name>/` with its own venv.

## 8. Docs conventions (verbatim)

**EXP pre-reg frontmatter** (`docs/exp/EXP-046-theorem-prover-001.md`):
```yaml
---
doc_id: exp-046-theorem-prover-001
title: 'EXP-046: THEOREM-PROVER-001 — does the theorem_prover body hit …?'
zone: lab
kind: exp
status: parked
owner: m
created: '2026-06-18'
last_updated: '2026-06-19'
last_verified: '2026-06-18'
tags: [lab, exp, symbolic-reasoning, …, pre-registered, dispatch-gated]
depends_on:
- kind: doc
  target: adr-004-reliability-discipline
- kind: code
  target: packages/lab-bodies/src/lab/bodies/theorem_prover/
---
```
The EXP body template (`docs/_templates/experiment.md`) then carries `Pre-registered: <git sha>`, `## Hypothesis`, `## Method` (Model/Quant/Backend/Tasks/Configs/Metrics/Seeds≥8/Judges), `## Success / failure criteria`, `## Kill criteria`.

**ADR header** (`docs/adr/ADR-071…`): YAML frontmatter (`doc_id/title/zone/kind: adr/status/owner/created/last_updated/last_verified/tags/depends_on`) then:
```
# ADR-071: <title>

Status: accepted (2026-07-14). …
## Context
```
(Nygard template: Context / Decision / Consequences / Considered alternatives.)

**Plan frontmatter** (`docs/plans/…`): `doc_id/title/zone/kind: plan/status/owner/created/last_updated/last_verified/tags`.

New docs need frontmatter; run `m docs scan` (or `--full`) to index, then `m docs touch <doc_id>` after edits (from a session — sandbox blocks the SQLite WAL).

## 9. store/models layout + how paths are referenced

`store/models/` → `/data/lab/models` (RAID0, re-downloadable, backed up nightly by `scripts/backup.sh`). Current contents: `awq/`, `gui-owl-7b-bf16/`, `gui-owl-7b-q4/`, `hf/`, `.hf-cache/`, `minicheck/`, `qwen3-embedding-0.6b/`. Referenced in code via `lab.core.settings.Settings.models_root` (default `Path("/data/lab/models")`); related: `data_home=/data/lab`, `hf_cache_root`, `ft_root`, `mlflow_url=http://localhost:5050`, `litellm_url`, `ollama_local_url=http://localhost:11434`, `llama_swap_url`. Containers bind `/data/lab/models` at the **same host path** so hardcoded absolute paths resolve inside the container. **A diffusion model would live at `/data/lab/models/<name>` and be referenced via `get_settings().models_root / "<name>"`.**

## 10. MLflow integration points

Tracking server on host port 5050 (`settings.mlflow_url`; but `ExpRun`/observability read `LAB_MLFLOW_URL`, and containers must use the tailnet/service host `http://lab-mlflow:5000` — `localhost` fails from pasta containers, per `with-lean.yaml` comments + memory `feedback_pasta_host_services_via_tailnet`). Two hooks: (1) `ExpRun` opens/tags/logs-artifacts a run automatically; (2) `lab.observability.mlflow_mirror.MlflowMirror` (`is_configured()`) mirrors experiment/finding rows. Bodies call MLflow via `lab.bodies._common`. **A diffusion sweep gets MLflow for free through ExpRun** — log CLIPScore/FID as metrics, sample grids as artifacts.

## Recommendation — the new package

**Create `packages/lab-diffusion/` (namespace `lab.diffusion.*`).** It satisfies ADR-017's add-a-package test: a distinct capability whose heavy cone (torch + diffusers + a scheduler) nothing else pulls. Slot it as a **leaf sibling of `lab-interp`** off `lab-core` (it needs `lab-core` for settings/gpu_lease and, when driven as an experiment, `lab-platform` for ExpRun/labjobs — so slot it at/above platform but keep torch/diffusers behind an **optional-dependency extra**, exactly like `lab-interp`'s `[project.optional-dependencies] interp = [transformer-lens, torch]`). `import lab.diffusion.pipelines` must be safe without torch installed; `load_pipeline()` raises a clear `RuntimeError` if the extra is missing. Run it from `.venv-interp` (the torch venv), never the lint `.venv`; dispatch heavy loads via `systemd-run --user -p MemoryMax=… --collect`, not lab-dispatch (which hardcodes the torch-less `.venv`, per memory `feedback_lab_dispatch_interp_venv` / `feedback_torch_exp_dispatch_systemd_run`).

Contents: `pipelines.py` (lazy diffusers loader keyed on `settings.models_root`), `schedulers.py`, `backends.py` (device/offload/quant policy), a `lab.tasks.diffusion` eval set + `lab.eval` scorers (CLIPScore/FID/VLM-judge adherence), a `lab diffusion` CLI verb (`cli/diffusion.py`), and — only if generation becomes agent-tool-driven — a `lab.bodies.image_generator` body with a `BODY_VERIFICATION` entry (`NONE` for raw pixels).

## Invariants that apply — adopt / defer / skip

- **ADOPT labjobs** on every batch driver >2s (lint-enforced on dispatch).
- **ADOPT ExpRun** on any pre-registered generation sweep (invariant + hook). One-off "make a picture" scripts take `# EXP_PERSISTENCE_EXEMPT`.
- **ADOPT gpu_lease / wait_for_gpu_free + detached memory-capped loads** — the single hardest local constraint; a diffusion model and a resident LLM cannot co-reside on 12 GB.
- **ADOPT the optional-dependency + lazy-import pattern** from `lab-interp` so the mypy/lint gate (torch-less `.venv`) stays green.
- **DEFER ADR-039 containerization** for pure generation — the operative sentence binds only tool-using `run_agent` surfaces, not text/image→image inference. Revisit the moment a body exposes generation as an LLM-callable tool (then a `with-lean`-style spec + the unsolved gVisor-GPU-passthrough problem apply).
- **SKIP a new coordination substrate** — reuse `crew` claims for concurrent-write safety and MLflow/ExpRun for the scoreboard; don't invent parallel state.

## File-collision surfaces under concurrent sessions

The tree at `/data/lab/code` is shared by the human + parallel Claude sessions on one working copy (no per-session checkout). Hazards to plan around:
- **`docs/exp/EXP-NNN-*.md` number races** — two sessions grabbing the next EXP number collide; use `lab exp` / `new-exp` to allocate, and `crew claim <path>` before writing.
- **`_verification_registry.py`, `cli/__init__.py`, root `pyproject.toml`/`uv.lock`** — any new package touches shared registration points; serialize via `crew claim` + single-committer (memory `feedback_autonomous_dispatch_committer_pattern`).
- **Branch-switch hazard** — another session's `git checkout` switches YOUR branch mid-task on the shared tree; commit from an isolated **worktree** with `UV_PROJECT_ENVIRONMENT=/data/lab/code/.venv` (memory `feedback_shared_repo_branch_switch_hazard` / `feedback_worktree_commit_env_gotchas`).
- **`analysis/` output dir** — the writable container bind; namespace per-EXP (`analysis/exp-NNN/`) and beware container-UID-owned dirs blocking host writes.
- **`.venv-interp` re-sync** — `uv sync` can flip site-packages perms 640/750 and break a running container; `chmod -R a+rX` before dispatch (memory `feedback_uv_sync_venv_perms_break_containers`).
- **The GPU itself** — the ultimate shared resource; the Valkey `gpu_lease` mutex is the coordination point, not a file.

## Sources
- `/home/user/lab/code/docs/adr/ADR-017-workspace-package-boundaries.md`
- `/home/user/lab/code/docs/adr/ADR-022-lab-bodies-package.md`
- `/home/user/lab/code/docs/adr/ADR-039-agent-containerization-invariant.md`
- `/home/user/lab/code/packages/lab-platform/src/lab/platform/exp_persistence.py`
- `/home/user/lab/code/packages/lab-platform/src/lab/platform/labjobs/__init__.py`
- `/home/user/lab/code/packages/lab-platform/src/lab/platform/dispatch.py`
- `/home/user/lab/code/packages/lab-platform/src/lab/platform/gpu_probe.py`
- `/home/user/lab/code/packages/lab-core/src/lab/core/gpu_lease.py`
- `/home/user/lab/code/packages/lab-core/src/lab/core/settings.py`
- `/home/user/lab/code/packages/lab-bodies/src/lab/bodies/registry.py`
- `/home/user/lab/code/packages/lab-bodies/src/lab/bodies/_verification_registry.py`
- `/home/user/lab/code/packages/lab-bodies/src/lab/bodies/analyst/analyst.py`
- `/home/user/lab/code/packages/lab-interp/pyproject.toml`
- `/home/user/lab/code/packages/lab-cli/src/lab/cli/exp.py`
- `/home/user/lab/code/packages/lab-cli/pyproject.toml`
- `/home/user/lab/code/conf/agents/text-only.yaml`
- `/home/user/lab/code/conf/agents/with-lean.yaml`
- `/home/user/lab/code/apps/vram/pyproject.toml`
- `/home/user/lab/code/apps/README.md`
- `/home/user/lab/code/docs/exp/EXP-046-theorem-prover-001.md`
- `/home/user/lab/code/docs/_templates/experiment.md`
- `/home/user/lab/code/docs/adr/ADR-071-heddle-absorbs-loom.md`
- `/home/user/lab/code/docs/plans/agent-build-from-domain-survey-2026-06-18.md`
- `/home/user/.claude/CLAUDE.md`, `/home/user/lab/code/CLAUDE.md` (invariants, hardware frame, memory feedback notes)
