-- council executor ledger (design §10, R41-R43, design amendments 2 & 3).
-- Applied idempotently by `council db migrate`. db `m`, schema `council`.

-- One row per external-executor run. The `pending` row is written BEFORE spawn
-- and finalized exactly once by the adapter's parent process (finally block +
-- `council exec reap` for orphans). A SIGKILLed run left `running` past its
-- timeout is reaped to `timeout` — the ledger is never ambiguous (amendment 3).
create table if not exists council.executor_runs (
  id              uuid primary key,
  adapter         text not null,
  task            text not null,
  workspace       text not null,
  model_card      text not null,
  cc_session_id   text,                    -- Claude Code child session (stitching)
  claude_version  text,                    -- `claude --version` at invoke (R42 version pin)
  status          text not null,           -- pending|running|completed|failed|violation|timeout
  started_at      timestamptz not null default now(),
  ended_at        timestamptz,
  artifacts       jsonb,                   -- [{path, sha256, bytes}, ...]
  transcript_path text,
  usage           jsonb,                   -- token usage from the stream-json result
  reason          text
);
create index if not exists council_executor_runs_status
  on council.executor_runs (status, started_at);
create index if not exists council_executor_runs_cc_session
  on council.executor_runs (cc_session_id);

-- Dead-letter table for unparseable / unknown stream-json lines (amendment 2):
-- stream-json is an unstable surface, so garbage never crashes the adapter — it
-- lands here + emits an `executor.parse_failure` event.
create table if not exists council.executor_dead_letters (
  id               uuid primary key,
  executor_run_id  uuid references council.executor_runs(id),
  raw              text not null,
  reason           text not null,
  ts               timestamptz not null default now()
);
create index if not exists council_executor_dead_letters_run
  on council.executor_dead_letters (executor_run_id, ts);
