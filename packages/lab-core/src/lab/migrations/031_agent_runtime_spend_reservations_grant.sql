-- 031_agent_runtime_spend_reservations_grant.sql
--
-- Extends the `lab_agent_runtime` least-privilege LOGIN role (created in 019)
-- with access to the `spend_reservations` table (created later, in 028).
--
-- The containerized agent runtime MUST reserve spend (ADR-026) before every
-- model call: lab.platform.spend.reserve_spend() does SELECT (outstanding
-- reservations) + INSERT (the reservation) and later UPDATE (finalize/release).
-- 019 granted actor_spend / actor_spend_caps / spend_idempotency but predates
-- 028, so the reservation table was never granted — every containerized model
-- call fails with `InsufficientPrivilege: permission denied for table
-- spend_reservations`, i.e. a real containerized agent cannot call a model at
-- all. (Surfaced 2026-07-21 by the R4 containerized coder-body serve.)
--
-- SELECT/INSERT/UPDATE mirror the actor_spend grants; reservation_id is a text
-- PK so there is no sequence to grant. No DELETE (reservations are settled by
-- status update, never removed — see spend.py finalize/release).

GRANT SELECT, INSERT, UPDATE ON spend_reservations TO lab_agent_runtime;
