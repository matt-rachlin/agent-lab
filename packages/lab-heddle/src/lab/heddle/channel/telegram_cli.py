"""``heddle telegram gateway`` — run the Telegram reach channel as a service.

Mounts the :class:`~lab.heddle.channel.telegram.TelegramGateway` under the Heddle
CLI via the same ``register(app)`` seam every other Wave feature uses. The command
resolves a DEPLOYED Bundle digest into a :class:`~lab.heddle.channel.sdk.BundleRunner`,
builds a :class:`~lab.heddle.channel.sdk.Router` with the inline prompt-injection
defense + PII ingress/egress filters, wires a live
:class:`~lab.heddle.channel.telegram.TelegramChannel`, and pumps
``getUpdates → route → sendMessage`` until stopped.

It is a **service** (`kind="service"` labjob, ADR-077): a long-running process that
runs until killed rather than until finished, so it stays OFF the labjobs board and
is watched via ``labjobs list --kind service`` / systemd. Shutdown is graceful —
SIGINT/SIGTERM set a stop event and the poll loop returns after its current cycle.

The bot token is read from ``$TELEGRAM_BOT_TOKEN`` at runtime (never hardcoded);
supply it via ``cs use TELEGRAM_BOT_TOKEN -- heddle telegram gateway ...``. Absent,
the command exits non-zero with a clear "set TELEGRAM_BOT_TOKEN" message.
"""

from __future__ import annotations

import signal
import threading

import typer
from lab.heddle.channel.injection_defense import PromptInjectionFilter, Strictness
from lab.heddle.channel.pii import PiiEgressFilter, PiiIngressFilter
from lab.heddle.channel.sdk import BundleRunner, Router
from lab.heddle.channel.telegram import (
    DEFAULT_API_ROOT,
    DEFAULT_LONG_POLL_S,
    MissingTokenError,
    TelegramChannel,
    TelegramClient,
    TelegramGateway,
    resolve_token,
)


def build_router(
    digest: str,
    *,
    stub: bool = False,
    strictness: Strictness = Strictness.BALANCED,
) -> Router:
    """Build the routing seam for the gateway: BundleRunner + inline security filters.

    Ingress: prompt-injection defense (blocks a poisoned message before the agent)
    then PII-redaction (masks PII in what the agent sees). Egress: PII-redaction
    (masks PII in the reply before it leaves the box). This is exactly the SDK's
    filter-hook contract — the gateway routes every message through it."""
    runner = BundleRunner(digest, stub=stub)
    return (
        Router(runner)
        .add_ingress_filter(PromptInjectionFilter(strictness=strictness))
        .add_ingress_filter(PiiIngressFilter())
        .add_egress_filter(PiiEgressFilter())
    )


def register(app: typer.Typer) -> None:
    """Attach the ``heddle telegram`` sub-commands to ``app`` (call from cli.py)."""
    telegram_app = typer.Typer(
        no_args_is_help=True,
        help="Telegram reach channel — talk to a deployed agent over a Telegram bot.",
    )

    @telegram_app.command("gateway")
    def gateway(
        digest: str = typer.Option(
            ...,
            "--digest",
            "-d",
            help="The DEPLOYED Bundle digest to route messages into (run==deployed).",
        ),
        api_root: str = typer.Option(
            DEFAULT_API_ROOT, "--api-root", help="Telegram Bot API root (override for a proxy)."
        ),
        long_poll_s: int = typer.Option(
            DEFAULT_LONG_POLL_S, "--long-poll", help="getUpdates long-poll seconds."
        ),
        stub: bool = typer.Option(
            False, "--stub", help="Run the served Bundle offline (scripted StubLLM)."
        ),
        strict: bool = typer.Option(
            False, "--strict", help="Injection defense STRICT (block on any signal)."
        ),
    ) -> None:
        """Foreground service: poll Telegram, route messages to the deployed agent.

        Reads ``$TELEGRAM_BOT_TOKEN`` at runtime (supply via ``cs use``). Runs until
        Ctrl-C / SIGTERM."""
        from lab.platform.labjobs import Job

        try:
            token = resolve_token()
        except MissingTokenError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=2) from exc

        client = TelegramClient(token, api_root=api_root, long_poll_s=long_poll_s)
        channel = TelegramChannel(client=client)
        router = build_router(
            digest, stub=stub, strictness=Strictness.STRICT if strict else Strictness.BALANCED
        )
        gw = TelegramGateway(channel=channel, client=client, router=router)

        presence = channel.presence()
        typer.echo(
            f"heddle telegram gateway  digest={digest[:19]}…  "
            f"presence={presence.status.value} ({presence.detail})  "
            f"filters=injection+pii  long_poll={long_poll_s}s"
        )
        if not presence.online:
            typer.echo(
                "warning: Telegram presence is not ONLINE — check the token / network.", err=True
            )

        stop = threading.Event()

        def _handle_signal(signum: int, frame: object) -> None:
            typer.echo(f"\nsignal {signum} received — shutting down after this poll…")
            stop.set()

        signal.signal(signal.SIGINT, _handle_signal)
        signal.signal(signal.SIGTERM, _handle_signal)

        with Job.submit(
            title="heddle telegram gateway",
            kind="service",
            description=(
                f"Telegram reach channel: long-polls getUpdates, routes each message through "
                f"the prompt-injection + PII filters and a run under deployed Bundle {digest[:19]}…, "
                f"and sends the agent's reply back over the Telegram Bot API. Runs until killed."
            ),
            links={"asb_digest": digest},
        ) as job:
            bar = job.bar("polls", total=1_000_000)

            def _on_poll(polls: int, results: list) -> None:  # type: ignore[type-arg]
                for r in results:
                    tag = "BLOCKED" if r.blocked else ("ran" if r.ran_agent else "skip")
                    typer.echo(f"  [{tag}] {r.inbound.sender}: {r.inbound.text[:60]!r}")
                bar.update(polls, message=f"offset={gw.offset}")

            gw.serve_forever(stop=stop, on_poll=_on_poll)

        typer.echo("stopped")
        client.close()

    app.add_typer(telegram_app, name="telegram")
