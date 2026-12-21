create table if not exists public.channels (
  id uuid primary key default gen_random_uuid(),
  business_name text not null,
  creator_user_id uuid not null references public.users(id) on delete restrict,
  login_phone_e164 text unique,
  tier smallint not null default 0 check(tier in (0,1)),
  badge text,
  created_at timestamptz not null default now()
);

create table if not exists public.channel_admins (
  channel_id uuid not null references public.channels(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  role text not null default 'admin' check(role in ('owner','admin')),
  created_at timestamptz not null default now(),
  primary key(channel_id,user_id)
);

create table if not exists public.communities (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  created_by uuid not null references public.users(id) on delete restrict,
  created_at timestamptz not null default now()
);

create table if not exists public.community_groups (
  id uuid primary key default gen_random_uuid(),
  community_id uuid not null references public.communities(id) on delete cascade,
  parent_group_id uuid references public.community_groups(id) on delete cascade,
  name text not null,
  created_at timestamptz not null default now()
);

create table if not exists public.community_admins (
  community_id uuid not null references public.communities(id) on delete cascade,
  group_id uuid references public.community_groups(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  position_tag text,
  level integer not null default 1,
  appointed_by uuid references public.users(id) on delete set null,
  created_at timestamptz not null default now(),
  primary key(community_id,group_id,user_id)
);

create index if not exists community_groups_parent_idx on public.community_groups(parent_group_id);
create index if not exists community_admins_user_idx on public.community_admins(user_id);
