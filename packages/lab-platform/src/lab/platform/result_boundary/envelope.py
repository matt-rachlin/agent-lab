"""The crossing contract — the only shapes allowed to leave the local tier.

Spec of record: ``docs/plans/plan-result-minimization-boundary-2026-07-12.md``
§4 (the crossing contract) + §5.1 (structured returns). This module defines the
*envelope* every local-tier result is minimized into before an orchestrator may
see it, plus the per-pipeline typed allowlist (:class:`CrossingSchema`) that
authorizes each crossing.

Design invariant (the whole point of the boundary): **no free-form string
crosses.** The only value types permitted in a :class:`Crossing.fields` map are

- scalars (``bool`` / ``int`` / ``float``) — flags, codes, counts,
- :class:`Token` — an *opaque* id standing in for a vaulted sensitive value,
- :class:`EnumVal` — a member of a schema-declared closed set,
- :class:`BoundedStr` — a short, length-capped, already-tokenized string the
  pipeline's schema explicitly permits.

A raw sensitive value (PII / PHI / privileged text / a vault value) appearing in
a serialized :class:`Crossing` is a boundary breach (§2). The tokenizer
(:mod:`lab.platform.result_boundary.tokenizer`) and the boundary
(:mod:`lab.platform.result_boundary.boundary`) enforce that upstream; this module
makes the *shape* unable to carry one in the first place.

Deviation from the spec sketch, flagged deliberately: the spec lists
``Enum`` in the ``CrossVal`` union. A bare :class:`enum.Enum` is not a
JSON-serializable, self-describing envelope member (Pydantic needs a concrete
subclass), so an enum member crosses as an explicit :class:`EnumVal` wrapper —
which keeps the envelope round-trippable and lets a :class:`CrossingSchema`
validate the member against its declared set. The boundary accepts a Python
``enum.Enum`` at its input and converts it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum, StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

# A hard ceiling for *any* BoundedStr, independent of the (tighter) per-field
# cap a schema may impose. Belt-and-suspenders: even a mis-declared schema can
# never let an unbounded blob of prose cross as a "bounded" string.
MAX_BOUNDED_STR_LEN = 512

_SHA256_HEX_RE = re.compile(r"\A[0-9a-f]{64}\Z")


class FieldType(StrEnum):
    """The value type a :class:`CrossingSchema` may declare for a field."""

    BOOL = "bool"
    INT = "int"
    FLOAT = "float"
    ENUM = "enum"
    TOKEN = "token"  # noqa: S105 - an entity-type label, not a credential
    BOUNDED_STR = "bounded_str"


class ViolationReason(StrEnum):
    """Why a field failed schema validation (see spec §8 failure table)."""

    NOT_ALLOWLISTED = "not_allowlisted"
    FREE_PROSE = "free_prose"
    ENUM_OUT_OF_RANGE = "enum_out_of_range"
    TYPE_MISMATCH = "type_mismatch"
    MISSING_REQUIRED = "missing_required"
    TOO_LONG = "too_long"
    VAULT_MISS = "vault_miss"


class Token(BaseModel):
    """An opaque handle standing in for a vaulted sensitive value.

    ``id`` is the ``TYPE_index`` token string (e.g. ``"SSN_1"``); it is opaque —
    no value is derivable from it. The value lives only in the local-tier vault
    (:class:`lab.platform.result_boundary.vault.Vault`) and never crosses.
    """

    model_config = ConfigDict(frozen=True)

    kind: Literal["token"] = "token"
    id: str = Field(..., min_length=1)


class EnumVal(BaseModel):
    """A member of a schema-declared closed set (the envelope form of an enum)."""

    model_config = ConfigDict(frozen=True)

    kind: Literal["enum"] = "enum"
    member: str = Field(..., min_length=1, max_length=MAX_BOUNDED_STR_LEN)


class BoundedStr(BaseModel):
    """A short, length-capped, already-tokenized string a schema explicitly permits.

    The ``text`` here is the *redacted* form the tokenizer produced — any
    detected sensitive span has already been replaced by its token id. This is
    the only string-bearing member of :data:`CrossVal`.
    """

    model_config = ConfigDict(frozen=True)

    kind: Literal["bounded_str"] = "bounded_str"
    text: str = Field(..., max_length=MAX_BOUNDED_STR_LEN)


class EvidenceRef(BaseModel):
    """A local-only pointer to evidence — an artifact id + content hash, never
    the content itself (§4). The human de-references it on the local render.
    """

    model_config = ConfigDict(frozen=True)

    artifact_id: str = Field(..., min_length=1)
    content_hash: str = Field(..., description="sha256 hex of the artifact content.")

    @field_validator("content_hash")
    @classmethod
    def _hash_is_sha256_hex(cls, v: str) -> str:
        if not _SHA256_HEX_RE.match(v):
            raise ValueError(
                "EvidenceRef.content_hash must be a 64-char lowercase sha256 hex "
                "digest (a pointer, never the evidence content)."
            )
        return v


# The constrained union of everything allowed to cross. Deliberately NO bare
# ``str`` — only the length-capped, tokenized ``BoundedStr``. Each model member
# carries a ``kind`` literal so Pydantic discriminates them unambiguously.
CrossVal = bool | int | float | Token | EnumVal | BoundedStr

# The crossing lifecycle status (§4). ``verified`` is the only "crossed" state;
# the other three are fail-closed holds/errors (§8).
CrossingStatus = Literal["verified", "needs_review", "error", "unavailable"]


class Crossing(BaseModel):
    """The typed envelope — the *only* thing the orchestration tier receives (§2/§4)."""

    model_config = ConfigDict(frozen=True)

    crossing_id: str = Field(..., min_length=1, description="ULID; the provenance key.")
    run_id: str = Field(..., min_length=1)
    agent: str = Field(..., min_length=1, description="Emitting body/agent id.")
    schema_id: str = Field(..., min_length=1, description="Which CrossingSchema authorized this.")
    fields: dict[str, CrossVal] = Field(default_factory=dict)
    status: CrossingStatus
    tokens: list[str] = Field(default_factory=list, description="Token ids referenced in fields.")
    evidence: list[EvidenceRef] = Field(default_factory=list)
    minimized: bool = Field(default=False, description="True once cross() has processed it.")


# --------------------------------------------------------------------------- #
# CrossingSchema — the per-pipeline typed allowlist (F1, N2).
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class FieldViolation:
    """One field's schema-validation failure."""

    field: str
    reason: ViolationReason
    detail: str = ""


@dataclass(frozen=True)
class SchemaValidation:
    """The result of :meth:`CrossingSchema.validate_fields`."""

    ok: bool
    violations: tuple[FieldViolation, ...]
    recognized: frozenset[str]

    @property
    def by_reason(self) -> dict[ViolationReason, list[FieldViolation]]:
        out: dict[ViolationReason, list[FieldViolation]] = {}
        for v in self.violations:
            out.setdefault(v.reason, []).append(v)
        return out


class FieldSpec(BaseModel):
    """A single allowlisted field's declared type + constraints."""

    model_config = ConfigDict(frozen=True)

    type: FieldType
    required: bool = False
    load_bearing: bool = Field(
        default=True,
        description="If an unknown/missing field is load-bearing, the crossing holds (§8).",
    )
    enum_values: frozenset[str] | None = Field(
        default=None, description="Allowed members; required when type == ENUM."
    )
    max_len: int | None = Field(
        default=None, description="Per-field cap for BOUNDED_STR (<= MAX_BOUNDED_STR_LEN)."
    )

    @field_validator("max_len")
    @classmethod
    def _cap_max_len(cls, v: int | None) -> int | None:
        if v is not None and (v <= 0 or v > MAX_BOUNDED_STR_LEN):
            raise ValueError(f"max_len must be in 1..{MAX_BOUNDED_STR_LEN}, got {v}")
        return v


class CrossingSchema(BaseModel):
    """A per-pipeline typed allowlist (§4). A field not on it cannot cross (F1)."""

    model_config = ConfigDict(frozen=True)

    schema_id: str = Field(..., min_length=1)
    fields: dict[str, FieldSpec]

    @field_validator("fields")
    @classmethod
    def _enum_fields_declare_values(cls, v: dict[str, FieldSpec]) -> dict[str, FieldSpec]:
        for name, spec in v.items():
            if spec.type is FieldType.ENUM and not spec.enum_values:
                raise ValueError(f"field {name!r}: type==enum requires a non-empty enum_values set")
        return v

    def effective_max_len(self, name: str) -> int:
        """The BOUNDED_STR cap for ``name`` (per-field or the module ceiling)."""
        spec = self.fields.get(name)
        if spec is None or spec.max_len is None:
            return MAX_BOUNDED_STR_LEN
        return spec.max_len

    def validate_fields(self, fields: Mapping[str, object]) -> SchemaValidation:
        """Structurally validate a raw field map against the allowlist.

        Named ``validate_fields`` (not ``validate``) on purpose: Pydantic v2
        reserves ``validate`` as a deprecated classmethod, and overriding it with
        an instance method trips both mypy and pyright. This does the F1 work the
        spec's ``.validate(fields)`` describes: reject any non-allowlisted field
        and any disallowed free string. Vault-existence checks (VAULT_MISS) need
        the vault and happen in ``ResultBoundary.cross``, not here.
        """
        violations: list[FieldViolation] = []
        recognized: set[str] = set()

        for name, value in fields.items():
            spec = self.fields.get(name)
            if spec is None:
                violations.append(FieldViolation(name, ViolationReason.NOT_ALLOWLISTED))
                continue
            recognized.add(name)
            violations.extend(self._check_value(name, spec, value))

        for name, spec in self.fields.items():
            if spec.required and name not in fields:
                violations.append(FieldViolation(name, ViolationReason.MISSING_REQUIRED))

        return SchemaValidation(
            ok=not violations,
            violations=tuple(violations),
            recognized=frozenset(recognized),
        )

    @staticmethod
    def _check_value(name: str, spec: FieldSpec, value: object) -> list[FieldViolation]:
        vr = ViolationReason
        # A raw string is free prose unless the field is declared to bear one.
        if isinstance(value, str) and spec.type not in (
            FieldType.BOUNDED_STR,
            FieldType.ENUM,
            FieldType.TOKEN,
        ):
            return [FieldViolation(name, vr.FREE_PROSE, f"string on a {spec.type.value} field")]

        if spec.type is FieldType.BOOL:
            if not isinstance(value, bool):
                return [FieldViolation(name, vr.TYPE_MISMATCH, "expected bool")]
        elif spec.type is FieldType.INT:
            if isinstance(value, bool) or not isinstance(value, int):
                return [FieldViolation(name, vr.TYPE_MISMATCH, "expected int")]
        elif spec.type is FieldType.FLOAT:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return [FieldViolation(name, vr.TYPE_MISMATCH, "expected float")]
        elif spec.type is FieldType.ENUM:
            member = value.value if isinstance(value, Enum) else value
            if not isinstance(member, str):
                return [FieldViolation(name, vr.TYPE_MISMATCH, "enum member must be a string")]
            allowed = spec.enum_values or frozenset()
            if member not in allowed:
                return [
                    FieldViolation(
                        name, vr.ENUM_OUT_OF_RANGE, f"{member!r} not in {sorted(allowed)}"
                    )
                ]
        elif spec.type is FieldType.TOKEN and not isinstance(value, (Token, str)):
            return [FieldViolation(name, vr.TYPE_MISMATCH, "expected a Token or token id")]
        elif spec.type is FieldType.BOUNDED_STR and not isinstance(value, str):
            return [FieldViolation(name, vr.TYPE_MISMATCH, "expected a string")]
        return []


__all__ = [
    "MAX_BOUNDED_STR_LEN",
    "BoundedStr",
    "CrossVal",
    "Crossing",
    "CrossingSchema",
    "CrossingStatus",
    "EnumVal",
    "EvidenceRef",
    "FieldSpec",
    "FieldType",
    "FieldViolation",
    "SchemaValidation",
    "Token",
    "ViolationReason",
]
