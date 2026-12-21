-- Relationship state: follow and friendship are separate; soft-block retains visibility.
create table if not exists public.follows (
  follower_id uuid not null references public.users(id) on delete cascade,
  target_id uuid not null references public.users(id) on delete cascade,
  state text not null check (state in ('pending','accepted')),
  created_at timestamptz not null default now(),
  primary key (follower_id, target_id),
  check (follower_id <> target_id)
);

create table if not exists public.friends (
  user_a uuid not null references public.users(id) on delete cascade,
  user_b uuid not null references public.users(id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key (user_a, user_b),
  check (user_a < user_b)
);

create table if not exists public.relationship_blocks (
  actor_id uuid not null references public.users(id) on delete cascade,
  target_id uuid not null references public.users(id) on delete cascade,
  kind text not null check (kind in ('soft','hard')),
  created_at timestamptz not null default now(),
  primary key (actor_id, target_id),
  check (actor_id <> target_id)
);

create index if not exists follows_target_state_idx on public.follows(target_id, state);
create index if not exists friends_user_b_idx on public.friends(user_b);
create index if not exists relationship_blocks_target_idx on public.relationship_blocks(target_id, kind);

-- Canonical relationship predicates. These are security-definer to avoid RLS recursion.
create or replace function public.is_friend(a uuid, b uuid)
returns boolean language sql stable security definer set search_path = public
as $$ select exists (select 1 from public.friends f where f.user_a = least(a,b) and f.user_b = greatest(a,b)); $$;

create or replace function public.has_hard_block(a uuid, b uuid)
returns boolean language sql stable security definer set search_path = public
as $$ select exists (select 1 from public.relationship_blocks rb where rb.kind='hard' and ((rb.actor_id=a and rb.target_id=b) or (rb.actor_id=b and rb.target_id=a))); $$;

create or replace function public.has_soft_block(a uuid, b uuid)
returns boolean language sql stable security definer set search_path = public
as $$ select exists (select 1 from public.relationship_blocks rb where rb.kind='soft' and ((rb.actor_id=a and rb.target_id=b) or (rb.actor_id=b and rb.target_id=a))); $$;

create or replace function public.can_interact(viewer uuid, subject uuid)
returns boolean language sql stable security definer set search_path = public
as $$
  select viewer is not null and subject is not null and viewer <> subject
    and not public.has_hard_block(viewer,subject)
    and not public.has_soft_block(viewer,subject)
    and (public.is_friend(viewer,subject) or exists (
      select 1 from public.users u where u.id=subject and u.is_private=false and u.deleted_at is null
    ));
$$;

create or replace function public.can_see_post(viewer uuid, post_author uuid, post_visibility text, excluded_ids uuid[] default '{}')
returns boolean language sql stable security definer set search_path = public
as $$
  select viewer is not null and not public.has_hard_block(viewer,post_author)
    and not (viewer = any(coalesce(excluded_ids,'{}'::uuid[])))
    and (viewer = post_author or post_visibility='global'
      or (post_visibility='followers' and exists(select 1 from public.follows f where f.follower_id=viewer and f.target_id=post_author and f.state='accepted'))
      or (post_visibility='friends' and public.is_friend(viewer,post_author))
      or post_visibility='custom');
$$;

create or replace function public.can_see_story(viewer uuid, story_author uuid, audience_type text, audience jsonb)
returns boolean language sql stable security definer set search_path = public
as $$
  select viewer is not null and not public.has_hard_block(viewer,story_author)
    and (viewer=story_author or (
      case when audience_type='public' then
        coalesce((audience->>'general')::boolean,false)
        or exists(select 1 from public.follows f where f.follower_id=viewer and f.target_id=story_author and f.state='accepted')
      else
        (coalesce((audience->>'all_friends')::boolean,false) and public.is_friend(viewer,story_author))
        or viewer = any(array(select jsonb_array_elements_text(coalesce(audience->'specific_ids','[]'::jsonb))::uuid))
        or viewer = any(array(select jsonb_array_elements_text(coalesce(audience->'tagged_ids','[]'::jsonb))::uuid))
      end
    ) and not (viewer = any(array(select jsonb_array_elements_text(coalesce(audience->'excluded_ids','[]'::jsonb))::uuid))));
$$;
