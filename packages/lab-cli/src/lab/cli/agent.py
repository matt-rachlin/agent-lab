"""`lab agent` — Phase 6 agent harness."""

from __future__ import annotations

import subprocess
from pathlib import Path

import typer
from rich.table import Table

from lab.cli._common import console

# ---------------------------------------------------------------------------
# agent — Phase 6 agent harness (stubs; bodies in 6b/6c/6d)
# ---------------------------------------------------------------------------

agent_app = typer.Typer(help="Agent harness (Phase 6 — stubs)")

agent_tools_app = typer.Typer(help="Agent tool servers")
agent_app.add_typer(agent_tools_app, name="tools")

agent_sandbox_app = typer.Typer(help="Agent sandbox image")
agent_app.add_typer(agent_sandbox_app, name="sandbox")


@agent_app.command("run")
def agent_run(
    task: str = typer.Option(..., "--task", help="Task slug to run"),
    model: str = typer.Option(..., "--model", help="LiteLLM model id"),
    suite: str = typer.Option(
        "agent",
        "--suite",
        help="Task suite to load from (e.g. pbs-agent-v0.1, smoke)",
    ),
    max_turns: int | None = typer.Option(None, "--max-turns", help="Override the task's max_turns"),
    tool_budget: int | None = typer.Option(
        None, "--tool-budget", help="Override the task's tool_budget"
    ),
    temperature: float = typer.Option(0.0, "--temperature", help="Sampling temperature"),
    max_tokens: int = typer.Option(1024, "--max-tokens", help="Max response tokens"),
    no_persist: bool = typer.Option(
        False, "--no-persist", help="Skip MinIO/Postgres write — useful for local debugging"
    ),
    pipeline_plan_only: bool = typer.Option(
        False,
        "--pipeline-plan-only",
        help=(
            "Print the lab.platform.model_pool PipelineModelPlan JSON that "
            "would be declared for this task+model (Phase 19c) and exit "
            "without loading anything."
        ),
    ),
    allow_slow_models: bool = typer.Option(
        False,
        "--allow-slow-models",
        help=(
            "Phase 19e: opt into ceiling-class models tagged `slow_mode` in "
            "lab.models (e.g. llama-3.3-70b-q4 at 6-10 tok/s). Default off; "
            "agent_run refuses to dispatch without this flag."
        ),
    ),
) -> None:
    """Run a single agent cell end-to-end via the Inspect harness.

    Loads the task from the registry, opens a Podman+gVisor sandbox, runs
    the multi-turn agent loop, mirrors the result into MinIO + Postgres, and
    prints a Rich summary.
    """
    import json as _json
    import uuid as _uuid

    from inspect_ai import eval as inspect_eval

    from lab.agent.sandbox import Sandbox
    from lab.inspect_bridge.adapter import lab_task_to_inspect
    from lab.inspect_bridge.logwriter import SweepContext, write_run_from_inspect_log
    from lab.tasks.registry import Task as LabTask
    from lab.tasks.registry import get_tasks

    # Phase 19e — slow-model gate. Reuses the same DB-driven capability
    # check as the sweep runner so a single registration controls both
    # entry points. `--allow-slow-models` opts in explicitly.
    if not allow_slow_models:
        from lab.sweep.runner import _slow_models_in

        slow = _slow_models_in([model])
        if slow:
            console.print(
                f"[red]ERROR[/]: model {model!r} is tagged `slow_mode` in lab.models "
                "(ceiling-class, 6-10 tok/s). Pass --allow-slow-models to opt in."
            )
            raise typer.Exit(code=2)

    rows = get_tasks(suite, [task])
    if not rows:
        console.print(f"[red]task {task!r} not found in suite {suite!r}")
        raise typer.Exit(code=2)
    row = rows[0]
    payload = row["payload"]
    if isinstance(payload, str):
        payload = _json.loads(payload)
    lab_task = LabTask.model_validate(
        {
            "suite": row["suite"],
            "slug": row["slug"],
            "category": row.get("category"),
            "difficulty": row.get("difficulty"),
            "input": payload["input"],
            "system": payload.get("system"),
            # Phase 16.4: tasks can reference a prompt by id; resolved at
            # adapter-build time via PromptRegistry.
            "system_prompt_id": payload.get("system_prompt_id"),
            "tools": payload.get("tools"),
            "max_turns": max_turns if max_turns is not None else payload.get("max_turns", 1),
            "tool_budget": tool_budget
            if tool_budget is not None
            else payload.get("tool_budget", 0),
            "success_predicate": payload.get("success_predicate"),
            "sandbox": payload.get("sandbox"),
            "gold_answer": payload.get("gold_answer"),
            "rubric": payload.get("rubric"),
            "description": payload.get("description"),
        }
    )

    # Phase 19c — `--pipeline-plan-only` short-circuits before any sandbox
    # or model load. Prints the JSON plan to stdout so an operator (or a
    # debugging script) can confirm what the model_pool would pre-flight
    # without paying any actual cost.
    #
    # The `is True` check is deliberate: when this function is invoked
    # directly from Python (as the unit tests do), Typer's default
    # OptionInfo object is truthy and would erroneously trigger the
    # short-circuit. Strict-True keeps tests that pass nothing here
    # working unchanged.
    if pipeline_plan_only is True:
        from lab.platform.model_pool import plan_for_cell

        plan = plan_for_cell(
            pipeline_id=f"adhoc-{lab_task.slug}",
            model_id=model,
            tools=lab_task.tools,
        )
        console.print_json(plan.model_dump_json())
        return

    sandbox_cfg = lab_task.sandbox or {}
    network = sandbox_cfg.get("network", "none")
    env = dict(sandbox_cfg.get("env", {}))
    workspace_files_raw = sandbox_cfg.get("workspace_files") or {}
    workspace_files = {
        k: v.encode("utf-8") if isinstance(v, str) else v for k, v in workspace_files_raw.items()
    }

    from lab.agent.tools import task_needs_hf_cache_mount, task_needs_kb_mount
    from lab.core.settings import get_settings as _get_settings_kb

    kb_root_mount: Path | None = None
    if task_needs_kb_mount(lab_task.tools):
        kb_root_mount = _get_settings_kb().kb_root
        env.setdefault("LAB_KB_ROOT", "/kb")
        # The kb_query MCP tool needs to embed the query via Ollama, which
        # lives on the host. Inside the sandbox `localhost` is the container,
        # so point the vendored embedder at the podman-provided alias for
        # the host. Allow callers to override (e.g. tests) by setting
        # OLLAMA_HOST in task.sandbox.env beforehand. See `lab.rag.embedder`.
        env.setdefault("OLLAMA_HOST", "http://host.containers.internal:11434")
        # Also force the sandbox into bridge-network mode with
        # host.containers.internal as an allow-listed host. Podman injects
        # the /etc/hosts entry automatically; sandbox.py knows to skip the
        # `_resolve_host_ipv4` step for this magic name. Without this the
        # container has no network and can never reach Ollama.
        if network == "none":
            network = ["host.containers.internal"]
        elif isinstance(network, list) and "host.containers.internal" not in network:
            network = [*network, "host.containers.internal"]

    # Phase 7 reranker: share the HF cache across cells so the ~1.5 GB
    # cross-encoder weights download exactly once. Only mounted when the
    # task can actually trigger the reranker (kb_query in tools AND
    # LAB_RAG_RERANKER != "none"). The setting carries the host directory;
    # we create it on first use so a clean clone JIT-bootstraps. We force
    # ``HF_HUB_OFFLINE=1`` because the sandbox network is locked to
    # ``host.containers.internal`` only (no huggingface.co reachability) —
    # the cache MUST be warm host-side first, or the reranker silently
    # falls back to stage-1.
    hf_cache_mount: Path | None = None
    if task_needs_hf_cache_mount(lab_task.tools):
        hf_cache_root = _get_settings_kb().hf_cache_root
        hf_cache_root.mkdir(parents=True, exist_ok=True)
        hf_cache_mount = hf_cache_root
        env.setdefault("HF_HOME", "/hf-cache")
        env.setdefault("TRANSFORMERS_CACHE", "/hf-cache/transformers")
        env.setdefault("HF_HUB_OFFLINE", "1")
        env.setdefault("TRANSFORMERS_OFFLINE", "1")
    # Propagate the host's LAB_RAG_RERANKER (if any) into the sandbox so
    # the reranker can be disabled / pinned globally without per-task env
    # surgery. Done unconditionally — the value is harmless when the tool
    # never fires.
    import os as _os

    _host_reranker = _os.environ.get("LAB_RAG_RERANKER")
    if _host_reranker is not None:
        env.setdefault("LAB_RAG_RERANKER", _host_reranker)

    # Phase 7.1: point the in-sandbox LabReranker at the host-side HTTP
    # service when kb_query is in play AND the reranker isn't disabled.
    # The sandbox image no longer carries sentence-transformers/torch, so
    # without this URL the reranker silently falls through to pass-through.
    # ``host.containers.internal`` is already in the network allow-list
    # above (the kb_query branch added it for Ollama); the rerank server
    # binds 127.0.0.1 host-side but podman maps it on the same alias.
    if task_needs_hf_cache_mount(lab_task.tools, reranker_env=env.get("LAB_RAG_RERANKER")):
        _rerank_port = _os.environ.get("LAB_RAG_RERANKER_PORT", "8401")
        env.setdefault(
            "LAB_RAG_RERANKER_URL",
            f"http://host.containers.internal:{_rerank_port}",
        )

    run_id_ = f"adhoc-{lab_task.slug}-{_uuid.uuid4().hex[:8]}"
    console.print(
        f"[bold]agent run[/]: task={lab_task.slug} model={model} "
        f"max_turns={lab_task.max_turns} tool_budget={lab_task.tool_budget}"
    )

    import shutil
    import tempfile

    parent_dir = tempfile.mkdtemp(prefix="lab-inspect-parent-")
    log_dir = str(Path(parent_dir) / "inspect")
    try:
        with Sandbox(
            network=network,
            env=env,
            workspace_files=workspace_files,
            kb_root_mount=kb_root_mount,
            hf_cache_mount=hf_cache_mount,
            hf_cache_target="/hf-cache",
        ) as sandbox:
            inspect_task = lab_task_to_inspect(
                lab_task,
                model=model,
                sandbox=sandbox,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            logs = inspect_eval(
                inspect_task,
                display="plain",
                log_samples=True,
                log_dir=log_dir,
                log_format="json",
                log_realtime=False,
            )
    finally:
        shutil.rmtree(parent_dir, ignore_errors=True)
    if not logs:
        console.print("[red]inspect_ai.eval returned no logs")
        raise typer.Exit(code=1)
    log = logs[0]
    samples = getattr(log, "samples", None) or []
    if not samples:
        console.print("[red]inspect log has no samples")
        raise typer.Exit(code=1)
    sample = samples[0]
    lab_agent = (sample.metadata or {}).get("lab_agent") or {}

    trace_uri = None
    if not no_persist:
        import psycopg as _psycopg

        from lab.core.settings import get_settings as _get_settings

        with _psycopg.connect(_get_settings().pg_dsn) as pg, pg.cursor() as cur:
            cur.execute(
                "SELECT model_id FROM models WHERE litellm_id = %s LIMIT 1",
                (model,),
            )
            mrow = cur.fetchone()
            cur.execute("SELECT manifest_sha FROM manifests ORDER BY captured_at DESC LIMIT 1")
            manr = cur.fetchone()
        if mrow is None:
            console.print(f"[yellow]no models row for litellm_id={model!r} — skipping persist")
        else:
            ctx = SweepContext(
                run_id=run_id_,
                experiment_id=None,
                experiment_slug="adhoc",
                model_id=int(mrow[0]),
                model_litellm_id=model,
                task_id=int(row["task_id"]),
                task_slug=lab_task.slug,
                config_hash="adhoc",
                config={
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                },
                seed=0,
                manifest_sha=str(manr[0]) if manr is not None else "adhoc",
            )
            try:
                trace_uri = write_run_from_inspect_log(log, ctx)
            except Exception as exc:
                console.print(f"[yellow]logwriter failed: {exc} — continuing with summary only")

    summary = Table(title=f"agent run — {lab_task.slug}")
    summary.add_column("metric")
    summary.add_column("value")
    summary.add_row("turns used", str(lab_agent.get("actual_turns")))
    summary.add_row("tool calls", str(lab_agent.get("tool_call_count")))
    summary.add_row("terminated", str(lab_agent.get("terminated_reason")))
    summary.add_row("total latency (ms)", str(lab_agent.get("total_latency_ms")))
    summary.add_row("error", str(lab_agent.get("error") or "—"))
    # Show every scorer the adapter ran. Inspect stores them keyed by
    # registered scorer name.
    for scorer_name, scored in (sample.scores or {}).items():
        summary.add_row(f"scorer:{scorer_name}", str(scored.value))
    if trace_uri:
        summary.add_row("trajectory", trace_uri)
    console.print(summary)


@agent_tools_app.command("list")
def agent_tools_list() -> None:
    """List registered agent tools with their parameter schemas.

    Schemas come from the FastMCP servers themselves — never hand-coded — so
    this is the authoritative view of the tool surface the agent will see.
    """
    from lab.inspect_bridge.tools import discover_tool_schemas

    schemas = discover_tool_schemas()
    table = Table("Tool", "Required", "Optional", "Description")
    for name in sorted(schemas):
        s = schemas[name]
        props = s.input_schema.get("properties", {})
        required = set(s.input_schema.get("required", []))
        req_str = ", ".join(sorted(p for p in props if p in required))
        opt_str = ", ".join(sorted(p for p in props if p not in required))
        desc = (s.description.splitlines()[0] if s.description else "").strip()
        table.add_row(name, req_str or "(none)", opt_str or "(none)", desc[:60])
    console.print(table)


@agent_tools_app.command("test")
def agent_tools_test(
    name: str = typer.Argument(..., help="Tool name to smoke-test"),
) -> None:
    """Run a tool's smoke test end-to-end inside the sandbox.

    Each tool has a hard-coded minimal-effort call that exercises the
    happy path (e.g. `fs_write` writes a file, `fs_read` reads it back).
    Useful for validating that a freshly-built sandbox image is wired up
    correctly without spinning up a whole eval.
    """
    from lab.agent.sandbox import Sandbox, gvisor_available
    from lab.agent.tools import TOOL_SERVERS
    from lab.inspect_bridge.tools import _invoke_tool_via_sandbox_sync

    if name not in TOOL_SERVERS:
        console.print(f"[red]unknown tool[/]: {name} (known: {sorted(TOOL_SERVERS)})")
        raise typer.Exit(code=2)
    if not gvisor_available():
        console.print("[red]gVisor not available — run `just sandbox-build` and install runsc[/]")
        raise typer.Exit(code=2)
    smoke_args: dict[str, dict[str, object]] = {
        "fs_write": {"path": "smoke.txt", "content": "hello\n", "mode": "overwrite"},
        "fs_read": {"path": "smoke.txt"},
        "fs_grep": {"pattern": "hello", "path": "."},
        "shell_exec": {"command": "echo ok"},
        "http_fetch": {"url": "https://example.com/"},
        "python_eval": {"code": "print(2+2)"},
        "kb_query": {"kb_name": "bash", "question": "how do I redirect stderr to stdout", "k": 3},
    }
    args = smoke_args[name]
    network: str | list[str] = "none"
    env: dict[str, str] = {}
    workspace_files: dict[str, bytes] = {}
    kb_root_mount: Path | None = None
    if name == "http_fetch":
        network = ["example.com"]
        env = {"LAB_HTTP_ALLOWLIST": "example.com"}
    elif name in {"fs_read", "fs_grep"}:
        # Stage a file so the read/grep have something to look at.
        workspace_files = {"smoke.txt": b"hello smoke\n"}
    elif name == "kb_query":
        # Mount the lab KB root read-only. The smoke test runs against the
        # `bash` KB, which is `enrichment_pending` with 0 indexed chunks, so
        # `kb_query` short-circuits to the empty-KB path before touching
        # Ollama — no network needed.
        from lab.core.settings import get_settings as _get_settings_kb

        kb_root_mount = _get_settings_kb().kb_root
        env["LAB_KB_ROOT"] = "/kb"
    with Sandbox(
        network=network,
        env=env,
        workspace_files=workspace_files,
        kb_root_mount=kb_root_mount,
    ) as sb:
        try:
            result = _invoke_tool_via_sandbox_sync(sb, TOOL_SERVERS[name], name, args)
        except Exception as exc:
            console.print(f"[red]tool {name} failed[/]: {exc}")
            raise typer.Exit(code=1) from exc
    import json as _json

    console.print(f"[green]{name} OK[/]")
    console.print(_json.dumps(result, indent=2, default=str))


@agent_sandbox_app.command("build")
def agent_sandbox_build(
    image: str = typer.Option("lab-agent-sandbox:0.1", "--image", help="Image tag to build"),
    containerfile: Path = typer.Option(
        Path("containers/Containerfile.agent-sandbox"),
        "--containerfile",
        help="Containerfile path (relative to repo root)",
    ),
    context: Path = typer.Option(Path("."), "--context", help="Build context directory"),
    digest_out: Path = typer.Option(
        Path("conf/sandbox-image.sha"),
        "--digest-out",
        help="Where to write the resulting image digest",
    ),
) -> None:
    """Build the agent sandbox image and record its digest.

    Calls `podman build` and writes the resulting image ID to
    `conf/sandbox-image.sha` so `experiment_runs.sandbox_image_hash` can be
    populated from the same source of truth.
    """

    build_cmd = [
        "podman",
        "build",
        "-t",
        image,
        "-f",
        str(containerfile),
        str(context),
    ]
    console.print(f"[dim]$ {' '.join(build_cmd)}[/]")
    try:
        subprocess.run(build_cmd, check=True)
    except subprocess.CalledProcessError as exc:
        console.print(f"[red]podman build failed (exit {exc.returncode})[/]")
        raise typer.Exit(code=exc.returncode) from exc
    inspect = subprocess.run(
        ["podman", "image", "inspect", image, "--format", "{{.Id}}"],
        check=True,
        capture_output=True,
        text=True,
    )
    digest = inspect.stdout.strip()
    digest_out.parent.mkdir(parents=True, exist_ok=True)
    digest_out.write_text(digest + "\n", encoding="utf-8")
    console.print(f"[green]built[/] {image} -> [bold]{digest}[/]")
    console.print(f"[dim]digest written to {digest_out}[/]")
