"""Required env-var registry for `lab env doctor`. Added by 2026-06-15 audit P3.6."""

# Each entry: (var_name, required: bool, hint: str)
REQUIRED_ENV_VARS = [
    ("LAB_HOME", False, "Lab data root; defaults to /data/lab"),
    ("OLLAMA_API_KEY", True, "Required for Ollama Cloud routes; set to PLACEHOLDER to fail closed"),
    ("LAB_PG_DSN", True, "Postgres connection string for the lab DB"),
    ("LAB_REDIS_URL", True, "Valkey/Redis URL"),
    ("LAB_S3_ENDPOINT", True, "MinIO endpoint"),
    ("LAB_S3_BUCKET", True, "MinIO bucket name"),
    ("LAB_S3_ACCESS_KEY", True, "MinIO access key"),
    ("LAB_S3_SECRET_KEY", True, "MinIO secret key"),
    ("LAB_MLFLOW_URL", True, "MLflow tracking URL"),
    ("LAB_LITELLM_URL", True, "LiteLLM proxy URL"),
    ("LAB_LITELLM_KEY", True, "LiteLLM master key"),
    ("LAB_LLAMA_SWAP_URL", True, "llama-swap router URL"),
    (
        "PYTORCH_CUDA_ALLOC_CONF",
        False,
        "Phase 19c CUDA fragmentation mitigation; set to expandable_segments:True",
    ),
    ("MINIO_ROOT_USER", True, "MinIO root user (compose.yml interpolation)"),
    ("MINIO_ROOT_PASSWORD", True, "MinIO root password (compose.yml interpolation)"),
    ("MINIO_SECRET", True, "MinIO secret key (compose.yml interpolation)"),
    ("LITELLM_MASTER_KEY", True, "LiteLLM proxy master key (compose.yml interpolation)"),
    ("PG_M_PASSWORD", True, "Postgres password for user 'm' (compose.yml LiteLLM connection)"),
]
