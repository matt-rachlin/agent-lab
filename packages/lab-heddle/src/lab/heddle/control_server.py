"""Heddle control surface as an MCP server — the Slice-3 external-controller seam.

This is the ADR-064 §3 decision made concrete: **the control surface is exposed
as an MCP server so Claude Code sockets in with a transport it speaks natively.**
The human TUI and an external Claude Code instance become *indistinguishable
clients of one protocol* — both subscribe to the same event fan-out and both
steer through the same single-consumer command channel. Neither is privileged in
transport; only in policy (ADR-064 §2).

The seam realized is four-way::

    worker  ──emits fact events──▶  heddle:events:<run_id>  ──┬──▶ human TUI (subscribe)
                                                            └──▶ Claude Code   (run_events / run_state)

    human TUI ──┐                                           ┌──▶ CommandHandler ──▶ fact events
                ├──publish Command──▶ heddle:commands:<run_id>─┤   (the ONLY writer)
    Claude Code ┘  (steer, source=controller)               └──▶ worker drains at yield points

An external controller is **just another command publisher** (:func:`publish_command`
from Slice 2). Its ``steer(run_id, kind, ...)`` builds a
``Command(source="controller", ...)`` and drops it on ``heddle:commands:<run_id>`` —
the exact channel the human TUI uses. From there the flow is identical regardless
of source: the worker drains it, the :class:`~heddle.commands.CommandHandler`
validates it, and only then appends the resulting fact event(s).

The load-bearing ADR-064 §6 guarantee — *privileged in policy, not transport* —
is realized precisely because ``steer`` has no special write path:

- ``steer(run_id, "inject", msg)`` publishes a command that the handler turns into
  a ``MessageEmitted`` — untrusted context, nothing more. It **cannot** resolve a
  pending confirmation (an inject never flips ``awaiting_confirmation``).
- Only an explicit ``steer(run_id, "approve")`` resolves a pending confirmation,
  and even then the worker's ``dispatch_tool`` authz check still runs *after* the
  approval. The confirmation gate and the authz gate are downstream of injection
  and run identically whether ``source`` is ``human`` or ``controller``.

Tools
-----

OBSERVE (read-only, ADR-058 fail-closed posture — these never write the log):

- ``list_runs(limit)``          — recent runs + coarse status.
- ``run_state(run_id)``         — the projection (status, turns, last
  action/observation, ``awaiting_confirmation``).
- ``run_events(run_id, since_seq)`` — events after ``since_seq`` (replay/backfill
  for an attaching controller catching up on a live run).
- ``pending_confirmation(run_id)``  — the prompt blocking the run, if any.

- ``check_policy(kind, source?, control_token?)`` — dry-run policy verdict for a
  would-be steer (read-only; nothing published).

CONTROL (the single write path — a command publish, gate-not-bypass):

- ``steer(run_id, kind, message?, name?, args?, model?, root_worker?,
  control_token?)`` — publish a ``controller`` command; ``kind ∈ {pause, resume,
  inject, interrupt, approve, deny, edit, set_model, kill_subtree}``.

Auth (ADR-064 §6 — minimal for this slice)
------------------------------------------

The server binds **loopback only**: stdio (a local Claude Code subprocess) or
``127.0.0.1`` for the HTTP transport (:data:`FastMCP` already defaults ``host`` to
``127.0.0.1``). The observe-token vs control-token split is now policy-as-code
(:mod:`lab.heddle.runs.policy`, Slice 6): a :class:`~heddle.policy.Policy` can require an
observe token for the read tools and a control token for ``steer``; the handler
re-checks the same policy downstream of injection and appends a
``CommandRejected`` audit fact on denial.

Remote hardening (the wave-5B command layer — implemented here) vs transport
(deferred): a remote controller passes ``steer`` a full **signed**
:class:`~heddle.commands.Command` envelope via ``signed_command``. That path is
verified with :func:`~heddle.commands.verify_incoming` (Ed25519 against the
:class:`~heddle.signing.TrustStore`), checked for freshness/uniqueness by a
:class:`~heddle.remote.ReplayGuard`, and journaled to the
:mod:`lab.heddle.runs.command_journal` *before* publish — any failure means nothing is
published. The unsigned loopback path (stdio / 127.0.0.1) is unchanged.
Wrapping FastMCP's own HTTP transport in mTLS is **deferred**: FastMCP/uvicorn
doesn't expose the server socket for :func:`lab.heddle.runs.remote.server_ssl_context`
wrapping without forking its runner, and this file's design is explicitly
"privileged in policy, not transport" — the load-bearing security for a remote
controller is the command layer above (signature + replay + journal + the
handler-side policy gate), which holds regardless of transport. A remote MCP
deployment should ride the mTLS-terminated ``heddle web --remote`` plane or a
tailnet-scoped tunnel; the server itself still binds loopback only.

The steer path's safety does **not** rest on transport trust. It rests on the
command going through the same authz + confirmation gates as a human command
(above). A controller that can reach this server can *inject* prompts; it does not
thereby inherit tool/spend authority — the single most load-bearing rule in
ADR-064.
"""

from __future__ import annotations

import contextlib
import hmac
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, cast, runtime_checkable

from lab.heddle.runs import registry, spec_store
from lab.heddle.runs.commands import Command, CommandKind, publish_command, verify_incoming
from lab.heddle.runs.events import Event
from lab.heddle.runs.policy import Policy, PolicyDenied, default_policy
from lab.heddle.runs.remote import ReplayGuard
from lab.heddle.runs.signing import TrustStore
from lab.heddle.runs.store import RunSummary, project
from pydantic import ValidationError

if TYPE_CHECKING:
    from lab.heddle.runs.bus import Bus
    from lab.heddle.runs.commands import CommandSource
    from lab.heddle.runs.supervisor import RunSupervisor
    from mcp.server.fastmcp import FastMCP

#: The steering verbs a controller may issue via ``steer``. ``query`` is excluded
#: — read intent is served by the dedicated observe tools, not a write command.
CONTROLLER_KINDS: frozenset[CommandKind] = frozenset(
    {
        CommandKind.PAUSE,
        CommandKind.RESUME,
        CommandKind.INJECT,
        CommandKind.INTERRUPT,
        CommandKind.APPROVE,
        CommandKind.DENY,
        CommandKind.EDIT,
        CommandKind.SET_MODEL,
        CommandKind.KILL_SUBTREE,
    }
)


@runtime_checkable
class RunReader(Protocol):
    """The read side the control surface needs: replay + a recent-runs index.

    :class:`lab.heddle.runs.store.EventStore` satisfies it against Postgres; the worker's
    :class:`lab.heddle.runs.worker.ListSink` satisfies it in-memory, so the surface runs the
    identical code path offline in tests that it runs live.
    """

    def replay(self, run_id: str) -> list[Event]: ...

    def list_runs(self, limit: int = 20) -> list[RunSummary]: ...


# --------------------------------------------------------------------------- #
# The control surface — plain functions, MCP-independent (headless-testable)
# --------------------------------------------------------------------------- #


@dataclass
class ControlSurface:
    """The observe + control functions behind the MCP tools.

    Kept free of any MCP dependency so every tool is exercised headless in tests
    by calling the method directly. :func:`build_server` wraps these as FastMCP
    tools; nothing in the tool wrappers has logic the methods don't.

    ``store`` is the read side (any :class:`RunReader`). ``bus`` is where
    ``steer`` publishes commands — the *same* ``heddle:commands`` channel the human
    TUI publishes on.

    Slice-6 policy plumbing:

    - ``policy`` is the declarative :class:`~heddle.policy.Policy` this surface
      enforces locally on OBSERVE reads (``assert_observe``) and consults for the
      *advisory* verdict returned in ``steer`` receipts. The **authoritative**
      command gate remains the worker-side :class:`~heddle.commands.CommandHandler`
      — downstream of injection, so a publisher that bypasses this surface still
      hits the same policy at the handler.
    - ``observe_token`` / ``control_token`` are the credentials *this attached
      controller presented* (e.g. via env at ``heddle serve-control`` time). The
      control token rides in each steer command's payload so the handler-side
      token gate can verify it; the handler only copies whitelisted payload
      fields into facts, so tokens never reach the event log.

    Wave-5B remote-command hardening (transport-agnostic — see the module
    docstring):

    - ``trust_store`` is the Ed25519 authorization list a ``signed_command``
      steer is verified against (``None`` → :meth:`TrustStore.default`).
    - ``replay_guard`` rejects stale/duplicate signed commands; one guard per
      surface so its id cache spans the surface's lifetime.
    - ``journal_dsn`` is where signed steers are recorded BEFORE publish
      (``None`` → the default heddle Postgres). Journal down → the signed steer
      is refused, never published unaudited.

    Spawn plumbing (the agent-management seam):

    - ``supervisor`` is the shared :class:`~heddle.supervisor.RunSupervisor` behind
      ``spawn_run`` / ``active_spawned`` — the *same* process-wide pool the web
      dashboard uses, so a run spawned here is steerable from either surface.
      ``None`` (the default) lazily resolves
      :func:`~heddle.supervisor.default_supervisor` on first use, so a surface that
      never spawns never builds a pool.
    """

    store: RunReader
    bus: Bus
    policy: Policy = field(default_factory=default_policy)
    observe_token: str | None = None
    control_token: str | None = None
    trust_store: TrustStore | None = None
    replay_guard: ReplayGuard = field(default_factory=ReplayGuard)
    journal_dsn: str | None = None
    supervisor: RunSupervisor | None = None

    # --- OBSERVE (read-only) ------------------------------------------------ #

    def _assert_observe(self) -> None:
        """Gate reads on the observe token (the control token implies it)."""
        self.policy.assert_observe(self.observe_token or self.control_token)

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        """Recent runs with coarse status (newest first)."""
        self._assert_observe()
        return [s.summarize() for s in self.store.list_runs(limit)]

    def run_state(self, run_id: str) -> dict[str, Any]:
        """The current projection of ``run_id`` (status, turns, last action, …)."""
        self._assert_observe()
        state = project(self.store.replay(run_id))
        return {
            "run_id": state.run_id,
            "status": state.status.value,
            "agent": state.agent,
            "goal": state.goal,
            "event_count": state.event_count,
            "last_seq": state.last_seq,
            "last_action": state.last_action,
            "last_observation": state.last_observation,
            "result": state.result,
            "error": state.error,
            "awaiting_confirmation": state.awaiting_confirmation,
            "confirmation_prompt": state.confirmation_prompt,
            "messages": state.messages,
        }

    def run_events(self, run_id: str, since_seq: int = -1) -> list[dict[str, Any]]:
        """Events of ``run_id`` with ``seq > since_seq`` (replay/backfill).

        An attaching controller catches up by calling this with ``since_seq=-1``
        (the whole log), then polls with the last ``seq`` it saw. Read-only — the
        durable Postgres log, not the live bus, so nothing is ever missed.
        """
        self._assert_observe()
        return [_event_dict(ev) for ev in self.store.replay(run_id) if ev.seq > since_seq]

    def pending_confirmation(self, run_id: str) -> dict[str, Any] | None:
        """The confirmation prompt blocking ``run_id``, or ``None`` if not blocked.

        A controller reads this to decide whether an ``approve``/``deny`` steer has
        anything to resolve — the same projection the handler's policy consults.
        """
        self._assert_observe()
        state = project(self.store.replay(run_id))
        if not state.awaiting_confirmation:
            return None
        return {"run_id": run_id, "prompt": state.confirmation_prompt}

    def list_agents(self) -> list[dict[str, Any]]:
        """The registered agent specs a controller may spawn (OBSERVE, read-only).

        Folds the file-backed specs into the registry via
        :func:`lab.heddle.runs.spec_store.load_into_registry` (idempotent — re-registering
        the same ``(name, version)`` overwrites in place) and returns every
        registry row: ``name``, ``version``, ``is_default`` (the version an
        unpinned spawn serves), ``model_id``, ``tools``, ``confirm_tools``, and
        ``max_turns``. Gated by the observe token like every other read.
        """
        self._assert_observe()
        spec_store.load_into_registry()
        return [
            {
                "name": row.spec.name,
                "version": row.version,
                "is_default": row.is_default,
                "model_id": row.spec.model_id,
                "tools": list(row.spec.tools),
                "confirm_tools": list(row.spec.confirm_tools),
                "max_turns": row.spec.max_turns,
            }
            for row in registry.list_specs()
        ]

    def active_spawned(self) -> list[dict[str, Any]]:
        """Runs this process spawned via the supervisor (OBSERVE, newest first).

        A point-in-time view of the supervisor's routing handles: ``run_id``,
        ``spec_name``, ``state`` (``queued`` | ``running`` | ``finished`` |
        ``errored``), and ``started_at`` (epoch seconds at submit). This
        complements :meth:`list_runs`, which reads the durable event log — this
        one is the in-memory pool view, so it also shows a run still queued
        before its first fact lands. Gated by the observe token.
        """
        self._assert_observe()
        return [
            {
                "run_id": a.run_id,
                "spec_name": a.spec_name,
                "state": a.state,
                "started_at": a.started_at,
            }
            for a in self._resolve_supervisor().active()
        ]

    def _resolve_supervisor(self) -> RunSupervisor:
        """Lazily bind the process-wide supervisor on first spawn/introspect use."""
        if self.supervisor is None:
            from lab.heddle.runs.supervisor import default_supervisor

            self.supervisor = default_supervisor()
        return self.supervisor

    # --- CONTROL (the single write path) ------------------------------------ #

    def steer(
        self,
        run_id: str,
        kind: str,
        message: str | None = None,
        *,
        name: str | None = None,
        args: dict[str, Any] | None = None,
        model: str | None = None,
        root_worker: str | None = None,
        control_token: str | None = None,
        signed_command: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Publish a ``controller`` command onto ``run_id``'s command channel.

        This is the ONLY write path the surface exposes, and it has no privileged
        shortcut: it builds a ``Command(source="controller", kind, payload)`` and
        hands it to :func:`publish_command` — the identical
        ``heddle:commands`` → :class:`~heddle.commands.CommandHandler` → fact-event
        flow the human TUI uses. ``kind ∈ CONTROLLER_KINDS``. Kind-specific
        parameters: ``message`` for ``inject``; ``name`` + ``args`` for ``edit``;
        ``model`` for ``set_model``; ``root_worker`` for ``kill_subtree`` (each
        ignored by the other kinds). ``control_token`` (default: the surface's
        own) is attached to the payload for the handler-side token gate.

        ``signed_command`` is the remote-controller path: the full Ed25519-signed
        :class:`Command` envelope, built and signed client-side. When given, the
        other kind parameters are ignored (the envelope IS the command) and the
        request runs the hardened path — signature verification, replay guard,
        journal-before-publish (:meth:`_steer_signed`). A verification or
        freshness failure returns ``{published: False, verified: False,
        denied: <reason>}`` and publishes nothing.

        Returns a receipt ``{published, kind, source, command_id, stream_id,
        policy}``. ``published`` is ``False`` when the bus is down (the command is
        not lost — it simply was never accepted; the caller can retry).
        ``policy`` is this surface's *advisory* verdict; the authoritative check
        runs in the worker-side handler, which appends ``CommandRejected`` (and
        mutates nothing) on denial — watch ``run_events`` for it.
        """
        if signed_command is not None:
            return self._steer_signed(run_id, signed_command)
        try:
            cmd_kind = CommandKind(kind)
        except ValueError as exc:
            known = ", ".join(sorted(k.value for k in CONTROLLER_KINDS))
            raise ValueError(f"unknown steer kind {kind!r}; expected one of: {known}") from exc
        if cmd_kind not in CONTROLLER_KINDS:
            known = ", ".join(sorted(k.value for k in CONTROLLER_KINDS))
            raise ValueError(f"steer kind {kind!r} not permitted; expected one of: {known}")

        payload: dict[str, Any] = {}
        if cmd_kind is CommandKind.INJECT and message:
            payload["message"] = message
        elif cmd_kind is CommandKind.EDIT:
            payload["name"] = name or ""
            payload["args"] = dict(args or {})
        elif cmd_kind is CommandKind.SET_MODEL:
            payload["model"] = model or ""
        elif cmd_kind is CommandKind.KILL_SUBTREE:
            payload["root_worker"] = root_worker or ""
        token = control_token if control_token is not None else self.control_token
        if token:
            payload["control_token"] = token
        # source="controller" is the whole point: a controller command is a
        # first-class command, indistinguishable in transport from the human's.
        cmd = Command.new(run_id, cmd_kind, source="controller", payload=payload)
        verdict = self.policy.check(cmd)
        stream_id = publish_command(self.bus, cmd)
        return {
            "published": stream_id is not None,
            "kind": cmd_kind.value,
            "source": cmd.source,
            "command_id": cmd.id,
            "stream_id": stream_id,
            "policy": verdict.as_dict(),
        }

    def _steer_signed(self, run_id: str, envelope: dict[str, Any]) -> dict[str, Any]:
        """The hardened remote-command path: verify → replay-check → journal → publish.

        Command-layer defense in depth, deliberately transport-agnostic (module
        docstring): whatever carried the envelope here, it executes only if the
        signature verifies against the trust store, the command is fresh and
        unseen, and the journal recorded it. The publish itself is the ordinary
        channel — the worker-side policy gate still rules downstream, exactly
        as for an unsigned local steer. Malformed/disallowed envelopes raise
        ``ValueError`` (caller bug); signature/freshness failures return a
        deny receipt (attack surface — journaled best-effort, never raised).
        """
        try:
            cmd = Command.model_validate(envelope)
        except ValidationError as exc:
            raise ValueError(
                f"malformed signed command envelope ({exc.error_count()} validation errors)"
            ) from exc
        if cmd.kind not in CONTROLLER_KINDS:
            known = ", ".join(sorted(k.value for k in CONTROLLER_KINDS))
            raise ValueError(
                f"steer kind {cmd.kind.value!r} not permitted; expected one of: {known}"
            )
        if cmd.run_id != run_id:
            # run_id is a signed field — a signed command must not be spliced
            # onto a different run by the caller.
            raise ValueError(
                f"signed command run_id {cmd.run_id!r} does not match steer target {run_id!r}"
            )
        if cmd.source != "controller":
            # F5: a remote controller must not sign as "human" to dodge a
            # source-keyed policy — signed envelopes speak as the controller.
            raise ValueError(
                f"signed command must declare source='controller' (got {cmd.source!r})"
            )
        trust = self.trust_store if self.trust_store is not None else TrustStore.default()
        ok, reason = verify_incoming(cmd, trust)
        if not ok:
            self._journal_best_effort(cmd, reason=f"signature: {reason}")
            return self._deny_receipt(cmd, f"signature verification failed: {reason}")
        ok, reason = self.replay_guard.check(cmd)
        if not ok:
            self._journal_best_effort(cmd, reason=f"replay: {reason}")
            return self._deny_receipt(cmd, reason)
        from lab.heddle.runs.command_journal import record_command

        try:
            # Audit BEFORE publish; fail closed — no journal row, no steer.
            record_command(cmd, verdict="pending", dsn=self.journal_dsn)
        except Exception:
            # F2: nothing was published — release the replay reservation so an
            # honest retry of the same envelope isn't rejected as a replay.
            self.replay_guard.release(cmd)
            return self._deny_receipt(
                cmd, "command journal unavailable — refusing an unaudited remote steer"
            )
        verdict = self.policy.check(cmd)
        stream_id = publish_command(self.bus, cmd)
        if stream_id is None:
            # F2: the publish failed (bus down) — the id is un-burned; the
            # caller's retry of this exact signed envelope must pass.
            self.replay_guard.release(cmd)
        return {
            "published": stream_id is not None,
            "verified": True,
            "kind": cmd.kind.value,
            "source": cmd.source,
            "signer": cmd.signer,
            "command_id": cmd.id,
            "stream_id": stream_id,
            "policy": verdict.as_dict(),
        }

    def _journal_best_effort(self, cmd: Command, *, reason: str) -> None:
        """Journal a rejected signed steer if the journal is up (deny-path audit)."""
        from lab.heddle.runs.command_journal import record_command

        with contextlib.suppress(Exception):
            record_command(cmd, verdict="rejected", reason=reason, dsn=self.journal_dsn)

    @staticmethod
    def _deny_receipt(cmd: Command, reason: str) -> dict[str, Any]:
        """A structured refusal: nothing was published, and here is why."""
        return {
            "published": False,
            "verified": False,
            "denied": reason,
            "kind": cmd.kind.value,
            "source": cmd.source,
            "signer": cmd.signer,
            "command_id": cmd.id,
            "stream_id": None,
        }

    def check_policy(
        self, kind: str, source: str = "controller", control_token: str | None = None
    ) -> dict[str, Any]:
        """The policy verdict a command of ``kind`` from ``source`` would get.

        Dry-run only — nothing is published. Uses this surface's policy (the same
        one the handler should be configured with) so a controller can see
        whether a steer would be rejected before spending it. ``control_token``
        defaults to the surface's own credential.
        """
        if source not in ("human", "controller"):
            raise ValueError(f"unknown source {source!r}; expected 'human' or 'controller'")
        payload: dict[str, Any] = {}
        token = control_token if control_token is not None else self.control_token
        if token:
            payload["control_token"] = token
        cmd = Command.new(
            "policy-check",
            CommandKind(kind),
            source=cast("CommandSource", source),
            payload=payload,
        )
        verdict = self.policy.check(cmd)
        return {"kind": kind, "source": source, **verdict.as_dict()}

    def _assert_control(self, token: str | None) -> None:
        """Fail-closed control-token gate for spawn (mirrors :mod:`lab.heddle.runs.policy`).

        ``spawn_run`` is a *local* control action — unlike ``steer`` it does not
        ride the command channel where the worker-side handler re-checks policy
        downstream, so the token gate is enforced here, at the surface, fail-closed.
        When the active policy configures a ``control_token`` every spawn must
        present it (the ``token`` argument, else this surface's own
        ``control_token``), compared with :func:`hmac.compare_digest` exactly as
        :meth:`heddle.policy.Policy._check_token` does. When no control token is
        configured the open local posture allows it — the same unsigned-loopback
        default the rest of the surface runs under.
        """
        required = self.policy.control_token
        if required is None:
            return
        presented = token if token is not None else self.control_token
        if not presented or not hmac.compare_digest(
            presented.encode("utf-8"), required.encode("utf-8")
        ):
            raise PolicyDenied(
                "control token required to spawn" if not presented else "control token invalid"
            )

    def spawn_run(
        self,
        spec_name: str,
        input: str,
        *,
        version: str | None = None,
        stub: bool = False,
        max_turns: int | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        """Spawn a steerable agent run on the shared pool; return a receipt (CONTROL).

        Resolves ``spec_name`` (default version, or pinned ``version``) and submits
        it to the process-wide :class:`~heddle.supervisor.RunSupervisor` with
        ``source="controller"``, returning at once with
        ``{run_id, spec_name, version, model_id}``. ``stub=True`` runs the offline
        scripted LLM; ``max_turns`` overrides the spec's own cap.

        **Spawning grants ZERO approval authority.** A spawned run's
        confirmation-gated tools still block at their gate until an explicit
        ``steer(run_id, kind="approve")`` — and per the load-bearing ADR-064 §6
        rule a controller ``inject`` can never resolve that gate (an inject is a
        ``MessageEmitted``, not a resolution). The supervisor never touches
        ``unattended_confirm``; it stays the worker default (fail-closed). So
        this tool starts a run, it does not pre-authorize what the run proposes.

        Fail-closed everywhere: the control-token gate refuses an untokened spawn
        under a locked policy (``PolicyDenied``); an unknown spec/version raises
        ``ValueError`` and leaks no handle; a saturated pool raises ``ValueError``
        asking the caller to retry later.
        """
        self._assert_control(token)
        from lab.heddle.runs.supervisor import QueueFull, SpawnError

        supervisor = self._resolve_supervisor()
        try:
            receipt = supervisor.spawn(
                spec_name,
                input,
                version=version,
                stub=stub,
                max_turns=max_turns,
                source="controller",
            )
        except QueueFull as exc:
            raise ValueError(f"spawn pool saturated ({exc}); try again later") from exc
        except SpawnError as exc:
            raise ValueError(str(exc)) from exc
        return {
            "run_id": receipt.run_id,
            "spec_name": receipt.spec_name,
            "version": receipt.version,
            "model_id": receipt.model_id,
        }


def _event_dict(ev: Event) -> dict[str, Any]:
    """A JSON-serializable view of an event for the observe tools."""
    return {
        "seq": ev.seq,
        "id": ev.id,
        "type": ev.type.value,
        "source": ev.source,
        "caused_by": ev.caused_by,
        "ts": ev.timestamp.isoformat(),
        "payload": ev.payload,
    }


# --------------------------------------------------------------------------- #
# FastMCP wrapping — Claude Code attaches here as an MCP client
# --------------------------------------------------------------------------- #

_INSTRUCTIONS = """\
Heddle control plane — observe and steer live agent runs.

You are an external controller attached to the same runs a human TUI is watching.
You are privileged only in policy, never in transport: your steering is untrusted
input to the authz + confirmation gates, exactly like the human's.

Observe (read-only): list_runs, run_state, run_events, pending_confirmation,
list_agents (spawnable specs), active_spawned (runs this process spawned),
check_policy (dry-run policy verdict for a would-be steer).
Steer (write): steer(run_id, kind, message?, name?, args?, model?, root_worker?,
control_token?) with kind ∈ {pause, resume, inject, interrupt, approve, deny,
edit, set_model, kill_subtree}.
Spawn (write): spawn_run(spec_name, input, version?, stub?, max_turns?, token?)
starts a new steerable run and returns its receipt.

An `inject` adds context but CANNOT approve a pending confirmation — only an
explicit `approve` resolves it, and the tool's authz gate still runs afterward.
Spawning is the same story: it starts a run but grants ZERO approval authority —
the spawned run's confirmation-gated tools still block until you `approve`, and
an `inject` can never bypass that gate. Every steer is additionally checked
against a declarative policy at the worker-side handler; a denied command
appends a CommandRejected audit fact and changes nothing. When a control token
is configured, present it to steer and to spawn_run.\
"""


def build_server(surface: ControlSurface, *, name: str = "heddle-control") -> FastMCP:
    """Wrap a :class:`ControlSurface` as a FastMCP server.

    Each tool is a thin adapter over the corresponding surface method — no logic
    lives in the wrappers, so the headless surface tests fully cover them. The
    server binds loopback by default (see the module docstring on auth).
    """
    from mcp.server.fastmcp import FastMCP

    mcp: FastMCP = FastMCP(name, instructions=_INSTRUCTIONS)

    @mcp.tool()
    def list_runs(limit: int = 20) -> list[dict[str, Any]]:
        """List recent runs with coarse status (newest first)."""
        return surface.list_runs(limit)

    @mcp.tool()
    def run_state(run_id: str) -> dict[str, Any]:
        """Current projection of a run: status, turns, last action/observation."""
        return surface.run_state(run_id)

    @mcp.tool()
    def run_events(run_id: str, since_seq: int = -1) -> list[dict[str, Any]]:
        """Events for a run with seq > since_seq (replay/backfill on attach)."""
        return surface.run_events(run_id, since_seq)

    @mcp.tool()
    def pending_confirmation(run_id: str) -> dict[str, Any] | None:
        """The confirmation prompt blocking a run, or null if not blocked."""
        return surface.pending_confirmation(run_id)

    @mcp.tool()
    def steer(
        run_id: str,
        kind: str,
        message: str | None = None,
        name: str | None = None,
        args: dict[str, Any] | None = None,
        model: str | None = None,
        root_worker: str | None = None,
        control_token: str | None = None,
        signed_command: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Steer a run: pause|resume|inject|interrupt|approve|deny|edit|set_model|kill_subtree.

        Kind-specific params: message (inject), name+args (edit), model
        (set_model), root_worker (kill_subtree), control_token (when the policy
        requires one). Publishes a controller command through the SAME gate the
        human TUI uses — an inject cannot approve a pending confirmation; only
        `approve` can, and the tool's authz gate still runs after approval. The
        receipt carries an advisory policy verdict; the authoritative policy
        check runs at the handler (denial → CommandRejected on the log).
        signed_command (a full Ed25519-signed Command envelope, for REMOTE
        controllers) runs the hardened path instead: signature verification,
        replay guard, and journal-before-publish; a failure returns
        {published: false, denied: <reason>} and publishes nothing.
        """
        return surface.steer(
            run_id,
            kind,
            message,
            name=name,
            args=args,
            model=model,
            root_worker=root_worker,
            control_token=control_token,
            signed_command=signed_command,
        )

    @mcp.tool()
    def check_policy(
        kind: str, source: str = "controller", control_token: str | None = None
    ) -> dict[str, Any]:
        """Dry-run the steering policy: the verdict a command of `kind` from `source` would get.

        Read-only — nothing is published. Use before a steer to see whether the
        policy would reject it (and why).
        """
        return surface.check_policy(kind, source, control_token)

    @mcp.tool()
    def list_agents() -> list[dict[str, Any]]:
        """OBSERVE: the registered agent specs a controller may spawn.

        Read-only — folds file-backed specs into the registry (idempotent) and
        lists every version: name, version, is_default, model_id, tools,
        confirm_tools, max_turns.
        """
        return surface.list_agents()

    @mcp.tool()
    def active_spawned() -> list[dict[str, Any]]:
        """OBSERVE: runs this process spawned via the supervisor (newest first).

        Read-only in-memory pool view — run_id, spec_name, state
        (queued|running|finished|errored), started_at. Complements list_runs
        (the durable log) by also showing a run still queued before its first fact.
        """
        return surface.active_spawned()

    @mcp.tool()
    def spawn_run(
        spec_name: str,
        input: str,
        version: str | None = None,
        stub: bool = False,
        max_turns: int | None = None,
        token: str | None = None,
    ) -> dict[str, Any]:
        """CONTROL: spawn a steerable run of `spec_name`; return its receipt.

        Submits the spec to the shared pool (source=controller) and returns
        {run_id, spec_name, version, model_id} at once. version pins a spec
        version; stub runs the offline scripted LLM; max_turns overrides the
        spec's cap; token satisfies a locked policy's control-token gate.

        Spawning starts a run but grants ZERO approval authority: the spawned
        run's confirmation-gated tools still block until an explicit
        steer(kind="approve"), and an inject can NEVER bypass that gate (ADR-064
        §6). Errors: PolicyDenied (untokened under a locked policy), or a
        ValueError for an unknown spec/version or a saturated pool (retry later).
        """
        return surface.spawn_run(
            spec_name,
            input,
            version=version,
            stub=stub,
            max_turns=max_turns,
            token=token,
        )

    return mcp


def build_default_server(*, name: str = "heddle-control") -> FastMCP:
    """Build a server wired to the live Postgres store + Valkey bus.

    Convenience for ``heddle serve-control``: constructs an :class:`EventStore`
    (truth) and a :class:`Bus` (the command channel) and wraps them. The active
    policy comes from ``$HEDDLE_POLICY_FILE`` (open default when unset); the
    credentials this server presents on behalf of its attached controller come
    from ``$HEDDLE_CONTROL_TOKEN`` / ``$HEDDLE_OBSERVE_TOKEN``.
    """
    import os

    from lab.heddle.runs.bus import Bus
    from lab.heddle.runs.policy import active_policy
    from lab.heddle.runs.store import EventStore

    policy, _src = active_policy()
    surface = ControlSurface(
        store=EventStore(),
        bus=Bus(),
        policy=policy,
        observe_token=os.environ.get("HEDDLE_OBSERVE_TOKEN") or None,
        control_token=os.environ.get("HEDDLE_CONTROL_TOKEN") or None,
    )
    return build_server(surface, name=name)


def serve(
    *,
    transport: str = "stdio",
    host: str = "127.0.0.1",
    port: int = 8765,
    name: str = "heddle-control",
) -> None:
    """Run the Heddle control MCP server (loopback-bound).

    ``transport="stdio"`` is the default a local Claude Code launches as a
    subprocess. ``transport="http"`` serves streamable-HTTP on ``host:port`` —
    ``host`` stays ``127.0.0.1`` (loopback) for this slice; a remote controller is
    Slice-6 mTLS hardening, not this bind.
    """
    server = build_default_server(name=name)
    if transport == "stdio":
        server.run(transport="stdio")
        return
    if transport == "http":
        server.settings.host = host
        server.settings.port = port
        server.run(transport="streamable-http")
        return
    raise ValueError(f"unknown transport {transport!r}; expected 'stdio' or 'http'")
