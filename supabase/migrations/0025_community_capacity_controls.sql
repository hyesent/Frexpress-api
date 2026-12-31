-- Community and subgroup member caps. 0 means unlimited.
-- Bring the legacy community_groups table up to the contract used by the existing RPC/UI.
alter table public.community_groups add column if not exists bio text not null default '';
alter table public.community_groups add column if not exists created_by uuid references public.users(id) on delete set null;
update public.community_groups g set created_by=c.created_by from public.communities c where c.id=g.community_id and g.created_by is null;

-- The group-creation RPC provisions an announcements channel for each group.
create table if not exists public.community_channels (
  id uuid primary key default gen_random_uuid(),
  community_id uuid not null references public.communities(id) on delete cascade,
  group_id uuid references public.community_groups(id) on delete cascade,
  name text not null default 'Announcements',
  channel_type text not null default 'announcements' check(channel_type='announcements'),
  created_at timestamptz not null default now(),
  unique(community_id,group_id,channel_type)
);
create unique index if not exists community_channels_root_announcement_idx on public.community_channels(community_id) where group_id is null;
alter table public.community_channels enable row level security;
drop policy if exists community_channels_read on public.community_channels;
create policy community_channels_read on public.community_channels for select to authenticated using(
  (group_id is null and exists(select 1 from public.community_members m where m.community_id=community_channels.community_id and m.user_id=auth.uid()))
  or (group_id is not null and exists(select 1 from public.community_group_members gm where gm.group_id=community_channels.group_id and gm.user_id=auth.uid()))
);
revoke all on public.community_channels from anon,public;
grant select on public.community_channels to authenticated;

alter table public.communities
  add column if not exists member_cap integer not null default 0;
alter table public.community_groups
  add column if not exists member_cap integer not null default 0;

alter table public.communities drop constraint if exists communities_member_cap_nonnegative;
alter table public.communities add constraint communities_member_cap_nonnegative check(member_cap >= 0);
alter table public.community_groups drop constraint if exists community_groups_member_cap_nonnegative;
alter table public.community_groups add constraint community_groups_member_cap_nonnegative check(member_cap >= 0);

create or replace function public.set_community_member_cap(p_community_id uuid,p_member_cap integer)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); current_count integer;
begin
  if me is null or not public.has_active_frexpress_session() then raise exception 'Active session required'; end if;
  if p_member_cap is null or p_member_cap < 0 then raise exception 'Member cap must be zero or a positive number'; end if;
  if not exists(select 1 from public.communities c where c.id=p_community_id and c.created_by=me)
    and not exists(select 1 from public.community_members m where m.community_id=p_community_id and m.user_id=me and m.role='admin')
    and not exists(select 1 from public.community_admins a where a.community_id=p_community_id and a.user_id=me and a.group_id is null and a.admin_type='full') then
    raise exception 'Full community administrator permission required';
  end if;
  perform 1 from public.communities where id=p_community_id for update;
  select count(*) into current_count from public.community_members where community_id=p_community_id;
  if p_member_cap > 0 and p_member_cap < current_count then raise exception 'The cap cannot be lower than the current community membership (% members)',current_count; end if;
  if p_member_cap > 0 and exists(select 1 from public.community_groups where community_id=p_community_id and member_cap>p_member_cap) then raise exception 'Lower subgroup caps before setting a smaller community-wide cap'; end if;
  update public.communities set member_cap=p_member_cap where id=p_community_id;
  return jsonb_build_object('status','updated','member_cap',p_member_cap);
end $$;

create or replace function public.set_community_group_member_cap(p_group_id uuid,p_member_cap integer)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); current_count integer; cid uuid; community_cap integer;
begin
  if me is null or not public.has_active_frexpress_session() then raise exception 'Active session required'; end if;
  if p_member_cap is null or p_member_cap < 0 then raise exception 'Member cap must be zero or a positive number'; end if;
  select community_id into cid from public.community_groups where id=p_group_id;
  if cid is null then raise exception 'Group not found'; end if;
  if not public.can_manage_community_group(p_group_id,me) then raise exception 'Group administrator permission required'; end if;
  perform 1 from public.community_groups where id=p_group_id for update;
  select member_cap into community_cap from public.communities where id=cid;
  select count(*) into current_count from public.community_group_members where group_id=p_group_id;
  if p_member_cap > 0 and p_member_cap < current_count then raise exception 'The cap cannot be lower than the current group membership (% members)',current_count; end if;
  if community_cap > 0 and p_member_cap > community_cap then raise exception 'A group cap cannot exceed the community-wide member cap'; end if;
  update public.community_groups set member_cap=p_member_cap where id=p_group_id;
  return jsonb_build_object('status','updated','member_cap',p_member_cap);
end $$;

create or replace function public.join_community(p_community_id uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); c public.communities%rowtype; current_count integer;
begin
  if me is null or not public.has_active_frexpress_session() then raise exception 'Authentication required'; end if;
  select * into c from public.communities where id=p_community_id for update;
  if not found then raise exception 'Community not found'; end if;
  if c.visibility='private' and not exists(select 1 from public.community_invitations i where i.community_id=c.id and i.invitee_id=me and i.status='pending') then
    raise exception 'This is a private community. You need an invitation.';
  end if;
  if not exists(select 1 from public.community_members where community_id=c.id and user_id=me) and c.member_cap>0 then
    select count(*) into current_count from public.community_members where community_id=c.id;
    if current_count>=c.member_cap then raise exception 'This community has reached its member limit'; end if;
  end if;
  insert into public.community_members(community_id,user_id,role) values(c.id,me,case when c.created_by=me then 'owner' else 'member' end) on conflict do nothing;
  update public.community_invitations set status='accepted',resolved_at=now() where community_id=c.id and invitee_id=me and status='pending';
  return jsonb_build_object('status','joined','community_id',c.id,'member_cap',c.member_cap);
end $$;

create or replace function public.join_community_group(p_group_id uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); g public.community_groups%rowtype; c public.communities%rowtype; group_count integer; community_count integer;
begin
  if me is null or not public.has_active_frexpress_session() then raise exception 'Authentication required'; end if;
  select * into g from public.community_groups where id=p_group_id for update;
  if not found then raise exception 'Community group not found'; end if;
  select * into c from public.communities where id=g.community_id for update;
  if c.visibility='private' and not exists(select 1 from public.community_members where community_id=c.id and user_id=me)
    and not exists(select 1 from public.community_invitations where community_id=c.id and invitee_id=me and status='pending') then
    raise exception 'Join the private community by invitation first';
  end if;
  if not exists(select 1 from public.community_members where community_id=c.id and user_id=me) and c.member_cap>0 then
    select count(*) into community_count from public.community_members where community_id=c.id;
    if community_count>=c.member_cap then raise exception 'This community has reached its member limit'; end if;
  end if;
  if not exists(select 1 from public.community_group_members where group_id=g.id and user_id=me) then
    if c.member_cap>0 and not exists(select 1 from public.community_members where community_id=c.id and user_id=me) then
      select count(*) into community_count from public.community_members where community_id=c.id;
      if community_count>=c.member_cap then raise exception 'This community has reached its member limit'; end if;
    end if;
    if g.member_cap>0 then
      select count(*) into group_count from public.community_group_members where group_id=g.id;
      if group_count>=g.member_cap then raise exception 'This group has reached its member limit'; end if;
    end if;
  end if;
  insert into public.community_members(community_id,user_id,role) values(c.id,me,case when c.created_by=me then 'owner' else 'member' end) on conflict do nothing;
  update public.community_invitations set status='accepted',resolved_at=now() where community_id=c.id and invitee_id=me and status='pending';
  insert into public.community_group_members(group_id,user_id) values(g.id,me) on conflict do nothing;
  return jsonb_build_object('status','joined','group_id',g.id,'community_id',c.id,'group_member_cap',g.member_cap,'community_member_cap',c.member_cap);
end $$;

revoke all on function public.set_community_member_cap(uuid,integer) from public,anon;
revoke all on function public.set_community_group_member_cap(uuid,integer) from public,anon;
revoke all on function public.join_community(uuid) from public,anon;
revoke all on function public.join_community_group(uuid) from public,anon;
grant execute on function public.set_community_member_cap(uuid,integer) to authenticated;
grant execute on function public.set_community_group_member_cap(uuid,integer) to authenticated;
grant execute on function public.join_community(uuid) to authenticated;
grant execute on function public.join_community_group(uuid) to authenticated;
