"""Wire the control plane onto a DEPLOYED serve run (Wave-4 assurance, roadmap §43).

The steering primitives already control EXP / worker runs: a
:class:`~lab.heddle.runs.commands.Steering` drains ``heddle:commands:<run_id>`` at
the worker's yield points, runs each command through the policy-gated
:class:`~lab.heddle.runs.commands.CommandHandler`, and folds the result into the
loop (pause/resume/inject/set_model/edit/kill_subtree/approve/deny). What did NOT
exist was the connection from that machinery to a **deployed** serve — a run
started under a certified Agent-System Bundle via
:func:`lab.heddle.bundle.serve.serve_bundle`. This module is that connection: NEW
wiring that binds the existing :class:`Steering` to a served run's store and
command channel, so a live deployed interaction is steerable exactly like an EXP
run — on the SAME gated control-plane path, never a second one.

Gate preservation (the load-bearing invariant — ADR-064 §6):

* Every steer is drained off ``heddle:commands:<run_id>`` and passes through the
  same :class:`CommandHandler` the human TUI's commands do. A controller steer is
  therefore **untrusted input** to the authz + confirmation gates, never a
  privileged bypass — it is privileged only in policy, never in transport.
* An ``inject`` is a ``MessageEmitted`` and nothing more: it can never resolve a
  pending confirmation. Only an explicit ``approve`` writes a
  ``ConfirmationResolved``, and the worker's dispatch authz still runs after it.
* A policy-denied steer appends exactly one ``CommandRejected`` audit fact and is
  **not** folded into the loop (a denied ``pause`` cannot park a served run, a
  denied ``set_model`` cannot swap the model).
* The command bus itself must meet the ADR-064 F1 posture (loopback OR AUTH):
  :func:`assert_secure_command_bus` fails closed on a naked network Valkey before
  a single command is drained, so a deployed serve cannot be silently steerable
  by anyone who can reach the port.

This module adds NO new command kinds, NO new handler, and does NOT touch the
platform control plane (``agent_runtime`` / ``lab.platform.control``): it is a
thin, additive seam that hands :func:`serve_bundle`'s worker route a ready
:class:`Steering` bound to the served run. The body route (a real
``lab.bodies.*`` body) keeps its own honest ``run_callable(bus=…)`` wiring — the
lab harness exposes only interrupt / kill_subtree mid-run, so its steer surface
is deliberately narrower (see :mod:`lab.heddle.runs.lab_bridge`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from lab.heddle.runs.commands import FactStore, Steering
from lab.heddle.runs.policy import assert_secure_command_bus
from ulid import ULID

if TYPE_CHECKING:
    from lab.heddle.runs.bus import Bus
    from lab.heddle.runs.policy import Policy
    from lab.heddle.runs.signing import TrustStore
    from lab.heddle.runs.worker import RunSink

#: Command-channel poll cadence for a served run's yield points. Matches the
#: worker default (:class:`Steering`); a deployed serve is interactive, so the
#: 50 ms idle poll trades a little latency for a near-zero idle CPU cost.
DEFAULT_SERVE_POLL_INTERVAL = 0.05


def assert_secure_serve_bus(bus: Bus, *, require_secure_bus: bool = True) -> None:
    """Fail closed unless a deployed serve's command bus meets the ADR-064 F1 posture.

    A served run that binds a live command channel (worker route via
    :func:`steerable_serve`, body route via :func:`lab.heddle.runs.lab_bridge.run_callable`)
    must not drain ``heddle:commands:<run_id>`` off a naked network Valkey — anyone
    who can reach the port could then ``XADD`` steering (pause/kill/inject) onto a
    live deployed interaction. This is the single choke-point BOTH serve routes call
    before a command is drained, so the fail-closed posture is symmetric across them;
    it delegates to :func:`lab.heddle.runs.policy.assert_secure_command_bus` (loopback
    OR AUTH OR an injected in-process client), which honors the
    ``HEDDLE_ALLOW_INSECURE_CONTROL`` research override. ``require_secure_bus=False``
    is the explicit opt-out for a caller that has already asserted the transport.
    """
    if require_secure_bus:
        assert_secure_command_bus(bus, context="deployed serve command plane")


def steerable_serve(
    bus: Bus,
    store: RunSink,
    run_id: str | None,
    *,
    policy: Policy | None = None,
    trust_store: TrustStore | None = None,
    poll_interval: float = DEFAULT_SERVE_POLL_INTERVAL,
    require_secure_bus: bool = True,
) -> tuple[Steering, str]:
    """Bind a :class:`Steering` to a deployed serve run — the worker-route seam.

    Resolves ``run_id`` (minting a stable ``run-<ULID>`` when ``None``, so the
    caller and the command channel agree on the id BEFORE the run starts),
    verifies the command bus meets the ADR-064 F1 posture, and returns a
    :class:`Steering` whose :class:`CommandHandler` is bound to the **same**
    ``store`` the served run appends to — the requirement that command-derived
    facts (``RunPaused`` / ``MessageEmitted`` / ``ModelChanged`` / …) share the
    run's gap-free ``seq`` ordering and land on the one durable, replayable log.

    ``store`` MUST satisfy :class:`~lab.heddle.runs.commands.FactStore` (append +
    replay) — the same requirement steering imposes everywhere, and one the
    served store already meets (a bare :class:`EventStore`, or the Wave-4
    ``InteractionSink`` wrapping it). A bare :class:`RunSink` with no ``replay``
    raises :class:`TypeError` rather than silently dropping the confirmation gate
    (``approve``/``deny`` replay the log to see if a confirm is pending).

    ``policy`` is the declarative authz gate (``None`` = the open
    :func:`default_policy`, byte-for-byte the EXP-worker steer posture); it is
    consulted downstream of injection for every command. ``trust_store`` is the
    Ed25519 anchor a signature-required policy verifies against. When
    ``require_secure_bus`` is set (the default), an insecure command bus fails
    closed here via :func:`assert_secure_command_bus` (honoring the
    ``HEDDLE_ALLOW_INSECURE_CONTROL`` research override).

    Returns ``(steering, resolved_run_id)``; the caller passes BOTH the
    steering and the resolved id into
    :func:`lab.heddle.runs.worker.run_worker`.
    """
    if not isinstance(store, FactStore):
        raise TypeError(
            "a steerable deployed serve needs a store with replay() "
            "(lab.heddle.runs.commands.FactStore); got a bare RunSink — steering's "
            "confirmation gate replays the log to resolve approve/deny"
        )
    assert_secure_serve_bus(bus, require_secure_bus=require_secure_bus)
    resolved = run_id or f"run-{ULID()}"
    steering = Steering.for_run(
        bus,
        store,
        resolved,
        poll_interval=poll_interval,
        policy=policy,
        trust_store=trust_store,
    )
    return steering, resolved
