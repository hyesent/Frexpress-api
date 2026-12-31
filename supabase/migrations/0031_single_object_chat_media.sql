-- Frexpress² single-object media transfer rewrite.
-- One encrypted B2 object per attachment; normal files have one download per recipient,
-- view-once open limits are enforced against the local cached copy. All expire within 24h.

alter table public.chat_media_transfers
  drop constraint if exists chat_media_transfers_owner_user_id_fkey;
alter table public.chat_media_transfers
  add constraint chat_media_transfers_owner_user_id_fkey
  foreign key (owner_user_id) references public.auth_accounts(id) on delete cascade not valid;

alter table public.chat_media_transfers alter column chunk_count set default 1;

alter table public.chat_media_transfers
  add column if not exists object_key text,
  add column if not exists object_version_id text,
  add column if not exists cipher_bytes bigint,
  add column if not exists download_limit integer not null default 1,
  add column if not exists expiry_seconds integer not null default 86400;

update public.chat_media_transfers set expires_at=created_at+interval '24 hours' where expires_at is null;

alter table public.chat_media_transfers
  drop constraint if exists chat_media_transfers_download_limit_check;
alter table public.chat_media_transfers
  add constraint chat_media_transfers_download_limit_check check (download_limit = 1);

create table if not exists public.chat_media_recipient_downloads (
  transfer_id uuid not null references public.chat_media_transfers(id) on delete cascade,
  user_id uuid not null references public.auth_accounts(id) on delete cascade,
  download_count integer not null default 0 check (download_count between 0 and 1),
  download_limit integer not null default 1 check (download_limit = 1),
  download_lease uuid,
  download_lease_until timestamptz,
  download_started_at timestamptz,
  consumed_at timestamptz,
  created_at timestamptz not null default now(),
  primary key (transfer_id,user_id)
);
create index if not exists chat_media_expiry_idx on public.chat_media_transfers(status,expires_at);
create index if not exists chat_media_recipient_pending_idx on public.chat_media_recipient_downloads(user_id,transfer_id) where consumed_at is null;
alter table public.chat_media_recipient_downloads enable row level security;
revoke all on public.chat_media_recipient_downloads from anon,authenticated;
grant select,insert,update,delete on public.chat_media_recipient_downloads to service_role;

create or replace function public.reserve_chat_media_download(p_transfer_id uuid,p_user_id uuid,p_lease uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare t public.chat_media_transfers; r public.chat_media_recipient_downloads;
begin
  select * into t from public.chat_media_transfers where id=p_transfer_id for update;
  if not found or t.status<>'ready' or t.object_key is null then raise exception 'Media is unavailable'; end if;
  if t.expires_at is null or t.expires_at<=now() then
    update public.chat_media_transfers set status='expired' where id=t.id;
    raise exception 'Media has expired';
  end if;
  if not exists(select 1 from public.chat_members where chat_id=t.chat_id and user_id=p_user_id) then raise exception 'Not a chat member'; end if;
  select * into r from public.chat_media_recipient_downloads where transfer_id=p_transfer_id and user_id=p_user_id for update;
  if not found then raise exception 'This account is not an intended media recipient'; end if;
  if r.download_count>=r.download_limit then raise exception 'Media download limit has been reached'; end if;
  if r.download_lease is not null and r.download_lease_until>now() then raise exception 'A download is already in progress'; end if;
  update public.chat_media_recipient_downloads
    set download_lease=p_lease,download_lease_until=now()+interval '60 minutes',download_started_at=null
    where transfer_id=p_transfer_id and user_id=p_user_id;
  return jsonb_build_object('expires_at',t.expires_at,'cipher_bytes',t.cipher_bytes,'download_limit',r.download_limit,'download_count',r.download_count);
end $$;

create or replace function public.finish_chat_media_download(p_transfer_id uuid,p_user_id uuid,p_lease uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare t public.chat_media_transfers; r public.chat_media_recipient_downloads; new_count integer; all_consumed boolean;
begin
  select * into t from public.chat_media_transfers where id=p_transfer_id for update;
  if not found or t.status<>'ready' then raise exception 'Media is unavailable'; end if;
  if not exists(select 1 from public.chat_members where chat_id=t.chat_id and user_id=p_user_id) then raise exception 'Not a chat member'; end if;
  select * into r from public.chat_media_recipient_downloads where transfer_id=p_transfer_id and user_id=p_user_id for update;
  if not found then raise exception 'Media recipient authorization was not found'; end if;
  if r.download_lease is distinct from p_lease or r.download_lease_until is null or r.download_lease_until<now() then raise exception 'Download authorization expired'; end if;
  if r.download_started_at is null then raise exception 'The media object was not downloaded'; end if;
  if t.expires_at<=now() then update public.chat_media_transfers set status='expired' where id=t.id; raise exception 'Media has expired'; end if;
  new_count:=r.download_count+1;
  update public.chat_media_recipient_downloads
    set download_count=new_count,download_lease=null,download_lease_until=null,download_started_at=null,
        consumed_at=case when new_count>=r.download_limit then now() else null end
    where transfer_id=p_transfer_id and user_id=p_user_id;
  select not exists(select 1 from public.chat_media_recipient_downloads where transfer_id=p_transfer_id and download_count<download_limit)
    into all_consumed;
  if all_consumed then update public.chat_media_transfers set status='deleted' where id=p_transfer_id; end if;
  return jsonb_build_object('downloaded',true,'recipient_download_count',new_count,'downloads_remaining',greatest(0,r.download_limit-new_count),'object_consumed',all_consumed);
end $$;

create or replace function public.abort_chat_media_download(p_transfer_id uuid,p_user_id uuid,p_lease uuid)
returns void language plpgsql security definer set search_path=public as $$
begin
  update public.chat_media_recipient_downloads
    set download_lease=null,download_lease_until=null,download_started_at=null
    where transfer_id=p_transfer_id and user_id=p_user_id and download_lease=p_lease;
end $$;

revoke all on function public.reserve_chat_media_download(uuid,uuid,uuid) from public,anon,authenticated;
revoke all on function public.finish_chat_media_download(uuid,uuid,uuid) from public,anon,authenticated;
revoke all on function public.abort_chat_media_download(uuid,uuid,uuid) from public,anon,authenticated;
grant execute on function public.reserve_chat_media_download(uuid,uuid,uuid) to service_role;
grant execute on function public.finish_chat_media_download(uuid,uuid,uuid) to service_role;
grant execute on function public.abort_chat_media_download(uuid,uuid,uuid) to service_role;


-- Create per-recipient download allowances only for members who actually receive
-- the encrypted message. Blocked recipients are excluded by the relay payload.
create or replace function public.enqueue_chat_message(p_chat_id uuid,p_message_id uuid,p_sender_id uuid,p_ciphertexts jsonb,p_epoch integer,p_payload_kind text,p_key_scheme text,p_anonymous boolean,p_sender_public_key text default null,p_media_transfer_ids uuid[] default '{}'::uuid[],p_blocked_user_ids uuid[] default '{}'::uuid[])
returns integer language plpgsql security definer set search_path=public as $$
declare inserted_count integer; linked_count integer;
begin
  if jsonb_typeof(p_ciphertexts)<>'object' or p_ciphertexts='{}'::jsonb then raise exception 'Invalid encrypted message envelope'; end if;
  insert into public.chat_delivery_queue(chat_id,message_id,sender_id,recipient_id,ciphertexts,epoch,key_scheme,payload_kind,anonymous,sender_public_key)
  select p_chat_id,p_message_id,p_sender_id,cm.user_id,p_ciphertexts,p_epoch,p_key_scheme,p_payload_kind,p_anonymous,p_sender_public_key
  from public.chat_members cm where cm.chat_id=p_chat_id and cm.user_id<>p_sender_id and not (cm.user_id=any(coalesce(p_blocked_user_ids,'{}'::uuid[])))
  on conflict(chat_id,message_id,recipient_id) do nothing;
  get diagnostics inserted_count=row_count;
  if cardinality(coalesce(p_media_transfer_ids,'{}'::uuid[]))>0 then
    select count(*) into linked_count from public.chat_media_transfers
      where id=any(p_media_transfer_ids) and chat_id=p_chat_id and message_id=p_message_id
        and owner_user_id=p_sender_id and status='ready';
    if linked_count<>cardinality(p_media_transfer_ids) then raise exception 'Encrypted media manifest does not match this message'; end if;
    update public.chat_media_transfers set linked_to_message=true where id=any(p_media_transfer_ids);
    insert into public.chat_media_recipient_downloads(transfer_id,user_id,download_limit)
    select t.id,cm.user_id,t.download_limit
    from public.chat_media_transfers t
    join public.chat_members cm on cm.chat_id=t.chat_id
    where t.id=any(p_media_transfer_ids) and cm.user_id<>p_sender_id
      and not (cm.user_id=any(coalesce(p_blocked_user_ids,'{}'::uuid[])))
    on conflict(transfer_id,user_id) do nothing;
  end if;
  return inserted_count;
end $$;
revoke all on function public.enqueue_chat_message(uuid,uuid,uuid,jsonb,integer,text,text,boolean,text,uuid[],uuid[]) from public,anon,authenticated;
grant execute on function public.enqueue_chat_message(uuid,uuid,uuid,jsonb,integer,text,text,boolean,text,uuid[],uuid[]) to service_role;
