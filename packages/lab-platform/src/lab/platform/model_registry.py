"""Lab-wide, license-aware model registry policy (ADR-074).

The registry is the single structural gate on what a generation request — chosen
by an LLM agent, not a human — may load. It enforces six rules, all by data +
structure rather than convention:

1. **Full license field set per entry.** An entry missing any license field is
   invalid and refuses to load (pydantic-required fields make this so).
2. **Safe-container-only format gate.** ``registry.py`` refuses to load any weight
   whose ``format`` is not in :data:`LOADABLE_FORMATS` (``safetensors`` + ``gguf``
   as of the ADR-074 2026-07-15 amendment) — there is no unsandboxed-pickle path
   in the loader at all.
3. **Community hubs are untrusted provenance.** A ``community-unverified`` source
   is un-loadable unless it carries both ``scanned=True`` and
   ``provenance_reviewed=True``.
4. **Intent gating.** :meth:`Registry.agent_selectable` filters the pool on the
   request ``intent``: ``commercial`` returns only ``commercial_ok`` +
   non-``internal_only`` entries; ``internal`` returns everything.
5. **Derivative inheritance.** :func:`effective_license` computes a
   LoRA/fine-tune/merge's commercial status from its base, not from
   author-supplied metadata — a Flux-dev LoRA is non-commercial, full stop.
6. **Disk routing.** A ``path`` that resolves under ``/data`` (RAID0) is
   rejected; weights live on the /home HF cache.

Data is per-model YAML, directory-discovered and **append-only** (plan §4
steward rule) — parallel build lanes add files, there is no central index to
merge. The Postgres ``gen_models`` mirror is written by ``artifacts.py`` /
migration 022 so Heddle + ad-hoc SQL read policy without importing this package.

Pure data + stdlib + pydantic + pyyaml — no torch, no diffusers. Safe to import
in the torch-less gate venv.
"""

from __future__ import annotations

import enum
import re
from collections.abc import Iterable
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, ValidationError, model_validator

#: The only weight formats the loader will accept — ADR-074 rule 2. Both members
#: are *safe containers*: a declarative header + raw tensor blobs, with nothing in
#: the format's grammar that can name code to run. That is the property the rule
#: gates on; ``safetensors`` was merely the first format we had that had it.
#:
#: ``gguf`` was admitted by the ADR-074 amendment of 2026-07-15 (FLUX-class 12B
#: models only fit this card quantized, and refusing GGUF pushed them outside the
#: registry — the one place license/provenance policy is enforced — while buying
#: no security). Its residual risk is parser memory-safety, which safetensors
#: shares; that is categorically unlike pickle's *by-design* execution grant (see
#: :data:`PICKLE_FORMATS`). GGUF is parsed here via the pure-Python ``gguf``
#: package under diffusers, not llama.cpp's C parser.
#:
#: Extending this set requires an ADR amendment, not a data-entry change — hence a
#: module constant rather than a per-entry allow: rule 1's thesis is that a
#: data-entry error must not be able to defeat the gate.
LOADABLE_FORMATS: frozenset[str] = frozenset({"safetensors", "gguf"})

#: Pickle-class formats that grant arbitrary-code execution on load. Never
#: loadable; named explicitly so a mislabeled entry produces a clear refusal.
PICKLE_FORMATS: frozenset[str] = frozenset({"pickle", "ckpt", "bin", "pt", "pth"})

#: ``license_id`` sentinels meaning the license could not be established. Such an
#: entry can never be marked ``commercial_ok`` (ADR-074: unknown license → not
#: commercial).
UNKNOWN_LICENSE_IDS: frozenset[str] = frozenset({"", "unknown", "unverified"})

#: The directory this package ships its seed YAML entries under. Discovery is
#: append-only: a later lane drops more ``*.yaml`` files here.
DEFAULT_MODELS_DIR: Path = Path(__file__).resolve().parent / "models"

#: Hub revisions must be immutable commit identifiers, never moving refs such as
#: ``main``. Hugging Face commit ids are 40 lowercase hexadecimal characters.
_PINNED_REVISION_RE = re.compile(r"^[0-9a-f]{40}$")

#: Filename-level backstop for an entry that lies about its declared format.
PICKLE_WEIGHT_SUFFIXES: frozenset[str] = frozenset(
    {".pickle", ".pkl", ".ckpt", ".bin", ".pt", ".pth"}
)


class RegistryError(Exception):
    """Raised when a registry file is invalid or a model cannot be loaded."""


class ProvenanceSource(enum.StrEnum):
    """Where a weight came from — HF-canonical vs untrusted community hub."""

    HF_CANONICAL = "hf-canonical"
    COMMUNITY_UNVERIFIED = "community-unverified"


class ModelEntry(BaseModel):
    """One registry entry: operational fields + the ADR-074 license field set.

    Every field below is required unless it carries a default; a YAML file
    missing a required license field fails validation and the whole registry
    load raises (fail-loud, ADR-074 rule 1).
    """

    model_config = {"extra": "forbid", "frozen": True}

    # ── operational ──────────────────────────────────────────────────────────
    id: str
    family: str
    modality: str = "image"
    params: str  # human-readable, e.g. "6B", "3.5B", "12B"
    quant: str  # e.g. "fp16", "fp8", "svdq-int4"
    path: str  # HF repo id or an absolute /home path (never /data — rule 6)
    vram_class: str  # e.g. "12gb-native", "int4-7gb"
    # Pinned HF revision (commit SHA). Kept optional at validation time so a
    # registry can report legacy/broken entries, but every load gate refuses an
    # absent or floating value.
    revision: str | None = None
    # ``gguf_file``: for ``format: gguf`` entries, the exact filename to load out
    # of ``path``. A GGUF repo ships every quantization side by side (Q2_K … Q8_0
    # … F16), so unlike a safetensors diffusers repo the repo id alone does not
    # identify the weight — the backend loads this file via ``from_single_file``.
    # Required when ``format == "gguf"`` (enforced below); absent otherwise.
    gguf_file: str | None = None
    # ``single_file``: the exact **safetensors** checkpoint to load out of ``path``
    # when the repo ships several side by side. The safetensors twin of
    # ``gguf_file``, and needed for the same reason: ``Lightricks/LTX-Video``
    # carries every LTX release (0.9, 0.9.1, 0.9.5, … plus the distilled variants)
    # in one repo, so the repo id alone does not identify the weight. When set, the
    # loader assembles the pipeline component-wise from this file via
    # ``from_single_file`` instead of ``from_pretrained``. Absent = a normal
    # diffusers layout (the Wan repos).
    single_file: str | None = None
    # ``base_repo``: the diffusers repo supplying the components a bare quantized
    # transformer does not carry (text encoders, VAE, tokenizers, scheduler). Only
    # meaningful for single-file quant entries; ``base_revision`` pins it.
    base_repo: str | None = None
    base_revision: str | None = None

    # ── licensing (ADR-074 rule 1) ───────────────────────────────────────────
    license_id: str
    commercial_ok: bool | Literal["conditional"]
    revenue_or_mau_gate: str | None = None
    output_rights: str
    # ``derivative_inherits``: when this entry is used as a base, do its
    # restrictions pass to derivatives? Default True (the safe direction).
    derivative_inherits: bool = True
    # ``base_model``: set on a LoRA/fine-tune/merge to the registry id of its
    # base; drives effective_license() inheritance.
    base_model: str | None = None
    jurisdiction_exclusions: list[str] = Field(default_factory=list)
    provenance_source: ProvenanceSource
    format: str
    scanned: bool = False
    provenance_reviewed: bool = False
    # ``internal_only``: excluded from the default (commercial) agent pool;
    # requires an explicit intent=internal request to select (ADR-074 rule 4).
    internal_only: bool = False

    @model_validator(mode="after")
    def _check_license_and_routing(self) -> ModelEntry:
        # Unknown license can never be commercial (ADR-074).
        if (
            self.license_id.strip().lower() in UNKNOWN_LICENSE_IDS
            and self.commercial_ok is not False
        ):
            raise ValueError(
                f"entry {self.id!r}: unknown license_id {self.license_id!r} cannot be "
                "marked commercial_ok"
            )
        # Disk routing: reject /data RAID0 (rule 6). HF repo ids (no leading '/')
        # are fine; absolute paths must live under /home.
        p = self.path.strip()
        if p.startswith("/"):
            resolved = str(Path(p))
            if resolved.startswith("/data"):
                raise ValueError(
                    f"entry {self.id!r}: path {self.path!r} is under /data RAID0; "
                    "diffusion weights must live on /home"
                )
        # A GGUF repo ships every quantization side by side, so an entry that does
        # not name its file is ambiguous — fail loud rather than let the backend
        # guess which quant it loaded (ADR-074 amendment 2026-07-15).
        if self.format == "gguf" and not (self.gguf_file or "").strip():
            raise ValueError(
                f"entry {self.id!r}: format 'gguf' requires gguf_file naming the exact "
                "file to load (a GGUF repo carries many quantizations)"
            )
        return self

    # ── load gates (ADR-074 rules 2 + 3) ─────────────────────────────────────
    def loadable_reason(self) -> str | None:
        """Return the refusal reason if this entry may NOT be loaded, else None."""
        declared_format = self.format.strip().lower().lstrip(".")
        if declared_format in PICKLE_FORMATS:
            return f"format {self.format!r} is a pickle-class format (RCE surface); refused"
        for candidate in (self.path, self.single_file, self.gguf_file):
            if not candidate:
                continue
            suffix = Path(candidate).suffix.lower()
            if suffix in PICKLE_WEIGHT_SUFFIXES:
                return (
                    f"weight {candidate!r} has refused pickle checkpoint suffix {suffix!r} "
                    "(RCE surface)"
                )
        if declared_format not in LOADABLE_FORMATS:
            allowed = ", ".join(sorted(LOADABLE_FORMATS))
            return (
                f"format {self.format!r} is not a loadable safe container; loader accepts "
                f"only {{{allowed}}} (ADR-074 rule 2)"
            )
        if self.provenance_source is ProvenanceSource.COMMUNITY_UNVERIFIED and not (
            self.scanned and self.provenance_reviewed
        ):
            return (
                "community-unverified provenance requires scanned=True and "
                "provenance_reviewed=True before load (ADR-074 rule 3)"
            )
        return None

    @property
    def is_loadable(self) -> bool:
        return self.loadable_reason() is None

    def ensure_loadable(self) -> None:
        """Raise :class:`RegistryError` if this entry may not be loaded."""
        reason = self.loadable_reason()
        if reason is not None:
            raise RegistryError(f"model {self.id!r} refused: {reason}")


class EffectiveLicense(BaseModel):
    """The resolved license posture of a (possibly-derivative) model.

    ``source`` is ``own`` for a base model and ``inherited`` when restrictions
    were pulled up from a base via :func:`effective_license`.
    """

    model_config = {"frozen": True}

    license_id: str
    commercial_ok: bool | Literal["conditional"]
    internal_only: bool
    output_rights: str
    source: Literal["own", "inherited"]


def effective_license(model: ModelEntry, base: ModelEntry | None = None) -> EffectiveLicense:
    """Resolve ``model``'s effective license, inheriting from ``base`` if given.

    ADR-074 rule 5: a derivative inherits its base's restrictions structurally.
    When ``base`` is provided and ``base.derivative_inherits`` is true, the
    derivative's ``commercial_ok`` is the AND of both (a non-commercial base
    forces the derivative non-commercial regardless of its own declared value),
    ``internal_only`` is the OR of both, and the license id/output-rights are the
    base's. A Flux-dev LoRA thus comes out non-commercial, full stop.
    """
    if base is None:
        return EffectiveLicense(
            license_id=model.license_id,
            commercial_ok=model.commercial_ok,
            internal_only=model.internal_only,
            output_rights=model.output_rights,
            source="own",
        )
    if not base.derivative_inherits:
        # Base explicitly does not propagate (e.g. a permissive base whose
        # authors waived inheritance); the derivative keeps its own posture.
        return EffectiveLicense(
            license_id=model.license_id,
            commercial_ok=model.commercial_ok,
            internal_only=model.internal_only,
            output_rights=model.output_rights,
            source="own",
        )
    commercial = _and_commercial(base.commercial_ok, model.commercial_ok)
    return EffectiveLicense(
        license_id=base.license_id,
        commercial_ok=commercial,
        internal_only=base.internal_only or model.internal_only,
        output_rights=base.output_rights,
        source="inherited",
    )


def _and_commercial(
    a: bool | Literal["conditional"], b: bool | Literal["conditional"]
) -> bool | Literal["conditional"]:
    """AND two ``commercial_ok`` values (False dominates; conditional is sticky)."""
    if a is False or b is False:
        return False
    if a == "conditional" or b == "conditional":
        return "conditional"
    return True


class Registry:
    """An in-memory view over the discovered model YAML entries."""

    def __init__(self, entries: Iterable[ModelEntry]) -> None:
        self._entries: dict[str, ModelEntry] = {}
        for entry in entries:
            if entry.id in self._entries:
                raise RegistryError(f"duplicate model id {entry.id!r} in registry")
            self._entries[entry.id] = entry

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, model_id: object) -> bool:
        return model_id in self._entries

    def all(self) -> list[ModelEntry]:
        """Every entry, id-sorted for stable listing."""
        return [self._entries[k] for k in sorted(self._entries)]

    def get(self, model_id: str) -> ModelEntry:
        try:
            return self._entries[model_id]
        except KeyError as exc:
            raise RegistryError(f"no registry entry for model id {model_id!r}") from exc

    def agent_selectable(self, intent: object) -> list[ModelEntry]:
        """The model pool an agent may select under ``intent`` (ADR-074 rule 4).

        ``commercial`` → only ``commercial_ok is True`` and not ``internal_only``
        (revenue-gated ``"conditional"`` entries are excluded from the default
        pool). ``internal`` → every loadable entry. Un-loadable entries
        (pickle/unverified) are never selectable regardless of intent.
        """
        pool = [e for e in self.all() if e.is_loadable]
        intent_value = getattr(intent, "value", intent)
        if intent_value == "commercial":
            return [e for e in pool if e.commercial_ok is True and not e.internal_only]
        if intent_value != "internal":
            raise RegistryError(f"unknown registry intent {intent_value!r}")
        return pool

    def load(self, model_id: str) -> ModelEntry:
        """Return a model entry only after every ADR-074 load gate passes.

        This is deliberately a metadata helper: domain loaders receive the
        validated entry and remain responsible for constructing their runtime.
        Keeping construction out of this module preserves its torch-free import.
        """
        entry = self.get(model_id)
        entry.ensure_loadable()
        revision = (entry.revision or "").strip()
        if not _PINNED_REVISION_RE.fullmatch(revision):
            raise RegistryError(
                f"model {entry.id!r} refused: revision must be an immutable "
                "40-character lowercase commit SHA; "
                f"got {entry.revision!r}"
            )
        if entry.base_repo:
            base_revision = (entry.base_revision or "").strip()
            if not _PINNED_REVISION_RE.fullmatch(base_revision):
                raise RegistryError(
                    f"model {entry.id!r} refused: base_repo requires base_revision as an "
                    "immutable 40-character lowercase commit SHA; "
                    f"got {entry.base_revision!r}"
                )
        return entry

    def resolve_effective_license(self, model_id: str) -> EffectiveLicense:
        """Effective license for ``model_id``, walking one base link if present."""
        entry = self.get(model_id)
        base = self.get(entry.base_model) if entry.base_model else None
        return effective_license(entry, base)


def _load_entry_file(path: Path) -> ModelEntry:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise RegistryError(f"{path}: invalid YAML ({exc})") from exc
    if not isinstance(raw, dict):
        raise RegistryError(f"{path}: expected a mapping, got {type(raw).__name__}")
    try:
        return ModelEntry.model_validate(raw)
    except ValidationError as exc:
        raise RegistryError(f"{path}: invalid model entry ({exc})") from exc


def load_registry(models_dir: Path | None = None) -> Registry:
    """Discover and parse every ``*.yaml`` under ``models_dir`` (append-only).

    Raises :class:`RegistryError` on the first invalid file so a malformed or
    license-incomplete entry cannot silently disappear from the gate.
    """
    directory = models_dir or DEFAULT_MODELS_DIR
    if not directory.is_dir():
        raise RegistryError(f"models dir not found: {directory}")
    entries = [_load_entry_file(p) for p in sorted(directory.glob("*.yaml"))]
    return Registry(entries)


def load(model_id: str, *, models_dir: Path | None = None) -> ModelEntry:
    """Discover a registry and return one fully load-gated entry."""
    return load_registry(models_dir).load(model_id)


__all__ = [
    "DEFAULT_MODELS_DIR",
    "LOADABLE_FORMATS",
    "PICKLE_FORMATS",
    "PICKLE_WEIGHT_SUFFIXES",
    "EffectiveLicense",
    "ModelEntry",
    "ProvenanceSource",
    "Registry",
    "RegistryError",
    "effective_license",
    "load",
    "load_registry",
]
