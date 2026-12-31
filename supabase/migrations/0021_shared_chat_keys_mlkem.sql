-- One AES-256-GCM key per conversation. Only the authenticated Edge Function's service role can read it.
create table if not exists public.chat_key_versions (
  chat_id uuid not null references public.chats(id) on delete cascade,
  key_version integer not null check (key_version>0),
  key_material_b64 text not null,
  created_at timestamptz not null default now(),
  next_rotate_at timestamptz not null,
  primary key(chat_id,key_version)
);
create table if not exists public.chat_key_exchange_requests (
  chat_id uuid not null references public.chats(id) on delete cascade,
  user_id uuid not null references public.auth_accounts(id) on delete cascade,
  request_id uuid not null,
  session_id text not null,
  created_at timestamptz not null default now(),
  primary key(chat_id,user_id,request_id)
);
alter table public.chat_key_versions enable row level security;
alter table public.chat_key_exchange_requests enable row level security;
revoke all on public.chat_key_versions,public.chat_key_exchange_requests from anon,authenticated;
grant select,insert,update,delete on public.chat_key_versions,public.chat_key_exchange_requests to service_role;

create or replace function public.get_or_create_chat_key_version(p_chat_id uuid,p_new_key_b64 text,p_rotation_seconds integer)
returns table(key_version integer,key_material_b64 text,next_rotate_at timestamptz,created_at timestamptz)
language plpgsql security definer set search_path=public as $$
declare current_row public.chat_key_versions; next_version integer;
begin
 if p_rotation_seconds<43200 or p_rotation_seconds>864000 then raise exception 'Rotation interval is outside the allowed range'; end if;
 perform pg_advisory_xact_lock(hashtextextended(p_chat_id::text,0));
 select * into current_row from public.chat_key_versions where chat_id=p_chat_id order by chat_key_versions.key_version desc limit 1 for update;
 if current_row.chat_id is null or current_row.next_rotate_at<=now() then
   select coalesce(max(v.key_version),0)+1 into next_version from public.chat_key_versions v where v.chat_id=p_chat_id;
   insert into public.chat_key_versions(chat_id,key_version,key_material_b64,next_rotate_at)
   values(p_chat_id,next_version,p_new_key_b64,now()+make_interval(secs=>p_rotation_seconds)) returning * into current_row;
 end if;
 return query select current_row.key_version,current_row.key_material_b64,current_row.next_rotate_at,current_row.created_at;
end $$;
revoke all on function public.get_or_create_chat_key_version(uuid,text,integer) from public,anon,authenticated;
grant execute on function public.get_or_create_chat_key_version(uuid,text,integer) to service_role;
create table if not exists public.chat_key_version_members (
  chat_id uuid not null,
  key_version integer not null,
  user_id uuid not null references public.auth_accounts(id) on delete cascade,
  associated_at timestamptz not null default now(),
  primary key(chat_id,key_version,user_id),
  foreign key(chat_id,key_version) references public.chat_key_versions(chat_id,key_version) on delete cascade
);
alter table public.chat_key_version_members enable row level security;
revoke all on public.chat_key_version_members from anon,authenticated;
grant select,insert,update,delete on public.chat_key_version_members to service_role;
