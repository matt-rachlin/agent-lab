#!/usr/bin/env bash
# LABJOBS_EXEMPT: one-time bootstrap; runs in seconds.
# Bootstrap the scoped Postgres role for containerized agent runtime.
#
# Creates (or updates) the lab_agent_runtime role with a fresh password,
# grants least-privilege access on the lab database, and stores the
# password in cs so lab-dispatch can inject it into containers.
#
# Usage:
#   scripts/bootstrap_lab_agent_runtime_pg_role.sh
#
# Requires:
#   - psql connected to the host Postgres as a superuser
#   - cs helper on PATH

set -euo pipefail

PW="$(openssl rand -hex 32)"
DB="${LAB_DB:-lab}"

psql -d "$DB" -v ON_ERROR_STOP=1 <<EOF
DO \$\$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lab_agent_runtime') THEN
        CREATE ROLE lab_agent_runtime WITH LOGIN PASSWORD '$PW';
    ELSE
        ALTER ROLE lab_agent_runtime WITH PASSWORD '$PW';
    END IF;
END \$\$;

GRANT USAGE ON SCHEMA public TO lab_agent_runtime;

-- Tables the agent runtime writes
GRANT SELECT, INSERT ON public.agent_action_log TO lab_agent_runtime;
GRANT SELECT, UPDATE ON public.agent_control TO lab_agent_runtime;
GRANT SELECT, INSERT, UPDATE ON public.experiment_runs TO lab_agent_runtime;
GRANT SELECT, INSERT ON public.agent_logs TO lab_agent_runtime;
GRANT SELECT, INSERT ON public.trust_transitions TO lab_agent_runtime;
GRANT SELECT, INSERT, UPDATE ON public.actor_spend TO lab_agent_runtime;

-- Read-only tables
GRANT SELECT ON public.actor_spend_caps TO lab_agent_runtime;
GRANT SELECT ON public.experiments TO lab_agent_runtime;
GRANT SELECT ON public.spend_idempotency TO lab_agent_runtime;

-- Defense in depth: revoke from sensitive tables if they exist
DO \$\$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = 'trust') THEN
        EXECUTE 'REVOKE ALL ON public.trust FROM lab_agent_runtime';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = 'public' AND tablename = 'secrets') THEN
        EXECUTE 'REVOKE ALL ON public.secrets FROM lab_agent_runtime';
    END IF;
END \$\$;

-- Sequences for INSERTs
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO lab_agent_runtime;
EOF

echo "$PW" | cs set LAB_AGENT_RUNTIME_PG_PASSWORD --persist

echo "lab_agent_runtime role bootstrapped on database '$DB' and password stored in cs as LAB_AGENT_RUNTIME_PG_PASSWORD"
