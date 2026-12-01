"""Dead-man's-switch — auto-fire the fleet kill switch if a check-in lapses.

The :mod:`~lab.heddle.runs.killswitch` is a *human-pulled* emergency stop. The
dead-man's-switch is its **autonomic** counterpart: the human (or a supervising
process) must periodically *check in*; if that check-in ever lapses beyond the
configured interval, the switch presumes the operator is gone and fires the kill
switch on its own. It is the "if I stop responding, stop the fleet" guarantee —
a watchdog timer whose expiry is wired to the kill switch.

**The lease, not a timestamp compare.** A check-in renews a *lease* — a value with
an explicit ``deadline`` — kept in Valkey under a native TTL equal to the time
remaining. This is the lab's resource-existence liveness model applied honestly:
the lease **key existing** is the live signal, and the key *ceasing to exist* (Valkey
expiring it) is the lapse signal — the deadline is not something a monitor has to
be alive to notice, because the key vanishes on its own. The monitor additionally
compares ``now`` against the stored ``deadline`` so it fires promptly on the next
poll rather than waiting for the key's TTL sweep; the two agree, and either alone
is sufficient (belt-and-suspenders for a safety-critical control).

**Real timer, not a stub.** :meth:`DeadMansSwitch.monitor` is a genuine poll loop
that sleeps ``poll_interval_s`` between checks, integrates labjobs (``kind=service``)
so it is visible on ``m status``, and calls the injected ``on_lapse`` — in the CLI,
:meth:`lab.heddle.runs.killswitch.KillSwitch.trigger` — exactly once when the lease
lapses, then exits (its job is done; the fleet is being stopped).

**Arming.** A fresh switch that has never been checked in is *disarmed* — it will
not fire (there is nothing yet to protect). Starting the monitor arms it (an
implicit first check-in), so the deadline clock starts when supervision starts.

The store, clock and sleep are injected seams, so the whole arm → renew → lapse →
fire cycle is driven by a fake clock in tests with no wall-clock wait and no Valkey.

CLI (mounted by ``cli.py`` calling :func:`register`):

- ``heddle deadman check-in [--name] [--interval]`` — the operator's periodic renew.
- ``heddle deadman status [--name]`` — armed? seconds remaining? lapsed?
- ``heddle deadman monitor [--name] [--interval] [--poll] [--deployed-only]`` —
  the watchdog daemon that fires the kill switch on lapse.
"""

from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Protocol

import typer
from lab.heddle.runs.killswitch import KillReport, KillSwitch

logger = logging.getLogger("lab.heddle.runs.deadman")

#: Valkey key template for a named dead-man's-switch lease.
LEASE_KEY = "heddle:deadman:{name}"

DEFAULT_NAME = "fleet"
DEFAULT_INTERVAL_S = 300.0
DEFAULT_POLL_S = 5.0


def _now() -> datetime:
    return datetime.now(UTC)


class DeadmanState(StrEnum):
    """The three states a lease can be in when observed."""

    DISARMED = "disarmed"  # never checked in / lease cleared — will not fire
    OK = "ok"  # armed, deadline in the future
    LAPSED = "lapsed"  # armed, deadline passed (or lease vanished) — fire


# --------------------------------------------------------------------------- #
# Lease store — the durable deadline (Valkey TTL in prod, in-memory in tests)
# --------------------------------------------------------------------------- #


class LeaseStore(Protocol):
    """Persist a single ``deadline`` for a named lease.

    ``read`` returns the current deadline or ``None`` when the lease is absent
    (never armed, cleared, or — for a TTL-backed store — expired and swept).
    """

    def renew(self, deadline: datetime) -> None: ...

    def read(self) -> datetime | None: ...

    def clear(self) -> None: ...


@dataclass
class InMemoryLeaseStore:
    """Test/offline :class:`LeaseStore` — a plain in-process deadline.

    It does **not** self-expire (there is no TTL thread); the
    :class:`DeadMansSwitch` decides ``LAPSED`` by comparing ``now`` to the stored
    deadline, which is exactly the comparison the monitor makes against a
    TTL-backed store before the key's own sweep. So a fake-clock test exercises the
    identical firing logic that runs in production.
    """

    deadline: datetime | None = None

    def renew(self, deadline: datetime) -> None:
        self.deadline = deadline

    def read(self) -> datetime | None:
        return self.deadline

    def clear(self) -> None:
        self.deadline = None


class ValkeyLeaseStore:
    """Production :class:`LeaseStore` — a Valkey key under a native TTL.

    ``renew`` writes the ISO deadline with ``SET key <deadline> PX <ms-remaining>``;
    the key's existence is the live signal and its TTL expiry is the lapse signal,
    so even a monitor that dies leaves a lease that vanishes on schedule. Reads
    fail soft: an unreachable Valkey yields ``None`` (observed as ``DISARMED``),
    never an exception into the watchdog — which is why :class:`DeadMansSwitch`
    treats a *post-arm* vanished lease as a fail-safe lapse (see its ``fail_safe``).
    The client is injectable so tests can drive a ``fakeredis`` instance.
    """

    def __init__(self, name: str = DEFAULT_NAME, *, client: object | None = None) -> None:
        self.key = LEASE_KEY.format(name=name)
        self._client = client if client is not None else self._connect()

    @staticmethod
    def _connect() -> object | None:
        try:
            import redis

            from lab.platform.labjobs import _protocol as P

            r = redis.Redis.from_url(P.redis_url(), decode_responses=True)
            r.ping()
            return r
        except Exception:
            logger.warning("deadman: Valkey unreachable — lease store degraded")
            return None

    def renew(self, deadline: datetime) -> None:
        if self._client is None:
            return
        remaining_ms = max(1, int((deadline - _now()).total_seconds() * 1000))
        try:
            self._client.set(self.key, deadline.isoformat(), px=remaining_ms)  # type: ignore[attr-defined]
        except Exception:
            logger.warning("deadman: lease renew failed (Valkey down?)")

    def read(self) -> datetime | None:
        if self._client is None:
            return None
        try:
            raw = self._client.get(self.key)  # type: ignore[attr-defined]
        except Exception:
            return None
        if not raw:
            return None
        try:
            return datetime.fromisoformat(raw if isinstance(raw, str) else raw.decode())
        except (ValueError, AttributeError):
            return None

    def clear(self) -> None:
        if self._client is None:
            return
        with contextlib.suppress(Exception):
            self._client.delete(self.key)  # type: ignore[attr-defined]


# --------------------------------------------------------------------------- #
# The dead-man's-switch
# --------------------------------------------------------------------------- #


@dataclass(frozen=True, slots=True)
class DeadmanStatus:
    """A point-in-time observation of a lease."""

    state: DeadmanState
    deadline: datetime | None
    seconds_remaining: float | None

    @property
    def armed(self) -> bool:
        return self.state is not DeadmanState.DISARMED

    @property
    def lapsed(self) -> bool:
        return self.state is DeadmanState.LAPSED


class DeadMansSwitch:
    """A lease-backed watchdog: renew before the deadline, or the kill switch fires.

    ``interval_s`` is the check-in window (each :meth:`check_in` extends the deadline
    to ``now + interval_s``). ``on_lapse`` is the effect fired exactly once when the
    lease lapses — in production, the fleet kill switch. ``clock`` is injectable so
    tests advance time without sleeping.

    ``fail_safe`` (default ``True``) governs what happens when the lease **vanishes
    unexpectedly** after the switch was armed — a TTL-backed lease whose Valkey key
    expired, OR a Valkey the watchdog can no longer reach. A dead-man's-switch that
    cannot confirm the operator is alive should fail *safe* = fire, so the default
    treats a post-arm vanished lease as a lapse. The tradeoff is loud and real: a
    transient Valkey outage will trip the fleet. Set ``fail_safe=False`` to instead
    re-arm on a vanished lease (fail-open — only for a deployment that would rather
    risk a runaway agent than a false stop). An **explicit** :meth:`disarm` is always
    honored regardless — it returns the switch to the pristine, never-fires state.
    """

    def __init__(
        self,
        *,
        name: str = DEFAULT_NAME,
        interval_s: float = DEFAULT_INTERVAL_S,
        store: LeaseStore | None = None,
        on_lapse: Callable[[str], object] | None = None,
        clock: Callable[[], datetime] = _now,
        fail_safe: bool = True,
    ) -> None:
        if interval_s <= 0:
            raise ValueError("interval_s must be > 0")
        self.name = name
        self.interval_s = interval_s
        self.store: LeaseStore = store if store is not None else ValkeyLeaseStore(name)
        self.on_lapse = on_lapse
        self.clock = clock
        self.fail_safe = fail_safe
        #: Whether this switch has ever been armed. Distinguishes a pristine switch
        #: (never checked in — must not fire) from one whose lease vanished after
        #: arming (fail-safe candidate). Cleared by an explicit :meth:`disarm`.
        self._ever_armed = False

    # -- lease ops ---------------------------------------------------------- #

    def check_in(self) -> datetime:
        """Renew the lease: extend the deadline to ``now + interval_s``. Returns it."""
        deadline = self.clock() + timedelta(seconds=self.interval_s)
        self.store.renew(deadline)
        self._ever_armed = True
        logger.info("deadman[%s] check-in — deadline %s", self.name, deadline.isoformat())
        return deadline

    def disarm(self) -> None:
        """Clear the lease so the switch will not fire (deliberate stand-down).

        Resets the armed history, so a subsequent vanished-lease observation is
        treated as pristine (no fire) rather than a fail-safe lapse.
        """
        self.store.clear()
        self._ever_armed = False
        logger.info("deadman[%s] disarmed", self.name)

    def status(self) -> DeadmanStatus:
        """Observe the lease: disarmed / ok / lapsed, with seconds remaining."""
        deadline = self.store.read()
        if deadline is None:
            return DeadmanStatus(DeadmanState.DISARMED, None, None)
        remaining = (deadline - self.clock()).total_seconds()
        state = DeadmanState.OK if remaining > 0 else DeadmanState.LAPSED
        return DeadmanStatus(state, deadline, remaining)

    # -- the watchdog ------------------------------------------------------- #

    def fire(self, status: DeadmanStatus) -> object:
        """Invoke ``on_lapse`` with a human-readable reason. Returns its result."""
        overdue = -(status.seconds_remaining or 0.0)
        reason = (
            f"dead-man's-switch '{self.name}' lapsed: no check-in for "
            f">{self.interval_s:.0f}s (overdue by {overdue:.0f}s)"
        )
        logger.warning("deadman[%s] LAPSED — firing kill switch: %s", self.name, reason)
        if self.on_lapse is None:
            raise RuntimeError("dead-man's-switch lapsed but no on_lapse handler configured")
        return self.on_lapse(reason)

    def tick(self, *, arm_if_disarmed: bool = True) -> DeadmanStatus:
        """One watchdog check. Arms a pristine switch, fires on lapse (fail-safe).

        Returns the observed status. Semantics:

        - **DISARMED + never armed** — a pristine switch. When ``arm_if_disarmed``,
          this performs the implicit first check-in (starting supervision arms the
          clock) and returns ``OK``; otherwise it returns ``DISARMED`` and does not
          fire (nothing to protect yet).
        - **DISARMED + previously armed** — the lease *vanished* (TTL expiry, or a
          Valkey the watchdog can no longer reach). With ``fail_safe`` (default) this
          is a lapse and :meth:`fire` is called; without it, the switch re-arms.
        - **LAPSED** — the deadline passed while the lease is still present; fire.

        On any fire the caller (the monitor loop) stops afterward.
        """
        status = self.status()
        if status.state is DeadmanState.DISARMED:
            if self._ever_armed:
                if self.fail_safe:
                    self.fire(status)
                    return DeadmanStatus(DeadmanState.LAPSED, None, status.seconds_remaining)
                self.check_in()  # fail-open: re-arm on a vanished lease
                return self.status()
            if arm_if_disarmed:
                self.check_in()
                return self.status()
            return status
        if status.state is DeadmanState.LAPSED:
            self.fire(status)
        return status

    def monitor(
        self,
        *,
        poll_interval_s: float = DEFAULT_POLL_S,
        sleep: Callable[[float], None] = time.sleep,
        max_ticks: int | None = None,
        on_tick: Callable[[int, DeadmanStatus], None] | None = None,
    ) -> DeadmanStatus:
        """Run the watchdog until the lease lapses (or ``max_ticks`` is reached).

        A real poll loop: it arms on the first tick, then every ``poll_interval_s``
        re-reads the lease and, the moment it is ``LAPSED``, fires the kill switch
        and returns. ``sleep`` and ``max_ticks`` are injected so a fake-clock test
        drives the full loop deterministically; ``on_tick`` is an optional progress
        hook (the CLI advances a labjobs bar through it).
        """
        ticks = 0
        while True:
            status = self.tick()
            ticks += 1
            if on_tick is not None:
                on_tick(ticks, status)
            if status.state is DeadmanState.LAPSED:
                return status
            if max_ticks is not None and ticks >= max_ticks:
                return status
            sleep(poll_interval_s)


# --------------------------------------------------------------------------- #
# CLI — `heddle deadman check-in|status|monitor` (wired via register(app))
# --------------------------------------------------------------------------- #


def _fleet_kill(reason: str, *, actor: str, deployed_only: bool) -> KillReport:
    """The production ``on_lapse``: fire the fleet kill switch for real."""
    from lab.heddle.runs.bus import Bus
    from lab.heddle.runs.killswitch import _open_store

    ks = KillSwitch(_open_store(), bus=Bus())
    return ks.trigger(reason=reason, actor=actor, deployed_only=deployed_only)


def register(app: typer.Typer) -> None:
    """Attach the ``heddle deadman`` sub-commands to ``app`` (call from cli.py)."""
    dm_app = typer.Typer(
        no_args_is_help=True,
        help="Dead-man's-switch: auto-fire the fleet kill switch if a check-in lapses.",
    )

    @dm_app.command("check-in")
    def check_in(
        name: str = typer.Option(DEFAULT_NAME, "--name", help="Lease name."),
        interval: float = typer.Option(
            DEFAULT_INTERVAL_S, "--interval", help="Check-in window (seconds)."
        ),
    ) -> None:
        """Renew the lease — the operator's periodic 'I'm still here'."""
        dms = DeadMansSwitch(name=name, interval_s=interval, store=ValkeyLeaseStore(name))
        deadline = dms.check_in()
        typer.echo(f"deadman[{name}] armed — must check in again by {deadline.isoformat()}")

    @dm_app.command("status")
    def status(
        name: str = typer.Option(DEFAULT_NAME, "--name", help="Lease name."),
    ) -> None:
        """Report the lease: disarmed / ok (seconds remaining) / LAPSED."""
        dms = DeadMansSwitch(name=name, store=ValkeyLeaseStore(name))
        st = dms.status()
        if st.state is DeadmanState.DISARMED:
            typer.echo(f"deadman[{name}] DISARMED (no active lease)")
        elif st.state is DeadmanState.OK:
            typer.echo(
                f"deadman[{name}] OK — {st.seconds_remaining:.0f}s remaining "
                f"(deadline {st.deadline.isoformat() if st.deadline else '?'})"
            )
        else:
            typer.echo(f"deadman[{name}] LAPSED — kill switch would fire")
            raise typer.Exit(code=1)

    @dm_app.command("disarm")
    def disarm(
        name: str = typer.Option(DEFAULT_NAME, "--name", help="Lease name."),
    ) -> None:
        """Clear the lease (deliberate stand-down — the switch will not fire)."""
        DeadMansSwitch(name=name, store=ValkeyLeaseStore(name)).disarm()
        typer.echo(f"deadman[{name}] disarmed")

    @dm_app.command("monitor")
    def monitor(
        name: str = typer.Option(DEFAULT_NAME, "--name", help="Lease name."),
        interval: float = typer.Option(
            DEFAULT_INTERVAL_S, "--interval", help="Check-in window (seconds)."
        ),
        poll: float = typer.Option(DEFAULT_POLL_S, "--poll", help="Poll cadence (seconds)."),
        actor: str = typer.Option("deadman", "--actor", help="Audit actor for the kill."),
        deployed_only: bool = typer.Option(
            False, "--deployed-only", help="Kill only certified-Bundle runs on lapse."
        ),
    ) -> None:
        """Foreground watchdog: fire the fleet kill switch if the check-in lapses."""
        from lab.platform.labjobs import Job

        dms = DeadMansSwitch(
            name=name,
            interval_s=interval,
            store=ValkeyLeaseStore(name),
            on_lapse=lambda reason: _fleet_kill(reason, actor=actor, deployed_only=deployed_only),
        )
        typer.echo(
            f"deadman[{name}] monitor — interval={interval:.0f}s poll={poll:.0f}s "
            f"(check in via `heddle deadman check-in --name {name}`)"
        )
        with Job.submit(
            title=f"heddle deadman[{name}]",
            kind="service",
            description=(
                f"Dead-man's-switch watchdog for lease '{name}': polls every {poll:.0f}s; if no "
                f"check-in lands within {interval:.0f}s it fires the fleet kill switch "
                f"(deployed_only={deployed_only}) to stop every live agent run. Runs until Ctrl-C "
                "or a lapse."
            ),
        ) as job:
            bar = job.bar("polls", total=1_000_000)

            def _tick(n: int, st: DeadmanStatus) -> None:
                remaining = (
                    f"{st.seconds_remaining:.0f}s" if st.seconds_remaining is not None else "?"
                )
                bar.update(n, message=f"{st.state.value} ({remaining} left)")

            try:
                final = dms.monitor(poll_interval_s=poll, on_tick=_tick)
            except KeyboardInterrupt:
                typer.echo("\nstopped (lease left intact)")
                return
        if final.state is DeadmanState.LAPSED:
            typer.echo(f"deadman[{name}] LAPSED — fleet kill switch fired")
            raise typer.Exit(code=1)

    app.add_typer(dm_app, name="deadman")
