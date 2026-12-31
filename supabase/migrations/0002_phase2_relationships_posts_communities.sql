-- Frexpress² feature completion migration 0002
-- Apply after Frexpress-Clean-Database-Install-Direct-Supabase.sql.
-- Chat message bodies/polls/view-once payloads are NOT stored in PostgreSQL.

-- 1) Following and friendship are separate levels. Mutual follow unlocks a friend request;
--    an explicit acceptance is required before a friends row is created.
create table if not exists public.friend_requests (
  id uuid primary key default gen_random_uuid(),
  sender_id uuid not null references public.users(id) on delete cascade,
  recipient_id uuid not null references public.users(id) on delete cascade,
  status text not null default 'pending' check(status in ('pending','accepted','declined','cancelled')),
  created_at timestamptz not null default now(),
  resolved_at timestamptz,
  check(sender_id<>recipient_id)
);
create unique index if not exists friend_requests_one_pending_pair
  on public.friend_requests(least(sender_id,recipient_id),greatest(sender_id,recipient_id))
  where status='pending';
create index if not exists friend_requests_recipient_pending_idx
  on public.friend_requests(recipient_id,created_at desc) where status='pending';
alter table public.friend_requests enable row level security;
drop policy if exists friend_requests_participant_read on public.friend_requests;
create policy friend_requests_participant_read on public.friend_requests
  for select to authenticated using (auth.uid() in (sender_id,recipient_id));
revoke all on public.friend_requests from anon,public;
grant select on public.friend_requests to authenticated;

create or replace function public.create_friend_request(p_other_id uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); request_id uuid;
begin
  if me is null or p_other_id is null or me=p_other_id then raise exception 'Invalid friend request'; end if;
  if not public.has_active_frexpress_session() then raise exception 'Your session has expired. Sign in again.'; end if;
  if public.has_hard_block(me,p_other_id) or public.has_soft_block(me,p_other_id) then raise exception 'This relationship does not allow friend requests'; end if;
  if not (exists(select 1 from public.follows f where f.follower_id=me and f.target_id=p_other_id and f.state='accepted')
      and exists(select 1 from public.follows f where f.follower_id=p_other_id and f.target_id=me and f.state='accepted')) then
    raise exception 'You both need to follow each other before sending a friend request';
  end if;
  if public.is_friend(me,p_other_id) then return jsonb_build_object('status','friends'); end if;
  insert into public.friend_requests(sender_id,recipient_id) values(me,p_other_id)
    on conflict do nothing returning id into request_id;
  if request_id is null then
    select id into request_id from public.friend_requests where status='pending'
      and least(sender_id,recipient_id)=least(me,p_other_id)
      and greatest(sender_id,recipient_id)=greatest(me,p_other_id) limit 1;
  end if;
  return jsonb_build_object('status','pending','request_id',request_id);
end $$;

create or replace function public.resolve_friend_request(p_request_id uuid,p_accept boolean)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); req public.friend_requests%rowtype;
begin
  if me is null or not public.has_active_frexpress_session() then raise exception 'Authentication required'; end if;
  select * into req from public.friend_requests where id=p_request_id and recipient_id=me and status='pending' for update;
  if not found then raise exception 'Pending friend request not found'; end if;
  if p_accept then
    if not (exists(select 1 from public.follows f where f.follower_id=me and f.target_id=req.sender_id and f.state='accepted')
      and exists(select 1 from public.follows f where f.follower_id=req.sender_id and f.target_id=me and f.state='accepted')) then
      raise exception 'Mutual following is no longer active';
    end if;
    insert into public.friends(user_a,user_b) values(least(me,req.sender_id),greatest(me,req.sender_id)) on conflict do nothing;
    update public.friend_requests set status='accepted',resolved_at=now() where id=req.id;
    return jsonb_build_object('status','friends');
  end if;
  update public.friend_requests set status='declined',resolved_at=now() where id=req.id;
  return jsonb_build_object('status','declined');
end $$;
revoke all on function public.create_friend_request(uuid) from public,anon;
revoke all on function public.resolve_friend_request(uuid,boolean) from public,anon;
grant execute on function public.create_friend_request(uuid) to authenticated;
grant execute on function public.resolve_friend_request(uuid,boolean) to authenticated;

-- Correct the earlier auto-friend behavior: accepting a follow request only accepts the follow.
create or replace function public.accept_follow_request(p_follower_id uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid();
begin
  if me is null or me=p_follower_id or not public.has_active_frexpress_session() then raise exception 'Invalid follow request'; end if;
  update public.follows set state='accepted' where follower_id=p_follower_id and target_id=me and state='pending';
  if not found then raise exception 'Pending follow request not found'; end if;
  return jsonb_build_object('status','accepted','friendship_unlocked',exists(
    select 1 from public.follows f where f.follower_id=me and f.target_id=p_follower_id and f.state='accepted'));
end $$;
revoke all on function public.accept_follow_request(uuid) from public,anon;
grant execute on function public.accept_follow_request(uuid) to authenticated;

-- 2) Atomic post edits. Existing lifecycle trigger enforces the 60-minute/two-edit limit
--    and records the previous body in post_versions for 24 hours.
create or replace function public.update_post_with_history(p_post_id uuid,p_body text)
returns public.posts language plpgsql security invoker set search_path=public as $$
declare result public.posts%rowtype;
begin
  if auth.uid() is null or not public.has_active_frexpress_session() then raise exception 'Authentication required'; end if;
  if length(trim(coalesce(p_body,'')))=0 then raise exception 'A post cannot be empty'; end if;
  update public.posts set body=trim(p_body) where id=p_post_id and author_id=auth.uid() and deleted_at is null returning * into result;
  if not found then raise exception 'Post not found or no longer editable'; end if;
  return result;
end $$;
revoke all on function public.update_post_with_history(uuid,text) from public,anon;
grant execute on function public.update_post_with_history(uuid,text) to authenticated;

-- 3) Community membership is distinct from group membership and chat membership.
--    Public communities are discoverable/joinable; invitations can target followers or friends.
alter table public.communities add column if not exists visibility text not null default 'public'
  check(visibility in ('public','private'));
create table if not exists public.community_members (
  community_id uuid not null references public.communities(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  role text not null default 'member' check(role in ('owner','admin','member')),
  joined_at timestamptz not null default now(),
  nickname text,
  primary key(community_id,user_id),
  check(nickname is null or length(trim(nickname)) between 1 and 40)
);
create table if not exists public.community_invitations (
  id uuid primary key default gen_random_uuid(),
  community_id uuid not null references public.communities(id) on delete cascade,
  inviter_id uuid not null references public.users(id) on delete cascade,
  invitee_id uuid not null references public.users(id) on delete cascade,
  status text not null default 'pending' check(status in ('pending','accepted','declined','revoked')),
  created_at timestamptz not null default now(),
  resolved_at timestamptz,
  unique(community_id,invitee_id), check(inviter_id<>invitee_id)
);
alter table public.community_members enable row level security;
alter table public.community_invitations enable row level security;
drop policy if exists community_members_read on public.community_members;
create policy community_members_read on public.community_members for select to authenticated using (
  user_id=auth.uid() or exists(select 1 from public.communities c where c.id=community_id and c.visibility='public')
  or exists(select 1 from public.community_members mine where mine.community_id=community_id and mine.user_id=auth.uid() and mine.role in ('owner','admin'))
);
drop policy if exists community_invites_participant_read on public.community_invitations;
create policy community_invites_participant_read on public.community_invitations for select to authenticated using (auth.uid() in (inviter_id,invitee_id));
revoke all on public.community_members,public.community_invitations from anon,public;
grant select on public.community_members,public.community_invitations to authenticated;

create or replace function public.join_community(p_community_id uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); c public.communities%rowtype;
begin
  if me is null or not public.has_active_frexpress_session() then raise exception 'Authentication required'; end if;
  select * into c from public.communities where id=p_community_id;
  if not found then raise exception 'Community not found'; end if;
  if c.visibility='private' and not exists(select 1 from public.community_invitations i where i.community_id=c.id and i.invitee_id=me and i.status='pending') then
    raise exception 'This is a private community. You need an invitation.';
  end if;
  insert into public.community_members(community_id,user_id,role) values(c.id,me,case when c.created_by=me then 'owner' else 'member' end) on conflict do nothing;
  update public.community_invitations set status='accepted',resolved_at=now() where community_id=c.id and invitee_id=me and status='pending';
  return jsonb_build_object('status','joined','community_id',c.id);
end $$;

create or replace function public.invite_to_community(p_community_id uuid,p_user_id uuid,p_relation text)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid();
begin
  if me is null or not public.has_active_frexpress_session() then raise exception 'Authentication required'; end if;
  if p_relation not in ('follower','friend') then raise exception 'Invalid invitation relationship'; end if;
  if not exists(select 1 from public.community_members cm where cm.community_id=p_community_id and cm.user_id=me and cm.role in ('owner','admin'))
    and not exists(select 1 from public.communities c where c.id=p_community_id and c.created_by=me) then raise exception 'Community admin required'; end if;
  if p_relation='follower' and not exists(select 1 from public.follows f where f.follower_id=p_user_id and f.target_id=me and f.state='accepted') then raise exception 'That user does not follow you'; end if;
  if p_relation='friend' and not public.is_friend(me,p_user_id) then raise exception 'That user is not your friend'; end if;
  if public.has_hard_block(me,p_user_id) or public.has_soft_block(me,p_user_id) then raise exception 'Invitation not permitted'; end if;
  insert into public.community_invitations(community_id,inviter_id,invitee_id) values(p_community_id,me,p_user_id)
    on conflict(community_id,invitee_id) do update set inviter_id=excluded.inviter_id,status='pending',created_at=now(),resolved_at=null;
  return jsonb_build_object('status','invited');
end $$;
revoke all on function public.join_community(uuid) from public,anon;
revoke all on function public.invite_to_community(uuid,uuid,text) from public,anon;
grant execute on function public.join_community(uuid) to authenticated;
grant execute on function public.invite_to_community(uuid,uuid,text) to authenticated;

-- Creator is automatically the owner-member of every new community.
create or replace function public.add_community_creator_member()
returns trigger language plpgsql security definer set search_path=public as $$
begin
  insert into public.community_members(community_id,user_id,role) values(new.id,new.created_by,'owner') on conflict do nothing;
  return new;
end $$;
drop trigger if exists communities_add_creator_member on public.communities;
create trigger communities_add_creator_member after insert on public.communities for each row execute function public.add_community_creator_member();
insert into public.community_members(community_id,user_id,role)
select id,created_by,'owner' from public.communities on conflict do nothing;

-- 4) Profile identity contract: username is unique and display_name remains editable.
-- Existing users.username is retained as the canonical unique handle.
create index if not exists users_display_name_search_idx on public.users using gin(to_tsvector('simple',coalesce(display_name,'')));

-- Apply active-session enforcement to the new tables as a restrictive policy.
drop policy if exists frexpress_active_session_required on public.friend_requests;
create policy frexpress_active_session_required on public.friend_requests as restrictive for all to authenticated
  using(public.has_active_frexpress_session()) with check(public.has_active_frexpress_session());
drop policy if exists frexpress_active_session_required on public.community_members;
create policy frexpress_active_session_required on public.community_members as restrictive for all to authenticated
  using(public.has_active_frexpress_session()) with check(public.has_active_frexpress_session());
drop policy if exists frexpress_active_session_required on public.community_invitations;
create policy frexpress_active_session_required on public.community_invitations as restrictive for all to authenticated
  using(public.has_active_frexpress_session()) with check(public.has_active_frexpress_session());

-- Community membership is a prerequisite for joining any child group.
create or replace function public.join_community_group(p_group_id uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); c public.communities%rowtype; cid uuid;
begin
  if me is null or not public.has_active_frexpress_session() then raise exception 'Authentication required'; end if;
  select community_id into cid from public.community_groups where id=p_group_id;
  if cid is null then raise exception 'Community group not found'; end if;
  select * into c from public.communities where id=cid;
  if c.visibility='private' and not exists(select 1 from public.community_members where community_id=cid and user_id=me)
    and not exists(select 1 from public.community_invitations where community_id=cid and invitee_id=me and status='pending') then
    raise exception 'Join the private community by invitation first';
  end if;
  insert into public.community_members(community_id,user_id) values(cid,me) on conflict do nothing;
  insert into public.community_group_members(group_id,user_id) values(p_group_id,me) on conflict do nothing;
  return jsonb_build_object('status','joined','group_id',p_group_id,'community_id',cid);
end $$;
revoke all on function public.join_community_group(uuid) from public,anon;
grant execute on function public.join_community_group(uuid) to authenticated;

-- Group nicknames remain scoped to a community subgroup, never the user's profile name.

-- Non-recursive helper for private-community member visibility.
create or replace function public.is_community_admin(p_community_id uuid,p_user_id uuid default auth.uid())
returns boolean language sql stable security definer set search_path=public as $$
  select exists(select 1 from public.communities c where c.id=p_community_id and c.created_by=p_user_id)
    or exists(select 1 from public.community_members m where m.community_id=p_community_id and m.user_id=p_user_id and m.role in ('owner','admin'))
    or exists(select 1 from public.community_admins a where a.community_id=p_community_id and a.user_id=p_user_id);
$$;
revoke all on function public.is_community_admin(uuid,uuid) from public,anon;
grant execute on function public.is_community_admin(uuid,uuid) to authenticated;
drop policy if exists community_members_read on public.community_members;
create policy community_members_read on public.community_members for select to authenticated using (
  user_id=auth.uid() or exists(select 1 from public.communities c where c.id=community_members.community_id and c.visibility='public')
  or public.is_community_admin(community_members.community_id,auth.uid())
);
drop policy if exists communities_read on public.communities;
create policy communities_read on public.communities for select to authenticated using (
  visibility='public' or created_by=auth.uid() or exists(select 1 from public.community_members m where m.community_id=communities.id and m.user_id=auth.uid())
);
drop policy if exists community_groups_read on public.community_groups;
create policy community_groups_read on public.community_groups for select to authenticated using (
  exists(select 1 from public.communities c where c.id=community_groups.community_id and
    (c.visibility='public' or c.created_by=auth.uid() or exists(select 1 from public.community_members m where m.community_id=c.id and m.user_id=auth.uid())))
);

-- Close the legacy direct-friendship bypass: the old RPC name now creates a request only.
create or replace function public.create_friendship(p_other_id uuid)
returns jsonb language sql security definer set search_path=public as $$
  select public.create_friend_request(p_other_id);
$$;
revoke all on function public.create_friendship(uuid) from public,anon;
grant execute on function public.create_friendship(uuid) to authenticated;

-- Do not allow direct inserts into subgroup membership to bypass community membership/invites.
revoke insert,delete on public.community_group_members from authenticated;
grant select on public.community_group_members to authenticated;
grant execute on function public.join_community_group(uuid) to authenticated;
grant execute on function public.leave_community_group(uuid) to authenticated;

-- Normal group chats are friend-only. Followers/public profiles can use direct message
-- requests, but they cannot be inserted into a private friends group without acceptance.
create or replace function public.create_chat_with_members(p_kind text,p_member_ids uuid[])
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); cid uuid; mid uuid;
begin
  if me is null or not public.has_active_frexpress_session() then raise exception 'Active session required'; end if;
  if p_kind not in ('direct','group') or coalesce(cardinality(p_member_ids),0)<1 or cardinality(p_member_ids)>100 then raise exception 'Invalid chat'; end if;
  if not (me=any(p_member_ids)) then p_member_ids:=array_append(p_member_ids,me); end if;
  if (select count(distinct x) from unnest(p_member_ids) x)<>cardinality(p_member_ids) then raise exception 'Duplicate chat member'; end if;
  foreach mid in array p_member_ids loop
    if mid<>me then
      if p_kind='group' and not public.is_friend(me,mid) then raise exception 'Group chats are for friends only. Become friends before adding this person.'; end if;
      if not public.can_interact(me,mid) then raise exception 'A chat participant cannot be contacted'; end if;
    end if;
  end loop;
  insert into public.chats(kind,created_by) values(p_kind,me) returning id into cid;
  foreach mid in array p_member_ids loop
    insert into public.chat_members(chat_id,user_id,role) values(cid,mid,case when mid=me then 'owner' else 'member' end);
  end loop;
  return jsonb_build_object('chat_id',cid,'kind',p_kind,'member_ids',p_member_ids);
end $$;
revoke all on function public.create_chat_with_members(text,uuid[]) from public,anon;
grant execute on function public.create_chat_with_members(text,uuid[]) to authenticated;

create or replace function public.add_chat_member(p_chat_id uuid,p_user_id uuid)
returns jsonb language plpgsql security invoker set search_path=public as $$
declare chat_kind text;
begin
  if not public.has_active_frexpress_session() or not public.is_chat_admin(p_chat_id) then raise exception 'Chat admin required'; end if;
  select kind into chat_kind from public.chats where id=p_chat_id;
  if chat_kind='group' and not public.is_friend(auth.uid(),p_user_id) then raise exception 'Group chats are for friends only'; end if;
  if not public.can_interact(auth.uid(),p_user_id) then raise exception 'Interaction not permitted'; end if;
  insert into public.chat_members(chat_id,user_id,role) values(p_chat_id,p_user_id,'member') on conflict do nothing;
  return jsonb_build_object('status','added');
end $$;
revoke all on function public.add_chat_member(uuid,uuid) from public,anon;
grant execute on function public.add_chat_member(uuid,uuid) to authenticated;

-- Centralized, non-recursive visibility predicates for private community invitations.
create or replace function public.can_view_community(p_community_id uuid,p_user_id uuid default auth.uid())
returns boolean language sql stable security definer set search_path=public as $$
  select exists(select 1 from public.communities c where c.id=p_community_id and
    (c.visibility='public' or c.created_by=p_user_id
      or exists(select 1 from public.community_members m where m.community_id=c.id and m.user_id=p_user_id)
      or exists(select 1 from public.community_invitations i where i.community_id=c.id and i.invitee_id=p_user_id and i.status='pending')));
$$;
revoke all on function public.can_view_community(uuid,uuid) from public,anon;
grant execute on function public.can_view_community(uuid,uuid) to authenticated;
drop policy if exists communities_read on public.communities;
create policy communities_read on public.communities for select to authenticated using (
  public.can_view_community(communities.id,auth.uid())
);
drop policy if exists community_groups_read on public.community_groups;
create policy community_groups_read on public.community_groups for select to authenticated using (
  public.can_view_community(community_groups.community_id,auth.uid())
);

create or replace function public.is_community_group_member(p_group_id uuid,p_user_id uuid default auth.uid())
returns boolean language sql stable security definer set search_path=public as $$
  select exists(select 1 from public.community_group_members m where m.group_id=p_group_id and m.user_id=p_user_id);
$$;
revoke all on function public.is_community_group_member(uuid,uuid) from public,anon;
grant execute on function public.is_community_group_member(uuid,uuid) to authenticated;
drop policy if exists community_group_members_read on public.community_group_members;
create policy community_group_members_read on public.community_group_members for select to authenticated using (
  user_id=auth.uid() or public.is_community_group_member(group_id,auth.uid())
  or public.can_manage_community_group(group_id,auth.uid())
);

-- Per-contact chat organization overrides; lock PIN remains local to the device.
alter table public.chat_overrides add column if not exists is_pinned boolean not null default false;
