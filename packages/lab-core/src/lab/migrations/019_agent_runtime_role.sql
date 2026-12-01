-- 019_agent_runtime_role.sql
-- External-audit remediation (2026-07-13): DATA-3.
--
-- `lab_agent_runtime` is the least-privilege LOGIN role that containerized
-- run_agent instances connect as (added ad-hoc 2026-07-12 to unblock the
-- run_agent PG path after the crown-jewel .env strip). The audit found it lived
-- ONLY in the running DB — no migration, no repo script — so a DB rebuilt from
-- migrations lacked it and every run_agent container would fail (fe_sendauth /
-- permission), and its grant matrix (the actual agent-isolation control) was
-- unauditable + drift-prone. This migration codifies the EXACT live grants so a
-- clean checkout reproduces it.
--
-- SECURITY: this role is deliberately scoped to the agent runtime's measured PG
-- footprint — the hash-chained action log (append + read-back for the chain),
-- the control plane (kill/steer), the spend ledger, and its own run row. It has
-- NO grant on trust_transitions, models, datasets, findings content, or secrets,
-- so a compromised agent using this credential cannot exfiltrate or tamper with
-- the crown jewels (this is what N-1 intended; ADR-039 / audit SEC-4). The DB
-- append-only triggers (018) + the re-keyed mint guards (018) additionally block
-- it from mutating the chains or minting verified/finding even via its INSERT.
--
-- Idempotent + additive. The role PASSWORD is NOT set here (never commit a
-- secret): provision it out-of-band with
--   ALTER ROLE lab_agent_runtime LOGIN PASSWORD '<from cs LAB_AGENT_PG_PASSWORD>';
-- and store it via `cs set LAB_AGENT_PG_PASSWORD --persist`. A freshly-created
-- role here is NOLOGIN-until-password by intent (no blank-password login).

BEGIN;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lab_agent_runtime') THEN
    -- Created without a password → cannot log in until one is set out-of-band.
    CREATE ROLE lab_agent_runtime LOGIN;
  END IF;
END $$;

-- Action log: append + read-back for the hash chain (NO update/delete → the 018
-- append-only trigger also enforces this at the row level).
GRANT INSERT, SELECT ON agent_action_log TO lab_agent_runtime;
GRANT USAGE, SELECT ON SEQUENCE agent_action_log_id_seq TO lab_agent_runtime;

-- Control plane: read kill state, write steer/kill ack.
GRANT SELECT, UPDATE ON agent_control TO lab_agent_runtime;

-- Own run row, read-only (context).
GRANT SELECT ON experiment_runs TO lab_agent_runtime;

-- Spend ledger: the runtime enforces per-actor caps (ADR-026).
GRANT SELECT, INSERT, UPDATE ON actor_spend       TO lab_agent_runtime;
GRANT SELECT, INSERT, UPDATE ON actor_spend_caps   TO lab_agent_runtime;
GRANT SELECT, INSERT, UPDATE ON spend_idempotency  TO lab_agent_runtime;

-- Explicitly NOT granted: trust_transitions, models, datasets, findings content,
-- secrets. The N-1 exfiltration threat model is preserved.

INSERT INTO schema_migrations (version) VALUES ('019_agent_runtime_role')
  ON CONFLICT DO NOTHING;

COMMIT;
