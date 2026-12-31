-- Frexpress² next UI/business/community pass. Run after the Phase 3 updated clean install.
-- Existing community and chat data are preserved; only new columns/functions/triggers are added.

-- Community hierarchy: maximum ten direct children per parent (including the ten top-level groups).
create or replace function public.enforce_community_group_sibling_limit()
returns trigger language plpgsql security definer set search_path=public as $$
declare sibling_count integer;
begin
  if TG_OP='UPDATE' then
    if old.community_id=new.community_id and old.parent_group_id is not distinct from new.parent_group_id then return new; end if;
  end if;
  select count(*) into sibling_count
  from public.community_groups g
  where g.community_id=new.community_id
    and g.parent_group_id is not distinct from new.parent_group_id;
  if sibling_count >= 10 then
    raise exception 'A group can have at most ten direct subgroups at the same level';
  end if;
  return new;
end; $$;
drop trigger if exists community_group_sibling_limit on public.community_groups;
drop trigger if exists community_group_sibling_limit_update on public.community_groups;
create trigger community_group_sibling_limit before insert on public.community_groups
for each row execute function public.enforce_community_group_sibling_limit();
create trigger community_group_sibling_limit_update before update of community_id,parent_group_id on public.community_groups
for each row execute function public.enforce_community_group_sibling_limit();

-- Community group chat: author may edit/delete their own messages; admins may delete, never edit.
alter table public.community_group_messages add column if not exists updated_at timestamptz;
create or replace function public.edit_community_group_message(p_message_id uuid,p_body text)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); row_data public.community_group_messages%rowtype;
begin
  if me is null or not public.has_active_frexpress_session() then raise exception 'Active Frexpress session required'; end if;
  if length(trim(coalesce(p_body,'')))=0 then raise exception 'Message cannot be empty'; end if;
  select * into row_data from public.community_group_messages where id=p_message_id and deleted_at is null for update;
  if not found then raise exception 'Message not found'; end if;
  if row_data.sender_id<>me then raise exception 'Only the message author can edit it'; end if;
  if not exists(select 1 from public.community_group_members gm where gm.group_id=row_data.group_id and gm.user_id=me) then raise exception 'Group membership required'; end if;
  update public.community_group_messages set body=trim(p_body),updated_at=now() where id=p_message_id;
  return jsonb_build_object('status','updated','message_id',p_message_id,'body',trim(p_body));
end; $$;

create or replace function public.delete_community_group_message(p_message_id uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); row_data public.community_group_messages%rowtype;
begin
  if me is null or not public.has_active_frexpress_session() then raise exception 'Active Frexpress session required'; end if;
  select * into row_data from public.community_group_messages where id=p_message_id and deleted_at is null for update;
  if not found then raise exception 'Message not found'; end if;
  if row_data.sender_id<>me and not public.can_manage_community_group(row_data.group_id,me) then raise exception 'Message deletion permission denied'; end if;
  update public.community_group_messages set deleted_at=now(),body='Message deleted' where id=p_message_id;
  return jsonb_build_object('status','deleted','message_id',p_message_id);
end; $$;

-- Recursive comments: parent links are optional and every reply remains a regular comment row.
alter table public.comments add column if not exists parent_comment_id uuid references public.comments(id) on delete set null;
alter table public.comments add column if not exists updated_at timestamptz;
create index if not exists comments_parent_created_idx on public.comments(parent_comment_id,created_at);
create or replace function public.validate_comment_parent()
returns trigger language plpgsql set search_path=public as $$
declare parent_post uuid;
begin
  if new.parent_comment_id is null then return new; end if;
  if new.parent_comment_id=new.id then raise exception 'A comment cannot reply to itself'; end if;
  select post_id into parent_post from public.comments where id=new.parent_comment_id and deleted_at is null;
  if parent_post is null or parent_post<>new.post_id then raise exception 'Reply target must belong to the same post'; end if;
  return new;
end; $$;
drop trigger if exists comments_validate_parent on public.comments;
create trigger comments_validate_parent before insert or update of parent_comment_id,post_id on public.comments
for each row execute function public.validate_comment_parent();

create or replace function public.enforce_comment_author_window()
returns trigger language plpgsql set search_path=public as $$
begin
  if auth.uid()=old.author_id and (new.body is distinct from old.body or (old.deleted_at is null and new.deleted_at is not null)) then
    if now()>old.created_at+interval '1 hour' then raise exception 'Comments can only be edited or deleted within one hour of creation'; end if;
  end if;
  return new;
end; $$;
drop trigger if exists comments_author_window on public.comments;
create trigger comments_author_window before update on public.comments
for each row execute function public.enforce_comment_author_window();

-- Business profile details, opt-in feed inclusion, and professional posts.
alter table public.business_profiles add column if not exists business_name text not null default '';
alter table public.business_profiles add column if not exists category text not null default '';
alter table public.business_profiles add column if not exists location text not null default '';
alter table public.business_profiles add column if not exists phone text not null default '';
alter table public.business_profiles add column if not exists contact_email text not null default '';
alter table public.business_profiles add column if not exists include_in_feed boolean not null default false;
alter table public.posts add column if not exists business_profile_id uuid references public.business_profiles(id) on delete set null;
alter table public.posts add column if not exists post_type text not null default 'normal' check(post_type in ('normal','countdown'));
alter table public.posts add column if not exists scheduled_at timestamptz;
create index if not exists posts_business_profile_created_idx on public.posts(business_profile_id,created_at desc) where deleted_at is null;

-- Business transactions use the same encrypted, ephemeral chat relay, but remain in a separate UI surface.
alter table public.chats drop constraint if exists chats_kind_check;
alter table public.chats add constraint chats_kind_check check(kind in ('direct','group','business'));
alter table public.chats add column if not exists business_transaction_id uuid;
alter table public.business_transactions add column if not exists chat_id uuid references public.chats(id) on delete set null;
alter table public.business_transactions add column if not exists request_kind text not null default 'service' check(request_kind in ('goods','service'));
alter table public.business_transactions add column if not exists delivery_date date;
alter table public.business_transactions add column if not exists delivery_note text not null default '';
alter table public.business_transactions drop constraint if exists business_transactions_status_check;
alter table public.business_transactions add constraint business_transactions_status_check check(status in ('requested','accepted','discussion','declined','proposed','agreed','delivered','received','reviewed','completed','issue_reported','cancelled'));

create table if not exists public.business_broadcast_deliveries (
  id uuid primary key default gen_random_uuid(),
  broadcast_id uuid not null references public.business_broadcasts(id) on delete cascade,
  professional_id uuid not null references public.business_profiles(user_id) on delete cascade,
  customer_id uuid not null references auth.users(id) on delete cascade,
  chat_id uuid references public.chats(id) on delete set null,
  transaction_id uuid references public.business_transactions(id) on delete set null,
  delivered_at timestamptz not null default now(),
  unique(broadcast_id,customer_id)
);
alter table public.business_broadcast_deliveries enable row level security;
drop policy if exists frexpress_active_session_required on public.business_broadcast_deliveries;
create policy frexpress_active_session_required on public.business_broadcast_deliveries as restrictive for all to authenticated using(public.has_active_frexpress_session()) with check(public.has_active_frexpress_session());
drop policy if exists business_broadcast_deliveries_participant on public.business_broadcast_deliveries;
create policy business_broadcast_deliveries_participant on public.business_broadcast_deliveries for select to authenticated using(professional_id=auth.uid() or customer_id=auth.uid());

create index if not exists business_transactions_status_idx on public.business_transactions(professional_id,status,created_at desc);
create index if not exists business_reviews_reviewee_idx on public.business_reviews(reviewee_id,created_at desc);
drop policy if exists business_broadcast_deliveries_owner_insert on public.business_broadcast_deliveries;
create policy business_broadcast_deliveries_owner_insert on public.business_broadcast_deliveries for insert to authenticated with check(professional_id=auth.uid());

create or replace function public.list_community_directory()
returns table(id uuid,name text,bio text,visibility text,created_at timestamptz,group_count bigint,member_count bigint,is_member boolean,is_owner boolean)
language sql stable security definer set search_path=public as $$
  select c.id,c.name,c.bio,c.visibility,c.created_at,
    (select count(*) from public.community_groups g where g.community_id=c.id),
    (select count(*) from public.community_members m where m.community_id=c.id),
    exists(select 1 from public.community_members m where m.community_id=c.id and m.user_id=auth.uid()),
    c.created_by=auth.uid()
  from public.communities c
  where public.has_active_frexpress_session() and (c.visibility='public' or c.created_by=auth.uid() or exists(select 1 from public.community_members m where m.community_id=c.id and m.user_id=auth.uid()))
  order by c.created_at desc;
$$;
grant execute on function public.list_community_directory() to authenticated;

-- Business review can be submitted by the customer once the seller marks an order delivered
-- and the customer confirms receipt.
drop policy if exists business_reviews_insert on public.business_reviews;
create policy business_reviews_insert on public.business_reviews for insert to authenticated with check(
  reviewer_id=auth.uid() and exists(
    select 1 from public.business_transactions t
    where t.id=transaction_id and t.customer_id=auth.uid()
      and t.status in ('received','reviewed','completed')
      and reviewee_id=t.professional_id
  )
);

-- Make the business chat available in the transaction insert response.
create or replace function public.create_business_transaction_chat()
returns trigger language plpgsql security definer set search_path=public as $$
declare cid uuid;
begin
  insert into public.chats(kind,created_by,business_transaction_id) values('business',new.professional_id,new.id) returning id into cid;
  insert into public.chat_members(chat_id,user_id,role) values(cid,new.professional_id,'owner'),(cid,new.customer_id,'member') on conflict do nothing;
  new.chat_id:=cid;
  return new;
end; $$;
drop trigger if exists business_transaction_chat_after_insert on public.business_transactions;
drop trigger if exists business_transaction_chat_before_insert on public.business_transactions;
create trigger business_transaction_chat_before_insert before insert on public.business_transactions
for each row execute function public.create_business_transaction_chat();

do $$
declare tx record; cid uuid;
begin
  for tx in select id,professional_id,customer_id from public.business_transactions where chat_id is null loop
    insert into public.chats(kind,created_by,business_transaction_id) values('business',tx.professional_id,tx.id) returning id into cid;
    insert into public.chat_members(chat_id,user_id,role) values(cid,tx.professional_id,'owner'),(cid,tx.customer_id,'member') on conflict do nothing;
    update public.business_transactions set chat_id=cid where id=tx.id;
  end loop;
end $$;

drop policy if exists business_broadcasts_recipient_read on public.business_broadcasts;
create policy business_broadcasts_recipient_read on public.business_broadcasts for select to authenticated using(
  professional_id=auth.uid() or exists(select 1 from public.business_broadcast_deliveries d where d.broadcast_id=business_broadcasts.id and d.customer_id=auth.uid())
);

-- A customer explicitly adds opted-in professional profiles to their own BuisSpace feed.
create table if not exists public.business_feed_subscriptions (
  user_id uuid not null references auth.users(id) on delete cascade,
  professional_id uuid not null references public.business_profiles(user_id) on delete cascade,
  created_at timestamptz not null default now(),
  primary key(user_id,professional_id),
  check(user_id<>professional_id)
);
alter table public.business_feed_subscriptions enable row level security;
drop policy if exists frexpress_active_session_required on public.business_feed_subscriptions;
create policy frexpress_active_session_required on public.business_feed_subscriptions as restrictive for all to authenticated using(public.has_active_frexpress_session()) with check(public.has_active_frexpress_session());
drop policy if exists business_feed_subscriptions_self_read on public.business_feed_subscriptions;
create policy business_feed_subscriptions_self_read on public.business_feed_subscriptions for select to authenticated using(user_id=auth.uid());
drop policy if exists business_feed_subscriptions_self_insert on public.business_feed_subscriptions;
create policy business_feed_subscriptions_self_insert on public.business_feed_subscriptions for insert to authenticated with check(user_id=auth.uid() and exists(select 1 from public.business_profiles p where p.user_id=professional_id and p.include_in_feed));
drop policy if exists business_feed_subscriptions_self_delete on public.business_feed_subscriptions;
create policy business_feed_subscriptions_self_delete on public.business_feed_subscriptions for delete to authenticated using(user_id=auth.uid());

revoke all on function public.edit_community_group_message(uuid,text) from public,anon;
grant execute on function public.edit_community_group_message(uuid,text) to authenticated;
revoke all on function public.delete_community_group_message(uuid) from public,anon;
grant execute on function public.delete_community_group_message(uuid) to authenticated;
revoke all on function public.list_community_directory() from public,anon;
grant execute on function public.list_community_directory() to authenticated;
grant select,insert on public.business_broadcast_deliveries to authenticated;
grant select,insert,delete on public.business_feed_subscriptions to authenticated;
