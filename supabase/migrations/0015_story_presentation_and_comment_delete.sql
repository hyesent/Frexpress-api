-- Phase 6.1: story presentation metadata and owner-authorized comment deletion.
alter table public.stories add column if not exists background_id smallint not null default 1
  check (background_id between 1 and 6);
alter table public.stories add column if not exists font_style text not null default 'clean'
  check (font_style in ('clean','editorial','rounded','mono'));
alter table public.stories add column if not exists text_color text not null default '#ffffff'
  check (text_color ~ '^#[0-9a-fA-F]{6}$');

create or replace function public.delete_post_comment(p_comment_id uuid)
returns jsonb
language plpgsql
security definer
set search_path=public
as $$
declare
  v_author uuid;
  v_post_author uuid;
begin
  if auth.uid() is null then raise exception 'Authentication required'; end if;
  select c.author_id, p.author_id
    into v_author, v_post_author
  from public.comments c
  join public.posts p on p.id=c.post_id
  where c.id=p_comment_id and c.deleted_at is null;

  if not found then raise exception 'Comment not found'; end if;
  if auth.uid() <> v_author and auth.uid() <> v_post_author then
    raise exception 'You are not allowed to delete this comment';
  end if;

  update public.comments set deleted_at=now() where id=p_comment_id;
  return jsonb_build_object('deleted',true,'comment_id',p_comment_id);
end;
$$;
revoke all on function public.delete_post_comment(uuid) from public;
grant execute on function public.delete_post_comment(uuid) to authenticated;


-- A post view is a unique viewer/post pair. Reopening the same post updates
-- last_viewed_at in history but must not increase the public engagement count.
create or replace function public.get_public_post_view_count(p_post_id uuid)
returns bigint
language sql
stable
security definer
set search_path=public
as $$
  select count(*)::bigint
  from public.post_engagement e
  join public.posts p on p.id=e.post_id
  where e.post_id=p_post_id
    and e.kind='view'
    and p.deleted_at is null
    and public.can_see_post(auth.uid(),p.author_id,p.visibility,p.excluded_ids);
$$;
revoke all on function public.get_public_post_view_count(uuid) from public;
grant execute on function public.get_public_post_view_count(uuid) to authenticated;
