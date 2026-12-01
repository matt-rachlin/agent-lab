-- 022_diffusion_artifacts.sql
-- lab-diffusion domain artifact store + registry mirror (plan §2.2; ADR-074).
--
-- The `gen_*` tables are the durable record behind the diffusion domain: what
-- was generated (gen_artifacts), the jobs that produced it (gen_jobs), how it
-- scored (gen_scores), how artifacts derive from each other (gen_lineage, e.g.
-- refine loops / i2v chains), and a Postgres mirror of the license-aware model
-- registry (gen_models) so Heddle + ad-hoc SQL read license policy WITHOUT
-- importing lab.diffusion. ADR-074 owns this schema.
--
-- Files themselves live content-addressed on /home (never /data RAID0); these
-- rows carry only metadata + the store path.
--
-- Additive + idempotent (CREATE ... IF NOT EXISTS).

BEGIN;

-- ── artifacts ────────────────────────────────────────────────────────────────
-- Content-addressed generated media. sha256 is UNIQUE so identical outputs
-- de-duplicate and lab.diffusion.artifacts.ArtifactStore.insert_row can upsert.
CREATE TABLE IF NOT EXISTS gen_artifacts (
    id          bigserial PRIMARY KEY,
    sha256      text NOT NULL UNIQUE,
    modality    text NOT NULL,                       -- image | video | audio | mesh | text
    path        text NOT NULL,                       -- content-addressed /home path
    thumb_path  text,
    bytes       bigint NOT NULL,
    width       integer,
    height      integer,
    duration    double precision,                    -- seconds, for video/audio
    created_at  timestamptz NOT NULL DEFAULT now(),
    run_ref     text,                                -- Heddle run / labjobs id
    exp_slug    text                                 -- EXP-DNN when produced by a sweep
);
CREATE INDEX IF NOT EXISTS gen_artifacts_modality_idx ON gen_artifacts (modality);
CREATE INDEX IF NOT EXISTS gen_artifacts_created_idx  ON gen_artifacts (created_at);
CREATE INDEX IF NOT EXISTS gen_artifacts_exp_idx      ON gen_artifacts (exp_slug);

-- ── jobs ─────────────────────────────────────────────────────────────────────
-- One row per submitted generation job. cost_usd is populated only for cloud
-- jobs (ADR-073 §4); local jobs leave it NULL.
CREATE TABLE IF NOT EXISTS gen_jobs (
    id                bigserial PRIMARY KEY,
    request_json      jsonb NOT NULL,                -- the GenerationRequest
    backend           text NOT NULL,                 -- diffusers_local | comfyui | cloud
    model_id          text,                          -- registry id resolved for the run
    seed              bigint,
    status            text NOT NULL DEFAULT 'queued'
                      CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    started_at        timestamptz,
    finished_at       timestamptz,
    gpu_lease_held_ms bigint,
    error             text,
    cost_usd          numeric(10, 4)                 -- cloud only; NULL local
);
CREATE INDEX IF NOT EXISTS gen_jobs_status_idx ON gen_jobs (status, id);
CREATE INDEX IF NOT EXISTS gen_jobs_model_idx  ON gen_jobs (model_id);

-- ── scores ───────────────────────────────────────────────────────────────────
-- Metric readings on an artifact (two-axis contract: alignment + preference).
-- metric_version + judge_model + prompt_hash pin reproducibility per the eval
-- discipline.
CREATE TABLE IF NOT EXISTS gen_scores (
    id             bigserial PRIMARY KEY,
    artifact_id    bigint NOT NULL REFERENCES gen_artifacts (id) ON DELETE CASCADE,
    metric         text NOT NULL,                    -- e.g. VQAScore, HPSv2, CMMD
    value          double precision NOT NULL,
    metric_version text,
    judge_model    text,
    prompt_hash    text,
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS gen_scores_artifact_idx ON gen_scores (artifact_id);
CREATE INDEX IF NOT EXISTS gen_scores_metric_idx   ON gen_scores (metric);

-- ── lineage ──────────────────────────────────────────────────────────────────
-- Directed edges between artifacts: refine loops, i2v chains, upscale passes.
CREATE TABLE IF NOT EXISTS gen_lineage (
    id                 bigserial PRIMARY KEY,
    artifact_id        bigint NOT NULL REFERENCES gen_artifacts (id) ON DELETE CASCADE,
    parent_artifact_id bigint NOT NULL REFERENCES gen_artifacts (id) ON DELETE CASCADE,
    edge_kind          text NOT NULL,                -- refine | i2v | upscale | edit | cutout
    created_at         timestamptz NOT NULL DEFAULT now(),
    UNIQUE (artifact_id, parent_artifact_id, edge_kind)
);
CREATE INDEX IF NOT EXISTS gen_lineage_artifact_idx ON gen_lineage (artifact_id);
CREATE INDEX IF NOT EXISTS gen_lineage_parent_idx   ON gen_lineage (parent_artifact_id);

-- ── models (registry mirror) ─────────────────────────────────────────────────
-- Mirror of the per-model YAML registry (lab.diffusion.registry) so Heddle's
-- model/LoRA view + SQL read the ADR-074 license field set directly. The YAML
-- files are canonical; this table is derived and regenerated from them.
CREATE TABLE IF NOT EXISTS gen_models (
    id                     text PRIMARY KEY,         -- registry model id
    family                 text NOT NULL,
    modality               text NOT NULL DEFAULT 'image',
    params                 text,
    quant                  text,
    path                   text NOT NULL,
    vram_class             text,
    license_id             text NOT NULL,
    commercial_ok          text NOT NULL,            -- 'true' | 'false' | 'conditional'
    revenue_or_mau_gate    text,
    output_rights          text NOT NULL,
    derivative_inherits    boolean NOT NULL DEFAULT true,
    base_model             text,
    jurisdiction_exclusions text[] NOT NULL DEFAULT '{}',
    provenance_source      text NOT NULL,            -- hf-canonical | community-unverified
    format                 text NOT NULL,            -- safetensors (loader gate)
    scanned                boolean NOT NULL DEFAULT false,
    provenance_reviewed    boolean NOT NULL DEFAULT false,
    internal_only          boolean NOT NULL DEFAULT false,
    updated_at             timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS gen_models_commercial_idx ON gen_models (commercial_ok);

-- ── grants ───────────────────────────────────────────────────────────────────
-- The containerized runtime role (migration 019) may record its own generation
-- work (jobs/artifacts/scores/lineage) and READ the license registry, but never
-- rewrite the registry mirror. Guarded so a DB without the role still migrates.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lab_agent_runtime') THEN
        GRANT SELECT, INSERT, UPDATE ON gen_artifacts, gen_jobs, gen_scores, gen_lineage
            TO lab_agent_runtime;
        GRANT SELECT ON gen_models TO lab_agent_runtime;
        GRANT USAGE, SELECT ON SEQUENCE
            gen_artifacts_id_seq, gen_jobs_id_seq, gen_scores_id_seq, gen_lineage_id_seq
            TO lab_agent_runtime;
    END IF;
END $$;

INSERT INTO schema_migrations (version) VALUES ('022_diffusion_artifacts')
  ON CONFLICT DO NOTHING;

COMMIT;
