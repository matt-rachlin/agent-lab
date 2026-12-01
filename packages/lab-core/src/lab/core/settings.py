"""Pydantic-managed lab settings loaded from env / .env."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Lab runtime configuration."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_prefix="LAB_",
        extra="ignore",
    )

    home: Path = Field(default=Path("/data/lab"), description="Lab artifacts root")
    # Path roots — added 2026-06-15 audit P3.1 to make the lab re-rootable.
    # All default to the m-box layout under /data/lab; override via env
    # (LAB_DATA_HOME, LAB_CODE_ROOT, ...) or programmatically (Settings(...)).
    data_home: Path = Field(
        default=Path("/data/lab"),
        description="Datasets, models, FT artifacts, cache root.",
    )
    code_root: Path = Field(
        default=Path("/data/lab/code"),
        description="Repo root (this checkout).",
    )
    services_root: Path = Field(
        default=Path("/data/lab/services"),
        description="Podman compose state, bind mounts, litellm key file.",
    )
    runs_root: Path = Field(
        default=Path("/data/lab/runs"),
        description="harbor-jobs trajectories + sweep stdout logs.",
    )
    models_root: Path = Field(
        default=Path("/data/lab/models"),
        description="HF/AWQ model weights cache.",
    )
    ft_root: Path = Field(
        default=Path("/data/lab/ft"),
        description="Fine-tune artifacts root.",
    )
    kb_root: Path = Field(
        default=Path("~/db/kb").expanduser(),
        description="Knowledge-base root directory (lab.rag).",
    )
    hf_cache_root: Path = Field(
        default=Path("/data/lab/services/hf-cache"),
        description=(
            "Host directory bind-mounted into the sandbox at /hf-cache for the "
            "Phase 7 cross-encoder reranker. Shared rw across cells so the "
            "~1.5 GB Qwen3-Reranker weights download only once."
        ),
    )
    diffusion_store_root: Path = Field(
        default=Path("~/lab-diffusion-store").expanduser(),
        description=(
            "Content-addressed store for generated media (lab.diffusion.artifacts). "
            "On /home (555 GB free), never /data RAID0 (ADR-074 rule 6 / plan §2.2)."
        ),
    )
    diffusion_hf_cache: Path = Field(
        default=Path("~/.cache/huggingface-diffusion").expanduser(),
        description=(
            "Dedicated HuggingFace cache for diffusion weights. The box default "
            "~/.cache/huggingface is a symlink onto /data RAID0; diffusion weights "
            "live here on /home instead. The diffusers backend pins HF_HOME / "
            "HF_HUB_CACHE to this dir BEFORE any diffusers/huggingface import "
            "resolves paths (ADR-073 §1 / plan §3 disk-routing rule)."
        ),
    )
    pg_dsn: str = Field(default="postgresql://m@/lab")
    redis_url: str = Field(default="redis://localhost:6379/0")

    # Shared psycopg connection pool (lab.core.pg_pool). Sized for the handful
    # of concurrent tool calls that hit the control/trust/spend ledgers; a
    # per-call TCP handshake was the previous (slow) behaviour. Pool is lazy —
    # min_size=0 means zero connections until the first checkout, so tests and
    # PG-less paths pay nothing.
    pg_pool_max_size: int = Field(
        default=8, description="Max connections in the shared psycopg pool."
    )
    pg_pool_timeout_sec: float = Field(
        default=10.0, description="Seconds to wait for a free pooled connection before erroring."
    )

    s3_endpoint: str = Field(default="http://localhost:9000")
    s3_bucket: str = Field(default="lab")
    s3_access_key: str = Field(default="labadmin")
    s3_secret_key: str = Field(default="")

    mlflow_url: str = Field(default="http://localhost:5050")
    litellm_url: str = Field(
        default="http://127.0.0.1:14000"
    )  # socat hostfwd; direct :4000 publish dies after container restarts (see runbooks)
    litellm_key: str = Field(default="")

    ollama_local_url: str = Field(default="http://localhost:11434")
    ollama_cloud_url: str = Field(default="https://ollama.com")

    # Phase 19b/19c — llama-swap multi-model orchestrator. The
    # :class:`lab.core.model_pool.ModelPool` defaults to this URL for
    # pre-flight / predictive-load / teardown calls.
    llama_swap_url: str = Field(default="http://localhost:8080")


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings  # noqa: PLW0603  # reason: module-level singleton, by design
    if _settings is None:
        _settings = Settings()
    return _settings
