-- council ledger schema (design §5, R24-R26).
-- Applied idempotently by `council db migrate`. db `m`, schema `council`.

create schema if not exists council;

create table if not exists council.consultations (
  id            uuid primary key,
  session_id    text,
  parent_id     text,
  mode          text not null,          -- advise|critique|panel|delegate
  tag           text,
  model_ids     text[] not null,
  tokens_in     int,
  tokens_out    int,
  cost_usd      numeric(10,6),
  latency_ms    int,
  ok            boolean not null default true,
  created_at    timestamptz not null default now()
);

create table if not exists council.events (   -- append-only mirror of the bus, for TUI history
  event_id      uuid primary key,             -- idempotent on event_id (R26)
  ts            timestamptz not null,
  type          text not null,
  session_id    text,
  parent_id     text,
  payload       jsonb not null
);
create index if not exists council_events_session_ts on council.events (session_id, ts);

create table if not exists council.outcomes (
  consultation_id uuid primary key references council.consultations(id),
  changed         boolean not null,
  note            text,
  marked_at       timestamptz not null default now()
);
