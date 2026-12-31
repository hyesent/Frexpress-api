-- Frexpress Phase 3: BuisHub, direct-call membership, countdown expiry and group speaking schedules.
-- Run after the Phase 2 clean install. Link previews deliberately store URL only; no metadata cache/table.
create table if not exists public.business_profiles (
 id uuid primary key default gen_random_uuid(), user_id uuid not null unique references auth.users(id) on delete cascade,
 bio text not null default '', skills text[] not null default '{}', portfolio_url text,
 reputation_visible boolean not null default true, created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
 constraint business_profiles_max_skills check (cardinality(skills)<=5),
 constraint business_profiles_portfolio_url check (portfolio_url is null or portfolio_url ~* '^https?://')
);
create table if not exists public.business_listings (
 id uuid primary key default gen_random_uuid(), user_id uuid not null references public.business_profiles(user_id) on delete cascade,
 title text not null check(length(title) between 2 and 120), description text not null check(length(description)<=4000),
 kind text not null check(kind in ('service','product')), price_amount numeric(14,2) check(price_amount is null or price_amount>=0),
 status text not null default 'active' check(status in ('active','paused','archived')), created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create table if not exists public.business_transactions (
 id uuid primary key default gen_random_uuid(), customer_id uuid not null references auth.users(id) on delete cascade,
 professional_id uuid not null references public.business_profiles(user_id) on delete cascade,
 listing_id uuid references public.business_listings(id) on delete set null,
 request_text text not null, budget_amount numeric(14,2) check(budget_amount is null or budget_amount>=0),
 proposed_amount numeric(14,2) check(proposed_amount is null or proposed_amount>=0), agreed_amount numeric(14,2) check(agreed_amount is null or agreed_amount>=0),
 delivery_expectation text, delivered_at timestamptz, completed_at timestamptz,
 status text not null default 'requested' check(status in ('requested','accepted','declined','proposed','agreed','delivered','completed','issue_reported','cancelled')),
 created_at timestamptz not null default now(), updated_at timestamptz not null default now(), check(customer_id<>professional_id)
);
create table if not exists public.business_transaction_members (
 transaction_id uuid not null references public.business_transactions(id) on delete cascade,
 user_id uuid not null references auth.users(id) on delete cascade, created_at timestamptz not null default now(),
 primary key(transaction_id,user_id)
);
create table if not exists public.business_customer_contacts (
 professional_id uuid not null references public.business_profiles(user_id) on delete cascade,
 customer_id uuid not null references auth.users(id) on delete cascade, first_contact_at timestamptz not null default now(),
 primary key(professional_id,customer_id)
);
create table if not exists public.business_broadcasts (
 id uuid primary key default gen_random_uuid(), professional_id uuid not null references public.business_profiles(user_id) on delete cascade,
 title text not null, body text not null, recipient_ids uuid[] not null, delivery_mode text not null default 'individual_business_threads' check(delivery_mode='individual_business_threads'), created_at timestamptz not null default now()
);
create table if not exists public.business_reviews (
 id uuid primary key default gen_random_uuid(), transaction_id uuid not null references public.business_transactions(id) on delete cascade,
 reviewer_id uuid not null references auth.users(id) on delete cascade, reviewee_id uuid not null references auth.users(id) on delete cascade,
 rating smallint not null check(rating between 1 and 5), body text not null default '', created_at timestamptz not null default now(), unique(transaction_id,reviewer_id), check(reviewer_id<>reviewee_id)
);
-- A URL is stored as part of user-authored content only. No fetched preview metadata is persisted.
alter table public.posts add column if not exists expires_at timestamptz;
alter table public.posts add column if not exists offer_label text;
-- Admin speaking mode and recurring schedule are enforced by message-send authorization in the app/backend.
alter table public.community_groups add column if not exists speaking_mode text not null default 'everyone' check(speaking_mode in ('everyone','admins_only'));
alter table public.community_groups add column if not exists speaking_schedule jsonb not null default '{"timezone":"UTC","windows":[]}'::jsonb;
alter table public.communities add column if not exists speaking_mode text not null default 'everyone' check(speaking_mode in ('everyone','admins_only'));
alter table public.communities add column if not exists speaking_schedule jsonb not null default '{"timezone":"UTC","windows":[]}'::jsonb;

alter table public.business_profiles enable row level security;
alter table public.business_listings enable row level security;
alter table public.business_transactions enable row level security;
alter table public.business_transaction_members enable row level security;
alter table public.business_customer_contacts enable row level security;
alter table public.business_broadcasts enable row level security;
alter table public.business_reviews enable row level security;
drop policy if exists business_profiles_read on public.business_profiles;
create policy business_profiles_read on public.business_profiles for select to authenticated using(true);
drop policy if exists business_profiles_write on public.business_profiles;
create policy business_profiles_write on public.business_profiles for all to authenticated using(user_id=auth.uid()) with check(user_id=auth.uid());
drop policy if exists business_listings_read on public.business_listings;
create policy business_listings_read on public.business_listings for select to authenticated using(status='active' or user_id=auth.uid());
drop policy if exists business_listings_write on public.business_listings;
create policy business_listings_write on public.business_listings for all to authenticated using(user_id=auth.uid()) with check(user_id=auth.uid());
drop policy if exists business_transactions_participant on public.business_transactions;
create policy business_transactions_participant on public.business_transactions for select to authenticated using(customer_id=auth.uid() or professional_id=auth.uid());
drop policy if exists business_transactions_customer_insert on public.business_transactions;
create policy business_transactions_customer_insert on public.business_transactions for insert to authenticated with check(customer_id=auth.uid());
drop policy if exists business_transactions_participant_update on public.business_transactions;
create policy business_transactions_participant_update on public.business_transactions for update to authenticated using(customer_id=auth.uid() or professional_id=auth.uid()) with check(customer_id=auth.uid() or professional_id=auth.uid());
drop policy if exists business_transaction_members_read on public.business_transaction_members;
create policy business_transaction_members_read on public.business_transaction_members for select to authenticated using(user_id=auth.uid());
drop policy if exists business_contacts_read on public.business_customer_contacts;
create policy business_contacts_read on public.business_customer_contacts for select to authenticated using(professional_id=auth.uid() or customer_id=auth.uid());
drop policy if exists business_broadcasts_owner on public.business_broadcasts;
create policy business_broadcasts_owner on public.business_broadcasts for all to authenticated using(professional_id=auth.uid()) with check(professional_id=auth.uid());
drop policy if exists business_reviews_read on public.business_reviews;
create policy business_reviews_read on public.business_reviews for select to authenticated using(true);
drop policy if exists business_reviews_insert on public.business_reviews;
create policy business_reviews_insert on public.business_reviews for insert to authenticated with check(reviewer_id=auth.uid() and exists(select 1 from public.business_transactions t where t.id=transaction_id and t.status='completed' and (t.customer_id=auth.uid() or t.professional_id=auth.uid())));

-- Helper for authenticated signaling membership checks. FastAPI also verifies membership before opening sockets.
create index if not exists business_transactions_professional_idx on public.business_transactions(professional_id,created_at desc);
create index if not exists business_transactions_customer_idx on public.business_transactions(customer_id,created_at desc);
create index if not exists business_listings_search_idx on public.business_listings(status,created_at desc);

-- Populate private business discussion membership and eligible-customer list on first contact/order.
create or replace function public.register_business_transaction_members()
returns trigger language plpgsql security definer set search_path=public as $$
begin
 insert into public.business_transaction_members(transaction_id,user_id) values(new.id,new.customer_id),(new.id,new.professional_id) on conflict do nothing;
 insert into public.business_customer_contacts(professional_id,customer_id) values(new.professional_id,new.customer_id) on conflict do nothing;
 return new;
end; $$;
drop trigger if exists business_transaction_members_after_insert on public.business_transactions;
create trigger business_transaction_members_after_insert after insert on public.business_transactions for each row execute function public.register_business_transaction_members();
