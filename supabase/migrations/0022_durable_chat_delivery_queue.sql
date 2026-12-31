-- Durable ciphertext-only delivery buffer. It is not chat history.
create table if not exists public.chat_delivery_queue (
  chat_id uuid not null references public.chats(id) on delete cascade,
  message_id uuid not null,
  sender_id uuid not null references auth.users(id) on delete cascade,
  recipient_id uuid not null references auth.users(id) on delete cascade,
  ciphertexts jsonb not null,
  epoch integer not null,
  key_scheme text not null default 'shared-v1',
  payload_kind text not null default 'text',
  anonymous boolean not null default false,
  sender_public_key text,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null default now()+interval '7 days',
  primary key(chat_id,message_id,recipient_id),
  check(jsonb_typeof(ciphertexts)='object')
);
create index if not exists chat_delivery_recipient_idx on public.chat_delivery_queue(recipient_id,created_at);
create index if not exists chat_delivery_expiry_idx on public.chat_delivery_queue(expires_at);
create table if not exists public.chat_message_delivery_receipts (
  chat_id uuid not null references public.chats(id) on delete cascade,
  message_id uuid not null,
  sender_id uuid not null references auth.users(id) on delete cascade,
  recipient_id uuid not null references auth.users(id) on delete cascade,
  anonymous boolean not null default false,
  delivered_at timestamptz not null default now(),
  primary key(chat_id,message_id,recipient_id)
);
create index if not exists chat_delivery_receipt_sender_idx on public.chat_message_delivery_receipts(chat_id,sender_id,delivered_at);
alter table public.chat_message_delivery_receipts enable row level security;
revoke all on public.chat_message_delivery_receipts from anon,authenticated;
grant select,insert,update,delete on public.chat_message_delivery_receipts to service_role;
alter table public.chat_delivery_queue enable row level security;
revoke all on public.chat_delivery_queue from anon,authenticated;
grant select,insert,update,delete on public.chat_delivery_queue to service_role;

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
   select count(*) into linked_count from public.chat_media_transfers where id=any(p_media_transfer_ids) and chat_id=p_chat_id and message_id=p_message_id and owner_user_id=p_sender_id and status='ready';
   if linked_count<>cardinality(p_media_transfer_ids) then raise exception 'Encrypted media manifest does not match this message'; end if;
   update public.chat_media_transfers set linked_to_message=true where id=any(p_media_transfer_ids);
 end if;
 return inserted_count;
end $$;

create or replace function public.get_pending_chat_messages(p_chat_id uuid,p_user_id uuid)
returns setof jsonb language plpgsql security definer set search_path=public as $$
begin
 delete from public.chat_delivery_queue where expires_at<=now();
 if not exists(select 1 from public.chat_members where chat_id=p_chat_id and user_id=p_user_id) then raise exception 'Not a chat member'; end if;
 return query select jsonb_build_object('type','message','message_id',q.message_id,'sender_id',case when q.anonymous then null else q.sender_id end,'ciphertexts',q.ciphertexts,'epoch',q.epoch,'key_scheme',q.key_scheme,'payload_kind',q.payload_kind,'anonymous',q.anonymous,'sender_public_key',q.sender_public_key,'created_at',q.created_at)
 from public.chat_delivery_queue q where q.chat_id=p_chat_id and q.recipient_id=p_user_id and q.expires_at>now() order by q.created_at asc;
end $$;

create or replace function public.ack_chat_message_delivery(p_chat_id uuid,p_message_id uuid,p_user_id uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare queued public.chat_delivery_queue;
begin
 if not exists(select 1 from public.chat_members where chat_id=p_chat_id and user_id=p_user_id) then raise exception 'Not a chat member'; end if;
 select * into queued from public.chat_delivery_queue where chat_id=p_chat_id and message_id=p_message_id and recipient_id=p_user_id for update;
 if not found then return jsonb_build_object('acked',false); end if;
 insert into public.chat_message_delivery_receipts(chat_id,message_id,sender_id,recipient_id,anonymous)
 values(queued.chat_id,queued.message_id,queued.sender_id,p_user_id,queued.anonymous)
 on conflict(chat_id,message_id,recipient_id) do update set delivered_at=now();
 delete from public.chat_delivery_queue where chat_id=p_chat_id and message_id=p_message_id and recipient_id=p_user_id;
 return jsonb_build_object('acked',true,'sender_id',queued.sender_id,'anonymous',queued.anonymous,'reader_id',case when queued.anonymous then 'anonymous' else p_user_id::text end);
end $$;

create or replace function public.get_chat_delivery_receipts(p_chat_id uuid,p_sender_id uuid)
returns setof jsonb language plpgsql security definer set search_path=public as $$
begin
 return query select jsonb_build_object('type','delivered','message_id',r.message_id,'reader_id',case when r.anonymous then 'anonymous' else r.recipient_id::text end,'anonymous',r.anonymous)
 from public.chat_message_delivery_receipts r where r.chat_id=p_chat_id and r.sender_id=p_sender_id order by r.delivered_at asc;
end $$;
revoke all on function public.enqueue_chat_message(uuid,uuid,uuid,jsonb,integer,text,text,boolean,text,uuid[],uuid[]) from public,anon,authenticated;
revoke all on function public.get_pending_chat_messages(uuid,uuid) from public,anon,authenticated;
revoke all on function public.ack_chat_message_delivery(uuid,uuid,uuid) from public,anon,authenticated;
revoke all on function public.get_chat_delivery_receipts(uuid,uuid) from public,anon,authenticated;
grant execute on function public.enqueue_chat_message(uuid,uuid,uuid,jsonb,integer,text,text,boolean,text,uuid[],uuid[]) to service_role;
grant execute on function public.get_pending_chat_messages(uuid,uuid) to service_role;
grant execute on function public.ack_chat_message_delivery(uuid,uuid,uuid) to service_role;
grant execute on function public.get_chat_delivery_receipts(uuid,uuid) to service_role;
