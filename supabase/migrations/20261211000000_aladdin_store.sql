-- Aladdin AI persistent store (used when SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are set).
-- Run once in the Supabase SQL editor, or with the Supabase CLI: supabase db push.

-- One row holds the whole personal data set (memories, notes, calendar, file metadata).
create table if not exists public.aladdin_state (
  id          text primary key,
  data        jsonb not null,
  updated_at  timestamptz not null default now()
);

-- Generated images and uploaded text files, base64 encoded.
create table if not exists public.aladdin_blobs (
  key           text primary key,
  content_type  text not null,
  data_base64   text not null,
  created_at    timestamptz not null default now()
);

-- Row-level security ON with no policies: the anon and authenticated roles get
-- nothing. Only the service role key (server side) can read or write these tables.
alter table public.aladdin_state enable row level security;
alter table public.aladdin_blobs enable row level security;
