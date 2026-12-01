-- Executor hardening level (Gate-4 security fix, design amendments 1 & §10).
-- Records the enforcement layer that actually held for a run so an OS-sandbox
-- downgrade is NEVER silent (delivery standard: no silent feature-flags-off):
--   os-confined     — the claude process ran inside a bwrap jail (workspace RW,
--                     rest of the filesystem read-only): a kernel boundary.
--   permission-only — bwrap was unavailable/unusable (e.g. nested userns); only
--                     Claude Code's in-process permission rules + its own Bash
--                     sandbox confined the run. Degraded; surfaced explicitly.
alter table council.executor_runs
  add column if not exists hardening_level text;
