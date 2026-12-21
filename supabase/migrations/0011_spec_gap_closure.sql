-- Frexpress²: security and feature-contract closure. Chat bodies remain ephemeral.

-- Country is an explicit, user-editable feed-location field; location remains free-form profile text.
alter table public.users add column if not exists country text;

-- Compute age class from DOB on creation and prevent edits to identity/compliance fields.
create or replace function public.protect_profile_identity_fields()
returns trigger language plpgsql security definer set search_path=public as $$
begin
  if tg_op='INSERT' then
    if new.dob is null then raise exception 'Date of birth is required'; end if;
    new.age_class := case when new.dob > (current_date - interval '18 years')::date then 'teen' else 'adult' end;
    new.verified_tier := null;
    new.joined_at := coalesce(new.joined_at, now());
    return new;
  end if;
  if new.id is distinct from old.id
     or new.phone_e164 is distinct from old.phone_e164
     or new.dob is distinct from old.dob
     or new.age_class is distinct from old.age_class
     or new.verified_tier is distinct from old.verified_tier
     or new.joined_at is distinct from old.joined_at
     or new.created_at is distinct from old.created_at then
    raise exception 'Identity and verification fields cannot be changed';
  end if;
  return new;
end $$;
drop trigger if exists users_protect_identity_fields on public.users;
create trigger users_protect_identity_fields before insert or update on public.users
for each row execute function public.protect_profile_identity_fields();

-- Story settings are writable only by their author; API exposes both toggles.

-- Private, de-duplicated post browsing history. A revisit updates last_viewed_at.
create table if not exists public.post_view_history (
  user_id uuid not null references public.users(id) on delete cascade,
  post_id uuid not null references public.posts(id) on delete cascade,
  first_viewed_at timestamptz not null default now(),
  last_viewed_at timestamptz not null default now(),
  primary key(user_id,post_id)
);
create index if not exists post_view_history_user_recent_idx on public.post_view_history(user_id,last_viewed_at desc);
alter table public.post_view_history enable row level security;
create policy post_view_history_owner_select on public.post_view_history for select to authenticated using(user_id=auth.uid());
create policy post_view_history_owner_insert on public.post_view_history for insert to authenticated with check(user_id=auth.uid() and exists(select 1 from public.posts p where p.id=post_id and p.deleted_at is null and public.can_see_post(auth.uid(),p.author_id,p.visibility,p.excluded_ids)));
create policy post_view_history_owner_update on public.post_view_history for update to authenticated using(user_id=auth.uid()) with check(user_id=auth.uid());
revoke all on public.post_view_history from anon;
grant select,insert,update on public.post_view_history to authenticated;

-- Comment engagement supports likes and quotes independently of post engagement.
create table if not exists public.comment_likes (
  comment_id uuid not null references public.comments(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key(comment_id,user_id)
);
create table if not exists public.comment_quotes (
  id uuid primary key default gen_random_uuid(),
  comment_id uuid not null references public.comments(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  added_text text not null default '',
  created_at timestamptz not null default now(),
  unique(comment_id,user_id)
);
alter table public.comment_likes enable row level security;
alter table public.comment_quotes enable row level security;
create policy comment_likes_read on public.comment_likes for select to authenticated using(exists(select 1 from public.comments c join public.posts p on p.id=c.post_id where c.id=comment_id and c.deleted_at is null and public.can_see_post(auth.uid(),p.author_id,p.visibility,p.excluded_ids)));
create policy comment_likes_self_write on public.comment_likes for insert to authenticated with check(user_id=auth.uid() and exists(select 1 from public.comments c join public.posts p on p.id=c.post_id where c.id=comment_id and c.deleted_at is null and public.can_see_post(auth.uid(),p.author_id,p.visibility,p.excluded_ids) and public.can_interact(auth.uid(),p.author_id)));
create policy comment_likes_self_delete on public.comment_likes for delete to authenticated using(user_id=auth.uid());
create policy comment_quotes_read on public.comment_quotes for select to authenticated using(exists(select 1 from public.comments c join public.posts p on p.id=c.post_id where c.id=comment_id and c.deleted_at is null and public.can_see_post(auth.uid(),p.author_id,p.visibility,p.excluded_ids)));
create policy comment_quotes_self_write on public.comment_quotes for all to authenticated using(user_id=auth.uid()) with check(user_id=auth.uid() and exists(select 1 from public.comments c join public.posts p on p.id=c.post_id where c.id=comment_id and c.deleted_at is null and public.can_see_post(auth.uid(),p.author_id,p.visibility,p.excluded_ids) and public.can_interact(auth.uid(),p.author_id)));

-- User feedback used by feed ranking and moderation preferences.
create table if not exists public.post_feedback (
  post_id uuid not null references public.posts(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  kind text not null check(kind in ('interested','not_interested')),
  created_at timestamptz not null default now(),
  primary key(post_id,user_id)
);
alter table public.post_feedback enable row level security;
create policy post_feedback_self_all on public.post_feedback for all to authenticated using(user_id=auth.uid()) with check(user_id=auth.uid() and exists(select 1 from public.posts p where p.id=post_id and public.can_see_post(auth.uid(),p.author_id,p.visibility,p.excluded_ids)));

-- Notifications are metadata only; no chat message body is stored here.
create table if not exists public.notifications (
  id uuid primary key default gen_random_uuid(),
  recipient_id uuid not null references public.users(id) on delete cascade,
  actor_id uuid references public.users(id) on delete set null,
  kind text not null check(kind in ('follow','friend','like','comment','repost','quote','story_like','story_comment','mention','system')),
  entity_id uuid,
  preview text,
  read_at timestamptz,
  created_at timestamptz not null default now()
);
create index if not exists notifications_recipient_recent_idx on public.notifications(recipient_id,created_at desc);
alter table public.notifications enable row level security;
create policy notifications_recipient_read on public.notifications for select to authenticated using(recipient_id=auth.uid());
create policy notifications_recipient_update on public.notifications for update to authenticated using(recipient_id=auth.uid()) with check(recipient_id=auth.uid());

-- Group anonymous mode: setting only. No message content or anonymous message table is added.
alter table public.chats add column if not exists allow_anonymous_messages boolean not null default false;
create or replace function public.set_group_anonymous_messages(p_chat_id uuid,p_enabled boolean)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); ck text;
begin
  if me is null then raise exception 'Authentication required'; end if;
  select kind into ck from public.chats where id=p_chat_id;
  if ck is null then raise exception 'Chat not found'; end if;
  if ck <> 'group' then raise exception 'Anonymous messages are only available in groups'; end if;
  if not public.is_chat_admin(p_chat_id,me) then raise exception 'Group admin required'; end if;
  update public.chats set allow_anonymous_messages=p_enabled where id=p_chat_id;
  return jsonb_build_object('chat_id',p_chat_id,'allow_anonymous_messages',p_enabled);
end $$;
revoke all on function public.set_group_anonymous_messages(uuid,boolean) from public;
grant execute on function public.set_group_anonymous_messages(uuid,boolean) to authenticated;

-- Secure creation path for message requests; only one pending request per pair.
create unique index if not exists chat_requests_one_pending_pair_idx
on public.chat_requests(sender_id,recipient_id) where status='pending';
create or replace function public.create_chat_request(p_recipient_id uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); rid uuid;
begin
  if me is null or p_recipient_id is null or me=p_recipient_id then raise exception 'Invalid recipient'; end if;
  if not public.can_interact(me,p_recipient_id) then raise exception 'This user cannot receive a chat request from you'; end if;
  insert into public.chat_requests(sender_id,recipient_id,status)
  values(me,p_recipient_id,'pending')
  on conflict (sender_id,recipient_id) where status='pending' do nothing
  returning id into rid;
  if rid is null then raise exception 'A pending request already exists'; end if;
  return jsonb_build_object('request_id',rid,'status','pending');
end $$;
revoke all on function public.create_chat_request(uuid) from public;
grant execute on function public.create_chat_request(uuid) to authenticated;

-- View-history writes happen through an authenticated RPC and only record visible posts.
create or replace function public.record_post_view(p_post_id uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); author uuid; vis text; excluded uuid[];
begin
  if me is null then raise exception 'Authentication required'; end if;
  select author_id,visibility,excluded_ids into author,vis,excluded from public.posts where id=p_post_id and deleted_at is null;
  if author is null or not public.can_see_post(me,author,vis,excluded) then raise exception 'Post not available'; end if;
  insert into public.post_engagement(post_id,user_id,kind) values(p_post_id,me,'view') on conflict do nothing;
  insert into public.post_view_history(user_id,post_id) values(me,p_post_id)
  on conflict(user_id,post_id) do update set last_viewed_at=now();
  return jsonb_build_object('recorded',true);
end $$;
revoke all on function public.record_post_view(uuid) from public;
grant execute on function public.record_post_view(uuid) to authenticated;

-- Comment and feedback writes are still subject to visibility/interact predicates via RLS.

create or replace function public.get_feed(p_scope text default 'following',p_limit integer default 30,p_offset integer default 0)
returns setof public.posts language plpgsql stable security definer set search_path=public as $$
declare me uuid:=auth.uid(); my_country text;
begin
  if me is null then raise exception 'Authentication required'; end if;
  if p_scope not in ('country','world','following','friends') then raise exception 'Invalid feed scope'; end if;
  if p_limit < 1 or p_limit > 100 or p_offset < 0 then raise exception 'Invalid pagination'; end if;
  select country into my_country from public.users where id=me;
  return query
  select p.* from public.posts p
  join public.users author on author.id=p.author_id
  where p.deleted_at is null
    and public.can_see_post(me,p.author_id,p.visibility,p.excluded_ids)
    and case p_scope
      when 'country' then my_country is not null and lower(coalesce(author.country,''))=lower(my_country)
      when 'world' then p.visibility='global'
      when 'following' then p.visibility='global' or exists(select 1 from public.follows f where f.follower_id=me and f.target_id=p.author_id and f.state='accepted') or public.is_friend(me,p.author_id)
      when 'friends' then public.is_friend(me,p.author_id)
      else false end
  order by p.created_at desc
  limit p_limit offset p_offset;
end $$;
revoke all on function public.get_feed(text,integer,integer) from public;
grant execute on function public.get_feed(text,integer,integer) to authenticated;

-- Browsing identities are private: don't expose individual view-engagement rows via the general engagement policy.
drop policy if exists post_engagement_visible_read on public.post_engagement;
create policy post_engagement_visible_read on public.post_engagement for select to authenticated
using (
  (kind <> 'view' or user_id=auth.uid())
  and exists(select 1 from public.posts p where p.id=post_id and public.can_see_post(auth.uid(),p.author_id,p.visibility,p.excluded_ids))
);
create or replace function public.get_post_analytics(p_post_id uuid)
returns jsonb language plpgsql stable security definer set search_path=public as $$
declare me uuid:=auth.uid(); p public.posts%rowtype; likes_count bigint; reposts_count bigint; shares_count bigint; views_count bigint; comments_count bigint;
begin
  if me is null then raise exception 'Authentication required'; end if;
  select * into p from public.posts where id=p_post_id and deleted_at is null;
  if p.id is null or not public.can_see_post(me,p.author_id,p.visibility,p.excluded_ids) then raise exception 'Post not available'; end if;
  select count(*) into likes_count from public.post_engagement where post_id=p_post_id and kind='like';
  select count(*) into reposts_count from public.post_engagement where post_id=p_post_id and kind='repost';
  select count(*) into shares_count from public.post_engagement where post_id=p_post_id and kind='share';
  select count(*) into views_count from public.post_engagement where post_id=p_post_id and kind='view';
  select count(*) into comments_count from public.comments where post_id=p_post_id and deleted_at is null;
  return jsonb_build_object('likes',likes_count,'reposts',reposts_count,'shares',shares_count,'views',views_count,'comments',comments_count);
end $$;
revoke all on function public.get_post_analytics(uuid) from public;
grant execute on function public.get_post_analytics(uuid) to authenticated;

-- Activity notifications are metadata previews only; chat message contents are never included.
create or replace function public.emit_activity_notification()
returns trigger language plpgsql security definer set search_path=public as $$
declare recipient uuid; actor uuid; event_kind text; entity uuid; preview_text text;
begin
  actor := coalesce((to_jsonb(new)->>'user_id')::uuid,(to_jsonb(new)->>'author_id')::uuid,(to_jsonb(new)->>'follower_id')::uuid,(to_jsonb(new)->>'viewer_id')::uuid);
  entity := coalesce((to_jsonb(new)->>'post_id')::uuid,(to_jsonb(new)->>'story_id')::uuid,(to_jsonb(new)->>'comment_id')::uuid);
  preview_text := null;
  if tg_table_name='follows' then
    recipient := (to_jsonb(new)->>'target_id')::uuid; event_kind := 'follow'; entity := null;
  elsif tg_table_name='post_engagement' then
    select author_id into recipient from public.posts where id=(to_jsonb(new)->>'post_id')::uuid;
    event_kind := case to_jsonb(new)->>'kind' when 'like' then 'like' when 'repost' then 'repost' else null end;
  elsif tg_table_name='comments' then
    select author_id into recipient from public.posts where id=(to_jsonb(new)->>'post_id')::uuid;
    event_kind := 'comment'; preview_text := left((to_jsonb(new)->>'body'),160);
  elsif tg_table_name='post_quotes' then
    select author_id into recipient from public.posts where id=(to_jsonb(new)->>'post_id')::uuid;
    event_kind := 'quote'; preview_text := left((to_jsonb(new)->>'added_text'),160);
  elsif tg_table_name='comment_likes' then
    select author_id into recipient from public.comments where id=(to_jsonb(new)->>'comment_id')::uuid;
    event_kind := 'like';
  elsif tg_table_name='story_likes' then
    select author_id into recipient from public.stories where id=(to_jsonb(new)->>'story_id')::uuid;
    event_kind := 'story_like';
  elsif tg_table_name='story_comments' then
    select author_id into recipient from public.stories where id=(to_jsonb(new)->>'story_id')::uuid;
    event_kind := 'story_comment'; preview_text := left((to_jsonb(new)->>'body'),160);
  end if;
  if recipient is not null and actor is not null and recipient<>actor and event_kind is not null then
    insert into public.notifications(recipient_id,actor_id,kind,entity_id,preview)
    values(recipient,actor,event_kind,entity,preview_text);
  end if;
  return new;
end $$;

drop trigger if exists notify_follow_activity on public.follows;
create trigger notify_follow_activity after insert on public.follows for each row when (new.state='accepted') execute function public.emit_activity_notification();
drop trigger if exists notify_post_engagement_activity on public.post_engagement;
create trigger notify_post_engagement_activity after insert on public.post_engagement for each row when (new.kind in ('like','repost')) execute function public.emit_activity_notification();
drop trigger if exists notify_comment_activity on public.comments;
create trigger notify_comment_activity after insert on public.comments for each row execute function public.emit_activity_notification();
drop trigger if exists notify_quote_activity on public.post_quotes;
create trigger notify_quote_activity after insert on public.post_quotes for each row execute function public.emit_activity_notification();
drop trigger if exists notify_comment_like_activity on public.comment_likes;
create trigger notify_comment_like_activity after insert on public.comment_likes for each row execute function public.emit_activity_notification();
drop trigger if exists notify_story_like_activity on public.story_likes;
create trigger notify_story_like_activity after insert on public.story_likes for each row execute function public.emit_activity_notification();
drop trigger if exists notify_story_comment_activity on public.story_comments;
create trigger notify_story_comment_activity after insert on public.story_comments for each row execute function public.emit_activity_notification();
drop trigger if exists notify_follow_accept_activity on public.follows;
create trigger notify_follow_accept_activity after update on public.follows
for each row when (old.state is distinct from new.state and new.state='accepted')
execute function public.emit_activity_notification();
