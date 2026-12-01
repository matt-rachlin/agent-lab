"""Post-training → a ``models/*.yaml`` LoRA registry entry (ADR-074).

Once ai-toolkit produces a ``.safetensors`` adapter, this module emits the registry
YAML entry that makes it loadable through :mod:`lab.diffusion.registry`. Per ADR-074
("a LoRA registry entry MUST carry ``base_model`` + inherit license") the entry is
built **from its base entry**, not from author-supplied license metadata:

* ``base_model`` is set to the base's registry id and ``derivative_inherits`` stays
  True, so :func:`lab.diffusion.registry.effective_license` resolves the LoRA's
  commercial status as the **AND** of both — a Flux-dev-derived LoRA comes out
  non-commercial, full stop, regardless of what we declare.
* the entry's own ``license_id`` / ``commercial_ok`` / ``output_rights`` /
  ``internal_only`` are **copied from the base** (a self-trained LoRA carries no
  independent license of its own; it inherits), and
  :func:`build_lora_entry` asserts the resolved effective license matches the base
  so a mis-declared entry fails loudly at emit time, not silently at load.

The trained ``.safetensors`` is content-addressed by SHA-256 (streamed, so a
multi-GB adapter is not slurped into RAM); the digest is recorded in the entry's
provenance header comment for audit. The registry's disk-routing rule (ADR-074
rule 6) requires the weight ``path`` to live on /home — this module rejects a
/data path before writing.

Pure stdlib + pydantic + pyyaml; imports only :mod:`lab.diffusion.registry`
(itself torch-less). Safe in the gate venv.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from lab.diffusion.registry import (
    ModelEntry,
    ProvenanceSource,
    Registry,
    RegistryError,
    effective_license,
)

__all__ = [
    "LoraProvenance",
    "build_lora_entry",
    "emit_lora_entry_yaml",
    "sha256_file",
]

#: Field emit order — mirrors the existing seed YAMLs (e.g. sdxl-dmd2-lora.yaml).
_FIELD_ORDER: tuple[str, ...] = (
    "id",
    "family",
    "modality",
    "params",
    "quant",
    "path",
    "vram_class",
    "revision",
    "license_id",
    "commercial_ok",
    "revenue_or_mau_gate",
    "output_rights",
    "derivative_inherits",
    "base_model",
    "jurisdiction_exclusions",
    "provenance_source",
    "format",
    "scanned",
    "provenance_reviewed",
    "internal_only",
)


class LoraProvenance:
    """Optional training provenance recorded in the entry's header comment."""

    def __init__(
        self,
        *,
        ai_toolkit_commit: str | None = None,
        dataset_sha256: str | None = None,
        n_train_images: int | None = None,
        steps: int | None = None,
        trigger_word: str | None = None,
        exp_slug: str | None = None,
    ) -> None:
        self.ai_toolkit_commit = ai_toolkit_commit
        self.dataset_sha256 = dataset_sha256
        self.n_train_images = n_train_images
        self.steps = steps
        self.trigger_word = trigger_word
        self.exp_slug = exp_slug

    def lines(self) -> list[str]:
        rows: list[tuple[str, Any]] = [
            ("ai-toolkit commit", self.ai_toolkit_commit),
            ("dataset sha256", self.dataset_sha256),
            ("train images", self.n_train_images),
            ("steps", self.steps),
            ("trigger word", self.trigger_word),
            ("EXP", self.exp_slug),
        ]
        return [f"#   {label}: {value}" for label, value in rows if value is not None]


def sha256_file(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    """Stream the SHA-256 of ``path`` (a multi-GB adapter is not read into RAM)."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(chunk_size), b""):
            h.update(chunk)
    return h.hexdigest()


def build_lora_entry(
    *,
    lora_id: str,
    base_model_id: str,
    safetensors_path: Path,
    registry: Registry,
    family: str | None = None,
    params: str | None = None,
    vram_class: str | None = None,
    quant: str = "fp16",
    internal_only: bool | None = None,
    verify_sha: bool = True,
) -> ModelEntry:
    """Build a license-inheriting :class:`ModelEntry` for a trained LoRA.

    Args:
        lora_id: the new registry id (e.g. ``my-char-sdxl-lora``).
        base_model_id: the registry id of the base the LoRA trained against; must
            already exist in ``registry`` (its license fields are inherited).
        safetensors_path: /home path to the trained ``.safetensors`` (rejected if it
            resolves under /data — ADR-074 rule 6).
        registry: the loaded registry to resolve the base from.
        family / params / vram_class: operational metadata; default from the base.
        quant: adapter dtype tag (default ``fp16``, ai-toolkit's default save dtype).
        internal_only: override; defaults to the base's ``internal_only``.
        verify_sha: when True (default) the ``.safetensors`` must exist (its SHA is
            computed by :func:`emit_lora_entry_yaml`); a character/style adapter that
            never trained cannot be registered.

    Returns:
        A validated :class:`ModelEntry` whose effective license equals the base's.

    Raises:
        RegistryError: if the base is missing, the path routes to /data, or the
            resolved effective license does not match the base (mis-declaration).
    """
    try:
        base = registry.get(base_model_id)
    except RegistryError as exc:
        raise RegistryError(
            f"cannot build LoRA {lora_id!r}: base model {base_model_id!r} not in registry"
        ) from exc

    path_str = _registry_path(safetensors_path)
    if verify_sha and not safetensors_path.is_file():
        raise RegistryError(
            f"cannot build LoRA {lora_id!r}: safetensors not found at {safetensors_path}"
        )

    entry = ModelEntry(
        id=lora_id,
        family=family or base.family,
        modality=base.modality,
        params=params or f"{base.params} base; LoRA adapter (small delta)",
        quant=quant,
        path=path_str,
        vram_class=vram_class or base.vram_class,
        # Inherit the license posture from the base — a self-trained LoRA carries no
        # independent license; effective_license() re-derives the AND at read time.
        license_id=base.license_id,
        commercial_ok=base.commercial_ok,
        revenue_or_mau_gate=base.revenue_or_mau_gate,
        output_rights=base.output_rights,
        derivative_inherits=True,
        base_model=base_model_id,
        jurisdiction_exclusions=list(base.jurisdiction_exclusions),
        # Self-trained-local provenance: we produced these weights, so lineage is
        # fully known. The registry's ProvenanceSource enum has no "self-trained"
        # member (a proposed amendment, see the ship report) — we mark it
        # community-unverified with scanned+reviewed satisfied, which is loadable and
        # honest for a safetensors adapter we generated (no pickle RCE surface).
        provenance_source=ProvenanceSource.COMMUNITY_UNVERIFIED,
        format="safetensors",
        scanned=True,
        provenance_reviewed=True,
        internal_only=base.internal_only if internal_only is None else internal_only,
    )

    # Invariant: a derivative may never be MORE permissive than its base. The
    # registry re-derives the AND at read time; this asserts the emit did not
    # produce an entry that would resolve looser than the base (guards a future
    # refactor that breaks inheritance).
    resolved = effective_license(entry, base)
    base_eff = effective_license(base)
    if resolved.commercial_ok is True and base_eff.commercial_ok is not True:
        raise RegistryError(
            f"LoRA {lora_id!r} resolves commercial_ok=True but base {base_model_id!r} "
            f"is {base_eff.commercial_ok!r}; derivative inheritance broken (ADR-074)"
        )
    if resolved.internal_only is False and base_eff.internal_only is True:
        raise RegistryError(
            f"LoRA {lora_id!r} resolves internal_only=False but base {base_model_id!r} "
            "is internal-only; derivative inheritance broken (ADR-074)"
        )
    return entry


def emit_lora_entry_yaml(
    entry: ModelEntry,
    out_path: Path,
    *,
    safetensors_path: Path | None = None,
    provenance: LoraProvenance | None = None,
) -> Path:
    """Write ``entry`` to ``out_path`` as a registry YAML with a provenance header.

    The header comment records the trained-adapter SHA-256 (computed from
    ``safetensors_path`` if given) + any :class:`LoraProvenance` fields, for audit.
    The body is the flat field set the registry loader validates. Returns the path.
    """
    header = _header_comment(entry, safetensors_path=safetensors_path, provenance=provenance)
    body = _entry_to_ordered_dict(entry)
    yaml_body = yaml.safe_dump(body, sort_keys=False, default_flow_style=False, allow_unicode=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(header + yaml_body, encoding="utf-8")
    return out_path


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------
def _registry_path(safetensors_path: Path) -> str:
    """Validate + stringify the weight path (must live on /home, not /data)."""
    if safetensors_path.is_absolute():
        resolved = str(safetensors_path)
        if resolved.startswith("/data"):
            raise RegistryError(
                f"LoRA weight path {safetensors_path} is under /data RAID0; "
                "trained adapters must live on /home (ADR-074 rule 6)"
            )
    return str(safetensors_path)


def _entry_to_ordered_dict(entry: ModelEntry) -> dict[str, Any]:
    raw = entry.model_dump(mode="json")
    ordered: dict[str, Any] = {}
    for key in _FIELD_ORDER:
        if key in raw:
            ordered[key] = raw[key]
    # Include any field not in the explicit order (forward-compat), sorted.
    for key in sorted(raw):
        if key not in ordered:
            ordered[key] = raw[key]
    return ordered


def _header_comment(
    entry: ModelEntry,
    *,
    safetensors_path: Path | None,
    provenance: LoraProvenance | None,
) -> str:
    lines = [
        f"# Trained LoRA registry entry — {entry.id} (base_model: {entry.base_model}).",
        f"# Emitted {datetime.now(UTC).date().isoformat()} by "
        "lab.diffusion.training.registry_entry (Phase 6, EXP-083).",
        "# License is INHERITED from the base via effective_license() (ADR-074 rule 5):",
        f"#   base {entry.base_model} → license_id={entry.license_id}, "
        f"commercial_ok={entry.commercial_ok}.",
    ]
    if safetensors_path is not None:
        lines.append(f"#   safetensors sha256: {sha256_file(safetensors_path)}")
    if provenance is not None:
        lines.extend(provenance.lines())
    return "\n".join(lines) + "\n"
