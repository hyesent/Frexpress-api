-- Chat content is never persisted here. This migration stores chat structure and strictly short-lived delivery metadata only.
create table if not exists public.chats (
  id uuid primary key default gen_random_uuid(),
  kind text not null check (kind in ('direct','group')),
  created_at timestamptz not null default now(),
  created_by uuid not null references public.users(id)
);

create table if not exists public.chat_members (
  chat_id uuid not null references public.chats(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  role text not null default 'member' check (role in ('owner','admin','member')),
  joined_at timestamptz not null default now(),
  primary key(chat_id,user_id)
);

create table if not exists public.chat_overrides (
  user_id uuid not null references public.users(id) on delete cascade,
  target_id uuid not null references public.users(id) on delete cascade,
  active_status boolean,
  last_seen boolean,
  is_archived boolean not null default false,
  is_favourite boolean not null default false,
  is_locked boolean not null default false,
  category text,
  labels text[] not null default '{}',
  primary key(user_id,target_id),
  check(user_id <> target_id)
);

create table if not exists public.chat_announcements (
  id uuid primary key default gen_random_uuid(),
  chat_id uuid not null references public.chats(id) on delete cascade,
  author_id uuid not null references public.users(id),
  body text not null check (length(trim(body)) > 0),
  created_at timestamptz not null default now()
);

create table if not exists public.relay_message_refs (
  id uuid primary key default gen_random_uuid(),
  chat_id uuid not null references public.chats(id) on delete cascade,
  sender_id uuid not null references public.users(id) on delete cascade,
  msg_id uuid not null,
  delivered_at timestamptz,
  expires_at timestamptz not null default (now() + interval '10 minutes'),
  created_at timestamptz not null default now(),
  unique(chat_id,msg_id)
);

create table if not exists public.chat_requests (
  id uuid primary key default gen_random_uuid(),
  chat_id uuid references public.chats(id) on delete cascade,
  sender_id uuid not null references public.users(id) on delete cascade,
  recipient_id uuid not null references public.users(id) on delete cascade,
  status text not null default 'pending' check(status in ('pending','accepted','declined')),
  created_at timestamptz not null default now(),
  resolved_at timestamptz,
  check(sender_id <> recipient_id)
);

create index if not exists chat_members_user_idx on public.chat_members(user_id);
create index if not exists relay_message_refs_expiry_idx on public.relay_message_refs(expires_at);
create index if not exists chat_requests_recipient_status_idx on public.chat_requests(recipient_id,status);

-- RLS-safe membership predicates avoid recursive policies on chat_members.
create or replace function public.is_chat_member(p_chat_id uuid, p_user_id uuid default auth.uid())
returns boolean language sql stable security definer set search_path = public
as $$ select exists(select 1 from public.chat_members m where m.chat_id=p_chat_id and m.user_id=p_user_id); $$;

create or replace function public.is_chat_admin(p_chat_id uuid, p_user_id uuid default auth.uid())
returns boolean language sql stable security definer set search_path = public
as $$ select exists(select 1 from public.chat_members m where m.chat_id=p_chat_id and m.user_id=p_user_id and m.role in ('owner','admin')); $$;
