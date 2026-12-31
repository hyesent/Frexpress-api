-- Executive Settings: main Channel accounts appoint/revoke CEOs, administrators and managers by username.
-- CEO profile badges are assigned by the owning Channel account, not by self-submitted applications.

alter table public.users
  add column if not exists ceo_channel_id uuid references public.channels(id) on delete set null;
create unique index if not exists users_one_ceo_channel_assignment
  on public.users(ceo_channel_id) where ceo_channel_id is not null;

-- Clear legacy self-verified CEO labels; only a main-account appointment can restore the badge.
update public.users set ceo_designation=null,ceo_business_name=null,ceo_verified_at=null
 where ceo_channel_id is null and ceo_verified_at is not null;

create table if not exists public.channel_executive_assignments (
  channel_id uuid not null references public.channels(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  role text not null check (role in ('ceo','admin','manager')),
  title text not null,
  assigned_by uuid not null references public.users(id) on delete restrict,
  created_at timestamptz not null default now(),
  primary key(channel_id,user_id)
);
create unique index if not exists channel_one_ceo_per_main_account
  on public.channel_executive_assignments(channel_id) where role='ceo';
create index if not exists channel_executive_user_idx
  on public.channel_executive_assignments(user_id,created_at desc);

-- Preserve existing Channel administrators and publishing managers in the new directory.
insert into public.channel_executive_assignments(channel_id,user_id,role,title,assigned_by,created_at)
select a.channel_id,a.user_id,'admin','Administrator',c.creator_user_id,coalesce(a.created_at,now())
  from public.channel_admins a join public.channels c on c.id=a.channel_id
 where a.user_id is distinct from c.creator_user_id
on conflict(channel_id,user_id) do nothing;
insert into public.channel_executive_assignments(channel_id,user_id,role,title,assigned_by,created_at)
select s.channel_id,s.user_id,
       case when s.role='branch_admin' then 'admin' else 'manager' end,
       case when s.role='branch_admin' then 'Administrator' else 'Manager' end,
       c.creator_user_id,coalesce(s.created_at,now())
  from public.channel_subaccount_staff s join public.channels c on c.id=s.channel_id
 where s.role in ('branch_admin','social_media_manager')
   and s.user_id is distinct from c.creator_user_id
on conflict(channel_id,user_id) do nothing;

alter table public.channel_executive_assignments enable row level security;
grant select,insert,update,delete on public.channel_executive_assignments to authenticated;
drop policy if exists channel_executives_owner_read on public.channel_executive_assignments;
create policy channel_executives_owner_read on public.channel_executive_assignments
  for select to authenticated using (
    exists(select 1 from public.channels c where c.id=channel_id and c.creator_user_id=auth.uid())
  );
drop policy if exists channel_executives_owner_insert on public.channel_executive_assignments;
create policy channel_executives_owner_insert on public.channel_executive_assignments
  for insert to authenticated with check (
    assigned_by=auth.uid() and exists(select 1 from public.channels c where c.id=channel_id and c.creator_user_id=auth.uid())
  );
drop policy if exists channel_executives_owner_update on public.channel_executive_assignments;
create policy channel_executives_owner_update on public.channel_executive_assignments
  for update to authenticated using (
    exists(select 1 from public.channels c where c.id=channel_id and c.creator_user_id=auth.uid())
  ) with check (
    assigned_by=auth.uid() and exists(select 1 from public.channels c where c.id=channel_id and c.creator_user_id=auth.uid())
  );
drop policy if exists channel_executives_owner_delete on public.channel_executive_assignments;
create policy channel_executives_owner_delete on public.channel_executive_assignments
  for delete to authenticated using (
    exists(select 1 from public.channels c where c.id=channel_id and c.creator_user_id=auth.uid())
  );

-- CEO identity fields are controlled by the authenticated main-account executive workflow.
create or replace function public.guard_ceo_identity_fields()
returns trigger language plpgsql security definer set search_path=public as $$
begin
  if coalesce(auth.role(),'') <> 'service_role' and (
    new.ceo_designation is distinct from old.ceo_designation or
    new.ceo_business_name is distinct from old.ceo_business_name or
    new.ceo_verified_at is distinct from old.ceo_verified_at or
    new.ceo_channel_id is distinct from old.ceo_channel_id
  ) then
    raise exception 'CEO identity can only be changed through Executive Settings';
  end if;
  return new;
end; $$;
drop trigger if exists users_guard_ceo_identity_fields on public.users;
create trigger users_guard_ceo_identity_fields
  before update of ceo_designation,ceo_business_name,ceo_verified_at,ceo_channel_id on public.users
  for each row execute function public.guard_ceo_identity_fields();

-- Remove the old self-application workflow; assignments are made by the owning main account.
drop table if exists public.ceo_verification_applications cascade;

-- A branch/sub-account inherits the parent Channel's verified badge and verification state.
create or replace function public.inherit_parent_channel_badge()
returns trigger language plpgsql security definer set search_path=public as $$
begin
  if new.parent_channel_id is not null then
    select p.badge,p.verification_status,p.verified_at
      into new.badge,new.verification_status,new.verified_at
      from public.channels p where p.id=new.parent_channel_id;
    if not found then raise exception 'Parent Channel does not exist'; end if;
  end if;
  return new;
end; $$;
drop trigger if exists channels_inherit_parent_badge on public.channels;
create trigger channels_inherit_parent_badge
  before insert or update of parent_channel_id on public.channels
  for each row execute function public.inherit_parent_channel_badge();

create or replace function public.propagate_parent_channel_badge()
returns trigger language plpgsql security definer set search_path=public as $$
begin
  update public.channels child
     set badge=new.badge,
         verification_status=new.verification_status,
         verified_at=new.verified_at
   where child.parent_channel_id=new.id
     and (child.badge,child.verification_status,child.verified_at)
         is distinct from (new.badge,new.verification_status,new.verified_at);
  return new;
end; $$;
drop trigger if exists channels_propagate_parent_badge on public.channels;
create trigger channels_propagate_parent_badge
  after update of badge,verification_status,verified_at on public.channels
  for each row execute function public.propagate_parent_channel_badge();

-- Bring existing branches into line with their parent badge.
with recursive inherited as (
  select id,parent_channel_id,badge,verification_status,verified_at
    from public.channels where parent_channel_id is null
  union all
  select child.id,child.parent_channel_id,parent.badge,parent.verification_status,parent.verified_at
    from public.channels child join inherited parent on child.parent_channel_id=parent.id
)
update public.channels c
   set badge=i.badge,verification_status=i.verification_status,verified_at=i.verified_at
  from inherited i
 where c.id=i.id and c.parent_channel_id is not null
   and (c.badge,c.verification_status,c.verified_at)
       is distinct from (i.badge,i.verification_status,i.verified_at);
