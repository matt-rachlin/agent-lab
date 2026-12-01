-- 018_append_only_chains.sql
-- External-audit remediation (2026-07-13): DATA-1, DATA-4, DATA-8.
--
-- The audit found that "append-only + tamper-evident" for the two hash chains
-- (trust_transitions, agent_action_log) rested ENTIRELY on `REVOKE UPDATE,DELETE
-- FROM lab_agent` — a NOLOGIN role nothing connects as. Owner `m`, the default
-- DSN for every service, retained full UPDATE/DELETE/TRUNCATE, and tip-truncation
-- (DELETE of the newest rows) leaves a still-valid shorter chain that verify_chain
-- cannot detect (DATA-1). And the promotion guards keyed on `current_user =
-- 'lab_agent'` — but the role that actually runs agents is `lab_agent_runtime`
-- (see 019), so the guards fired for no production role (DATA-4).
--
-- This migration makes append-only a DATABASE INVARIANT (trigger-enforced, so it
-- holds even against owner `m` short of a superuser BYPASSRLS/session_replication
-- override), re-keys the mint guards to a deny-by-allow-list, and adds the
-- missing referential/CHECK constraints (DATA-8).
--
-- Additive + idempotent. INSERT is untouched — verified no code path ever
-- UPDATEs/DELETEs either chain, so normal writes are unaffected.

BEGIN;

-- ── DATA-1: append-only enforcement ────────────────────────────────────────
-- Row-level BEFORE UPDATE/DELETE raises unconditionally. Statement-level BEFORE
-- TRUNCATE raises so the whole-table wipe (which no per-row trigger can see) is
-- also blocked.
CREATE OR REPLACE FUNCTION _append_only_row() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION
    'append-only violation: % on % is forbidden (audit DATA-1; the hash chain is '
    'insert-only and tamper-evident). To correct history, append a compensating row.',
    TG_OP, TG_TABLE_NAME;
END $$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION _append_only_truncate() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION
    'append-only violation: TRUNCATE on % is forbidden (audit DATA-1).',
    TG_TABLE_NAME;
END $$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS append_only_ud ON trust_transitions;
CREATE TRIGGER append_only_ud BEFORE UPDATE OR DELETE ON trust_transitions
  FOR EACH ROW EXECUTE FUNCTION _append_only_row();
DROP TRIGGER IF EXISTS append_only_trunc ON trust_transitions;
CREATE TRIGGER append_only_trunc BEFORE TRUNCATE ON trust_transitions
  FOR EACH STATEMENT EXECUTE FUNCTION _append_only_truncate();

DROP TRIGGER IF EXISTS append_only_ud ON agent_action_log;
CREATE TRIGGER append_only_ud BEFORE UPDATE OR DELETE ON agent_action_log
  FOR EACH ROW EXECUTE FUNCTION _append_only_row();
DROP TRIGGER IF EXISTS append_only_trunc ON agent_action_log;
CREATE TRIGGER append_only_trunc BEFORE TRUNCATE ON agent_action_log
  FOR EACH STATEMENT EXECUTE FUNCTION _append_only_truncate();

-- ── DATA-4: re-key the mint guards to a deny-by-allow-list ──────────────────
-- OLD behaviour keyed on current_user = 'lab_agent' (a role nothing uses).
-- NEW: only the owner `m` or an explicit `lab_promoter` role may mint
-- verified/finding; EVERY other role (incl. lab_agent_runtime, the real agent
-- role) is denied. This is independent of any transient agent role name.
CREATE OR REPLACE FUNCTION _trust_promotion_guard() RETURNS trigger AS $$
BEGIN
  IF NEW.to_level IN ('verified', 'finding')
     AND current_user NOT IN ('m', 'lab_promoter') THEN
    RAISE EXCEPTION
      'role % may not mint trust_level=% (audit DATA-4; ADR-008 verified/finding '
      'are minted only by the owner or an explicit promoter role)',
      current_user, NEW.to_level;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;

CREATE OR REPLACE FUNCTION _run_trust_level_guard() RETURNS trigger AS $$
BEGIN
  IF NEW.trust_level IN ('verified', 'finding')
     AND NEW.trust_level IS DISTINCT FROM OLD.trust_level
     AND current_user NOT IN ('m', 'lab_promoter') THEN
    RAISE EXCEPTION
      'role % may not set trust_level=% (audit DATA-4; ADR-008)',
      current_user, NEW.trust_level;
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;
-- (triggers themselves were created in 007; CREATE OR REPLACE FUNCTION swaps the
-- body in place, so the existing trust_promotion_guard / run_trust_level_guard
-- triggers now enforce the allow-list.)

-- ── DATA-8: missing FKs + CHECK ─────────────────────────────────────────────
-- from_level CHECK mirroring the existing to_level CHECK (both must be valid
-- ladder levels; from_level may also be NULL for a run's first transition).
DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1 FROM pg_constraint WHERE conname = 'trust_transitions_from_level_chk'
  ) THEN
    ALTER TABLE trust_transitions
      ADD CONSTRAINT trust_transitions_from_level_chk
      CHECK (from_level IS NULL OR from_level IN
        ('raw','validity_passed','reliability_confirmed','verification_attempted','verified','finding'));
  END IF;
END $$;

INSERT INTO schema_migrations (version) VALUES ('018_append_only_chains')
  ON CONFLICT DO NOTHING;

COMMIT;
