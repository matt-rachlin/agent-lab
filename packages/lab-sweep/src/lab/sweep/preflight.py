"""Sweep preflight checks.

Refuse to start a sweep when the LiteLLM proxy is configured in a way that
caused EXP-001 thrash: any local-Ollama model without an explicit `keep_alive`
will get unloaded between cells, defeating the whole sweep.

The dataset-overlap check (audit P4.3, 2026-06-15) refuses to start a sweep
that grades an FT model against tasks present in its own SFT training mix,
unless the sweep config explicitly opts in via
``contamination_disclosed: true`` AND ``tier: informational_memorization``
(per ADR-009 amendment 2026-06-15).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

from lab.core.settings import get_settings

if TYPE_CHECKING:
    from lab.sweep.config import SweepConfig


class PreflightError(RuntimeError):
    """Preflight refused to start the sweep."""


class TierAuthorityError(PreflightError):
    """ADR-026: the sweep's actor/model combination is forbidden by tier
    authority (private actor → cloud, or actor's cap already at zero
    headroom today)."""


def _default_config_paths() -> tuple[Path, ...]:
    """Discovery order; first existing path wins. Resolved at call time so
    LAB_CODE_ROOT / LAB_SERVICES_ROOT overrides take effect (2026-06-15 audit P3.1).
    """
    s = get_settings()
    return (
        s.code_root / "conf" / "serving" / "litellm-config.yaml",
        s.code_root / "conf" / "litellm" / "config.yaml",
        s.services_root / "litellm-config.yaml",
    )


def _find_default_config() -> Path | None:
    for p in _default_config_paths():
        if p.exists():
            return p
    return None


def _is_ollama_local(litellm_params: dict[str, Any]) -> bool:
    """A model is treated as local-Ollama if its `model` string starts with
    `ollama` and its `api_base` (when present) points at the local daemon.

    Cloud models also go through the local daemon but have `:Nb-cloud`,
    `:cloud`, or `-cloud` tags — they aren't materially affected by
    `keep_alive` because the local daemon never holds their weights in VRAM.
    Examples of cloud tags we must NOT treat as local:
        `ollama_chat/gpt-oss:20b-cloud`     (suffix `-cloud`)
        `ollama_chat/glm-5.1:cloud`         (plain `:cloud` tag)
        `ollama_chat/qwen3-coder:480b-cloud`
    """
    model = str(litellm_params.get("model", ""))
    if not model.startswith(("ollama_chat/", "ollama/")):
        return False
    tag = model.split("/", 1)[1] if "/" in model else ""
    # The piece after the colon is the actual Ollama tag.
    after_colon = tag.split(":", 1)[-1] if ":" in tag else ""
    return not (tag.endswith("-cloud") or "-cloud" in after_colon or after_colon == "cloud")


def check_litellm_keep_alive(config_path: Path | None = None) -> None:
    """Raise PreflightError if any local Ollama model lacks `keep_alive`."""
    path = config_path or _find_default_config()
    if path is None or not path.exists():
        # No discoverable config → don't block; nothing to verify.
        return
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return
    model_list = raw.get("model_list") or []
    offenders: list[str] = []
    for entry in model_list:
        if not isinstance(entry, dict):
            continue
        params = entry.get("litellm_params") or {}
        if not isinstance(params, dict):
            continue
        if not _is_ollama_local(params):
            continue
        if "keep_alive" not in params:
            offenders.append(str(entry.get("model_name") or params.get("model") or "<unknown>"))
    if offenders:
        joined = ", ".join(sorted(offenders))
        raise PreflightError(
            "LiteLLM proxy config has local Ollama models without `keep_alive`: "
            f"{joined}. Set `keep_alive: 5m` (or similar) on each "
            f"to prevent VRAM thrash between sweep cells. (config: {path})"
        )


_PIN_REQUIRED_FIELDS = ("artifact_sha", "quantization", "chat_template_sha", "system_prompt_sha")

# Audit P7.12 (A2 §F8): minimum prompt-variant count for importance-≥7 findings.
# Anchors F-013 prompt-robustness discipline at the sweep level.
_PROMPT_VARIANT_MIN_COUNT = 3
_IMPORTANCE_VARIANT_GATE_THRESHOLD = 7


def check_prompt_variants(sweep_cfg: SweepConfig) -> list[str]:
    """Warn-only: importance ≥7 sweeps should declare ``prompt_variants`` (≥3).

    Added by 2026-06-15 audit P7.12 (A2 §F8). Lookup precedence:
      1. ``sweep_cfg.target_importance``
      2. ``sweep_cfg.importance``
      3. ``sweep_cfg.experiment``'s permissive extras (when present)

    If no importance signal is found, the check is skipped (no warn). When
    importance is at or above the threshold and ``prompt_variants`` is missing
    or under-sized AND no ``prompt_robustness_exception`` is set, emit a WARN.

    TODO(audit-P8): tighten to error post-SGLang-spike.
    """
    importance: int | None = sweep_cfg.target_importance
    if importance is None:
        importance = sweep_cfg.importance
    if importance is None:
        # Look on experiment block extras.
        raw = sweep_cfg.model_dump()
        exp_raw = raw.get("experiment") or {}
        candidate = exp_raw.get("target_importance") or exp_raw.get("importance")
        if isinstance(candidate, int):
            importance = candidate
    if importance is None or importance < _IMPORTANCE_VARIANT_GATE_THRESHOLD:
        return []

    if sweep_cfg.prompt_robustness_exception:
        return [
            f"sweep '{sweep_cfg.experiment.slug}' importance={importance} — "
            f"prompt_variants gate bypassed via exception: "
            f"{sweep_cfg.prompt_robustness_exception!r}"
        ]

    variants = sweep_cfg.prompt_variants or []
    if len(variants) >= _PROMPT_VARIANT_MIN_COUNT:
        return []

    slug = sweep_cfg.experiment.slug
    return [
        f"[preflight WARN] sweep {slug}: importance ≥7 sweeps should carry "
        f"prompt_variants (≥{_PROMPT_VARIANT_MIN_COUNT}) per F-013/A2 §F8"
    ]


def check_model_pin(sweep_cfg: SweepConfig) -> list[str]:
    """Warn-only: return a list of human-readable warnings for missing model_pin fields.

    Added by 2026-06-15 audit P3.8 (A3 F-5). Promoted to errors in Phase 8
    POST-SPIKE per PLAN.md after the ADR-015 SGLang spike concludes.

    Pins are looked up via ``sweep_cfg.model_defaults[<litellm_id>].model_pin``.
    Models with no entry in ``model_defaults`` are treated as "no pin".
    """
    warnings: list[str] = []
    slug = sweep_cfg.experiment.slug
    defaults = sweep_cfg.model_defaults or {}
    # TODO(audit-P8): flip warnings to errors after SGLang spike concludes.
    for model_name in sweep_cfg.models:
        md = defaults.get(model_name)
        pin = getattr(md, "model_pin", None) if md is not None else None
        if pin is None:
            warnings.append(
                f"sweep '{slug}' model '{model_name}' has no model_pin — reproducibility at risk"
            )
            continue
        for field in _PIN_REQUIRED_FIELDS:
            if not getattr(pin, field, None):
                warnings.append(f"sweep '{slug}' model '{model_name}' missing model_pin.{field}")
    return warnings


# ---------------------------------------------------------------------------
# Audit P4.3 — dataset-overlap preflight gate
# ---------------------------------------------------------------------------

_FT_NAME_RE = re.compile(r"-ft-", re.IGNORECASE)


def _is_ft_model(model_name: str, defaults: dict[str, Any] | None) -> bool:
    """Identify FT models by name pattern OR model-pool entry kind."""
    if _FT_NAME_RE.search(model_name):
        return True
    if not defaults:
        return False
    entry = defaults.get(model_name)
    if entry is None:
        return False
    extra = getattr(entry, "extra", None) or {}
    kind = extra.get("kind") if isinstance(extra, dict) else None
    return kind == "ft"


def _model_card_path(model_name: str) -> Path | None:
    """Best-effort lookup of the model card for an FT model."""
    s = get_settings()
    candidates = (
        s.code_root / "docs" / "model-cards" / f"{model_name}.md",
        # litellm aliases drop `-latest` / `-q4`-style suffixes
        s.code_root / "docs" / "model-cards" / f"{model_name.rsplit('-', 1)[0]}.md",
        s.code_root / "docs" / "model-cards" / f"{model_name.replace('-q4-latest', '')}.md",
        s.code_root / "docs" / "model-cards" / f"{model_name.replace('-latest', '')}.md",
    )
    for p in candidates:
        if p.exists():
            return p
    # Final attempt: substring match against any card file.
    cards_dir = s.code_root / "docs" / "model-cards"
    if cards_dir.exists():
        stem = re.sub(r"-(?:q\d[_\w]*|latest|cloud)$", "", model_name)
        for p in cards_dir.glob("*.md"):
            if stem in p.stem:
                return p
    return None


def _parse_frontmatter(card: Path) -> dict[str, Any]:
    """Read YAML frontmatter from a model card.  Returns {} on failure."""
    text = card.read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 4)
    if end == -1:
        return {}
    try:
        data = yaml.safe_load(text[3:end])
    except yaml.YAMLError:
        return {}
    return data if isinstance(data, dict) else {}


def _train_mix_for(model_name: str, defaults: dict[str, Any] | None) -> Path | None:
    """Resolve the train_mix.jsonl path for an FT model via its card."""
    card = _model_card_path(model_name)
    if card is None:
        return None
    fm = _parse_frontmatter(card)
    td = fm.get("training_data") or {}
    train_mix = (td.get("train_mix") or {}) if isinstance(td, dict) else {}
    if not isinstance(train_mix, dict):
        return None
    path = train_mix.get("path")
    if not isinstance(path, str):
        return None
    return Path(path)


def _suite_path(suite_id: str) -> Path:
    s = get_settings()
    return s.code_root / "tasks" / suite_id


def _has_contamination_optin(sweep_cfg: SweepConfig) -> bool:
    """True iff the sweep config has both audit-amendment opt-ins.

    The opt-in fields live on the SweepConfig (extra=allow allows them)
    OR on the experiment ref's extra-permissive fields. We accept either:

      contamination_disclosed: true
      tier: informational_memorization
    """
    raw = sweep_cfg.model_dump()
    disclosed = bool(raw.get("contamination_disclosed"))
    tier = raw.get("tier")
    if disclosed and tier == "informational_memorization":
        return True
    # Also accept on the experiment block.
    exp_raw = raw.get("experiment") or {}
    return bool(exp_raw.get("contamination_disclosed")) and (
        exp_raw.get("tier") == "informational_memorization"
    )


def check_dataset_overlap(sweep_cfg: SweepConfig) -> list[str]:
    """Audit P4.3 — refuse to grade an FT model on its own training mix.

    For each FT model in the sweep:

    1. Resolve its ``training_data.train_mix.path`` from the model card.
    2. Compute slug/prompt/13-gram overlap against the sweep's eval suite.
    3. If overlap is detected:
       - If sweep config carries
         ``contamination_disclosed: true`` AND
         ``tier: informational_memorization`` — PASS with an INFO log line
         (returned as a non-fatal note in the result list).
       - Otherwise — raise :class:`PreflightError`.

    Returns a list of human-readable INFO/PASS messages for the orchestrator
    to surface; raises on hard failure.
    """
    # Late import keeps the script importable without lab-sweep's heavier deps
    # being loaded for unrelated callers.
    try:
        from scripts.preflight_dataset_overlap import compute_overlap_report
    except ImportError:
        import importlib.util
        import sys as _sys

        s = get_settings()
        script_path = s.code_root / "scripts" / "preflight_dataset_overlap.py"
        if not script_path.exists():
            return []
        spec = importlib.util.spec_from_file_location("preflight_dataset_overlap", script_path)
        if spec is None or spec.loader is None:
            return []
        module = importlib.util.module_from_spec(spec)
        _sys.modules["preflight_dataset_overlap"] = module
        spec.loader.exec_module(module)
        compute_overlap_report = module.compute_overlap_report

    defaults = sweep_cfg.model_defaults or {}
    suite_id = sweep_cfg.tasks.suite
    suite_dir = _suite_path(suite_id)
    if not suite_dir.exists():
        return [f"dataset-overlap: suite '{suite_id}' not found at {suite_dir}; skipped"]

    notes: list[str] = []
    optin = _has_contamination_optin(sweep_cfg)

    for model_name in sweep_cfg.models:
        if not _is_ft_model(model_name, defaults):
            continue
        train_mix = _train_mix_for(model_name, defaults)
        if train_mix is None or not train_mix.exists():
            notes.append(
                f"dataset-overlap: FT model '{model_name}' has no resolvable "
                "train_mix.jsonl in its card; skipped"
            )
            continue
        report = compute_overlap_report(suite_dir, train_mix)
        if report["exit_code"] == 0:
            notes.append(
                f"dataset-overlap: FT model '{model_name}' vs suite '{suite_id}' — OK (no overlap)"
            )
            continue
        # Overlap detected.
        violations = ", ".join(report["violations"]) or "overlap"
        if optin:
            notes.append(
                f"dataset-overlap: FT model '{model_name}' vs suite "
                f"'{suite_id}' — INFO ({violations}); permitted by "
                "contamination_disclosed=true + tier=informational_memorization"
            )
            continue
        raise PreflightError(
            f"Dataset-overlap gate failed: FT model '{model_name}' grades "
            f"against suite '{suite_id}' which overlaps its training mix "
            f"({violations}). Either grade on a held-out suite, or set both "
            "`contamination_disclosed: true` and "
            "`tier: informational_memorization` in the sweep config per "
            "ADR-009 amendment 2026-06-15."
        )

    return notes


# ---------------------------------------------------------------------------
# ADR-026 — tier-spend-authority preflight
# ---------------------------------------------------------------------------


def _sweep_actor(sweep_cfg: SweepConfig) -> str:
    """Resolve the actor name for ADR-026 lookups.

    Precedence:
      1. `sweep_cfg.experiment.actor` (if the schema gets the field; today
         it doesn't, so this path is a no-op).
      2. `sweep_cfg.experiment.slug` lowercased (default — every sweep has
         a slug, and the slug is a stable identifier per-experiment).
    """
    actor = getattr(sweep_cfg.experiment, "actor", None)
    if actor:
        return str(actor).strip().lower()
    return sweep_cfg.experiment.slug.strip().lower()


def check_tier_spend_authority(sweep_cfg: SweepConfig) -> list[str]:
    """ADR-026 preflight: refuse a sweep whose models route to a tier its
    actor cannot use, or whose per-day cap is already exhausted.

    Returns:
        Notes (informational) when the sweep stays at tier 0. The list is
        empty when nothing of interest is found.

    Raises:
        :class:`TierAuthorityError` for any of:
          - private actor (PRIVATE_ACTORS / private prefix) attempting
            tier > 0;
          - actor's today-spent at the routed tier is already at or above
            the cap.

    The sweep runner calls this BEFORE dispatching any cells. A refusal
    here costs nothing; a refusal mid-sweep would have already burned
    money on the cells that ran before the cap tripped.
    """
    from lab.platform.model_tier import classify_tier
    from lab.platform.spend import (
        SpendCapExceeded,
        TierForbidden,
        check_spend_authority,
    )

    actor = _sweep_actor(sweep_cfg)
    notes: list[str] = []
    tiers_seen: dict[int, list[str]] = {}
    for model_name in sweep_cfg.models:
        tier = classify_tier(model_name)
        tiers_seen.setdefault(tier, []).append(model_name)

    if not any(t > 0 for t in tiers_seen):
        return [
            f"tier-authority: actor={actor!r} sweep is all-tier-0 "
            f"({len(sweep_cfg.models)} model(s)); no cloud routing"
        ]

    for tier_level, models in tiers_seen.items():
        if tier_level == 0:
            continue
        try:
            check_spend_authority(actor=actor, tier=tier_level)  # type: ignore[arg-type]
        except TierForbidden as exc:
            raise TierAuthorityError(
                f"tier-authority: actor={actor!r} is forbidden from tier-{tier_level} "
                f"per ADR-026 §what-stays-local. Models routed at this tier: "
                f"{sorted(models)}. Rename the actor or grade with tier-0 models."
            ) from exc
        except SpendCapExceeded as exc:
            raise TierAuthorityError(
                f"tier-authority: actor={actor!r} tier-{tier_level} cap already exhausted "
                f"(spent ${exc.spent_micros / 1_000_000:.4f} ≥ cap "
                f"${exc.cap_micros / 1_000_000:.4f}). Wait for tomorrow's reset "
                f"or raise the cap in actor_spend_caps. Models routed at this "
                f"tier: {sorted(models)}."
            ) from exc
        notes.append(
            f"tier-authority: actor={actor!r} cleared tier-{tier_level} for "
            f"{len(models)} model(s); cap headroom checked"
        )
    return notes
