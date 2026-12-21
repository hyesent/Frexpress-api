-- Story TTL cleanup. Story content and dependent event rows are deleted; compact analytics survives.
create or replace function public.expire_stories()
returns integer language plpgsql security definer set search_path = public
as $$
declare r record; deleted_count integer := 0;
begin
  for r in select s.id, s.author_id, s.expires_at from public.stories s where s.expires_at <= now() loop
    insert into public.story_analytics(story_id,author_id,total_views,rewatch_count,expires_at,viewer_breakdown,collapsed_at)
    select r.id, r.author_id,
      count(v.id)::integer,
      greatest(count(v.id) - count(distinct v.viewer_id),0)::integer,
      r.expires_at,
      jsonb_build_object('unique_viewers',count(distinct v.viewer_id)), now()
    from public.story_views v where v.story_id=r.id
    on conflict(story_id) do update set
      total_views=excluded.total_views,
      rewatch_count=excluded.rewatch_count,
      expires_at=excluded.expires_at,
      viewer_breakdown=excluded.viewer_breakdown,
      collapsed_at=excluded.collapsed_at;
    delete from public.stories where id=r.id;
    deleted_count := deleted_count + 1;
  end loop;
  return deleted_count;
end;
$$;

-- Post edit history expires 24h after the original post creation, per the plan.
create or replace function public.cleanup_post_lifecycle()
returns jsonb language plpgsql security definer set search_path = public
as $$
declare versions_deleted integer; tombstones_deleted integer; relay_refs_deleted integer;
begin
  delete from public.post_versions where purge_at <= now();
  get diagnostics versions_deleted = row_count;
  delete from public.posts where deleted_at is not null and deleted_restorable_until <= now();
  get diagnostics tombstones_deleted = row_count;
  delete from public.relay_message_refs where delivered_at is not null or expires_at <= now();
  get diagnostics relay_refs_deleted = row_count;
  return jsonb_build_object('post_versions_deleted',versions_deleted,'tombstones_deleted',tombstones_deleted,'relay_refs_deleted',relay_refs_deleted);
end;
$$;

-- Keep post versions and tombstone deadlines consistent when posts are updated/deleted.
create or replace function public.enforce_post_lifecycle()
returns trigger language plpgsql security definer set search_path = public
as $$
begin
  if tg_op='UPDATE' and (new.body is distinct from old.body) then
    if old.edit_count >= 2 or now() > old.created_at + interval '60 minutes' then
      raise exception 'Post edit window closed or edit limit reached';
    end if;
    insert into public.post_versions(post_id,body,created_at,purge_at)
    values(old.id,old.body,now(),old.created_at + interval '24 hours');
    new.edit_count := old.edit_count + 1;
    new.edited := true;
    new.edited_at := now();
  end if;
  if tg_op='UPDATE' and old.deleted_at is null and new.deleted_at is not null then
    new.deleted_restorable_until := now() + interval '24 hours';
  end if;
  return new;
end;
$$;

drop trigger if exists posts_lifecycle_trigger on public.posts;
create trigger posts_lifecycle_trigger before update on public.posts
for each row execute function public.enforce_post_lifecycle();

-- Optional scheduler. Enable pg_cron in Supabase Dashboard if it is not already enabled,
-- then run the schedule statements below manually (kept separate to avoid failing local installs).
-- select cron.schedule('frexpress-expire-stories','* * * * *','select public.expire_stories();');
-- select cron.schedule('frexpress-post-cleanup','*/5 * * * *','select public.cleanup_post_lifecycle();');
