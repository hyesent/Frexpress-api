-- Phase 6.3: persist Story locations and make comment likes safe under RLS.
alter table public.stories
  add column if not exists location text null;

alter table public.stories drop constraint if exists stories_location_length_check;
alter table public.stories add constraint stories_location_length_check
  check (location is null or char_length(location) <= 120);

-- Use a SECURITY DEFINER RPC so clients do not need broad INSERT/DELETE
-- policies on comment_likes. The function still enforces the same visibility
-- and interaction rules before changing a like.
create or replace function public.set_comment_like(p_comment_id uuid, p_active boolean default true)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  v_author uuid;
  v_post_author uuid;
  v_visibility text;
  v_excluded uuid[];
  v_deleted timestamptz;
begin
  if auth.uid() is null then
    raise exception 'Authentication required';
  end if;

  select c.author_id, p.author_id, p.visibility, coalesce(p.excluded_ids, '{}'::uuid[]), c.deleted_at
    into v_author, v_post_author, v_visibility, v_excluded, v_deleted
  from public.comments c
  join public.posts p on p.id = c.post_id
  where c.id = p_comment_id;

  if not found or v_deleted is not null then
    raise exception 'Comment not found';
  end if;
  if not public.can_see_post(auth.uid(), v_post_author, v_visibility, v_excluded) then
    raise exception 'You cannot interact with this comment';
  end if;
  if auth.uid() <> v_post_author and not public.can_interact(auth.uid(), v_post_author) then
    raise exception 'You cannot interact with this account';
  end if;

  if coalesce(p_active, true) then
    insert into public.comment_likes(comment_id, user_id)
    values (p_comment_id, auth.uid())
    on conflict (comment_id, user_id) do nothing;
  else
    delete from public.comment_likes
    where comment_id = p_comment_id and user_id = auth.uid();
  end if;

  return jsonb_build_object(
    'comment_id', p_comment_id,
    'liked', coalesce(p_active, true),
    'like_count', (select count(*) from public.comment_likes where comment_id = p_comment_id)
  );
end;
$$;

revoke all on function public.set_comment_like(uuid, boolean) from public;
grant execute on function public.set_comment_like(uuid, boolean) to authenticated;
