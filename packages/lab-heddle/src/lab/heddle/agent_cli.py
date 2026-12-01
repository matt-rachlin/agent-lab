"""``heddle agent`` — CRUD for file-backed agent specs (the durable registry face).

Mounted by cli.py calling :func:`register` (the wave convention: a feature
package attaches its own sub-app, never edits cli.py). Commands operate on the
JSON files under :func:`lab.heddle.runs.spec_store.agent_dirs` and fold them into the live
:mod:`lab.heddle.runs.registry` so ``list``/``show`` present a single merged view of
file-backed specs and the in-code built-ins.

    heddle agent list                       # merged: file-backed + built-in
    heddle agent show <name> [--version V]
    heddle agent new <name> [options]       # writes a JSON spec file
    heddle agent rm <name> [--version V]    # deletes file(s); built-ins are immutable
    heddle agent set-default <name> <version>

Imports are lazy inside :func:`register` so mounting the sub-app never drags the
store/registry into an unrelated ``heddle`` invocation (bridge_cli.py pattern).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import typer


def register(app: typer.Typer) -> None:
    """Attach the ``heddle agent`` sub-commands to ``app`` (call from cli.py)."""
    import typer as _typer
    from lab.heddle.runs import registry, spec_store
    from lab.heddle.runs.worker import DEFAULT_MODEL, TOOLS, AgentSpec

    agent_app = _typer.Typer(
        no_args_is_help=True,
        help="CRUD for file-backed agent specs (durable face of the registry).",
    )

    def _file_versions() -> dict[tuple[str, str], spec_store.LoadedSpec]:
        """Map ``(name, version) → LoadedSpec`` for every file-backed spec."""
        return {(ls.spec.name, ls.version): ls for ls in spec_store.discover()}

    @agent_app.command("list")
    def list_specs() -> None:
        """List every spec — file-backed and built-in — with its default version."""
        spec_store.load_into_registry()
        file_keys = set(_file_versions())
        rows = registry.list_specs()
        if not rows:
            _typer.echo("(no agent specs)")
            return
        for row in rows:
            marker = "*" if row.is_default else " "
            origin = "file" if (row.spec.name, row.version) in file_keys else "built-in"
            tools = ", ".join(row.spec.tools) or "-"
            _typer.echo(
                f"{marker} {row.spec.name}@{row.version:5} [{origin:8}] "
                f"model={row.spec.model_id}  tools=[{tools}]"
            )

    @agent_app.command("show")
    def show(
        name: str = _typer.Argument(..., help="Spec name."),
        version: str | None = _typer.Option(None, "--version", "-v", help="Pin a version."),
    ) -> None:
        """Show one spec in full (incl. its source path when file-backed)."""
        spec_store.load_into_registry()
        try:
            row = registry.resolve(name, version)
        except KeyError as exc:
            _typer.echo(str(exc.args[0]), err=True)
            raise _typer.Exit(1) from None
        loaded = _file_versions().get((name, row.version))
        _typer.echo(f"name: {row.spec.name}")
        _typer.echo(f"version: {row.version}{' (default)' if row.is_default else ''}")
        _typer.echo(f"versions: {', '.join(registry.versions(name))}")
        _typer.echo(f"source: {loaded.path if loaded else '(built-in, in-code)'}")
        _typer.echo(f"model: {row.spec.model_id}")
        _typer.echo(f"tools: {', '.join(row.spec.tools) or '-'}")
        _typer.echo(f"confirm_tools: {', '.join(row.spec.confirm_tools) or '-'}")
        _typer.echo(f"max_turns: {row.spec.max_turns if row.spec.max_turns is not None else '-'}")
        _typer.echo(f"system_prompt: {row.spec.system_prompt}")

    @agent_app.command("new")
    def new(
        name: str = _typer.Argument(..., help="New spec name (filename-safe)."),
        model: str = _typer.Option(DEFAULT_MODEL, "--model", help="Model id."),
        system_prompt: str = _typer.Option("", "--system-prompt", help="System prompt text."),
        system_prompt_file: str | None = _typer.Option(
            None, "--system-prompt-file", help="Read the system prompt from a file."
        ),
        tool: list[str] | None = _typer.Option(
            None, "--tool", help="Grant a tool (repeatable); validated against the tool registry."
        ),
        confirm: list[str] | None = _typer.Option(
            None, "--confirm", help="Force a tool through the confirmation gate (repeatable)."
        ),
        max_turns: int | None = _typer.Option(None, "--max-turns", help="Per-spec turn cap."),
        version: str = _typer.Option("1", "--version", help="Spec version."),
        default: bool = _typer.Option(
            True, "--default/--no-default", help="Make this the served (default) version."
        ),
        from_spec: str | None = _typer.Option(
            None, "--from", help="Copy an existing registered spec as the base, then override."
        ),
        overwrite: bool = _typer.Option(
            False, "--overwrite", help="Overwrite an existing file for this name@version."
        ),
    ) -> None:
        """Create a spec file (optionally cloning ``--from`` then applying overrides)."""
        spec_store.load_into_registry()

        # Base: a clone of --from, else an empty spec with the given name.
        if from_spec is not None:
            try:
                base = registry.get(from_spec)
            except KeyError as exc:
                _typer.echo(str(exc.args[0]), err=True)
                raise _typer.Exit(2) from None
            data = base.to_dict()
            data["name"] = name
        else:
            data = AgentSpec(name=name, system_prompt="").to_dict()

        # Overrides — only apply a flag the user actually set (None = untouched),
        # so `--from x` keeps x's fields unless explicitly replaced.
        if system_prompt_file is not None:
            from pathlib import Path

            data["system_prompt"] = Path(system_prompt_file).read_text(encoding="utf-8")
        elif system_prompt:
            data["system_prompt"] = system_prompt
        if model != DEFAULT_MODEL or from_spec is None:
            data["model_id"] = model
        if tool:
            data["tools"] = list(tool)
        if confirm:
            data["confirm_tools"] = list(confirm)
        if max_turns is not None:
            data["max_turns"] = max_turns

        try:
            spec = AgentSpec.from_dict(data)
        except ValueError as exc:
            _typer.echo(f"invalid spec: {exc}", err=True)
            raise _typer.Exit(2) from None

        # Fail-closed: every declared tool must exist in the runtime registry.
        unknown = [t for t in (*spec.tools, *spec.confirm_tools) if t not in TOOLS]
        if unknown:
            known = ", ".join(sorted(TOOLS)) or "(none)"
            _typer.echo(f"unknown tool(s): {', '.join(unknown)}; known: {known}", err=True)
            raise _typer.Exit(2)

        try:
            path = spec_store.save(spec, version=version, default=default, overwrite=overwrite)
        except (FileExistsError, ValueError) as exc:
            _typer.echo(str(exc), err=True)
            raise _typer.Exit(1) from None
        _typer.echo(f"wrote {spec.name}@{version} -> {path}")

    @agent_app.command("rm")
    def rm(
        name: str = _typer.Argument(..., help="Spec name."),
        version: str | None = _typer.Option(
            None, "--version", "-v", help="Remove just this version (default: all)."
        ),
    ) -> None:
        """Delete a file-backed spec; built-ins (no file) cannot be removed."""
        try:
            removed = spec_store.delete(name, version)
        except ValueError as exc:
            _typer.echo(str(exc), err=True)
            raise _typer.Exit(2) from None
        if not removed:
            what = f"{name}@{version}" if version else name
            _typer.echo(
                f"no file-backed spec {what} to remove "
                "(built-in specs are in-code and cannot be deleted)",
                err=True,
            )
            raise _typer.Exit(1)
        for path in removed:
            _typer.echo(f"removed {path}")

    @agent_app.command("set-default")
    def set_default(
        name: str = _typer.Argument(..., help="Spec name."),
        version: str = _typer.Argument(..., help="Version to serve by default."),
    ) -> None:
        """Point a name's default at ``version`` on disk (rewrites the flags)."""
        try:
            rewritten = spec_store.set_default(name, version)
        except ValueError as exc:
            _typer.echo(str(exc), err=True)
            raise _typer.Exit(1) from None
        _typer.echo(f"default {name} -> {version} ({len(rewritten)} file(s) rewritten)")

    app.add_typer(agent_app, name="agent")
