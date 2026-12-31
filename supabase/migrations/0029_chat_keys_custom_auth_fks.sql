-- Align shared chat-key tables with Frexpress-owned accounts (no auth.users dependency).
-- Safe for databases where these tables were created by migration 0021.
do $$ begin
  if to_regclass('public.chat_key_exchange_requests') is not null then
    alter table public.chat_key_exchange_requests
      drop constraint if exists chat_key_exchange_requests_user_id_fkey;
    alter table public.chat_key_exchange_requests
      add constraint chat_key_exchange_requests_user_id_fkey
      foreign key (user_id) references public.auth_accounts(id) on delete cascade;
  end if;
  if to_regclass('public.chat_key_version_members') is not null then
    alter table public.chat_key_version_members
      drop constraint if exists chat_key_version_members_user_id_fkey;
    alter table public.chat_key_version_members
      add constraint chat_key_version_members_user_id_fkey
      foreign key (user_id) references public.auth_accounts(id) on delete cascade;
  end if;
end $$;
