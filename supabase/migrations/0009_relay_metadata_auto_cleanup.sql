-- Relay metadata is a short-lived operational marker, never chat history.
-- Hard TTL: 10 minutes. Delivered rows are removed immediately.

create or replace function public.prune_expired_relay_refs_before_insert()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  delete from public.relay_message_refs
  where delivered_at is not null or expires_at <= now();
  return new;
end;
$$;

drop trigger if exists relay_refs_prune_before_insert on public.relay_message_refs;
create trigger relay_refs_prune_before_insert
before insert on public.relay_message_refs
for each row execute function public.prune_expired_relay_refs_before_insert();

-- A successful delivery confirmation should not remain as a database row.
create or replace function public.remove_delivered_relay_ref()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  if new.delivered_at is not null then
    delete from public.relay_message_refs where id = new.id;
  end if;
  return null;
end;
$$;

drop trigger if exists relay_refs_delete_after_delivery on public.relay_message_refs;
create trigger relay_refs_delete_after_delivery
after update of delivered_at on public.relay_message_refs
for each row when (new.delivered_at is not null)
execute function public.remove_delivered_relay_ref();

-- Supabase supports pg_cron. Run all lifecycle cleanup once per minute so abandoned
-- references cannot accumulate. The insert trigger is an additional safety net.
create extension if not exists pg_cron;

create or replace function public.run_frexpress_maintenance()
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
  delete from public.relay_message_refs where delivered_at is not null or expires_at <= now();
  perform public.expire_stories();
  perform public.cleanup_post_lifecycle();
end;
$$;

do $$
declare existing_job bigint;
begin
  select jobid into existing_job from cron.job where jobname = 'frexpress-maintenance' limit 1;
  if existing_job is not null then
    perform cron.unschedule(existing_job);
  end if;
  perform cron.schedule('frexpress-maintenance', '* * * * *', 'select public.run_frexpress_maintenance();');
end;
$$;

comment on table public.relay_message_refs is
  'Temporary delivery coordination only; delivered rows are deleted immediately and all others expire within 10 minutes.';
