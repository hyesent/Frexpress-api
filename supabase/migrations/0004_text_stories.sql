-- V1 Stories are TEXT ONLY. Media columns are intentionally omitted.
create table if not exists public.stories (
  id uuid primary key default gen_random_uuid(),
  author_id uuid not null references public.users(id) on delete cascade,
  kind text not null default 'text' check(kind='text'),
  body text not null check(length(trim(body)) > 0),
  audience_type text not null check(audience_type in ('public','private')),
  audience jsonb not null default '{"general":true,"all_friends":false,"specific_ids":[],"excluded_ids":[],"tagged_ids":[]}'::jsonb,
  comments_enabled boolean not null default true,
  likes_enabled boolean not null default true,
  chosen_ttl interval not null check(chosen_ttl >= interval '30 minutes'),
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  constraint stories_expiry_after_creation check(expires_at > created_at)
);

create table if not exists public.story_views (
  id uuid primary key default gen_random_uuid(),
  story_id uuid not null references public.stories(id) on delete cascade,
  viewer_id uuid not null references public.users(id) on delete cascade,
  viewed_at timestamptz not null default now()
);

create table if not exists public.story_comments (
  id uuid primary key default gen_random_uuid(),
  story_id uuid not null references public.stories(id) on delete cascade,
  author_id uuid not null references public.users(id) on delete cascade,
  body text not null check(length(trim(body)) > 0),
  created_at timestamptz not null default now()
);

create table if not exists public.story_likes (
  story_id uuid not null references public.stories(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key(story_id,user_id)
);

-- Analytics intentionally survives deletion of the story content row.
create table if not exists public.story_analytics (
  story_id uuid primary key,
  author_id uuid not null references public.users(id) on delete cascade,
  total_views integer not null default 0,
  rewatch_count integer not null default 0,
  expires_at timestamptz not null,
  viewer_breakdown jsonb not null default '{}'::jsonb,
  collapsed_at timestamptz
);

create index if not exists stories_expiry_idx on public.stories(expires_at);
create index if not exists stories_author_created_idx on public.stories(author_id,created_at desc);
create index if not exists story_views_story_viewer_idx on public.story_views(story_id,viewer_id);
create index if not exists story_comments_story_idx on public.story_comments(story_id,created_at);
