-- Normalize legacy and current community administrator schemas for the admin office.
alter table public.community_admins add column if not exists id uuid default gen_random_uuid();
update public.community_admins set id=gen_random_uuid() where id is null;
alter table public.community_admins alter column id set default gen_random_uuid();
alter table public.community_admins alter column id set not null;
alter table public.community_admins add column if not exists admin_type text not null default 'delegated';
alter table public.community_admins add column if not exists level integer not null default 1;
alter table public.community_admins drop constraint if exists community_admins_admin_type_check;
alter table public.community_admins add constraint community_admins_admin_type_check check(admin_type in ('full','delegated'));
update public.community_admins set admin_type='full' where group_id is null;
alter table public.community_admins drop constraint if exists community_admins_level_check;
alter table public.community_admins add constraint community_admins_level_check check(level between 1 and 4);
do $$
declare pk_name text;
begin
  select con.conname into pk_name
  from pg_constraint con
  join pg_class rel on rel.oid=con.conrelid
  join pg_namespace nsp on nsp.oid=rel.relnamespace
  join lateral unnest(con.conkey) as key(attnum) on true
  join pg_attribute att on att.attrelid=rel.oid and att.attnum=key.attnum
  where nsp.nspname='public' and rel.relname='community_admins' and con.contype='p'
  group by con.conname
  having bool_or(att.attname='group_id');
  if pk_name is not null then execute format('alter table public.community_admins drop constraint %I',pk_name); end if;
end $$;
alter table public.community_admins alter column group_id drop not null;
do $$
begin
  if not exists(select 1 from pg_constraint where conrelid='public.community_admins'::regclass and contype='p') then
    alter table public.community_admins add constraint community_admins_pkey primary key(id);
  end if;
end $$;
create unique index if not exists community_admins_id_unique on public.community_admins(id);
create unique index if not exists community_admins_unique_scope_user_idx on public.community_admins(community_id,coalesce(group_id,'00000000-0000-0000-0000-000000000000'::uuid),user_id);
create index if not exists community_admins_office_idx on public.community_admins(community_id,group_id,created_at);
grant select on public.community_admins to authenticated;

-- One consistent RPC signature: the fifth parameter defaults for the newer four-argument UI.
drop function if exists public.appoint_community_group_admin(uuid,uuid,uuid,text);
drop function if exists public.appoint_community_group_admin(uuid,uuid,uuid,text,integer);
create function public.appoint_community_group_admin(p_community_id uuid,p_group_id uuid,p_user_id uuid,p_position_tag text default null,p_level integer default 1)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); owner_id uuid; target_type text;
begin
  if me is null or not public.has_active_frexpress_session() then raise exception 'Authentication required'; end if;
  select created_by into owner_id from public.communities where id=p_community_id;
  if owner_id is null then raise exception 'Community not found'; end if;
  if p_user_id=owner_id then raise exception 'The community owner is already the main administrator'; end if;
  if not exists(select 1 from public.community_members where community_id=p_community_id and user_id=p_user_id) then raise exception 'The administrator must be a community member'; end if;
  if p_group_id is not null and not exists(select 1 from public.community_groups where id=p_group_id and community_id=p_community_id) then raise exception 'Group does not belong to this community'; end if;
  if p_level not between 1 and 4 then raise exception 'Administrator level must be between 1 and 4'; end if;
  if me=owner_id or exists(select 1 from public.community_members m where m.community_id=p_community_id and m.user_id=me and m.role='admin') then target_type:=case when p_group_id is null then 'full' else 'delegated' end;
  else
    if p_group_id is null then raise exception 'Only the community owner can appoint a community-wide administrator'; end if;
    if not exists(select 1 from public.community_admins a where a.community_id=p_community_id and a.user_id=me and a.group_id is null and a.admin_type='full') then
      raise exception 'Only a full community administrator can appoint subgroup administrators';
    end if;
    target_type:='delegated';
  end if;
  delete from public.community_admins where community_id=p_community_id and user_id=p_user_id
    and coalesce(group_id,'00000000-0000-0000-0000-000000000000'::uuid)=coalesce(p_group_id,'00000000-0000-0000-0000-000000000000'::uuid);
  insert into public.community_admins(id,community_id,group_id,user_id,admin_type,level,position_tag,appointed_by)
  values(gen_random_uuid(),p_community_id,p_group_id,p_user_id,target_type,p_level,nullif(trim(coalesce(p_position_tag,'')),''),me);
  if p_group_id is not null then insert into public.community_group_members(group_id,user_id) values(p_group_id,p_user_id) on conflict do nothing; end if;
  return jsonb_build_object('status','appointed','user_id',p_user_id,'admin_type',target_type,'group_id',p_group_id,'level',p_level);
end $$;

create or replace function public.remove_community_group_admin(p_admin_id uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); target public.community_admins%rowtype; owner_id uuid;
begin
  if me is null or not public.has_active_frexpress_session() then raise exception 'Authentication required'; end if;
  select * into target from public.community_admins where id=p_admin_id for update;
  if not found then raise exception 'Administrator appointment not found'; end if;
  select created_by into owner_id from public.communities where id=target.community_id;
  if me<>owner_id and not exists(select 1 from public.community_members m where m.community_id=target.community_id and m.user_id=me and m.role='admin') and not exists(select 1 from public.community_admins a where a.community_id=target.community_id and a.user_id=me and a.group_id is null and a.admin_type='full') then
    raise exception 'Only the community owner or a full community administrator can revoke this appointment';
  end if;
  delete from public.community_admins where id=p_admin_id;
  return jsonb_build_object('status','removed','user_id',target.user_id);
end $$;
revoke all on function public.appoint_community_group_admin(uuid,uuid,uuid,text,integer) from public,anon;
revoke all on function public.remove_community_group_admin(uuid) from public,anon;
grant execute on function public.appoint_community_group_admin(uuid,uuid,uuid,text,integer) to authenticated;
grant execute on function public.remove_community_group_admin(uuid) to authenticated;

-- Enforce the intended authority boundary: full community admins act community-wide;
-- scoped group admins manage only their assigned group and its descendants.
create or replace function public.is_community_admin(p_community_id uuid,p_user_id uuid default auth.uid())
returns boolean language sql stable security definer set search_path=public as $$
  select exists(select 1 from public.communities c where c.id=p_community_id and c.created_by=p_user_id)
    or exists(select 1 from public.community_members m where m.community_id=p_community_id and m.user_id=p_user_id and m.role in ('owner','admin'))
    or exists(select 1 from public.community_admins a where a.community_id=p_community_id and a.user_id=p_user_id and a.group_id is null and a.admin_type='full');
$$;

create or replace function public.can_manage_community_group(p_group_id uuid,p_user_id uuid default auth.uid())
returns boolean language sql stable security definer set search_path=public as $$
  with recursive lineage(id,parent_group_id,community_id) as (
    select g.id,g.parent_group_id,g.community_id from public.community_groups g where g.id=p_group_id
    union all
    select p.id,p.parent_group_id,p.community_id from public.community_groups p join lineage l on p.id=l.parent_group_id
  )
  select exists(
    select 1 from lineage l join public.communities c on c.id=l.community_id
    where c.created_by=p_user_id
      or exists(select 1 from public.community_members m where m.community_id=l.community_id and m.user_id=p_user_id and m.role in ('owner','admin'))
      or exists(select 1 from public.community_admins a where a.community_id=l.community_id and a.user_id=p_user_id
        and ((a.group_id is null and a.admin_type='full') or a.group_id=l.id))
  );
$$;

create or replace function public.can_manage_community_parent(p_community_id uuid,p_parent_group_id uuid,p_user_id uuid default auth.uid())
returns boolean language sql stable security definer set search_path=public as $$
  select public.is_community_admin(p_community_id,p_user_id)
    or (p_parent_group_id is not null and public.can_manage_community_group(p_parent_group_id,p_user_id));
$$;

-- Group-scoped administrators cannot change the community's global structure or governance.
drop policy if exists community_groups_admin_write on public.community_groups;
drop policy if exists community_groups_admin_insert on public.community_groups;
drop policy if exists community_groups_admin_update_delete on public.community_groups;
drop policy if exists community_groups_admin_delete on public.community_groups;
create policy community_groups_admin_insert on public.community_groups for insert to authenticated
  with check(public.can_manage_community_parent(community_id,parent_group_id,auth.uid()));
create policy community_groups_admin_update_delete on public.community_groups for update to authenticated
  using(public.can_manage_community_group(id,auth.uid()))
  with check(public.can_manage_community_group(id,auth.uid()));
create policy community_groups_admin_delete on public.community_groups for delete to authenticated
  using(public.can_manage_community_group(id,auth.uid()));

drop policy if exists community_group_members_self_join on public.community_group_members;
revoke insert on public.community_group_members from authenticated;
drop policy if exists community_group_members_read on public.community_group_members;
create policy community_group_members_read on public.community_group_members for select to authenticated using(
  user_id=auth.uid()
  or exists(select 1 from public.community_group_members mine where mine.group_id=community_group_members.group_id and mine.user_id=auth.uid())
  or public.can_manage_community_group(community_group_members.group_id,auth.uid())
);

-- Only community-wide admins can publish community-wide announcements; scoped admins can
-- publish and manage announcements attached to groups in their own scope.
drop policy if exists community_announcements_admin_insert on public.community_announcements;
create policy community_announcements_admin_insert on public.community_announcements for insert to authenticated with check(
  author_id=auth.uid() and (
    (group_id is null and public.is_community_admin(community_id,auth.uid()))
    or (group_id is not null and public.can_manage_community_group(group_id,auth.uid()))
  )
);
drop policy if exists community_announcements_admin_update on public.community_announcements;
create policy community_announcements_admin_update on public.community_announcements for update to authenticated
  using((group_id is null and public.is_community_admin(community_id,auth.uid())) or (group_id is not null and public.can_manage_community_group(group_id,auth.uid())))
  with check(author_id=auth.uid() and ((group_id is null and public.is_community_admin(community_id,auth.uid())) or (group_id is not null and public.can_manage_community_group(group_id,auth.uid()))));

-- The appointment directory is private to the subject, community owner and full community admins.
drop policy if exists community_admins_read on public.community_admins;
create policy community_admins_read on public.community_admins for select to authenticated using(
  user_id=auth.uid()
  or exists(select 1 from public.communities c where c.id=community_admins.community_id and c.created_by=auth.uid())
  or public.is_community_admin(community_admins.community_id,auth.uid())
);

create or replace function public.invite_to_community(p_community_id uuid,p_user_id uuid,p_relation text default 'friend')
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid();
begin
  if me is null or not public.has_active_frexpress_session() then raise exception 'Authentication required'; end if;
  if not public.is_community_admin(p_community_id,me) then raise exception 'Full community administrator required'; end if;
  if p_relation not in ('friend','follower') then raise exception 'Invalid invitation relationship'; end if;
  if p_relation='friend' and not public.is_friend(me,p_user_id) then raise exception 'That user is not your friend'; end if;
  if p_relation='follower' and not exists(select 1 from public.follows f where f.follower_id=p_user_id and f.target_id=me and f.state='accepted') then raise exception 'That user does not follow you'; end if;
  if public.has_hard_block(me,p_user_id) or public.has_soft_block(me,p_user_id) then raise exception 'Invitation not permitted'; end if;
  insert into public.community_invitations(community_id,inviter_id,invitee_id) values(p_community_id,me,p_user_id)
    on conflict(community_id,invitee_id) do update set inviter_id=me,status='pending',created_at=now(),resolved_at=null;
  return jsonb_build_object('status','invited');
end $$;

revoke all on function public.is_community_admin(uuid,uuid) from public,anon;
revoke all on function public.can_manage_community_group(uuid,uuid) from public,anon;
revoke all on function public.can_manage_community_parent(uuid,uuid,uuid) from public,anon;
revoke all on function public.invite_to_community(uuid,uuid,text) from public,anon;
grant execute on function public.is_community_admin(uuid,uuid) to authenticated;
grant execute on function public.can_manage_community_group(uuid,uuid) to authenticated;
grant execute on function public.can_manage_community_parent(uuid,uuid,uuid) to authenticated;
grant execute on function public.invite_to_community(uuid,uuid,text) to authenticated;
