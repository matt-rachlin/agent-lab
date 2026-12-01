"""Heddle policy-as-code — the declarative authz layer over the steering gate
(Slice 6 control hardening).

ADR-064 §2 said controllers are "privileged only in policy, never in transport".
Until this module, "policy" was implicit (the handler's confirmation check).
This makes it explicit and declarative: a :class:`Policy` is data — token
requirements plus an ordered rule set — that the :class:`~heddle.commands.
CommandHandler` consults **before** applying any command. A denied command
appends a single ``CommandRejected`` audit fact (payload ``{command_kind,
source, reason}``) and mutates nothing else; the worker-side
:class:`~heddle.commands.Steering` also skips its local fold for a rejected
command, so a denied ``pause`` can never park the loop.

Two load-bearing properties:

- **Observe/control token split.** A controller may observe (the read-only
  surface tools + ``query``) with the *observe* token, but steering (every
  mutating kind) requires the *control* token when one is configured. The
  control token implies observe. Tokens are compared with
  :func:`hmac.compare_digest` and are carried in the command payload — they are
  **never** copied into fact events (the handler only writes whitelisted
  payload fields).
- **Downstream of injection.** :meth:`Policy.assert_authorized` runs inside the
  handler, i.e. *after* a command has been drained off the channel — injected
  steering is untrusted input to this gate, never a bypass of it. Anything that
  can publish on ``heddle:commands:<run_id>`` still cannot steer without passing
  the policy, and even an *allowed* ``inject`` remains a ``MessageEmitted`` that
  can never resolve a confirmation (the ADR-064 §6 rule is unchanged, one gate
  further down).

Rule evaluation is fail-closed where it matters: the token gate runs first and
is absolute; then the highest-priority matching rule wins, with ``deny``
beating ``allow`` at equal priority; :attr:`Policy.default_effect` decides when
nothing matches (``allow`` by default — the open, back-compatible posture).

Real-world-action rules (Wave 4 assurance §50)
----------------------------------------------

The same :class:`Policy` also gates a **deployed agent's real-world actions** —
a spend, an outbound domain, or any time-scoped tool call — through the SAME
priority / deny-wins / :attr:`~Policy.default_effect` machinery and the SAME
:class:`Verdict` / :class:`PolicyDenied` receipt shape the steer path uses. The
unit is an :class:`Action` (as a :class:`~lab.heddle.runs.commands.Command` is
the unit of the steer path); the rule kinds are :class:`SpendCapRule`,
:class:`DomainAllowlistRule`, and :class:`TimeWindowRule`, evaluated by
:meth:`Policy.check_action` / :meth:`Policy.assert_action_authorized`. Each rule
is self-contained and fail-closed: it emits an explicit ``allow`` verdict when
its constraint is satisfied and an explicit ``deny`` when it is violated, so an
out-of-bounds action is refused regardless of ``default_effect``. These rules
*compose* the existing platform primitives rather than duplicate them: the
per-day spend cap reads the ADR-026 ledger (:mod:`lab.platform.spend`) via an
injected :class:`SpendLedger`, and the domain allowlist reuses the squid
``dstdomain`` subdomain semantics of :mod:`lab.platform.egress_policy`.
"""

from __future__ import annotations

import hmac
import logging
import os
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal, Protocol

from lab.heddle.runs.commands import Command, CommandKind
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    import typer

_log = logging.getLogger(__name__)

#: Explicit, LOGGED research escape from the fail-secure command-plane posture.
#: Set to ``1``/``true``/``yes`` to run an intentionally insecure control plane
#: (a lab experiment on a private host); every run under it is logged loudly.
INSECURE_OVERRIDE_ENV = "HEDDLE_ALLOW_INSECURE_CONTROL"

#: Command kinds that mutate a run (directly or via worker-side effects) —
#: these require the control token when one is configured. ``query`` is the
#: only read-only verb on the command channel.
CONTROL_KINDS: frozenset[CommandKind] = frozenset(
    k for k in CommandKind if k is not CommandKind.QUERY
)

#: Read-only command kinds — gated by the observe token (control implies it).
OBSERVE_KINDS: frozenset[CommandKind] = frozenset({CommandKind.QUERY})

#: Env var naming a JSON policy file to load as the active policy.
POLICY_FILE_ENV = "HEDDLE_POLICY_FILE"

Effect = Literal["allow", "deny"]


class PolicyDenied(Exception):
    """Raised when a command (or an observe call) fails the policy gate."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class InsecureControlPlane(Exception):
    """A production command plane refused to start on an insecure posture (HEDDLE-02)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class _SecureBus(Protocol):
    """The transport-security surface :func:`assert_secure_command_bus` needs."""

    def is_secure_transport(self) -> bool: ...


def _insecure_override() -> bool:
    return os.environ.get(INSECURE_OVERRIDE_ENV, "").strip().lower() in {"1", "true", "yes"}


def command_ingress_secure(policy: Policy) -> tuple[bool, str]:
    """Whether ``policy`` *locks* the command channel (HEDDLE-02).

    A locked policy requires either an Ed25519 signature or a control token for
    every steering command, so a raw publish onto ``heddle:commands:<run_id>``
    is inert at the handler. The open :func:`default_policy` is *not* locked —
    it is the back-compatible posture, safe only behind a loopback/AUTH bus.
    """
    if policy.require_signature:
        return True, "signature-required"
    if policy.control_token is not None:
        return True, "control-token-required"
    return False, "open policy (no signature, no control token)"


def assert_secure_command_bus(bus: _SecureBus, *, context: str = "command plane") -> None:
    """Fail closed unless the command ``bus`` is loopback/AUTH (ADR-064 F1, HEDDLE-02).

    The load-bearing deployment invariant: a production command drain must not
    run against a non-loopback, password-less Valkey, where anyone who can reach
    the port can ``XADD`` steering. Raises :class:`InsecureControlPlane` unless
    the transport is secure OR :data:`INSECURE_OVERRIDE_ENV` is set (which is
    honored but logged at WARNING). In-process/injected buses (tests) are
    trusted transport and always pass.
    """
    if bus.is_secure_transport():
        return
    if _insecure_override():
        _log.warning(
            "%s running on an INSECURE command bus (non-loopback, password-less) — "
            "permitted only because %s is set; anyone who can reach the Valkey port "
            "can inject steering commands.",
            context,
            INSECURE_OVERRIDE_ENV,
        )
        return
    raise InsecureControlPlane(
        f"{context}: the command bus is neither loopback-bound nor AUTH-protected "
        f"(ADR-064 F1). Bind Valkey to loopback, set LAB_VALKEY_PASSWORD, or set "
        f"{INSECURE_OVERRIDE_ENV}=1 to accept the risk on a private host."
    )


class PolicyRule(BaseModel):
    """One declarative allow/deny rule over command source x kind.

    ``sources`` / ``kinds`` of ``None`` match anything; otherwise membership.
    ``priority`` orders rules (higher wins); at equal priority ``deny`` beats
    ``allow``. ``reason`` is surfaced verbatim in verdicts / audit facts.
    """

    model_config = ConfigDict(frozen=True)

    effect: Effect
    sources: tuple[str, ...] | None = None
    kinds: tuple[CommandKind, ...] | None = None
    priority: int = 0
    reason: str = ""

    def matches(self, cmd: Command) -> bool:
        """Whether this rule applies to ``cmd`` (source AND kind both match)."""
        if self.sources is not None and cmd.source not in self.sources:
            return False
        return not (self.kinds is not None and cmd.kind not in self.kinds)

    def describe(self) -> str:
        """Human-readable one-liner for verdicts when ``reason`` is empty."""
        srcs = ",".join(self.sources) if self.sources is not None else "*"
        kinds = ",".join(k.value for k in self.kinds) if self.kinds is not None else "*"
        return f"{self.effect} source={srcs} kind={kinds} (priority {self.priority})"


# --------------------------------------------------------------------------- #
# Real-world-action gating (Wave 4 assurance §50) — the same engine, a new unit
# --------------------------------------------------------------------------- #


class Action(BaseModel):
    """A real-world action a deployed agent proposes to take.

    The action-rule unit, mirroring how :class:`~lab.heddle.runs.commands.Command`
    is the steer-rule unit. ``domain`` drives :class:`DomainAllowlistRule`;
    ``cost_usd`` (+ ``tier`` for the ADR-026 ledger) drives :class:`SpendCapRule`;
    ``at`` (default: now) drives :class:`TimeWindowRule`. ``actor`` scopes any of
    them. ``kind`` is a free-form label (``"spend"``, ``"http"``, a tool name)
    surfaced in verdicts; it never gates on its own.
    """

    model_config = ConfigDict(frozen=True)

    actor: str = ""
    kind: str = ""
    domain: str | None = None
    cost_usd: float | None = None
    tier: int = 1
    at: datetime | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    @property
    def when(self) -> datetime:
        """The action's effective time (``at`` or now, in UTC) for windowing."""
        moment = self.at or datetime.now(UTC)
        return moment.astimezone(UTC) if moment.tzinfo is not None else moment.replace(tzinfo=UTC)

    @classmethod
    def spend(cls, actor: str, cost_usd: float, *, tier: int = 1, **kw: Any) -> Action:
        """A would-be spend action (checked against :class:`SpendCapRule`)."""
        return cls(actor=actor, kind="spend", cost_usd=cost_usd, tier=tier, **kw)

    @classmethod
    def outbound(cls, actor: str, domain: str, **kw: Any) -> Action:
        """A would-be outbound-network action (checked against a domain allowlist)."""
        return cls(actor=actor, kind=kw.pop("kind", "http"), domain=domain, **kw)


class SpendLedger(Protocol):
    """The already-spent oracle a per-day :class:`SpendCapRule` composes.

    Keeps the engine DB-free: the rule asks the ledger how much an actor has
    already spent, it does not run SQL. :func:`adr026_spend_ledger` is the real
    adapter over :mod:`lab.platform.spend` (ADR-026) — no ledger is reimplemented
    here. Tests inject an in-memory fake.
    """

    def spent_usd(self, *, actor: str, tier: int) -> float: ...


class _Adr026SpendLedger:
    """Real :class:`SpendLedger` composing the ADR-026 ledger (``actor_spend``)."""

    def spent_usd(self, *, actor: str, tier: int) -> float:
        from lab.platform.spend import Tier, get_spent_micros

        clamped: Tier = 0 if tier <= 0 else 2 if tier >= 2 else 1
        return get_spent_micros(actor=actor, tier=clamped) / 1_000_000


def adr026_spend_ledger() -> SpendLedger:
    """The production :class:`SpendLedger`: the ADR-026 spend ledger, composed."""
    return _Adr026SpendLedger()


class SpendCapRule(BaseModel):
    """Deny an action whose spend would breach a cap (fail-closed).

    ``scope="per_action"`` caps a single action's ``cost_usd``. ``scope="per_day"``
    caps the actor's *cumulative* daily spend and therefore composes the ADR-026
    ledger via the :class:`SpendLedger` passed to :meth:`Policy.check_action`:
    ``already_spent + cost_usd > cap_usd`` denies. A per-day rule with **no**
    ledger available fails closed (denies) — an unverifiable cap never permits a
    spend. ``tier`` selects the ADR-026 spend tier read from the ledger.
    """

    model_config = ConfigDict(frozen=True)

    kind: Literal["spend_cap"] = "spend_cap"
    cap_usd: float
    scope: Literal["per_action", "per_day"] = "per_action"
    tier: int = 1
    actors: tuple[str, ...] | None = None
    priority: int = 0
    reason: str = ""

    def describe(self) -> str:
        who = ",".join(self.actors) if self.actors is not None else "*"
        return (
            f"spend_cap {self.scope} <= ${self.cap_usd:.6f} actor={who} (priority {self.priority})"
        )

    def evaluate(self, action: Action, *, ledger: SpendLedger | None) -> Verdict | None:
        if action.cost_usd is None:
            return None
        if self.actors is not None and action.actor not in self.actors:
            return None
        if self.scope == "per_action":
            over = action.cost_usd > self.cap_usd
            reason = self.reason or (
                f"spend ${action.cost_usd:.6f} exceeds per-action cap ${self.cap_usd:.6f}"
            )
            return Verdict(allowed=not over, reason="" if not over else reason, rule=self)
        # per_day — compose the ADR-026 ledger (fail-closed when absent).
        if ledger is None:
            return Verdict(
                allowed=False,
                reason=self.reason
                or "per-day spend cap unverifiable (no ledger available); refusing (fail-closed)",
                rule=self,
            )
        spent = ledger.spent_usd(actor=action.actor, tier=self.tier)
        over = spent + action.cost_usd > self.cap_usd
        reason = self.reason or (
            f"per-day spend cap ${self.cap_usd:.6f} would be exceeded: "
            f"already ${spent:.6f} + ${action.cost_usd:.6f}"
        )
        return Verdict(allowed=not over, reason="" if not over else reason, rule=self)


class DomainAllowlistRule(BaseModel):
    """Allow an outbound action only to an allowlisted domain (deny-by-default).

    Reuses the squid ``dstdomain`` subdomain semantics of
    :mod:`lab.platform.egress_policy` (a leading-dot entry matches the domain and
    every subdomain; a bare entry matches that host exactly), so this policy and
    the running egress proxy agree on what "on the allowlist" means. An action
    whose ``domain`` is on the list is allowed; any other domain is denied.
    """

    model_config = ConfigDict(frozen=True)

    kind: Literal["domain_allowlist"] = "domain_allowlist"
    allowed_domains: tuple[str, ...] = ()
    actors: tuple[str, ...] | None = None
    priority: int = 0
    reason: str = ""

    def describe(self) -> str:
        who = ",".join(self.actors) if self.actors is not None else "*"
        return f"domain_allowlist {len(self.allowed_domains)} hosts actor={who} (priority {self.priority})"

    def evaluate(self, action: Action, *, ledger: SpendLedger | None) -> Verdict | None:
        if action.domain is None:
            return None
        if self.actors is not None and action.actor not in self.actors:
            return None
        from lab.platform.egress_policy import EgressPolicy
        from lab.platform.egress_policy import evaluate as _egress_evaluate

        ep = EgressPolicy(
            agent_id=action.actor or "action", default="deny", allowed_hosts=self.allowed_domains
        )
        decision = _egress_evaluate(ep, action.domain)
        if decision.allowed:
            return Verdict(allowed=True, reason="", rule=self)
        return Verdict(
            allowed=False,
            reason=self.reason
            or f"domain {action.domain!r} is not on the allowlist (deny-by-default)",
            rule=self,
        )


class TimeWindowRule(BaseModel):
    """Allow an action only inside a UTC time window (fail-closed outside it).

    The window is ``[start_hour, end_hour)`` in UTC; ``start_hour > end_hour``
    wraps past midnight (e.g. ``22..6`` = 22:00-06:00). ``days`` (weekday ints,
    ``0``=Mon .. ``6``=Sun; ``None`` = any day) further restricts it. An action
    inside the window is allowed; outside it is denied.
    """

    model_config = ConfigDict(frozen=True)

    kind: Literal["time_window"] = "time_window"
    start_hour: int = Field(ge=0, le=23)
    end_hour: int = Field(ge=0, le=24)
    days: tuple[int, ...] | None = None
    actors: tuple[str, ...] | None = None
    priority: int = 0
    reason: str = ""

    def describe(self) -> str:
        who = ",".join(self.actors) if self.actors is not None else "*"
        days = "any" if self.days is None else ",".join(str(d) for d in self.days)
        return (
            f"time_window {self.start_hour:02d}:00-{self.end_hour:02d}:00 UTC "
            f"days={days} actor={who} (priority {self.priority})"
        )

    def _in_window(self, moment: datetime) -> bool:
        if self.days is not None and moment.weekday() not in self.days:
            return False
        hour = moment.hour
        if self.start_hour <= self.end_hour:
            return self.start_hour <= hour < self.end_hour
        return hour >= self.start_hour or hour < self.end_hour  # wraps past midnight

    def evaluate(self, action: Action, *, ledger: SpendLedger | None) -> Verdict | None:
        if self.actors is not None and action.actor not in self.actors:
            return None
        inside = self._in_window(action.when)
        return Verdict(
            allowed=inside,
            reason=""
            if inside
            else (
                self.reason or f"action at {action.when.isoformat()} is outside the allowed window"
            ),
            rule=self,
        )


#: The discriminated union of real-world-action rule kinds (keyed on ``kind``).
ActionRule = Annotated[
    SpendCapRule | DomainAllowlistRule | TimeWindowRule,
    Field(discriminator="kind"),
]


class Verdict(BaseModel):
    """The outcome of a policy check — carried into receipts and audit facts.

    ``rule`` is the matching rule, whichever plane it came from: a
    :class:`PolicyRule` (steer command) or one of the real-world-action rule
    kinds. The receipt shape (:meth:`as_dict`) is identical either way.
    """

    model_config = ConfigDict(frozen=True)

    allowed: bool
    reason: str = ""
    rule: PolicyRule | SpendCapRule | DomainAllowlistRule | TimeWindowRule | None = None

    def as_dict(self) -> dict[str, Any]:
        """JSON-friendly view for control-surface receipts."""
        return {
            "allowed": self.allowed,
            "reason": self.reason,
            "rule": None if self.rule is None else self.rule.describe(),
        }


_ALLOW = Verdict(allowed=True, reason="")


def _resolve_scored(
    scored: list[tuple[int, Verdict]],
    *,
    default_effect: Effect,
    no_match_reason: str,
) -> Verdict:
    """Pick the winning verdict: highest priority, ``deny`` beating ``allow`` at a
    tie; fall to ``default_effect`` when nothing scored. Shared by the steer gate
    (:meth:`Policy.check`) and the real-world-action gate
    (:meth:`Policy.check_action`) so both planes resolve identically."""
    best: tuple[tuple[int, bool], Verdict] | None = None
    for priority, verdict in scored:
        key = (priority, not verdict.allowed)  # deny wins at equal priority
        if best is None or key > best[0]:
            best = (key, verdict)
    if best is not None:
        return best[1]
    if default_effect == "allow":
        return _ALLOW
    return Verdict(allowed=False, reason=no_match_reason)


class Policy(BaseModel):
    """A declarative policy over the steering command gate.

    - ``control_token`` — when set, every mutating command must present a
      matching ``control_token`` in its payload (unless its source is in
      ``token_exempt_sources``, e.g. the local human TUI).
    - ``observe_token`` — when set, observation (surface reads + ``query``)
      must present it; the control token also satisfies it.
    - ``rules`` — per-source/per-kind allow/deny with priority.
    - ``default_effect`` — verdict when no rule matches (default ``allow``).
    - ``require_signature`` — when ``True``, the run only accepts commands
      carrying a valid Ed25519 signature from a trusted signer. Enforced by
      the :class:`~heddle.commands.CommandHandler` (which needs a
      :class:`~heddle.signing.TrustStore`) BEFORE this policy's own check runs —
      so even a command ``XADD``-ed straight onto ``heddle:commands:<run_id>``
      is verified at the drain. ``False`` (the default) keeps the historical
      unsigned loopback behavior byte-for-byte.
    """

    model_config = ConfigDict(frozen=True)

    control_token: str | None = None
    observe_token: str | None = None
    token_exempt_sources: tuple[str, ...] = ()
    rules: tuple[PolicyRule, ...] = ()
    action_rules: tuple[ActionRule, ...] = ()
    default_effect: Effect = "allow"
    require_signature: bool = False

    # --- the command gate (runs inside the handler, downstream of injection) - #

    def check(self, cmd: Command) -> Verdict:
        """Evaluate ``cmd``: token gate first (absolute), then rules, then default."""
        token_verdict = self._check_token(cmd)
        if not token_verdict.allowed:
            return token_verdict
        scored: list[tuple[int, Verdict]] = []
        for rule in self.rules:
            if not rule.matches(cmd):
                continue
            allowed = rule.effect == "allow"
            reason = "" if allowed else (rule.reason or rule.describe())
            scored.append((rule.priority, Verdict(allowed=allowed, reason=reason, rule=rule)))
        return _resolve_scored(
            scored,
            default_effect=self.default_effect,
            no_match_reason=(
                f"denied by default policy (no rule matches {cmd.kind.value} from {cmd.source})"
            ),
        )

    def assert_authorized(self, cmd: Command) -> None:
        """Raise :class:`PolicyDenied` unless ``cmd`` passes :meth:`check`.

        This is the gate the :class:`~heddle.commands.CommandHandler` runs for
        every drained command — downstream of injection by construction.
        """
        verdict = self.check(cmd)
        if not verdict.allowed:
            raise PolicyDenied(verdict.reason)

    # --- the real-world-action gate (Wave 4 assurance §50) ------------------- #

    def check_action(self, action: Action, *, ledger: SpendLedger | None = None) -> Verdict:
        """Evaluate a deployed agent's ``action`` against the action rules.

        Same shape as :meth:`check`: each applicable rule scores a verdict, the
        highest-priority one wins (``deny`` beating ``allow`` at a tie), and
        :attr:`default_effect` decides when no action rule applies. ``ledger``
        (default: none) is handed to per-day :class:`SpendCapRule`\\ s so they can
        compose the ADR-026 spend ledger; pass :func:`adr026_spend_ledger` in
        production or an in-memory fake in tests. Fail-closed: a per-day spend
        rule with no ledger denies.
        """
        scored: list[tuple[int, Verdict]] = []
        for rule in self.action_rules:
            verdict = rule.evaluate(action, ledger=ledger)
            if verdict is not None:
                scored.append((rule.priority, verdict))
        return _resolve_scored(
            scored,
            default_effect=self.default_effect,
            no_match_reason=(
                f"denied by default policy (no action rule matches "
                f"{action.kind or 'action'} from {action.actor or '?'})"
            ),
        )

    def assert_action_authorized(
        self, action: Action, *, ledger: SpendLedger | None = None
    ) -> None:
        """Raise :class:`PolicyDenied` unless ``action`` passes :meth:`check_action`.

        The action-plane analogue of :meth:`assert_authorized` — the gate a
        deployed agent's tool/spend/egress chokepoint calls before acting.
        """
        verdict = self.check_action(action, ledger=ledger)
        if not verdict.allowed:
            raise PolicyDenied(verdict.reason)

    def _check_token(self, cmd: Command) -> Verdict:
        if cmd.source in self.token_exempt_sources:
            return _ALLOW
        presented = str(cmd.payload.get("control_token") or "")
        if (
            cmd.kind in CONTROL_KINDS
            and self.control_token is not None
            and not _token_ok(presented, self.control_token)
        ):
            return Verdict(
                allowed=False,
                reason=f"control token required to steer ({cmd.kind.value})"
                if not presented
                else "control token invalid",
            )
        if cmd.kind in OBSERVE_KINDS:
            observed = str(cmd.payload.get("observe_token") or "") or presented
            return self.check_observe(observed or None)
        return _ALLOW

    # --- the observe gate (runs at the control surface's read tools) --------- #

    def check_observe(self, presented: str | None) -> Verdict:
        """Whether ``presented`` grants observation. Control token implies it."""
        if self.observe_token is None:
            return _ALLOW
        token = presented or ""
        if _token_ok(token, self.observe_token):
            return _ALLOW
        if self.control_token is not None and _token_ok(token, self.control_token):
            return _ALLOW
        return Verdict(
            allowed=False,
            reason="observe token required" if not presented else "observe token invalid",
        )

    def assert_observe(self, presented: str | None) -> None:
        """Raise :class:`PolicyDenied` unless ``presented`` grants observation."""
        verdict = self.check_observe(presented)
        if not verdict.allowed:
            raise PolicyDenied(verdict.reason)

    # --- introspection -------------------------------------------------------- #

    def redacted_dump(self) -> dict[str, Any]:
        """A JSON-friendly dump with token *values* masked (presence kept)."""
        data = self.model_dump(mode="json")
        for key in ("control_token", "observe_token"):
            if data.get(key):
                data[key] = "***"
        return data


def _token_ok(presented: str, expected: str) -> bool:
    return hmac.compare_digest(presented.encode("utf-8"), expected.encode("utf-8"))


# --------------------------------------------------------------------------- #
# Construction helpers
# --------------------------------------------------------------------------- #


def default_policy() -> Policy:
    """The open, back-compatible policy: no tokens, no rules, default-allow.

    Every pre-Slice-6 behavior is preserved under it — the handler consults it
    and it always says yes, so the confirmation gate remains the only check.
    """
    return Policy()


def controller_locked_policy(control_token: str, *, observe_token: str | None = None) -> Policy:
    """The observe/control split, ready-made: humans steer freely; a controller
    may observe (optionally with ``observe_token``) but must present
    ``control_token`` to steer."""
    return Policy(
        control_token=control_token,
        observe_token=observe_token,
        token_exempt_sources=("human",),
    )


def action_policy(
    *,
    action_rules: tuple[ActionRule, ...] = (),
    default_effect: Effect = "deny",
    control_token: str | None = None,
) -> Policy:
    """A real-world-action policy (Wave 4 §50), fail-closed by default.

    Convenience over the raw :class:`Policy` constructor for the deployed-agent
    case: bundles action rules with a ``deny`` default (the fail-closed posture
    for real-world actions — nothing an unmatched action can slip through),
    optionally behind a control token. The verdict/receipt shape is identical to
    the steer path; only the unit (:class:`Action`) and rule kinds differ.
    """
    return Policy(
        action_rules=action_rules,
        default_effect=default_effect,
        control_token=control_token,
    )


def load_policy(path: str) -> Policy:
    """Load a :class:`Policy` from a JSON file (pydantic-validated)."""
    with open(path, encoding="utf-8") as fh:
        return Policy.model_validate_json(fh.read())


def active_policy() -> tuple[Policy, str]:
    """The process-wide active policy + where it came from.

    ``$HEDDLE_POLICY_FILE`` names a JSON policy file; absent that, the open
    :func:`default_policy` applies. Returns ``(policy, source_description)``.
    """
    path = os.environ.get(POLICY_FILE_ENV, "").strip()
    if path:
        return load_policy(path), path
    return default_policy(), "built-in default (open; set $HEDDLE_POLICY_FILE to override)"


# --------------------------------------------------------------------------- #
# CLI — `heddle policy show` (wired by cli.py calling register(app))
# --------------------------------------------------------------------------- #


def register(app: typer.Typer) -> None:
    """Attach the ``heddle policy`` sub-commands to ``app`` (call from cli.py)."""
    import json

    import typer as _typer

    policy_app = _typer.Typer(no_args_is_help=True, help="Inspect the steering policy.")

    @policy_app.command("show")
    def show(
        file: str = _typer.Option(
            "", "--file", "-f", help=f"Policy JSON file (default: ${POLICY_FILE_ENV} or built-in)."
        ),
    ) -> None:
        """Show the active policy (token values redacted)."""
        if file:
            pol, source = load_policy(file), file
        else:
            pol, source = active_policy()
        _typer.echo(f"# source: {source}")
        _typer.echo(json.dumps(pol.redacted_dump(), indent=2))

    app.add_typer(policy_app, name="policy")
