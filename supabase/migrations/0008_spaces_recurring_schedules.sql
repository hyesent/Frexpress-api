-- Frexpress Spaces recurring schedule definitions and occurrence registry.
-- Audio, participant presence, encryption keys and transcripts remain ephemeral.
create table if not exists public.spaces_recurring (
  id uuid primary key default gen_random_uuid(),
  owner_id uuid not null references public.users(id) on delete cascade,
  title text not null check (char_length(btrim(title)) between 1 and 120),
  room_type text not null check (room_type in ('open','public','multi_speaker')),
  start_time time not null,
  end_time time not null,
  days integer[] not null check (cardinality(days) between 1 and 7),
  timezone text not null,
  group_id uuid null,
  designated_speakers uuid[] not null default '{}',
  active boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint spaces_recurring_valid_window check (end_time > start_time),
  constraint spaces_recurring_valid_days check (days <@ array[0,1,2,3,4,5,6]::integer[])
);
create index if not exists spaces_recurring_owner_active_idx on public.spaces_recurring(owner_id, active, created_at desc);
create table if not exists public.spaces_recurring_occurrences (
  id uuid primary key default gen_random_uuid(),
  recurring_id uuid not null references public.spaces_recurring(id) on delete cascade,
  occurrence_date date not null,
  space_id uuid not null,
  starts_at timestamptz not null,
  ends_at timestamptz not null,
  created_at timestamptz not null default now(),
  unique(recurring_id, occurrence_date),
  check (ends_at > starts_at)
);
create index if not exists spaces_recurring_occurrence_window_idx on public.spaces_recurring_occurrences(recurring_id, ends_at desc);
alter table public.spaces_recurring enable row level security;
alter table public.spaces_recurring_occurrences enable row level security;
-- No client policies: schedule writes/reads go through the authenticated backend service role.
