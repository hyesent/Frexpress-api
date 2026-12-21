-- Public ECDH keys only. Private keys remain in each participant's local IndexedDB.
-- A new independent per-chat key pair is published for each seven-day epoch.
create table if not exists public.chat_key_bundles (
  id uuid primary key default gen_random_uuid(),
  chat_id uuid not null references public.chats(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  epoch bigint not null,
  public_key text not null,
  created_at timestamptz not null default now(),
  unique(chat_id,user_id,epoch)
);
alter table public.chat_key_bundles enable row level security;
drop policy if exists chat_key_bundles_member_read on public.chat_key_bundles;
create policy chat_key_bundles_member_read on public.chat_key_bundles
for select to authenticated using (public.is_chat_member(chat_id,auth.uid()));
drop policy if exists chat_key_bundles_self_insert on public.chat_key_bundles;
create policy chat_key_bundles_self_insert on public.chat_key_bundles
for insert to authenticated with check (user_id=auth.uid() and public.is_chat_member(chat_id,auth.uid()));
drop policy if exists chat_key_bundles_self_update on public.chat_key_bundles;
create policy chat_key_bundles_self_update on public.chat_key_bundles
for update to authenticated using (user_id=auth.uid() and public.is_chat_member(chat_id,auth.uid()))
with check (user_id=auth.uid() and public.is_chat_member(chat_id,auth.uid()));
create index if not exists chat_key_bundles_chat_epoch_idx on public.chat_key_bundles(chat_id,epoch);
