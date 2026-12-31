-- Phase 6.4: count one view per authenticated viewer for each post.
-- Carry forward viewer identities recorded by the older post_engagement
-- implementation before consolidating duplicates in the event table.
insert into public.post_view_events(post_id, viewer_id, viewed_at)
select e.post_id, e.user_id, e.created_at
from public.post_engagement e
join public.posts p on p.id = e.post_id
where e.kind = 'view'
  and e.user_id <> p.author_id
  and p.deleted_at is null
  and not exists (
    select 1 from public.post_view_events existing
    where existing.post_id = e.post_id
      and existing.viewer_id = e.user_id
  );

-- The post author is never a viewer of their own post.
delete from public.post_view_events v
using public.posts p
where p.id = v.post_id
  and p.author_id = v.viewer_id;

-- Preserve the first recorded view when cleaning up historical duplicates.
with ranked_views as (
  select id,
         row_number() over (
           partition by post_id, viewer_id
           order by viewed_at asc, id asc
         ) as row_number
  from public.post_view_events
)
delete from public.post_view_events e
using ranked_views r
where e.id = r.id
  and r.row_number > 1;

create unique index if not exists post_view_events_post_viewer_uidx
  on public.post_view_events(post_id, viewer_id);

-- The event table is the source of truth for both the public counter and the
-- author's viewer list. Repeated visits still refresh the private recent-view
-- history, but cannot create another public view row.
create or replace function public.record_post_view(p_post_id uuid)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  me uuid := auth.uid();
  author uuid;
  vis text;
  excluded uuid[];
  prior_rank smallint;
  inserted_event_id bigint;
  newly_recorded boolean := false;
  total_views bigint;
  unique_viewers bigint;
begin
  if me is null then
    raise exception 'Authentication required';
  end if;

  select author_id, visibility, excluded_ids
    into author, vis, excluded
  from public.posts
  where id = p_post_id
    and deleted_at is null;

  if author is null
     or not public.can_see_post(me, author, vis, excluded) then
    raise exception 'Post not available';
  end if;

  -- Authors viewing their own posts never count as viewers.
  if me = author then
    return jsonb_build_object(
      'recorded', false,
      'reason', 'author_view'
    );
  end if;

  insert into public.post_view_events(post_id, viewer_id)
  values (p_post_id, me)
  on conflict (post_id, viewer_id) do nothing
  returning id into inserted_event_id;

  newly_recorded := inserted_event_id is not null;

  -- Keep the existing 100-item recent-view history useful even when this
  -- viewer has already been counted for the post.
  perform pg_advisory_xact_lock(hashtextextended(me::text, 0));
  select recency_rank
    into prior_rank
  from public.post_view_history
  where user_id = me
    and post_id = p_post_id;

  if prior_rank is not null then
    update public.post_view_history
       set recency_rank = recency_rank - 1
     where user_id = me
       and recency_rank > prior_rank;

    update public.post_view_history
       set recency_rank = 100,
           last_viewed_at = now()
     where user_id = me
       and post_id = p_post_id;
  else
    delete from public.post_view_history
     where user_id = me
       and recency_rank = 1;

    update public.post_view_history
       set recency_rank = recency_rank - 1
     where user_id = me;

    insert into public.post_view_history(
      user_id, post_id, first_viewed_at, last_viewed_at, recency_rank
    ) values (
      me, p_post_id, now(), now(), 100
    );
  end if;

  select count(*)
    into total_views
  from public.post_view_events
  where post_id = p_post_id;

  -- The unique index guarantees this equals the number of distinct viewers.
  unique_viewers := total_views;

  return jsonb_build_object(
    'recorded', newly_recorded,
    'reason', case when newly_recorded then 'first_view' else 'already_viewed' end,
    'total_views', total_views,
    'unique_viewers', unique_viewers,
    'repeat_views', 0
  );
end;
$$;

revoke all on function public.record_post_view(uuid) from public;
grant execute on function public.record_post_view(uuid) to authenticated;

-- Keep public visibility checks, but read from the same table used by the
-- author's identity-resolved viewer list and post analytics.
create or replace function public.get_public_post_view_count(p_post_id uuid)
returns bigint
language sql
stable
security definer
set search_path = public
as $$
  select count(*)::bigint
  from public.post_view_events v
  join public.posts p on p.id = v.post_id
  where v.post_id = p_post_id
    and p.deleted_at is null
    and public.can_see_post(
      auth.uid(), p.author_id, p.visibility, p.excluded_ids
    );
$$;

revoke all on function public.get_public_post_view_count(uuid) from public;
grant execute on function public.get_public_post_view_count(uuid) to authenticated;
