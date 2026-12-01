"""Bundle-aware serving path — resolve a deployed Bundle and drive a run under it.

This closes the run==deployed leg of the charter's deploy-gap #3: the lifecycle
registry already proves ``deployed == certified`` (its deploy guard refuses any
digest whose manifest has not cleared the deployable-evidence bar), and this
module proves ``run == deployed`` by resolving a **deployed** :class:`BundleRecord`,
**re-verifying its integrity + faithful executability at serve time**, and stamping
the *registry's canonical digest* onto the run it starts — so an exported replay
bundle (``manifest.json``'s ``asb_digest``) carries the exact address the run
executed under. Certified digest, deployed digest, and run digest are then the same
object end-to-end. A record whose stored digest no longer matches its manifest, or
whose granted tools cannot be faithfully executed, is REFUSED (:class:`NotServableError`)
rather than served under a silently-different surface — stamping ``run==deployed``
while the executed surface differs would break this module's whole guarantee.

**Two serve routes — worker (demo) and real body (bridge).** A deployed Bundle's
``body.name`` is resolved along one of two routes, worker-first:

* **worker route** — ``body.name`` is a registered worker agent-spec in
  :mod:`lab.heddle.runs.registry` (the ADR-063 callable demo agents — ``echo`` /
  ``shell`` / any caller-registered spec). Served via the event-sourced
  :func:`lab.heddle.runs.worker.run_worker` — provenance-only, NOT sandboxed
  (see the ADR-039 note below). This route is unchanged from Wave-1.
* **body route (R4)** — ``body.name`` is a **bridgeable real ``lab.bodies.*`` body**
  (in the mission bridge's callable registry, :func:`lab.heddle.runs.lab_bridge.build_from_lab`).
  Served via :func:`lab.heddle.runs.lab_bridge.run_callable`, which drives the body on
  its OWN harness (:func:`lab.platform.agent_runtime.run_agent`) with its ADR-013 authz,
  ADR-026 kill/budget, and **ADR-039 containerization gates fully intact** — a
  tool-bearing body refuses to run uncontainerized. The deployed record's canonical
  digest is threaded into the run's ``RunStarted`` (``asb_digest``) exactly as the
  worker route threads it, so an exported replay bundle of a REAL body carries the
  same provenance stamp.

A ``body.name`` that is **neither** a worker spec nor a bridgeable body is refused with
:class:`UnsupportedBodyError`.

**ADR-039 containment — honest scope, per route.** The **worker route** drives
``run_worker``, NOT ``run_agent``, so it is **provenance-only and is NOT sandboxed**:
confirmation-gated tools (e.g. ``shell_exec``) stay fail-closed under the default
``unattended_confirm="deny"`` (the ``--allow-unattended`` opt-in flips it), but UNGATED
granted tools run unattended and uncontained — there is no container boundary on this
route. The **body route** delegates containment to the body's own ``run_agent`` call:
the ADR-039 invariant holds (a tool-bearing body refuses to run on the host unless the
lab container injected ``LAB_AGENT_CONTAINERIZED=1``); the bridge never passes
``allow_uncontainerized``.
"""

from __future__ import annotations

import dataclasses
import json
import logging
from typing import TYPE_CHECKING, Any, Literal

import typer
from lab.heddle.bundle.manifest import AgentSystemBundle, BundleValidationError
from lab.heddle.bundle.registry import BundleRecord, BundleRegistry, BundleState
from lab.heddle.bundle.serve_steering import assert_secure_serve_bus, steerable_serve
from lab.heddle.runs import lab_bridge as lab_bridge  # explicit re-export (serve.lab_bridge)
from lab.heddle.runs import registry as spec_registry
from lab.heddle.runs.bus import Bus
from lab.heddle.runs.commands import FactStore, Steering
from lab.heddle.runs.store import EventStore, RunState, project
from lab.heddle.runs.worker import (
    DEFAULT_MAX_TURNS,
    TOOLS,
    AgentSpec,
    LLMClient,
    RunSink,
    StubLLM,
    default_stub_script,
    run_worker,
)

if TYPE_CHECKING:
    from lab.heddle.runs.policy import Policy

logger = logging.getLogger(__name__)


class NotDeployedError(RuntimeError):
    """Base refusal: the Bundle digest is unknown, or not in the required lifecycle state.

    The serving path refuses to drive a run under a Bundle that is not registered in the
    required state (``deployed`` by default): only a deployed digest is provably a
    fully-certified digest, so serving anything else would break the run==deployed leg.
    Subclasses cover the integrity/faithfulness (:class:`NotServableError`) and Wave-1
    scope (:class:`UnsupportedBodyError`) refusals — the CLI catches this base so every
    refusal is a clean non-zero exit rather than a traceback.
    """


class NotServableError(NotDeployedError):
    """The record is in-state but cannot be verifiably + faithfully executed.

    Raised when serve-time re-verification fails: the record's stored digest no longer
    matches its manifest's content address (tamper), the required state's guard no longer
    holds (e.g. a ``deployed`` record that no longer clears the deployable bar), or a
    granted tool is absent from the executable tool set (serving it would silently reduce
    the surface, so ``run != deployed``). A Bundle you cannot faithfully execute is exactly
    the deploy-gate's reject case.
    """


class UnsupportedBodyError(NotDeployedError):
    """The manifest names a body neither serve route can execute.

    Serving resolves ``body.name`` worker-first: a registered worker agent-spec
    (``echo`` / ``shell`` / caller-registered) takes the ``run_worker`` route; a
    bridgeable real ``lab.bodies.*`` body (in the mission bridge's callable registry)
    takes the ``lab_bridge.run_callable`` route. A ``body.name`` that is **neither** —
    an unregistered worker name AND an unbridged body — is refused here.
    """


#: The serve route for a Bundle's body: ``run_worker`` (demo worker spec) or the
#: mission bridge's ``run_callable`` (a real ``lab.bodies.*`` body).
ServeRoute = Literal["worker", "bridge"]


def _bridgeable_specs() -> dict[str, Any]:
    """The mission bridge's callable-body registry, or ``{}`` when the lab is absent.

    Isolated behind this one call so (a) the routing check has a single, cheap seam and
    (b) a test can monkeypatch the bridge registry without importing the real
    ``lab.bodies.*`` fleet. Returns an empty mapping — never raises — when the
    ``lab-bridge`` extra is not installed, so a heddle-only environment simply has no
    bridge route (every real body then falls through to :class:`UnsupportedBodyError`).
    """
    if not lab_bridge.lab_available():
        return {}
    return dict(lab_bridge.build_from_lab())


def resolve_route(manifest: AgentSystemBundle) -> ServeRoute:
    """Pick the serve route for ``manifest.body``, worker-first — or refuse.

    Checks the worker agent-spec registry FIRST (so the demo-worker route is byte-for-byte
    what it was), then the mission bridge's callable registry. Raises
    :class:`UnsupportedBodyError` when the body is in neither — the clean typed refusal the
    CLI turns into an exit code.
    """
    name, version = manifest.body.name, manifest.body.version
    try:
        spec_registry.get(name, version)
        return "worker"
    except KeyError:
        pass
    if name in _bridgeable_specs():
        return "bridge"
    raise UnsupportedBodyError(
        f"body {name!r} is neither a registered worker agent-spec (echo/shell/…) nor a "
        "bridgeable lab.bodies.* body (see `heddle bridge list`) — nothing to serve it with."
    )


def spec_from_bundle(manifest: AgentSystemBundle, *, base: AgentSpec | None = None) -> AgentSpec:
    """Resolve the runnable :class:`AgentSpec` a Bundle manifest deploys.

    The base spec is looked up from the versioned agent-spec registry by
    ``manifest.body.name`` (and ``manifest.body.version`` when the manifest pins one),
    unless a ``base`` is supplied directly. The Bundle's bindings then overlay the base:
    ``manifest.model.default`` becomes :attr:`AgentSpec.model_id`, and the granted tool
    names (``manifest.tools``) become :attr:`AgentSpec.tools`. :class:`AgentSpec` is
    frozen, so the overlay is a :func:`dataclasses.replace`.

    Raises :class:`UnsupportedBodyError` (a clean typed error, not a raw ``KeyError``)
    when ``manifest.body.name`` is not a registered worker spec — the Wave-1 scope
    boundary (real ``lab.bodies.*`` bodies are the gateway-core follow-on).
    """
    if base is not None:
        resolved = base
    else:
        try:
            resolved = spec_registry.get(manifest.body.name, manifest.body.version)
        except KeyError as exc:
            raise UnsupportedBodyError(
                f"body {manifest.body.name!r} is not a registered worker agent-spec — "
                "Wave-1 serving drives run_worker over registered worker specs "
                "(echo/shell/…); executing a real lab.bodies.* body is the gateway-core "
                "(Wave-2) follow-on via run_agent."
            ) from exc
    return dataclasses.replace(
        resolved,
        model_id=manifest.model.default,
        tools=tuple(t.name for t in manifest.tools),
    )


def _verify_servable(
    record: BundleRecord,
    *,
    require_state: BundleState,
    executable_tools: frozenset[str] | None,
) -> None:
    """Re-verify — at serve time — that ``record`` can be faithfully executed.

    The registry record is trusted at rest; this re-checks it before we commit to a run,
    so a record tampered on disk (or a state whose guard no longer holds) cannot mint a
    false ``run==deployed`` provenance stamp:

    (a) the manifest's content digest still verifies (tamper-evidence);
    (b) the record's stored digest equals the manifest's canonical address;
    (c) the required state's guard genuinely holds (a ``deployed`` requirement re-runs
        :meth:`AgentSystemBundle.deployability_blockers`; ``certified`` re-asserts a
        certificate is present);
    (d) every granted tool name resolves in ``executable_tools`` — refusing rather than
        serving with a silently-reduced surface. ``executable_tools=None`` SKIPS this
        surface check: the body route delegates tool execution to the body's own ADR-039
        containerized ``run_agent`` (whose declared surface is the body's, not the
        worker's ``TOOLS``), so checking the Bundle's grants against the worker set would
        be the wrong surface. Integrity (a/b) and the state guard (c) still run.

    Raises :class:`NotServableError` on any failure.
    """
    manifest = record.manifest

    # (a) + (b) integrity: the record must still be the sealed object it claims to be.
    try:
        manifest.verify_digest()
    except BundleValidationError as exc:
        raise NotServableError(
            f"record {record.digest!r} failed integrity re-check: {exc}"
        ) from exc
    if record.digest != manifest.address:
        raise NotServableError(
            f"tampered record: stored digest {record.digest!r} != manifest content address "
            f"{manifest.address!r} — refusing to serve"
        )

    # (c) the required state's guard, re-asserted (not merely trusted from the state label).
    if require_state == "deployed":
        blockers = manifest.deployability_blockers()
        if blockers:
            raise NotServableError(
                "record is labelled 'deployed' but no longer clears the deployable-evidence "
                "bar: " + "; ".join(blockers)
            )
    elif require_state == "certified":
        if manifest.certificate is None:
            raise NotServableError(
                "record is labelled 'certified' but carries no evaluation certificate"
            )

    # (d) faithful execution: a granted tool we cannot run means the executed surface would
    # differ from the deployed surface — that breaks run==deployed, so refuse. Skipped for
    # the body route (executable_tools=None): containment is the body's own ADR-039 gate.
    if executable_tools is None:
        return
    granted = {t.name for t in manifest.tools}
    missing = sorted(granted - executable_tools)
    if missing:
        raise NotServableError(
            f"granted tool(s) {missing} are not in the executable tool set "
            f"{sorted(executable_tools)} — refusing to serve with a silently-reduced surface "
            "(the executed surface would differ from the deployed one, breaking run==deployed)"
        )


def _serve_bridged_body(
    record: BundleRecord,
    input: str,
    *,
    body_job: dict[str, Any] | None,
    store: RunSink,
    run_id: str | None,
    bus: Bus | None,
    steer_policy: Policy | None = None,
) -> RunState:
    """Serve a deployed Bundle whose body is a real ``lab.bodies.*`` body (R4 body route).

    Drives :func:`lab.heddle.runs.lab_bridge.run_callable` — the body runs on its own
    harness with its ADR-039 containerization gate intact — and threads the deployed
    record's canonical ``asb_digest`` onto the run's ``RunStarted``. The Bundle's
    ``model.default`` is authoritative: it overrides the bridge spec's model on the run,
    so the served body answers on the deployed model policy. The job dict comes from
    ``body_job`` (preferred), else a JSON object parsed from ``input`` — a bridged body
    needs structured input (e.g. ``{"task": …, "repo_root": …}``), not a bare string.

    **Tool leg of run==deployed.** Unlike the worker route (whose granted tools are the
    spec's ``tools`` and can be checked as a subset), a real body's tool surface is baked
    into its own entrypoint — the bridge cannot narrow it, so a subset check would be a
    lie. The honest contract is therefore EQUALITY: a body Bundle may serve only if its
    declared ``manifest.tools`` exactly equals the body's real tool-name surface (the
    bridgeable spec's ``tools``). Any difference — the Bundle declaring a narrower surface
    it was certified against, or an extra tool the body cannot actually run — is a
    silently-different executed surface, so we refuse with :class:`NotServableError`. This
    is symmetric with :func:`_verify_servable`'s check (d) on the worker route.

    Returns the folded :class:`RunState` (via :func:`project` over the store's replay),
    so both serve routes return the same projection type. Requires a store with
    ``replay()`` (:class:`~lab.heddle.runs.commands.FactStore`) — the same requirement the
    bridge itself imposes for a steerable run — since the projection folds the run's log.
    """
    if not isinstance(store, FactStore):
        raise TypeError(
            "the body route needs a store with replay() "
            "(lab.heddle.runs.commands.FactStore); got a bare RunSink"
        )
    # ADR-064 F1 (Wave-4 review #1): the body route drains heddle:commands:<run_id>
    # whenever a bus is given (run_callable → Steering + _SteeringRelay), so it must
    # fail closed on an insecure transport BEFORE it binds the channel — symmetric with
    # the worker route's assert in steerable_serve. Refused here (before any event is
    # appended) rather than exposing a kill/interrupt channel on a naked network Valkey.
    if bus is not None:
        assert_secure_serve_bus(bus)
    manifest = record.manifest
    # TODO(provenance-pin): the bridge registry (build_from_lab) is unversioned, so a
    # Bundle pinning manifest.body.version is served with whatever build_from_lab()
    # currently yields — the body-version leg of run==deployed is not yet enforced. Needs
    # a versioned bridge registry before it can be checked; tracked as a known gap.
    spec = _bridgeable_specs()[manifest.body.name]

    # Tool leg of run==deployed: the served surface is the body's real one and cannot be
    # narrowed through the bridge, so the Bundle's declared surface must EQUAL it exactly.
    declared = {t.name for t in manifest.tools}
    actual = set(spec.tools)
    if declared != actual:
        missing = sorted(declared - actual)  # declared but the body cannot run
        extra = sorted(actual - declared)  # the body runs but the Bundle did not declare
        raise NotServableError(
            f"body {manifest.body.name!r}: declared tool surface {sorted(declared)} != the "
            f"body's real surface {sorted(actual)} — the bridge cannot narrow a body's tools, "
            "so serving would run a silently-different surface (breaking run==deployed). "
            f"declared-only={missing}; body-only={extra}. Declare the body's exact surface."
        )

    job: dict[str, Any] = dict(body_job or {})
    if not job and input.strip():
        try:
            parsed = json.loads(input)
        except json.JSONDecodeError as exc:
            raise NotServableError(
                f"body route needs a structured job for {manifest.body.name!r}: pass body_job=… "
                f"or a JSON object as input (got a non-JSON string: {exc})"
            ) from exc
        if not isinstance(parsed, dict):
            raise NotServableError(
                f"body route needs a JSON OBJECT job for {manifest.body.name!r}, got "
                f"{type(parsed).__name__}"
            )
        job = parsed
    # The deployed Bundle's model policy is authoritative for the served run.
    job["model"] = manifest.model.default

    _result, rid = lab_bridge.run_callable(
        spec,
        job,
        store,
        run_id=run_id,
        bus=bus,
        policy=steer_policy,
        asb_digest=record.digest,
    )
    return project(store.replay(rid))


def serve_bundle(
    digest: str,
    input: str,
    *,
    registry: BundleRegistry | None = None,
    store: RunSink | None = None,
    llm: LLMClient | None = None,
    max_turns: int = DEFAULT_MAX_TURNS,
    stub: bool = False,
    run_id: str | None = None,
    require_state: BundleState = "deployed",
    unattended_confirm: str = "deny",
    executable_tools: frozenset[str] | None = None,
    body_job: dict[str, Any] | None = None,
    bus: Bus | None = None,
    steer_policy: Policy | None = None,
    trace: bool = True,
) -> RunState:
    """Drive a run under the deployed Bundle ``digest``, stamping its address on the run.

    Resolves ``digest`` in the lifecycle ``registry`` (a fresh :class:`BundleRegistry`
    when not supplied), refusing with :class:`NotDeployedError` if the digest is unknown
    or not in ``require_state`` (``"deployed"`` by default). It then **re-verifies the
    record at serve time** (:func:`_verify_servable`) — integrity, the required state's
    guard, and (worker route) faithful tool executability — refusing with
    :class:`NotServableError` rather than serving a tampered or surface-reduced Bundle.

    It then picks a serve route (:func:`resolve_route`, worker-first;
    :class:`UnsupportedBodyError` for a body that is neither a worker spec nor bridgeable):

    * **worker route** — builds the runnable spec (:func:`spec_from_bundle`), optionally
      swaps in the offline :class:`StubLLM` (``stub=True``), and calls
      :func:`lab.heddle.runs.worker.run_worker`;
    * **body route (R4)** — calls :func:`_serve_bridged_body`, which drives the real
      ``lab.bodies.*`` body through :func:`lab.heddle.runs.lab_bridge.run_callable` on its
      own containerized (ADR-039) harness. The body's structured job comes from ``body_job``
      (or a JSON object parsed from ``input``); the Bundle's ``model.default`` overrides the
      body's model; ``stub``/``llm``/``max_turns``/``executable_tools`` do not apply (the
      body owns its own harness). ``bus`` (when given) makes the bridged run steerable.

    ``bus`` (Wave-4 live steering, roadmap §43) makes a deployed serve controllable on
    the SAME gated control plane an EXP run uses. On the **worker route** it binds a
    :class:`~lab.heddle.runs.commands.Steering` (via
    :func:`lab.heddle.bundle.serve_steering.steerable_serve`) to the served run's store +
    command channel, so pause/resume halt/continue the loop, inject adds (untrusted)
    context, set_model swaps the model mid-run, and kill_subtree/interrupt stop it — every
    steer still passing the authz + confirmation gates (an inject can never approve a
    pending confirmation). On the **body route** ``bus`` rides the body's own honest
    ``run_callable`` wiring (interrupt / kill_subtree only — the lab harness exposes no
    other mid-run yield point). ``steer_policy`` is the declarative gate consulted for every
    drained command; a denied steer appends a ``CommandRejected`` audit fact and mutates
    nothing. It is **required** when a ``bus`` is given (fail-closed opt-in — a deployed
    serve must not silently default to an open allow-all gate): pass
    :func:`lab.heddle.runs.policy.default_policy` to opt into open steering explicitly, or a
    control-token/locked :class:`Policy` to restrict who may steer. The command bus must also
    meet the ADR-064 F1 posture (loopback OR AUTH); an insecure transport fails closed on
    both routes (:func:`lab.heddle.bundle.serve_steering.assert_secure_serve_bus`).

    Both routes stamp ``asb_digest=record.digest`` — the **registry's canonical address**,
    never the caller's ``digest`` string — onto the run's ``RunStarted``, so provenance is
    anchored to the object the registry holds, and both return the folded :class:`RunState`.
    The event ``store`` defaults to a Postgres-backed :class:`EventStore` (schema ensured).

    ``require_state`` other than ``"deployed"`` is a deliberate **relaxed serve** (serving
    a Bundle that has not passed the full deploy gate); it is never silent — a warning is
    logged naming the digest and state. ``unattended_confirm`` is forwarded to the worker:
    the default ``"deny"`` keeps confirmation-gated tools fail-closed for an unattended
    served run; ``"allow"`` is the explicit opt-in (the CLI's ``--allow-unattended``).
    ``executable_tools`` overrides the worker-route tool set faithfulness is checked against
    (default: the worker's built-in :data:`~lab.heddle.runs.worker.TOOLS`).
    """
    record = (registry or BundleRegistry()).get(digest)
    if record is None or record.state != require_state:
        got = "unregistered" if record is None else record.state
        raise NotDeployedError(
            f"Bundle {digest!r} is not servable: require state {require_state!r}, got {got!r}"
        )

    # Fail-closed opt-in (Wave-4 review #2): turning on a live command channel (bus=)
    # on a DEPLOYED serve is an authz decision, so the deployer must declare who may
    # steer. Silently defaulting to the open default_policy() would hand any controller
    # with channel access the same authority as the human, with no warning — refuse
    # instead. Pass steer_policy=default_policy() to opt into open steering explicitly,
    # or a control_token/locked policy to gate it.
    if bus is not None and steer_policy is None:
        raise ValueError(
            "live steering (bus=) on a deployed serve requires an explicit steer_policy: "
            "a deployed control plane must not default to an open allow-all gate. Pass "
            "steer_policy=lab.heddle.runs.policy.default_policy() to opt into open steering, "
            "or a control-token/locked Policy to restrict who may steer."
        )

    if require_state != "deployed":
        # A relaxed serve bypasses the full deploy gate — surface it, never silently.
        logger.warning(
            "relaxed serve: serving bundle %s in state %r (not 'deployed') — this Bundle has "
            "NOT passed the full deploy gate",
            record.digest,
            require_state,
        )

    # Faithfulness re-check: the worker route validates granted tools against the
    # executable worker TOOLS; the body route delegates tool execution to the body's
    # own containerized run_agent, so the worker-TOOLS surface check does not apply to
    # it. Route first, then verify against the right surface.
    route = resolve_route(record.manifest)

    if store is None:
        store = EventStore(bus=Bus())
        store.ensure_schema()

    # Wave-4 assurance (roadmap §44): bracket this served request as ONE durable,
    # replayable interaction. The wrapper only ADDS the InteractionStarted/Finished
    # brackets + per-call fidelity stamping and delegates every append verbatim, so
    # both serve routes are behaviourally unchanged (a plain worker turn keeps its
    # content address; cache-serve/replay are untouched). Opt out with trace=False.
    if trace:
        from lab.heddle.runs.interaction import InteractionSink

        store = InteractionSink(store, request=input, asb_digest=record.digest)

    if route == "bridge":
        # Body-route faithfulness is the ADR-039 container gate inside run_agent, not the
        # worker TOOLS set — skip the worker-surface tool check but keep integrity + the
        # deploy/certified guard (a=b=c below).
        _verify_servable(
            record,
            require_state=require_state,
            executable_tools=None,
        )
        return _serve_bridged_body(
            record,
            input,
            body_job=body_job,
            store=store,
            run_id=run_id,
            bus=bus,
            steer_policy=steer_policy,
        )

    _verify_servable(
        record,
        require_state=require_state,
        executable_tools=executable_tools if executable_tools is not None else frozenset(TOOLS),
    )

    spec = spec_from_bundle(record.manifest)

    if stub and llm is None:
        llm = StubLLM(default_stub_script(spec))

    # Live steering (Wave-4, roadmap §43): a served worker-route run is controllable
    # on the SAME gated control plane an EXP run uses. When a bus is supplied, bind a
    # Steering to the served store + command channel and resolve a stable run_id up
    # front (so the command channel and the run agree). With no bus the call is
    # byte-identical to the historical unsteered serve (steering=None, run_id unchanged).
    steering: Steering | None = None
    if bus is not None:
        steering, run_id = steerable_serve(bus, store, run_id, policy=steer_policy)

    return run_worker(
        spec,
        input,
        store,
        llm=llm,
        run_id=run_id,
        max_turns=max_turns,
        steering=steering,
        unattended_confirm="allow" if unattended_confirm == "allow" else "deny",
        asb_digest=record.digest,
    )


def register(app: typer.Typer) -> None:
    """Mount the top-level ``heddle bundle-serve`` command onto ``app``.

    A standalone command (NOT under the ``bundle`` sub-typer), so the Agent-System
    Bundle authoring CLI (``bundle/cli.py``) stays a single-writer surface owned by
    another package during the parallel build.
    """

    @app.command("bundle-serve")
    def bundle_serve(
        digest: str = typer.Argument(..., help="Deployed Bundle digest (sha256:…) to serve."),
        input: str = typer.Option(
            "Say hello via the shell.", "--input", "-i", help="Task input for the served run."
        ),
        body_json: str = typer.Option(
            "",
            "--body-json",
            help=(
                "Body route only: a JSON OBJECT job for a real lab.bodies.* body "
                '(e.g. \'{"task": "...", "repo_root": "..."}\'). Ignored on the worker route.'
            ),
        ),
        stub: bool = typer.Option(
            False, "--stub", help="Worker route only: run offline with the scripted StubLLM."
        ),
        max_turns: int = typer.Option(DEFAULT_MAX_TURNS, "--max-turns", help="Chat-loop turn cap."),
        allow_unattended: bool = typer.Option(
            False,
            "--allow-unattended",
            help=(
                "Allow confirmation-gated tools (e.g. shell_exec) to run without a human "
                "approve. Default: deny (fail-closed) — this is the explicit opt-in."
            ),
        ),
    ) -> None:
        """Resolve a DEPLOYED Bundle and drive a run under it, stamping its asb_digest.

        Auto-routes worker-vs-body (:func:`resolve_route`): a registered worker spec
        (echo/shell/…) drives the event-sourced worker (provenance-only, NOT sandboxed);
        a bridgeable real ``lab.bodies.*`` body drives its own containerized (ADR-039)
        ``run_agent`` via the mission bridge, taking its structured job from ``--body-json``.
        Refuses — as a clean exit 2 — a digest that is unknown / not ``deployed``
        (:class:`NotDeployedError`), a tampered or surface-reduced record
        (:class:`NotServableError`), or a body that is neither servable route
        (:class:`UnsupportedBodyError`).
        """
        body_job: dict[str, Any] | None = None
        if body_json.strip():
            try:
                parsed = json.loads(body_json)
            except json.JSONDecodeError as exc:
                typer.echo(f"--body-json is not valid JSON: {exc}", err=True)
                raise typer.Exit(code=2) from exc
            if not isinstance(parsed, dict):
                typer.echo("--body-json must be a JSON object", err=True)
                raise typer.Exit(code=2)
            body_job = parsed
        try:
            state = serve_bundle(
                digest,
                input,
                max_turns=max_turns,
                stub=stub,
                unattended_confirm="allow" if allow_unattended else "deny",
                body_job=body_job,
            )
        except NotDeployedError as exc:  # base of NotServable / UnsupportedBody too
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=2) from exc

        # Echo the STAMPED canonical address (what actually landed on the run), not the
        # caller's digest arg — they coincide for a legit record but the run is anchored
        # to record.digest.
        record = BundleRegistry().get(digest)
        stamped = record.digest if record is not None else digest
        typer.echo(f"served under asb_digest = {stamped}")
        typer.echo(f"run_id                 = {state.run_id}")
        typer.echo(f"final status           = {state.status.value}")
