-- Frexpress² V1: identity and profile foundation
create extension if not exists pgcrypto;
create extension if not exists citext;

create table if not exists public.users (
  id uuid primary key references auth.users(id) on delete cascade,
  phone_e164 text unique,
  username citext not null unique,
  display_name text,
  bio text,
  web_link text,
  location text,
  gender text,
  job text,
  dob date not null,
  age_class text not null check (age_class in ('teen','adult')),
  is_private boolean not null default true,
  verified_tier text check (verified_tier is null or verified_tier in ('celebrity')),
  liked_posts_public boolean not null default false,
  bookmarks_public boolean not null default false,
  comments_public boolean not null default false,
  joined_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  deleted_at timestamptz,
  constraint users_username_format check (username::text ~ '^[A-Za-z0-9_.]{3,30}$')
);

create table if not exists public.recovery_methods (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  kind text not null check (kind in ('gmail','passcode','security_questions','other')),
  payload jsonb not null,
  created_at timestamptz not null default now()
);

create table if not exists public.devices (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  device_id text not null,
  label text,
  last_seen_at timestamptz,
  revoked_at timestamptz,
  created_at timestamptz not null default now(),
  unique(user_id, device_id)
);

-- Metadata for app-managed device sessions only. Supabase Auth remains the credential/session authority.
create table if not exists public.sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  device_id uuid references public.devices(id) on delete set null,
  token_hash text,
  expires_at timestamptz not null,
  revoked_at timestamptz,
  created_at timestamptz not null default now()
);

create table if not exists public.celebrity_profiles (
  user_id uuid primary key references public.users(id) on delete cascade,
  verification_docs jsonb,
  verified_at timestamptz,
  badge text not null default 'purple_tick'
);

create table if not exists public.fan_accounts (
  id uuid primary key default gen_random_uuid(),
  owner_user_id uuid not null references public.users(id) on delete cascade,
  celebrity_user_id uuid not null references public.users(id) on delete cascade,
  handle citext not null unique,
  approved_at timestamptz,
  created_at timestamptz not null default now(),
  check (owner_user_id <> celebrity_user_id)
);

create index if not exists recovery_methods_user_idx on public.recovery_methods(user_id);
create index if not exists devices_user_idx on public.devices(user_id);
create index if not exists sessions_user_idx on public.sessions(user_id);
