"""The ``agent-system-bundle/1`` manifest: model, content-addressed digest, validation.

Design (ADR-079):

* The manifest is **immutable** (frozen) and **content-addressed** — its identity is the
  sha256 over its canonical JSON (sorted keys, tight separators) computed over every field
  *except* ``digest`` itself. Same bindings ⇒ same digest; any byte difference ⇒ a new
  Bundle.
* **Lifecycle state lives outside the manifest.** Certifying or deploying a Bundle must not
  change its digest, so "certified?/deployed?/retired?" belong in a separate registry keyed
  by digest (follow-on work). The manifest carries only inputs and bindings.
* The manifest can *carry* an evaluation certificate reference but cannot *assert*
  deployability — clearing :meth:`AgentSystemBundle.deployability_blockers` is necessary,
  not sufficient; the registry authorizes an actual deploy (charter §5).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

#: Schema identifier — bumped on any breaking manifest change.
BUNDLE_SCHEMA = "agent-system-bundle/1"

#: Reversibility of a tool's effects — load-bearing for the policy engine (ADR-079 §3).
Reversibility = Literal["reversible", "compensable", "irreversible"]

#: The privacy class of data a route may carry off-box (charter §5 route policy).
PrivacyClass = Literal["local-only", "private-cloud-ok", "public-ok"]

#: How a certificate's evidence sits on the trust ladder (ADR-008).
TrustLevel = Literal["raw", "valid", "reliable", "verified"]


class BundleValidationError(ValueError):
    """A Bundle failed structural or content validation."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class BodyRef(_Frozen):
    """The executable body this Bundle deploys (a registered ``lab.bodies.*`` name).

    ``version`` is best-effort provenance, resolved from the registry when known — the
    same posture :mod:`lab.heddle.runs.bundle` takes for agent versions.
    """

    name: str
    version: str | None = None


class Route(_Frozen):
    """One authorized sub-call route: which model answers ``name`` at which tier."""

    name: str
    model: str
    tier: str = "local"


class ModelPolicy(_Frozen):
    """The Bundle's model + route policy (ADR-018 inference plane, ADR-026 authority)."""

    default: str
    routes: tuple[Route, ...] = ()
    privacy_class: PrivacyClass = "local-only"


class ContainerRef(_Frozen):
    """The ADR-039 container the body runs in.

    ``spec`` is the ``conf/agents/<spec>.yaml`` path; ``image_digest`` is filled once the
    image is built (``None`` before build). A Bundle with a tool surface must carry a
    ``spec`` (ADR-039 tie, enforced in :meth:`AgentSystemBundle.validate`).
    """

    spec: str | None = None
    image_digest: str | None = None


class EgressPolicy(_Frozen):
    """The Bundle's declared egress allowlist — first-class in its identity.

    Deny-by-default (Wave 4, roadmap §54): a Bundle names exactly which off-box
    hosts its agent may reach; the runtime enforces it at the container network
    layer (the ``lab-egress-internal`` internal net + the ``lab-web-egress``
    per-agent proxy — see :mod:`lab.platform.egress_policy`). Because this field
    is part of the content-addressed manifest, changing the allowlist mints a
    new Bundle: an agent cannot silently widen its reach.

    ``allowed_hosts`` are DNS hostnames (a leading dot matches subdomains, squid
    ``dstdomain`` semantics). On-bridge service names the body always needs
    (``lab-litellm``, ``lab-pg``, ...) are contained by the internal network and
    need not be listed here — this list is the *off-box* allowlist.
    """

    default: Literal["deny", "allow"] = "deny"
    allowed_hosts: tuple[str, ...] = ()


class ToolGrant(_Frozen):
    """One tool the body may call, with the metadata the policy engine needs.

    ``reversibility`` is the field OpenClaw has no concept of — it lets the control plane
    gate irreversible actions (send money, delete) differently from reversible ones.
    """

    name: str
    scopes: tuple[str, ...] = ()
    reversibility: Reversibility = "reversible"
    cost_class: str = "free"


class KnowledgeBaseRef(_Frozen):
    """An optional body-scoped knowledge base (charter: PLANNED).

    Nullable everywhere today so the contract is stable when Bundle-owned KBs land; a
    present ``digest`` content-addresses a sealed LanceDB build.
    """

    name: str
    digest: str | None = None
    build_recipe: str | None = None


class Certificate(_Frozen):
    """Evaluation certificate reference (ADR-009 scoreboard + ADR-008 trust).

    ``real_drive`` is the EXP-019-class real-application drive link the charter §5
    ``deployable`` bar requires — its absence is a deployability blocker, not a validation
    error (an uncertified Bundle may still be declared and developed).
    """

    scoreboard_row: str
    trust_level: TrustLevel
    eval_suite: str
    verdict: str
    mlflow_run: str | None = None
    real_drive: str | None = None


class CompositionRef(_Frozen):
    """For a composed Bundle: the constituent Bundle digests and their topology."""

    members: tuple[str, ...]
    topology: str


class Expiry(_Frozen):
    """When the Bundle expires / must be re-certified."""

    expires_at: datetime | None = None
    recertify_after: str | None = None


def _canonical_bytes(payload: dict[str, object]) -> bytes:
    """RFC-8785-style canonical JSON: sorted keys, tight separators, UTF-8."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")


def compute_digest(bundle: AgentSystemBundle) -> str:
    """The content address of ``bundle`` — ``sha256:<hex>`` over its canonical JSON.

    The ``digest`` field is excluded from the hash so a sealed Bundle's digest is stable
    (hashing something that contains its own hash is not well-defined).
    """
    payload = bundle.model_dump(mode="json", by_alias=True, exclude={"digest"})
    return "sha256:" + hashlib.sha256(_canonical_bytes(payload)).hexdigest()


class AgentSystemBundle(_Frozen):
    """The ``agent-system-bundle/1`` manifest (ADR-079).

    Construct with :meth:`declare` (computes and seals the digest), then
    :meth:`check` the result. Load an existing manifest with :meth:`from_json` /
    :meth:`from_file` — both re-verify the digest.
    """

    # ``schema`` is the on-disk key; the Python attribute is ``schema_id`` so it does not
    # shadow pydantic's deprecated BaseModel.schema.
    schema_id: str = Field(default=BUNDLE_SCHEMA, alias="schema")
    name: str
    version: int
    created_at: datetime
    body: BodyRef
    model: ModelPolicy
    container: ContainerRef = ContainerRef()
    egress: EgressPolicy = EgressPolicy()
    rollback_from: str | None = Field(default=None, alias="rollback")
    expiry: Expiry = Expiry()
    tools: tuple[ToolGrant, ...] = ()
    knowledge_base: KnowledgeBaseRef | None = None
    certificate: Certificate | None = None
    composition: CompositionRef | None = None
    #: The content address, filled by :meth:`declare` / :meth:`seal`.
    digest: str | None = None

    # No populate_by_name: aliased fields (schema, rollback) are set by their alias, which
    # keeps mypy's pydantic plugin and pyright agreeing on the constructor signature.
    model_config = ConfigDict(frozen=True, extra="forbid")

    # ----- construction ---------------------------------------------------- #

    def seal(self) -> AgentSystemBundle:
        """Return a copy with ``digest`` set to this manifest's content address."""
        return self.model_copy(update={"digest": compute_digest(self)})

    @property
    def address(self) -> str:
        """The sealed content address as a plain ``str`` (raises if unsealed).

        ``digest`` is typed ``str | None`` because an unsealed manifest has none; this
        accessor is the narrowed form to pass wherever a ``str`` digest is required.
        """
        if self.digest is None:
            raise BundleValidationError("Bundle is unsealed — call seal() before using its address")
        return self.digest

    @classmethod
    def declare(cls, **fields: Any) -> AgentSystemBundle:
        """Build a Bundle from ``fields`` and seal its digest in one step."""
        return cls(**fields).seal()

    # ----- serialization --------------------------------------------------- #

    def to_json(self) -> str:
        """Canonical-key JSON (on-disk aliases, indented, deterministic ordering)."""
        payload = self.model_dump(mode="json", by_alias=True)
        return json.dumps(payload, indent=2, sort_keys=True)

    def to_file(self, path: Path | str) -> Path:
        out = Path(path).expanduser()
        out.write_text(self.to_json() + "\n", encoding="utf-8")
        return out

    @classmethod
    def from_json(cls, raw: str) -> AgentSystemBundle:
        """Parse + digest-verify a manifest. Raises :class:`BundleValidationError`."""
        try:
            bundle = cls.model_validate_json(raw)
        except ValueError as exc:
            raise BundleValidationError(f"invalid agent-system-bundle manifest: {exc}") from exc
        bundle.verify_digest()
        return bundle

    @classmethod
    def from_file(cls, path: Path | str) -> AgentSystemBundle:
        p = Path(path).expanduser()
        if not p.exists():
            raise BundleValidationError(f"no such Bundle manifest: {p}")
        return cls.from_json(p.read_text(encoding="utf-8"))

    # ----- validation ------------------------------------------------------ #

    def verify_digest(self) -> None:
        """Recompute the content address and confirm it matches ``digest``.

        Raises if the manifest is unsealed (``digest is None``) or was modified after
        sealing — the same tamper-evidence gate the replay bundle applies to its log.
        """
        if self.digest is None:
            raise BundleValidationError("Bundle is unsealed (digest is None) — call seal()")
        actual = compute_digest(self)
        if actual != self.digest:
            raise BundleValidationError(
                f"digest mismatch: manifest says {self.digest[:19]}…, "
                f"content is {actual[:19]}… — the manifest was modified after sealing"
            )

    def check(self, *, spec_root: Path | str | None = None) -> None:
        """Structural validation. Raises :class:`BundleValidationError` on the first fault.

        Enforces (ADR-079 §4):

        * schema is ``agent-system-bundle/1``;
        * the digest verifies;
        * **ADR-039 tie** — a Bundle with a tool surface must carry a container spec, and
          the spec file must exist (resolved under ``spec_root`` when the path is relative);
        * a composed Bundle's members are ``sha256:``-form digests.

        Deployability is *not* checked here — see :meth:`deployability_blockers`.
        """
        if self.schema_id != BUNDLE_SCHEMA:
            raise BundleValidationError(
                f"unknown schema {self.schema_id!r} (this heddle speaks {BUNDLE_SCHEMA!r})"
            )
        self.verify_digest()

        if self.tools:
            if not self.container.spec:
                raise BundleValidationError(
                    f"Bundle {self.name!r} grants {len(self.tools)} tool(s) but declares no "
                    "container.spec — a tool surface must be containerized (ADR-039)"
                )
            spec_path = Path(self.container.spec)
            if spec_root is not None and not spec_path.is_absolute():
                spec_path = Path(spec_root).expanduser() / spec_path
            if not spec_path.exists():
                raise BundleValidationError(
                    f"container spec {self.container.spec!r} does not exist "
                    f"(looked at {spec_path}) — ADR-039 requires a declared, present spec"
                )

        if self.composition is not None:
            for member in self.composition.members:
                if not member.startswith("sha256:"):
                    raise BundleValidationError(
                        f"composition member {member!r} is not a sha256: digest"
                    )

        kb = self.knowledge_base
        if kb is not None and kb.digest is not None and not kb.digest.startswith("sha256:"):
            raise BundleValidationError(
                f"knowledge_base {kb.name!r} digest {kb.digest!r} is not a sha256: content "
                "address — a sealed KB must be referenced by its content digest"
            )

        self._check_egress(spec_root=spec_root)

    def _check_egress(self, *, spec_root: Path | str | None = None) -> None:
        """Tie the declared egress allowlist to a real enforcement surface (F2).

        Enforcement derives from the container *spec*; identity is the *manifest*.
        A one-directional (subset) tie is a hole: declare narrow, enforce wide —
        the content-addressed "can't silently widen reach" guarantee is defeated
        (the mirror of the R4 tool-surface hole). So the tie is an **equality**:

        * ``egress.default`` is ``deny`` when off-box hosts are declared — an
          ``allow``-default egress list is contradictory (it grants everything);
        * the container spec's *off-box* ``allowed_hosts`` must EQUAL the Bundle's
          declared off-box egress — neither wider (spec enforces more than the
          manifest admits) nor narrower (manifest claims unenforced reach);
        * the spec must enforce deny-by-default (``network.default: deny`` + a
          verifiably-internal ``podman_network``).

        Because enforcement lives in the spec, the equality is checked whenever a
        spec file is present — not only when the manifest happens to declare
        hosts — which is what closes the declare-narrow / enforce-wide case.
        """
        from lab.platform.egress_policy import (
            normalize_external_hosts,
            spec_enforces_egress_deny,
        )

        declared = normalize_external_hosts(self.egress.allowed_hosts)
        if self.egress.default == "allow" and declared:
            raise BundleValidationError(
                f"Bundle {self.name!r} egress.default is 'allow' but names off-box hosts "
                f"{sorted(declared)!r} — an allow-default list is contradictory; use 'deny'"
            )

        spec_path: Path | None = None
        if self.container.spec:
            spec_path = Path(self.container.spec)
            if spec_root is not None and not spec_path.is_absolute():
                spec_path = Path(spec_root).expanduser() / spec_path

        if not declared and (spec_path is None or not spec_path.exists()):
            # Nothing declared and no spec to compare against — nothing to widen.
            return

        if declared and spec_path is None:
            raise BundleValidationError(
                f"Bundle {self.name!r} declares off-box egress hosts {sorted(declared)!r} but "
                "no container.spec — there is no network layer to enforce the allowlist on"
            )
        assert spec_path is not None
        if not spec_path.exists():
            raise BundleValidationError(
                f"container spec {self.container.spec!r} does not exist (looked at "
                f"{spec_path}) — cannot verify egress enforcement"
            )

        from lab.platform.container_spec import ContainerSpecError, load_spec

        try:
            spec = load_spec(spec_path)
        except (ContainerSpecError, ValueError) as exc:
            # A malformed spec cannot enforce anything at runtime (container_runner
            # rejects it), so there is no enforce-wide risk. But if the manifest
            # DECLARES off-box egress, we cannot verify it against an unparseable
            # spec — refuse. Nothing declared ⇒ nothing to widen ⇒ tolerate.
            if declared:
                raise BundleValidationError(
                    f"Bundle {self.name!r} declares egress {sorted(declared)!r} but its container "
                    f"spec {self.container.spec!r} is unparseable ({exc}) — cannot verify egress"
                ) from exc
            return
        enforced = normalize_external_hosts(spec.allowed_hosts)

        # If either side names off-box hosts, the spec must actually enforce deny.
        if (declared or enforced) and not spec_enforces_egress_deny(spec):
            raise BundleValidationError(
                f"Bundle {self.name!r} / spec {self.container.spec!r}: off-box egress is named "
                "but the spec does not enforce deny-by-default (needs network.default=deny + a "
                "verifiably-internal podman_network)"
            )

        if declared != enforced:
            widened = sorted(enforced - declared)
            narrowed = sorted(declared - enforced)
            detail = []
            if widened:
                detail.append(
                    f"spec ENFORCES {widened!r} the manifest does not declare (silent widening)"
                )
            if narrowed:
                detail.append(
                    f"manifest DECLARES {narrowed!r} the spec does not grant (unenforced reach)"
                )
            raise BundleValidationError(
                f"Bundle {self.name!r} egress mismatch vs spec {self.container.spec!r}: "
                + "; ".join(detail)
                + " — declared off-box egress must EQUAL the enforced set (F2)"
            )

    def egress_policy(self) -> Any:
        """Return the enforceable :class:`lab.platform.egress_policy.EgressPolicy`.

        Bridges the manifest's identity-side declaration to the platform's
        enforcement type (agent_id = this Bundle's name). Feed the result to
        :func:`lab.platform.egress_policy.render_squid_config` /
        :func:`~lab.platform.egress_policy.proxy_env`.
        """
        from lab.platform.egress_policy import EgressPolicy as PlatformEgressPolicy

        return PlatformEgressPolicy(
            agent_id=self.name,
            default=self.egress.default,
            allowed_hosts=self.egress.allowed_hosts,
        )

    def deployability_blockers(self) -> list[str]:
        """Advisory reasons this Bundle is not yet deployable (charter §5).

        An **empty** list means the manifest clears the deployable evidence bar — necessary
        but NOT sufficient: the lifecycle registry, not the manifest, authorizes an actual
        deploy (ADR-079 §2/§4). This method never mutates or grants anything.
        """
        blockers: list[str] = []
        cert = self.certificate
        if cert is None:
            blockers.append("uncertified: no evaluation certificate")
        else:
            if cert.trust_level != "verified":
                blockers.append(f"trust_level is {cert.trust_level!r}, need 'verified' (ADR-008)")
            if not (cert.real_drive or "").strip():
                blockers.append("no real-application drive link (charter §5 EXP-019-class)")
        if self.container.image_digest is None:
            blockers.append("container not built: no image_digest to deploy")
        return blockers
