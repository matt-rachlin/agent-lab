-- 027_authz_ratchet.sql
-- Durable earned-autonomy state and append-only promotion evidence (ADR-013).
-- No runtime-role grants: an agent cannot mint its own authorization evidence.
BEGIN;
CREATE TABLE IF NOT EXISTS authz_ratchet_state (
    actor          text NOT NULL,
    side_effect    text NOT NULL,
    workflow       text NOT NULL,
    clean_streak   bigint NOT NULL DEFAULT 0 CHECK (clean_streak >= 0),
    ratcheted      boolean NOT NULL DEFAULT false,
    promotion_ref  text,
    updated_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (actor, side_effect, workflow),
    CHECK (side_effect <> 'irreversible' OR NOT ratcheted)
);
CREATE TABLE IF NOT EXISTS authz_ratchet_events (
    id                    bigserial PRIMARY KEY,
    created_at            timestamptz NOT NULL DEFAULT now(),
    actor                 text NOT NULL,
    side_effect           text NOT NULL,
    workflow              text NOT NULL,
    event_type            text NOT NULL CHECK (event_type IN ('clean', 'incident', 'promotion')),
    prior_clean_streak    bigint NOT NULL CHECK (prior_clean_streak >= 0),
    clean_streak          bigint NOT NULL CHECK (clean_streak >= 0),
    prior_ratcheted       boolean NOT NULL,
    ratcheted             boolean NOT NULL,
    promotion_ref         text,
    approved_by           text,
    signature             text,
    promotion_payload     jsonb,
    CHECK (side_effect <> 'irreversible' OR NOT ratcheted),
    CHECK (
        (event_type = 'promotion'
         AND NOT prior_ratcheted AND ratcheted
         AND promotion_ref IS NOT NULL
         AND approved_by IS NOT NULL
         AND signature IS NOT NULL
         AND promotion_payload IS NOT NULL)
        OR
        (event_type <> 'promotion'
         AND promotion_ref IS NULL
         AND approved_by IS NULL
         AND signature IS NULL
         AND promotion_payload IS NULL)
    )
);
CREATE INDEX IF NOT EXISTS authz_ratchet_events_key_idx
    ON authz_ratchet_events (actor, side_effect, workflow, id);
CREATE OR REPLACE FUNCTION _authz_ratchet_promotion_guard() RETURNS trigger AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.ratcheted THEN
      RAISE EXCEPTION 'authz ratchet cannot be inserted in a promoted state';
    END IF;
    RETURN NEW;
  END IF;
  IF NOT OLD.ratcheted AND NEW.ratcheted AND (
    NEW.promotion_ref IS NULL
    OR NEW.promotion_ref IS NOT DISTINCT FROM OLD.promotion_ref
    OR NOT EXISTS (
    SELECT 1 FROM authz_ratchet_events e
     WHERE e.actor = NEW.actor
       AND e.side_effect = NEW.side_effect
       AND e.workflow = NEW.workflow
       AND e.event_type = 'promotion'
       AND e.promotion_ref = NEW.promotion_ref
       AND e.clean_streak = NEW.clean_streak
       AND e.ratcheted
       AND e.id > COALESCE((
         SELECT max(i.id) FROM authz_ratchet_events i
          WHERE i.actor = NEW.actor
            AND i.side_effect = NEW.side_effect
            AND i.workflow = NEW.workflow
            AND i.event_type = 'incident'
       ), 0)
    )
  ) THEN
    RAISE EXCEPTION 'authz ratchet promotion requires append-only signed approval evidence';
  END IF;
  RETURN NEW;
END $$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS authz_ratchet_promotion_guard ON authz_ratchet_state;
CREATE TRIGGER authz_ratchet_promotion_guard
  BEFORE INSERT OR UPDATE ON authz_ratchet_state
  FOR EACH ROW EXECUTE FUNCTION _authz_ratchet_promotion_guard();
DROP TRIGGER IF EXISTS append_only_ud ON authz_ratchet_events;
CREATE TRIGGER append_only_ud BEFORE UPDATE OR DELETE ON authz_ratchet_events
  FOR EACH ROW EXECUTE FUNCTION _append_only_row();
DROP TRIGGER IF EXISTS append_only_trunc ON authz_ratchet_events;
CREATE TRIGGER append_only_trunc BEFORE TRUNCATE ON authz_ratchet_events
  FOR EACH STATEMENT EXECUTE FUNCTION _append_only_truncate();
INSERT INTO schema_migrations (version) VALUES ('027_authz_ratchet') ON CONFLICT DO NOTHING;
COMMIT;
