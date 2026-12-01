"""Lab CLI — `uv run lab ...` or `lab ...` after install.

This package is the assembled Typer app. It was split out of a single
``cli.py`` module (DevEx 2026-07 review): each sub-app now lives in its own
module (``lab.cli.<name>``) and is mounted here. The ``lab.cli:app`` entry
point (see ``pyproject.toml`` ``[project.scripts]``) is unchanged.

A handful of symbols are re-exported at package level for backward
compatibility with call sites and tests that import them directly
(``from lab.cli import app, finding_app`` / ``lab.cli.agent_run`` /
patch target ``lab.cli.promote_finding``).
"""

from __future__ import annotations

import typer

from lab.cli import (
    agent,
    analyze,
    architect,
    ask,
    audit,
    cert,
    cove,
    data,
    debugger,
    diff_reviewer,
    diffusion,
    docs,
    drafter,
    env,
    eval_cmds,
    exp,
    finding,
    finetune,
    kb,
    log,
    messaging,
    misc,
    models,
    pipeline,
    quota,
    reflective_writer,
    repro,
    scout,
    steward,
    supervisor,
    sweep,
    tasks,
    verify,
)
from lab.cli._common import console
from lab.cli.agent import agent_run
from lab.cli.finding import finding_app

# promote_finding is re-exported so ``patch("lab.cli.promote_finding")`` keeps
# targeting the name the ``finding promote`` command resolves at call time.
from lab.core.finding import promote_finding
from lab.observability.log import configure_logging as _configure_logging
from lab.observability.tracing import configure_tracing as _configure_tracing

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.callback()
def _root(
    log_level: str = typer.Option(
        "INFO",
        "--log-level",
        envvar="LAB_LOG_LEVEL",
        help="stdlib log level for the structured logger (DEBUG/INFO/WARNING/ERROR).",
    ),
    log_json: bool | None = typer.Option(
        None,
        "--log-json/--no-log-json",
        envvar="LAB_LOG_JSON",
        help="Force JSON-mode logs. Default: auto (JSON off-TTY, console on-TTY).",
    ),
) -> None:
    """Lab CLI entrypoint — wires structured logging + OTel tracing once.

    Idempotent: subcommands that re-enter the lab through the same process
    won't re-wire. The OTel exporter target defaults to
    ``http://localhost:4317`` (Tempo); override with
    ``LAB_OTEL_EXPORTER_URL`` or set it to ``none`` to disable export
    while still keeping span creation in-process.
    """

    _configure_logging(level=log_level, json_mode=log_json)
    _configure_tracing()


# Sub-apps (one Typer per module).
app.add_typer(tasks.tasks_app, name="tasks")
app.add_typer(data.data_app, name="data")
app.add_typer(models.models_app, name="models")
app.add_typer(sweep.sweep_app, name="sweep")
app.add_typer(analyze.analyze_app, name="analyze")
app.add_typer(cert.cert_app, name="cert")
app.add_typer(repro.repro_app, name="repro")
app.add_typer(scout.scout_app, name="scout")
app.add_typer(steward.steward_app, name="steward")
app.add_typer(drafter.drafter_app, name="drafter")
app.add_typer(pipeline.pipeline_app, name="pipeline")
app.add_typer(debugger.debugger_app, name="debugger")
app.add_typer(architect.architect_app, name="architect")
app.add_typer(reflective_writer.reflective_writer_app, name="reflective-writer")
app.add_typer(supervisor.supervisor_app, name="supervisor")
app.add_typer(diff_reviewer.diff_reviewer_app, name="diff-reviewer")
app.add_typer(diffusion.diffusion_app, name="diffusion")
app.add_typer(finetune.finetune_app, name="finetune")
app.add_typer(cove.cove_app, name="cove")
app.add_typer(exp.exp_app, name="exp")
app.add_typer(finding.finding_app, name="finding")
app.add_typer(quota.quota_app, name="quota")
app.add_typer(audit.audit_app, name="audit")
app.add_typer(verify.verify_app, name="verify")
app.add_typer(eval_cmds.eval_app, name="eval")
app.add_typer(env.env_app, name="env")
app.add_typer(messaging.messaging_app, name="messaging")
app.add_typer(docs.docs_app, name="docs")
app.add_typer(agent.agent_app, name="agent")
app.add_typer(log.log_app, name="log")
app.add_typer(kb.kb_app, name="kb")

# Bare top-level commands.
app.command("ask")(ask.ask_cmd)
app.command("manifest")(misc.manifest_capture)
app.command("notify")(misc.notify_command)
app.command("today")(misc.today_command)
app.command("version")(misc.version)

# Command groups mounted via their own register(app) seam.

__all__ = ["agent_run", "app", "console", "finding_app", "promote_finding"]


if __name__ == "__main__":
    app()
