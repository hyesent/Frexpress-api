-- Initial private chat-media transfer metadata. Superseded by 0031 single-object B2 transfers.
create table if not exists public.chat_media_transfers (
  id uuid primary key,
  chat_id uuid not null references public.chats(id) on delete cascade,
  message_id uuid not null,
  owner_user_id uuid not null references auth.users(id) on delete cascade,
  is_view_once boolean not null default false,
  expires_at timestamptz,
  status text not null default 'uploading' check (status in ('uploading','ready','expired','deleted')),
  chunk_count integer not null check (chunk_count between 1 and 4096),
  total_cipher_bytes bigint not null check (total_cipher_bytes > 0),
  mime_type text not null default 'application/octet-stream',
  original_name text not null default 'attachment',
  download_count integer not null default 0 check (download_count between 0 and 1),
  download_lease uuid,
  download_lease_until timestamptz,
  created_at timestamptz not null default now(),
  completed_at timestamptz
);
create table if not exists public.chat_media_chunks (
  transfer_id uuid not null references public.chat_media_transfers(id) on delete cascade,
  chunk_index integer not null check (chunk_index >= 0),
  object_key text not null unique,
  cipher_bytes bigint not null check (cipher_bytes > 0),
  primary key (transfer_id,chunk_index)
);
create index if not exists chat_media_chat_created_idx on public.chat_media_transfers(chat_id,created_at desc);
alter table public.chat_media_transfers enable row level security;
alter table public.chat_media_chunks enable row level security;
revoke all on public.chat_media_transfers,public.chat_media_chunks from anon,authenticated;
grant select,insert,update,delete on public.chat_media_transfers,public.chat_media_chunks to service_role;

create or replace function public.reserve_chat_media_download(p_transfer_id uuid,p_user_id uuid,p_lease uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare t public.chat_media_transfers;
begin
 select * into t from public.chat_media_transfers where id=p_transfer_id for update;
 if not found or t.status<>'ready' then raise exception 'Media is not available'; end if;
 if not exists(select 1 from public.chat_members where chat_id=t.chat_id and user_id=p_user_id) then raise exception 'Not a chat member'; end if;
 if t.expires_at is not null and t.expires_at<=now() then update public.chat_media_transfers set status='expired' where id=t.id; raise exception 'Media has expired'; end if;
 if t.is_view_once and t.download_count>=1 then raise exception 'View-once media has already been downloaded'; end if;
 if t.download_lease is not null and t.download_lease_until>now() then raise exception 'Another download is already in progress'; end if;
 update public.chat_media_transfers set download_lease=p_lease,download_lease_until=now()+interval '15 minutes' where id=t.id;
 return jsonb_build_object('chat_id',t.chat_id,'chunk_count',t.chunk_count,'is_view_once',t.is_view_once,'expires_at',t.expires_at);
end $$;
create or replace function public.finish_chat_media_download(p_transfer_id uuid,p_user_id uuid,p_lease uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare t public.chat_media_transfers;
begin
 select * into t from public.chat_media_transfers where id=p_transfer_id for update;
 if not found or t.status<>'ready' then raise exception 'Media is not available'; end if;
 if not exists(select 1 from public.chat_members where chat_id=t.chat_id and user_id=p_user_id) then raise exception 'Not a chat member'; end if;
 if t.is_view_once and t.download_count>=1 and t.download_lease is null then
   return jsonb_build_object('downloaded',true,'consumed',true,'already_consumed',true);
 end if;
 if t.download_lease is distinct from p_lease or t.download_lease_until<now() then raise exception 'Download authorization expired'; end if;
 if t.is_view_once and t.download_count>=1 then raise exception 'View-once media has already been downloaded'; end if;
 update public.chat_media_transfers set download_count=case when is_view_once then 1 else download_count end,download_lease=null,download_lease_until=null where id=t.id;
 return jsonb_build_object('downloaded',true,'consumed',t.is_view_once);
end $$;
create or replace function public.abort_chat_media_download(p_transfer_id uuid,p_user_id uuid,p_lease uuid)
returns void language plpgsql security definer set search_path=public as $$
begin
 update public.chat_media_transfers set download_lease=null,download_lease_until=null
 where id=p_transfer_id and download_lease=p_lease and (not is_view_once or download_count=0);
end $$;
revoke all on function public.reserve_chat_media_download(uuid,uuid,uuid) from public,anon,authenticated;
revoke all on function public.finish_chat_media_download(uuid,uuid,uuid) from public,anon,authenticated;
revoke all on function public.abort_chat_media_download(uuid,uuid,uuid) from public,anon,authenticated;
grant execute on function public.reserve_chat_media_download(uuid,uuid,uuid) to service_role;
grant execute on function public.finish_chat_media_download(uuid,uuid,uuid) to service_role;
grant execute on function public.abort_chat_media_download(uuid,uuid,uuid) to service_role;
alter table public.chat_media_transfers add column if not exists linked_to_message boolean not null default false;
