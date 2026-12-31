-- Apply to an existing Frexpress database. Safe to run more than once.


-- Frexpress community-group conversations are ephemeral (24 hours).
-- Announcements and posts are deliberately unaffected.
alter table public.community_group_messages
  add column if not exists expires_at timestamptz;
update public.community_group_messages
   set expires_at = created_at + interval '24 hours'
 where expires_at is null;
alter table public.community_group_messages
  alter column expires_at set default (now() + interval '24 hours');
alter table public.community_group_messages
  alter column expires_at set not null;
create index if not exists community_group_messages_expiry_idx
  on public.community_group_messages(expires_at);

create or replace function public.set_community_group_message_expiry()
returns trigger language plpgsql security invoker set search_path=public as $$
begin
  new.expires_at := coalesce(new.expires_at, new.created_at + interval '24 hours', now() + interval '24 hours');
  if new.expires_at > new.created_at + interval '24 hours' then
    new.expires_at := new.created_at + interval '24 hours';
  end if;
  return new;
end; $$;
drop trigger if exists community_group_message_expiry_before_write on public.community_group_messages;
create trigger community_group_message_expiry_before_write
before insert or update of created_at, expires_at on public.community_group_messages
for each row execute function public.set_community_group_message_expiry();

create or replace function public.purge_expired_community_group_messages(p_batch_size integer default 5000)
returns integer language plpgsql security definer set search_path=public as $$
declare removed integer;
begin
  with doomed as (
    select id from public.community_group_messages
     where expires_at <= now()
     order by expires_at
     limit greatest(1, least(coalesce(p_batch_size,5000),20000))
     for update skip locked
  )
  delete from public.community_group_messages m using doomed d where m.id=d.id;
  get diagnostics removed = row_count;
  return removed;
end; $$;
revoke all on function public.purge_expired_community_group_messages(integer) from public, anon, authenticated;

-- Hide expired messages immediately even if the scheduled physical cleanup has not run yet.
drop policy if exists community_group_messages_read on public.community_group_messages;
create policy community_group_messages_read on public.community_group_messages
for select to authenticated
using (expires_at > now() and public.is_community_group_member(group_id,auth.uid()));

-- Supabase projects with pg_cron enabled get hourly physical deletion.
do $$ begin
  if exists (select 1 from pg_extension where extname='pg_cron') then
    perform cron.unschedule(jobid) from cron.job where jobname='frexpress-community-group-message-expiry';
    perform cron.schedule('frexpress-community-group-message-expiry','*/15 * * * *',
      'select public.purge_expired_community_group_messages(5000)');
  end if;
exception when undefined_table or undefined_function then
  raise notice 'pg_cron is not available; call public.purge_expired_community_group_messages() from a scheduled Supabase job.';
end $$;
