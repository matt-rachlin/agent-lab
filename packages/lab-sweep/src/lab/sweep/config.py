"""SweepConfig — declarative specification of a comparison sweep."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field


class ExperimentRef(BaseModel):
    """Reference to (or definition of) an experiment row to attach runs to."""

    model_config = ConfigDict(extra="forbid")

    slug: str
    title: str | None = None
    hypothesis: str | None = None
    plan_path: str | None = None
    create_if_missing: bool = True


class TaskRef(BaseModel):
    """Which tasks to run against."""

    model_config = ConfigDict(extra="forbid")

    suite: str
    slugs: list[str] | None = None  # None = all in suite


class PromptRef(BaseModel):
    """One named prompt family to include in the sweep matrix."""

    model_config = ConfigDict(extra="forbid")

    family: str
    version: str
    content: str | None = None  # If None, looked up by (family, version) from DB


class RunConfig(BaseModel):
    """A single config-cell in the sweep matrix.

    ``extra="forbid"``: an unknown *top-level* key (a knob misplaced outside
    the ``extra:`` dict) is a loud validation error, not a silent accept.
    Before the 2026-07-10 review fix such keys were accepted onto the model
    but excluded from :func:`config_hash`, so two distinct cells could share a
    config identity and overwrite each other. Sampleable knobs that are not
    first-class fields belong under ``extra:`` (which *is* hashed).
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    temperature: float = 0.0
    top_p: float = 1.0
    max_tokens: int | None = None
    scaffold: Literal[
        "single_turn", "react", "plan_execute", "composition_pipeline", "judge_panel"
    ] = "single_turn"
    extra: dict[str, Any] = Field(default_factory=dict)


class ModelPin(BaseModel):
    """Reproducibility pin for a single sweep model.

    Added by 2026-06-15 audit P3.8 (A3 F-5). All fields optional during the
    warn-only phase; promoted to required in Phase 8 POST-SPIKE.
    """

    model_config = ConfigDict(extra="forbid")

    litellm_name: str | None = None
    litellm_alias: str | None = None
    artifact_sha: str | None = None  # GGUF or AWQ SHA, "sha256:..." form
    quantization: str | None = None  # e.g. "Q4_K_M"
    chat_template_sha: str | None = None
    system_prompt_sha: str | None = None
    prompt_version: str | None = None
    hf_revision: str | None = None


class ModelDefaults(BaseModel):
    """Per-model defaults applied to every cell using that litellm_id."""

    model_config = ConfigDict(extra="forbid")

    system_prompt: str | None = None
    # Extra request-body fields merged into call_litellm_chat() per-model.
    # Use this for backend knobs that vary by model — e.g. Ollama's
    # `think: false` to disable qwen3 reasoning (see commit ae3f1db).
    # Per-model `extra` takes precedence over `config.extra` for overlapping
    # keys; system_prompt remains a separate field.
    extra: dict[str, Any] = Field(default_factory=dict)
    # Audit P3.8 — optional reproducibility pin. Surfaced by sweep preflight
    # as a WARNING when missing; flipped to error in Phase 8 POST-SPIKE.
    model_pin: ModelPin | None = None


class SweepConfig(BaseModel):
    """Top-level sweep specification (loaded from YAML)."""

    model_config = ConfigDict(extra="forbid")

    experiment: ExperimentRef
    tasks: TaskRef
    models: list[str]  # litellm_id values
    prompts: list[PromptRef] | None = None
    configs: list[RunConfig]
    seeds: list[int]

    # Precedence (highest → lowest): task.system > model_defaults[model].system_prompt > config.extra.system_prompt
    model_defaults: dict[str, ModelDefaults] = Field(default_factory=dict)

    judges: list[str] | None = None  # litellm_ids to use as judges in Phase 2+ (ignored Phase 1)
    max_concurrency: int = 1  # local sweeps: 1 (single GPU); cloud: up to 3 (Pro tier)
    request_timeout_sec: int = 600

    # Audit P4.3 / ADR-009 amendment 2026-06-15 — explicit opt-in for sweeps that
    # knowingly grade an FT model on a contaminated suite (memorization-ceiling).
    # When both are set, the dataset-overlap preflight passes with INFO instead of
    # raising. Findings derived from such a sweep are NOT scoreboard-deployable.
    contamination_disclosed: bool = False
    tier: Literal["verified", "candidate", "informational_memorization"] | None = None

    # Audit P7.12 (A2 §F8) — prompt-variant sweep gate. Sweeps whose target
    # finding will land at importance ≥7 must declare ≥3 prompt_variants
    # (per F-013 prompt-robustness discipline) OR an explicit
    # ``prompt_robustness_exception`` reason. Preflight emits a WARN today;
    # flipped to error in Phase 8 POST-SPIKE.
    prompt_variants: list[str] | None = None
    prompt_robustness_exception: str | None = None
    # Target importance for the finding this sweep grounds. Used by the
    # preflight gate to decide whether to require prompt_variants.
    target_importance: int | None = None
    importance: int | None = None


def load_sweep(path: Path) -> SweepConfig:
    """Load a sweep config from YAML or JSON."""
    text = path.read_text(encoding="utf-8")
    raw: Any = yaml.safe_load(text) if path.suffix in {".yaml", ".yml"} else json.loads(text)
    return SweepConfig.model_validate(raw)


def config_hash(config: RunConfig) -> str:
    """Stable hash of the sampleable parameters of a RunConfig.

    Excludes `name` (cosmetic) — two RunConfigs with the same parameters and
    different names should hash to the same value.
    """
    payload = {
        "temperature": config.temperature,
        "top_p": config.top_p,
        "max_tokens": config.max_tokens,
        "scaffold": config.scaffold,
        "extra": config.extra,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def run_id(
    experiment_slug: str,
    model_litellm_id: str,
    task_slug: str,
    config_hash_str: str,
    seed: int,
    prompt_family: str | None = None,
    prompt_version: str | None = None,
) -> str:
    """Deterministic hash for a (cell) run.

    Identical inputs → identical run_id, so retries are idempotent and a
    resumable sweep can simply skip rows whose run_id already exists.
    """
    parts = [
        experiment_slug,
        model_litellm_id,
        task_slug,
        config_hash_str,
        str(seed),
        prompt_family or "default",
        prompt_version or "default",
    ]
    canonical = "|".join(parts)
    return hashlib.sha256(canonical.encode()).hexdigest()[:24]
