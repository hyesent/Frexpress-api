-- V1 Posts are TEXT ONLY. No media JSON or storage pointer is present.
create table if not exists public.posts (
  id uuid primary key default gen_random_uuid(),
  author_id uuid not null references public.users(id) on delete cascade,
  author_kind text not null default 'user' check(author_kind in ('user','channel')),
  body text not null check(length(trim(body)) > 0),
  visibility text not null check(visibility in ('friends','followers','global','custom')),
  excluded_ids uuid[] not null default '{}',
  location text,
  hashtags text[] not null default '{}',
  category_pills text[] not null default '{}',
  community_id uuid,
  origin_group_id uuid,
  edited boolean not null default false,
  edit_count integer not null default 0 check(edit_count between 0 and 2),
  created_at timestamptz not null default now(),
  edited_at timestamptz,
  deleted_at timestamptz,
  deleted_restorable_until timestamptz
);

create table if not exists public.post_versions (
  id uuid primary key default gen_random_uuid(),
  post_id uuid not null references public.posts(id) on delete cascade,
  body text not null,
  created_at timestamptz not null default now(),
  purge_at timestamptz not null
);

create table if not exists public.post_engagement (
  post_id uuid not null references public.posts(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  kind text not null check(kind in ('like','repost','bookmark','share','view')),
  created_at timestamptz not null default now(),
  primary key(post_id,user_id,kind)
);

create table if not exists public.comments (
  id uuid primary key default gen_random_uuid(),
  post_id uuid not null references public.posts(id) on delete cascade,
  author_id uuid not null references public.users(id) on delete cascade,
  body text not null check(length(trim(body)) > 0),
  created_at timestamptz not null default now(),
  deleted_at timestamptz
);

create table if not exists public.comment_allowlist (
  post_id uuid not null references public.posts(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  primary key(post_id,user_id)
);

create table if not exists public.post_quotes (
  id uuid primary key default gen_random_uuid(),
  post_id uuid not null references public.posts(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  added_text text not null default '',
  created_at timestamptz not null default now(),
  unique(post_id,user_id)
);

create table if not exists public.post_comment_settings (
  post_id uuid primary key references public.posts(id) on delete cascade,
  comments_enabled boolean not null default true,
  allowlist_enabled boolean not null default false
);

create index if not exists posts_created_idx on public.posts(created_at desc) where deleted_at is null;
create index if not exists posts_author_created_idx on public.posts(author_id,created_at desc);
create index if not exists posts_visibility_created_idx on public.posts(visibility,created_at desc);
create index if not exists post_versions_purge_idx on public.post_versions(purge_at);
create index if not exists comments_post_created_idx on public.comments(post_id,created_at);
