-- Frexpress² Phase 5 identity + professional discovery foundation.
-- Safe to apply to the current Phase 4 clean install. Does not drop or rewrite existing data.
create extension if not exists pgcrypto;
create extension if not exists citext;

alter table public.auth_accounts add column if not exists identity_type text not null default 'personal' check (identity_type in ('personal','public_figure','channel'));
alter table public.auth_accounts add column if not exists public_figure_application_id uuid;
alter table public.users add column if not exists account_identity_type text not null default 'personal' check (account_identity_type in ('personal','public_figure','channel'));

-- One professional identity per personal account; Services and Goods are independent capabilities.
create table if not exists public.professional_profiles (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null unique references public.users(id) on delete cascade,
  display_name text,
  headline text,
  biography text not null default '',
  location text,
  services_enabled boolean not null default false,
  goods_enabled boolean not null default false,
  visibility text not null default 'public' check (visibility in ('public','private')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (services_enabled or goods_enabled)
);
create table if not exists public.professional_services (
  id uuid primary key default gen_random_uuid(),
  professional_id uuid not null references public.professional_profiles(id) on delete cascade,
  tag text not null,
  title text not null,
  description text not null,
  deliverables jsonb not null default '[]'::jsonb,
  skills jsonb not null default '[]'::jsonb,
  portfolio_urls jsonb not null default '[]'::jsonb,
  service_mode text not null default 'remote' check (service_mode in ('remote','onsite','both')),
  pricing_model text not null default 'quote' check (pricing_model in ('fixed','hourly','starting_at','quote','negotiable')),
  price_amount numeric(14,2), currency text not null default 'NGN',
  availability text,
  status text not null default 'active' check (status in ('draft','active','paused')),
  created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create index if not exists professional_services_discovery_idx on public.professional_services(tag,status);

create table if not exists public.professional_shops (
  id uuid primary key default gen_random_uuid(),
  professional_id uuid not null references public.professional_profiles(id) on delete cascade,
  name text not null,
  handle citext not null unique,
  category text not null,
  description text not null,
  logo_url text,
  cover_url text,
  location text,
  delivery_information text,
  collection_information text,
  contact_preferences jsonb not null default '{}'::jsonb,
  status text not null default 'active' check (status in ('draft','active','paused')),
  created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create index if not exists professional_shops_category_idx on public.professional_shops(category,status);

create table if not exists public.professional_products (
  id uuid primary key default gen_random_uuid(),
  shop_id uuid not null references public.professional_shops(id) on delete cascade,
  name text not null,
  category text not null,
  subcategory text,
  description text not null,
  price_amount numeric(14,2), currency text not null default 'NGN',
  price_negotiable boolean not null default false,
  quantity_available integer check (quantity_available is null or quantity_available >= 0),
  stock_status text not null default 'available' check (stock_status in ('available','limited','out_of_stock','made_to_order','preorder')),
  condition text check (condition is null or condition in ('new','used','refurbished','not_applicable')),
  specifications jsonb not null default '{}'::jsonb,
  variants jsonb not null default '[]'::jsonb,
  assets_metadata jsonb not null default '[]'::jsonb,
  warranty_information text,
  delivery_information text,
  status text not null default 'active' check (status in ('draft','active','paused','archived')),
  created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create index if not exists professional_products_category_idx on public.professional_products(category,status);
create index if not exists professional_products_shop_idx on public.professional_products(shop_id,status);

-- Tech Market is a discovery and enquiry system, not a checkout or payment system.
create table if not exists public.tech_market_listings (
  id uuid primary key default gen_random_uuid(),
  owner_user_id uuid not null references public.users(id) on delete cascade,
  title text not null,
  listing_type text not null check (listing_type in ('application','website','api_tool','prototype','concept','technical_opportunity')),
  category text not null,
  summary text not null,
  description text not null,
  target_users text,
  problem_statement text,
  solution_description text,
  features jsonb not null default '[]'::jsonb,
  technical_details jsonb not null default '{}'::jsonb,
  status text not null default 'concept' check (status in ('concept','design_prototype','in_development','working_demo','released','established')),
  demo_url text,
  documentation_url text,
  assets_metadata jsonb not null default '[]'::jsonb,
  commercial_intent text[] not null default '{}',
  asking_price numeric(14,2), currency text not null default 'NGN',
  pricing_note text,
  rights_declaration text not null,
  support_information text,
  moderation_status text not null default 'pending' check (moderation_status in ('pending','approved','limited','rejected')),
  created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create index if not exists tech_market_discovery_idx on public.tech_market_listings(listing_type,category,status,moderation_status,created_at desc);
create table if not exists public.tech_market_enquiries (
  id uuid primary key default gen_random_uuid(),
  listing_id uuid not null references public.tech_market_listings(id) on delete cascade,
  sender_user_id uuid not null references public.users(id) on delete cascade,
  recipient_user_id uuid not null references public.users(id) on delete cascade,
  enquiry_kind text not null check (enquiry_kind in ('product_question','demo_request','licensing','acquisition','collaboration','custom_development','other')),
  message text not null,
  chat_id uuid references public.chats(id) on delete set null,
  status text not null default 'open' check (status in ('open','responded','closed')),
  created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
  check (sender_user_id <> recipient_user_id)
);
create index if not exists tech_market_enquiries_inbox_idx on public.tech_market_enquiries(recipient_user_id,status,created_at desc);

-- Pre-registration Public Figure verification applications. Raw face video/images are not stored here.
create table if not exists public.public_figure_verification_applications (
  id uuid primary key default gen_random_uuid(),
  application_token_hash text not null unique,
  full_name text not null,
  social_links jsonb not null default '[]'::jsonb,
  selected_entity jsonb not null default '{}'::jsonb,
  research_facts jsonb not null default '[]'::jsonb,
  ai_questions jsonb not null default '[]'::jsonb,
  ai_answers jsonb not null default '[]'::jsonb,
  ai_score numeric(5,2),
  liveness_status text not null default 'not_started' check (liveness_status in ('not_started','provider_passed','manual_review','failed')),
  face_match_status text not null default 'not_started' check (face_match_status in ('not_started','provider_passed','manual_review','failed')),
  status text not null default 'started' check (status in ('started','questions_ready','answers_submitted','pending_review','verified','rejected','expired','claimed')),
  reviewer_note text,
  claimed_user_id uuid unique references public.users(id) on delete set null,
  expires_at timestamptz not null default now() + interval '48 hours',
  created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create index if not exists public_figure_applications_status_idx on public.public_figure_verification_applications(status,created_at desc);
create table if not exists public.public_figure_profiles (
  user_id uuid primary key references public.users(id) on delete cascade,
  full_name text not null,
  social_links jsonb not null,
  verified_at timestamptz not null default now(),
  badge text not null default 'purple_tick' check (badge='purple_tick'),
  year_one_follower_target integer not null default 10000,
  impersonation_reports integer not null default 0,
  dl_required boolean not null default false,
  created_at timestamptz not null default now()
);
create table if not exists public.public_figure_sub_profiles (
  id uuid primary key default gen_random_uuid(),
  public_figure_id uuid not null references public.public_figure_profiles(user_id) on delete cascade,
  kind text not null check (kind in ('personal_hidden','pr_account')),
  handle citext not null unique,
  searchable boolean not null default false,
  created_at timestamptz not null default now(), unique(public_figure_id,kind)
);
create table if not exists public.fan_clubs (
  id uuid primary key default gen_random_uuid(),
  public_figure_id uuid not null references public.public_figure_profiles(user_id) on delete cascade,
  name text not null,
  description text not null default '',
  created_at timestamptz not null default now(), deleted_at timestamptz
);
create table if not exists public.fan_club_members (
  fan_club_id uuid not null references public.fan_clubs(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  joined_at timestamptz not null default now(), primary key(fan_club_id,user_id)
);
create table if not exists public.public_figure_connection_requests (
  id uuid primary key default gen_random_uuid(),
  public_figure_id uuid not null references public.public_figure_profiles(user_id) on delete cascade,
  requester_id uuid not null references public.users(id) on delete cascade,
  introduction text not null check (length(introduction) between 20 and 2000),
  status text not null default 'pending' check (status in ('pending','accepted','rejected','withdrawn')),
  created_at timestamptz not null default now(), responded_at timestamptz,
  unique(public_figure_id,requester_id)
);

-- Bring Channels to the new single-verification model without destroying old channel rows.
alter table public.channels add column if not exists category text not null default 'organisation';
alter table public.channels add column if not exists official_domain text;
alter table public.channels add column if not exists parent_channel_id uuid references public.channels(id) on delete cascade;
alter table public.channels add column if not exists verification_status text not null default 'pending';
alter table public.channels add column if not exists verified_at timestamptz;
alter table public.channels add column if not exists impersonation_reports integer not null default 0;
alter table public.channels add column if not exists description text not null default '';
alter table public.channels add column if not exists logo_url text;
alter table public.channels drop constraint if exists channels_verification_status_check;
alter table public.channels add constraint channels_verification_status_check check (verification_status in ('pending','verified','paused','rejected'));
create table if not exists public.channel_verification_applications (
  id uuid primary key default gen_random_uuid(),
  channel_id uuid references public.channels(id) on delete cascade,
  applicant_user_id uuid references public.users(id) on delete cascade,
  business_name text not null,
  category text not null,
  official_domain text not null,
  challenge_token text not null,
  domain_verified_at timestamptz,
  official_link_verified_at timestamptz,
  status text not null default 'pending' check (status in ('pending','domain_verified','pending_review','verified','rejected','expired')),
  reviewer_note text,
  created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);
create table if not exists public.channel_subaccount_staff (
  channel_id uuid not null references public.channels(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  role text not null check (role in ('branch_admin','social_media_manager','customer_service_manager','analyst')),
  permissions jsonb not null default '{}'::jsonb,
  appointed_by uuid not null references public.users(id),
  created_at timestamptz not null default now(),
  primary key(channel_id,user_id)
);
create table if not exists public.channel_cs_requests (
  id uuid primary key default gen_random_uuid(),
  channel_id uuid not null references public.channels(id) on delete cascade,
  sender_user_id uuid not null references public.users(id) on delete cascade,
  message text not null,
  state text not null default 'pending' check (state in ('pending','accepted','declined','closed')),
  created_at timestamptz not null default now(), updated_at timestamptz not null default now()
);

-- RLS: authenticated Frexpress users only; service_role retains verification-review access.
do $$ declare t text; begin
  foreach t in array array['professional_profiles','professional_services','professional_shops','professional_products','tech_market_listings','tech_market_enquiries','public_figure_profiles','public_figure_sub_profiles','fan_clubs','fan_club_members','public_figure_connection_requests','channel_verification_applications','channel_subaccount_staff','channel_cs_requests'] loop
    execute format('alter table public.%I enable row level security',t);
    execute format('grant select,insert,update,delete on public.%I to authenticated',t);
  end loop;
end $$;
alter table public.public_figure_verification_applications enable row level security;
revoke all on public.public_figure_verification_applications from anon,authenticated;
grant all on public.public_figure_verification_applications to service_role;

-- Professional profile owner policies.
drop policy if exists professional_profiles_read on public.professional_profiles;
create policy professional_profiles_read on public.professional_profiles for select to authenticated using (visibility='public' or user_id=auth.uid());
drop policy if exists professional_profiles_owner on public.professional_profiles;
create policy professional_profiles_owner on public.professional_profiles for all to authenticated using (user_id=auth.uid()) with check (user_id=auth.uid());

drop policy if exists professional_services_read on public.professional_services;
create policy professional_services_read on public.professional_services for select to authenticated using (status='active' and exists(select 1 from public.professional_profiles p where p.id=professional_id and p.visibility='public') or exists(select 1 from public.professional_profiles p where p.id=professional_id and p.user_id=auth.uid()));
drop policy if exists professional_services_owner on public.professional_services;
create policy professional_services_owner on public.professional_services for all to authenticated using (exists(select 1 from public.professional_profiles p where p.id=professional_id and p.user_id=auth.uid())) with check (exists(select 1 from public.professional_profiles p where p.id=professional_id and p.user_id=auth.uid()));

drop policy if exists professional_shops_read on public.professional_shops;
create policy professional_shops_read on public.professional_shops for select to authenticated using (status='active' and exists(select 1 from public.professional_profiles p where p.id=professional_id and p.visibility='public') or exists(select 1 from public.professional_profiles p where p.id=professional_id and p.user_id=auth.uid()));
drop policy if exists professional_shops_owner on public.professional_shops;
create policy professional_shops_owner on public.professional_shops for all to authenticated using (exists(select 1 from public.professional_profiles p where p.id=professional_id and p.user_id=auth.uid())) with check (exists(select 1 from public.professional_profiles p where p.id=professional_id and p.user_id=auth.uid()));

drop policy if exists professional_products_read on public.professional_products;
create policy professional_products_read on public.professional_products for select to authenticated using (status='active' and exists(select 1 from public.professional_shops s join public.professional_profiles p on p.id=s.professional_id where s.id=shop_id and s.status='active' and p.visibility='public') or exists(select 1 from public.professional_shops s join public.professional_profiles p on p.id=s.professional_id where s.id=shop_id and p.user_id=auth.uid()));
drop policy if exists professional_products_owner on public.professional_products;
create policy professional_products_owner on public.professional_products for all to authenticated using (exists(select 1 from public.professional_shops s join public.professional_profiles p on p.id=s.professional_id where s.id=shop_id and p.user_id=auth.uid())) with check (exists(select 1 from public.professional_shops s join public.professional_profiles p on p.id=s.professional_id where s.id=shop_id and p.user_id=auth.uid()));

-- Tech Market listings are publicly discoverable only after moderation approval.
drop policy if exists tech_market_listings_read on public.tech_market_listings;
create policy tech_market_listings_read on public.tech_market_listings for select to authenticated using (moderation_status='approved' or owner_user_id=auth.uid());
drop policy if exists tech_market_listings_owner on public.tech_market_listings;
create policy tech_market_listings_owner on public.tech_market_listings for all to authenticated using (owner_user_id=auth.uid()) with check (owner_user_id=auth.uid());
drop policy if exists tech_market_enquiries_read on public.tech_market_enquiries;
create policy tech_market_enquiries_read on public.tech_market_enquiries for select to authenticated using (sender_user_id=auth.uid() or recipient_user_id=auth.uid());
drop policy if exists tech_market_enquiries_insert on public.tech_market_enquiries;
create policy tech_market_enquiries_insert on public.tech_market_enquiries for insert to authenticated with check (sender_user_id=auth.uid());
drop policy if exists tech_market_enquiries_update on public.tech_market_enquiries;
create policy tech_market_enquiries_update on public.tech_market_enquiries for update to authenticated using (sender_user_id=auth.uid() or recipient_user_id=auth.uid()) with check (sender_user_id=auth.uid() or recipient_user_id=auth.uid());

-- Public Figure profiles and clubs: public read, owner-controlled writes.
drop policy if exists public_figure_profiles_read on public.public_figure_profiles;
create policy public_figure_profiles_read on public.public_figure_profiles for select to authenticated using (true);
drop policy if exists public_figure_sub_profiles_read on public.public_figure_sub_profiles;
create policy public_figure_sub_profiles_read on public.public_figure_sub_profiles for select to authenticated using (kind='pr_account' or public_figure_id=auth.uid());
drop policy if exists public_figure_sub_profiles_owner on public.public_figure_sub_profiles;
create policy public_figure_sub_profiles_owner on public.public_figure_sub_profiles for all to authenticated using (public_figure_id=auth.uid()) with check (public_figure_id=auth.uid());
drop policy if exists fan_clubs_read on public.fan_clubs;
create policy fan_clubs_read on public.fan_clubs for select to authenticated using (deleted_at is null);
drop policy if exists fan_clubs_owner on public.fan_clubs;
create policy fan_clubs_owner on public.fan_clubs for all to authenticated using (public_figure_id=auth.uid()) with check (public_figure_id=auth.uid());
drop policy if exists fan_club_members_self on public.fan_club_members;
create policy fan_club_members_self on public.fan_club_members for all to authenticated using (user_id=auth.uid() or exists(select 1 from public.fan_clubs f where f.id=fan_club_id and f.public_figure_id=auth.uid())) with check (user_id=auth.uid() or exists(select 1 from public.fan_clubs f where f.id=fan_club_id and f.public_figure_id=auth.uid()));
drop policy if exists public_figure_connection_requests_read on public.public_figure_connection_requests;
create policy public_figure_connection_requests_read on public.public_figure_connection_requests for select to authenticated using (requester_id=auth.uid() or public_figure_id=auth.uid());
drop policy if exists public_figure_connection_requests_insert on public.public_figure_connection_requests;
create policy public_figure_connection_requests_insert on public.public_figure_connection_requests for insert to authenticated with check (requester_id=auth.uid());
drop policy if exists public_figure_connection_requests_update on public.public_figure_connection_requests;
create policy public_figure_connection_requests_update on public.public_figure_connection_requests for update to authenticated using (public_figure_id=auth.uid() or requester_id=auth.uid()) with check (public_figure_id=auth.uid() or requester_id=auth.uid());

-- Channel visibility and management.
drop policy if exists channels_read on public.channels;
create policy channels_read on public.channels for select to authenticated using (verification_status='verified' or creator_user_id=auth.uid());
drop policy if exists channels_owner_update on public.channels;
create policy channels_owner_update on public.channels for update to authenticated using (creator_user_id=auth.uid()) with check (creator_user_id=auth.uid());
drop policy if exists channel_verification_applications_read on public.channel_verification_applications;
create policy channel_verification_applications_read on public.channel_verification_applications for select to authenticated using (applicant_user_id=auth.uid() or exists(select 1 from public.channels c where c.id=channel_id and c.creator_user_id=auth.uid()));
drop policy if exists channel_verification_applications_insert on public.channel_verification_applications;
create policy channel_verification_applications_insert on public.channel_verification_applications for insert to authenticated with check (applicant_user_id=auth.uid());
drop policy if exists channel_subaccount_staff_read on public.channel_subaccount_staff;
create policy channel_subaccount_staff_read on public.channel_subaccount_staff for select to authenticated using (user_id=auth.uid() or appointed_by=auth.uid());
drop policy if exists channel_subaccount_staff_owner on public.channel_subaccount_staff;
create policy channel_subaccount_staff_owner on public.channel_subaccount_staff for all to authenticated using (appointed_by=auth.uid()) with check (appointed_by=auth.uid());
drop policy if exists channel_cs_requests_read on public.channel_cs_requests;
create policy channel_cs_requests_read on public.channel_cs_requests for select to authenticated using (sender_user_id=auth.uid() or exists(select 1 from public.channels c where c.id=channel_id and c.creator_user_id=auth.uid()) or exists(select 1 from public.channel_subaccount_staff s where s.channel_id=channel_id and s.user_id=auth.uid()));
drop policy if exists channel_cs_requests_insert on public.channel_cs_requests;
create policy channel_cs_requests_insert on public.channel_cs_requests for insert to authenticated with check (sender_user_id=auth.uid());
drop policy if exists channel_cs_requests_update on public.channel_cs_requests;
create policy channel_cs_requests_update on public.channel_cs_requests for update to authenticated using (exists(select 1 from public.channels c where c.id=channel_id and c.creator_user_id=auth.uid()) or exists(select 1 from public.channel_subaccount_staff s where s.channel_id=channel_id and s.user_id=auth.uid())) with check (exists(select 1 from public.channels c where c.id=channel_id and c.creator_user_id=auth.uid()) or exists(select 1 from public.channel_subaccount_staff s where s.channel_id=channel_id and s.user_id=auth.uid()));

-- Remove legacy tier semantics; retain legacy columns for backward-compatible reads only.
comment on column public.channels.badge is 'Legacy compatibility only. Channel identity uses the single hold-tick verification marker.';

grant update on public.channels to authenticated;

create table if not exists public.professional_enquiries (
  id uuid primary key default gen_random_uuid(),
  professional_profile_id uuid not null references public.professional_profiles(id) on delete cascade,
  sender_user_id uuid not null references public.users(id) on delete cascade,
  recipient_user_id uuid not null references public.users(id) on delete cascade,
  service_id uuid references public.professional_services(id) on delete set null,
  shop_id uuid references public.professional_shops(id) on delete set null,
  product_id uuid references public.professional_products(id) on delete set null,
  message text not null check(length(message) between 10 and 4000),
  chat_id uuid references public.chats(id) on delete set null,
  status text not null default 'open' check(status in ('open','responded','closed')),
  created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
  check(sender_user_id<>recipient_user_id),
  check(num_nonnulls(service_id,shop_id,product_id)<=1)
);
create index if not exists professional_enquiries_inbox_idx on public.professional_enquiries(recipient_user_id,status,created_at desc);
alter table public.professional_enquiries enable row level security;
grant select,insert,update on public.professional_enquiries to authenticated;
drop policy if exists professional_enquiries_read on public.professional_enquiries;
create policy professional_enquiries_read on public.professional_enquiries for select to authenticated using(sender_user_id=auth.uid() or recipient_user_id=auth.uid());
drop policy if exists professional_enquiries_insert on public.professional_enquiries;
create policy professional_enquiries_insert on public.professional_enquiries for insert to authenticated with check(sender_user_id=auth.uid());
drop policy if exists professional_enquiries_update on public.professional_enquiries;
create policy professional_enquiries_update on public.professional_enquiries for update to authenticated using(sender_user_id=auth.uid() or recipient_user_id=auth.uid()) with check(sender_user_id=auth.uid() or recipient_user_id=auth.uid());

-- Delegated Channel staff may publish only when their assigned role permits it.
drop policy if exists channels_read on public.channels;
create policy channels_read on public.channels for select to authenticated using (
  verification_status='verified' or creator_user_id=auth.uid()
  or exists(select 1 from public.channel_subaccount_staff s where s.channel_id=id and s.user_id=auth.uid())
);
drop policy if exists posts_author_insert on public.posts;
create policy posts_author_insert on public.posts for insert to authenticated with check (
  (author_kind='user' and author_id=auth.uid() and channel_id is null)
  or (author_kind='channel' and exists(
    select 1 from public.channels c where c.id=posts.channel_id and c.creator_user_id=posts.author_id
      and (c.creator_user_id=auth.uid()
        or exists(select 1 from public.channel_admins ca where ca.channel_id=c.id and ca.user_id=auth.uid())
        or exists(select 1 from public.channel_subaccount_staff s where s.channel_id=c.id and s.user_id=auth.uid() and (s.role in ('branch_admin','social_media_manager') or s.permissions->>'can_publish'='true')))
  ))
);
drop policy if exists posts_author_update on public.posts;
create policy posts_author_update on public.posts for update to authenticated
using (author_id=auth.uid() or (channel_id is not null and exists(select 1 from public.channels c where c.id=posts.channel_id and (c.creator_user_id=auth.uid() or exists(select 1 from public.channel_admins ca where ca.channel_id=c.id and ca.user_id=auth.uid()) or exists(select 1 from public.channel_subaccount_staff s where s.channel_id=c.id and s.user_id=auth.uid() and (s.role in ('branch_admin','social_media_manager') or s.permissions->>'can_publish'='true'))))))
with check (author_id=auth.uid() or (channel_id is not null and exists(select 1 from public.channels c where c.id=posts.channel_id and (c.creator_user_id=auth.uid() or exists(select 1 from public.channel_admins ca where ca.channel_id=c.id and ca.user_id=auth.uid()) or exists(select 1 from public.channel_subaccount_staff s where s.channel_id=c.id and s.user_id=auth.uid() and (s.role in ('branch_admin','social_media_manager') or s.permissions->>'can_publish'='true'))))));
drop policy if exists posts_author_delete on public.posts;
create policy posts_author_delete on public.posts for delete to authenticated using (
  author_id=auth.uid() or (channel_id is not null and exists(select 1 from public.channels c where c.id=posts.channel_id and (c.creator_user_id=auth.uid() or exists(select 1 from public.channel_admins ca where ca.channel_id=c.id and ca.user_id=auth.uid()) or exists(select 1 from public.channel_subaccount_staff s where s.channel_id=c.id and s.user_id=auth.uid() and (s.role='branch_admin' or s.permissions->>'can_delete_posts'='true')))))
);

alter table public.public_figure_connection_requests add column if not exists chat_id uuid references public.chats(id) on delete set null;
create table if not exists public.fan_club_posts (
  id uuid primary key default gen_random_uuid(),
  fan_club_id uuid not null references public.fan_clubs(id) on delete cascade,
  author_id uuid not null references public.users(id) on delete cascade,
  body text not null check(length(body) between 1 and 10000),
  created_at timestamptz not null default now()
);
create index if not exists fan_club_posts_feed_idx on public.fan_club_posts(fan_club_id,created_at desc);
alter table public.fan_club_posts enable row level security;
grant select,insert,delete on public.fan_club_posts to authenticated;
drop policy if exists fan_club_posts_member_read on public.fan_club_posts;
create policy fan_club_posts_member_read on public.fan_club_posts for select to authenticated using (
  exists(select 1 from public.fan_clubs f where f.id=fan_club_id and f.deleted_at is null and (f.public_figure_id=auth.uid() or exists(select 1 from public.fan_club_members m where m.fan_club_id=f.id and m.user_id=auth.uid())))
);
drop policy if exists fan_club_posts_member_insert on public.fan_club_posts;
create policy fan_club_posts_member_insert on public.fan_club_posts for insert to authenticated with check (
  author_id=auth.uid() and exists(select 1 from public.fan_clubs f where f.id=fan_club_id and f.deleted_at is null and (f.public_figure_id=auth.uid() or exists(select 1 from public.fan_club_members m where m.fan_club_id=f.id and m.user_id=auth.uid())))
);
drop policy if exists fan_club_posts_author_delete on public.fan_club_posts;
create policy fan_club_posts_author_delete on public.fan_club_posts for delete to authenticated using (author_id=auth.uid() or exists(select 1 from public.fan_clubs f where f.id=fan_club_id and f.public_figure_id=auth.uid()));
-- Only verified Public Figures can discover hidden Personal sub-profiles.
drop policy if exists public_figure_sub_profiles_read on public.public_figure_sub_profiles;
create policy public_figure_sub_profiles_read on public.public_figure_sub_profiles for select to authenticated using (
  kind='pr_account' or public_figure_id=auth.uid()
  or (kind='personal_hidden' and exists(select 1 from public.public_figure_profiles viewer where viewer.user_id=auth.uid()))
);

create table if not exists public.professional_updates (
  id uuid primary key default gen_random_uuid(),
  professional_profile_id uuid not null references public.professional_profiles(id) on delete cascade,
  author_id uuid not null references public.users(id) on delete cascade,
  product_id uuid references public.professional_products(id) on delete set null,
  service_id uuid references public.professional_services(id) on delete set null,
  body text not null check(length(body) between 1 and 10000),
  created_at timestamptz not null default now(),
  check(num_nonnulls(product_id,service_id)<=1)
);
create index if not exists professional_updates_feed_idx on public.professional_updates(created_at desc);
alter table public.professional_updates enable row level security;
grant select,insert,delete on public.professional_updates to authenticated;
drop policy if exists professional_updates_read on public.professional_updates;
create policy professional_updates_read on public.professional_updates for select to authenticated using (
  exists(select 1 from public.professional_profiles p where p.id=professional_profile_id and (p.visibility='public' or p.user_id=auth.uid()))
);
drop policy if exists professional_updates_insert on public.professional_updates;
create policy professional_updates_insert on public.professional_updates for insert to authenticated with check (
  author_id=auth.uid() and exists(select 1 from public.professional_profiles p where p.id=professional_profile_id and p.user_id=auth.uid())
);
drop policy if exists professional_updates_delete on public.professional_updates;
create policy professional_updates_delete on public.professional_updates for delete to authenticated using (author_id=auth.uid());

-- Migrate previously verified legacy identities into the new names and badge model.
insert into public.public_figure_profiles(user_id,full_name,social_links,verified_at,badge)
select cp.user_id,coalesce(nullif(u.display_name,''),u.username::text),
       case when u.web_link is not null and length(trim(u.web_link))>0 then jsonb_build_array(u.web_link) else '[]'::jsonb end,
       cp.verified_at,'purple_tick'
from public.celebrity_profiles cp join public.users u on u.id=cp.user_id
where cp.verified_at is not null
on conflict(user_id) do nothing;
do $$ begin
  if exists(select 1 from information_schema.columns where table_schema='public' and table_name='channels' and column_name='tier') then
    update public.channels set verification_status='verified',verified_at=coalesce(verified_at,created_at),badge='hold_tick' where tier=1;
    update public.channels set verification_status='pending',badge=null where tier=0;
  end if;
end $$;
comment on table public.celebrity_profiles is 'Legacy compatibility table. New Public Figure identity records are stored in public_figure_profiles.';
comment on table public.celebrity_verification_requests is 'Legacy verification queue. New pre-registration Public Figure AI verification uses public_figure_verification_applications.';
-- Remove the obsolete tier hierarchy after preserving verified Channel status.
alter table public.channels drop column if exists tier;

-- Advertising and future access entitlements; billing remains external to Frexpress.
create table if not exists public.ad_campaigns (
  id uuid primary key default gen_random_uuid(),
  owner_user_id uuid not null references public.users(id) on delete cascade,
  shop_id uuid references public.professional_shops(id) on delete cascade,
  placement text not null check(placement in ('feed','comment','status','business_space')),
  category text,
  headline text not null check(length(headline) between 2 and 180),
  body text not null check(length(body) between 1 and 2000),
  destination_url text,
  country_code text not null default 'NG',
  currency text,
  price_amount numeric(14,2),
  duration_days integer not null default 1 check(duration_days between 1 and 90),
  billing_reference text,
  billing_status text not null default 'externally_arranged' check(billing_status in ('externally_arranged','confirmed','not_required','rejected')),
  moderation_status text not null default 'pending' check(moderation_status in ('pending','approved','limited','rejected')),
  campaign_status text not null default 'draft' check(campaign_status in ('draft','scheduled','active','paused','completed')),
  starts_on date,
  ends_on date,
  created_at timestamptz not null default now(), updated_at timestamptz not null default now(),
  check((placement='business_space' and category is not null and shop_id is not null) or placement<>'business_space')
);
create index if not exists ad_campaigns_active_idx on public.ad_campaigns(placement,campaign_status,moderation_status,starts_on,ends_on);
alter table public.ad_campaigns enable row level security;
grant select,insert,update,delete on public.ad_campaigns to authenticated;
drop policy if exists ad_campaigns_read on public.ad_campaigns;
create policy ad_campaigns_read on public.ad_campaigns for select to authenticated using (
  (moderation_status='approved' and campaign_status='active') or owner_user_id=auth.uid()
);
drop policy if exists ad_campaigns_owner_write on public.ad_campaigns;
create policy ad_campaigns_owner_write on public.ad_campaigns for all to authenticated using(owner_user_id=auth.uid()) with check(owner_user_id=auth.uid());

create table if not exists public.business_ad_slot_reservations (
  id uuid primary key default gen_random_uuid(),
  campaign_id uuid not null references public.ad_campaigns(id) on delete cascade,
  category text not null,
  slot_date date not null,
  slot_index smallint not null check(slot_index between 1 and 10),
  subject_key text not null,
  created_at timestamptz not null default now(),
  unique(category,slot_date,slot_index),
  unique(category,slot_date,subject_key),
  unique(campaign_id,category,slot_date)
);
alter table public.business_ad_slot_reservations enable row level security;
grant select on public.business_ad_slot_reservations to authenticated;
drop policy if exists business_ad_slots_read on public.business_ad_slot_reservations;
create policy business_ad_slots_read on public.business_ad_slot_reservations for select to authenticated using (
  exists(select 1 from public.ad_campaigns c where c.id=campaign_id and c.moderation_status='approved' and c.campaign_status='active')
  or exists(select 1 from public.ad_campaigns c where c.id=campaign_id and c.owner_user_id=auth.uid())
);

create or replace function public.reserve_business_ad_slots(
  p_campaign_id uuid,p_category text,p_start_date date,p_days integer,p_subject_key text
) returns integer language plpgsql security definer set search_path=public as $$
declare d date; s integer; reserved integer:=0; inserted_id uuid;
begin
  if p_days<1 or p_days>90 then raise exception 'Invalid campaign duration'; end if;
  for d in select p_start_date + gs.day_offset from generate_series(0,p_days-1) as gs(day_offset) loop
    inserted_id:=null;
    for s in 1..10 loop
      insert into public.business_ad_slot_reservations(campaign_id,category,slot_date,slot_index,subject_key)
      values(p_campaign_id,p_category,d,s,p_subject_key)
      on conflict do nothing returning id into inserted_id;
      if inserted_id is not null then exit; end if;
    end loop;
    if inserted_id is null then raise exception 'No sponsored slots available for category % on %',p_category,d; end if;
    reserved:=reserved+1;
  end loop;
  return reserved;
end $$;
revoke all on function public.reserve_business_ad_slots(uuid,text,date,integer,text) from public,anon,authenticated;
grant execute on function public.reserve_business_ad_slots(uuid,text,date,integer,text) to service_role;

create table if not exists public.access_entitlements (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references public.users(id) on delete cascade,
  entitlement text not null check(entitlement in ('business_space','professional_identity')),
  starts_at timestamptz not null default now(),
  expires_at timestamptz not null,
  source text not null default 'external' check(source in ('external','manual','promotion')),
  external_reference text,
  status text not null default 'active' check(status in ('active','expired','revoked')),
  created_at timestamptz not null default now(),
  unique(user_id,entitlement,starts_at)
);
create index if not exists access_entitlements_user_idx on public.access_entitlements(user_id,entitlement,expires_at desc);
alter table public.access_entitlements enable row level security;
grant select on public.access_entitlements to authenticated;
drop policy if exists access_entitlements_owner_read on public.access_entitlements;
create policy access_entitlements_owner_read on public.access_entitlements for select to authenticated using(user_id=auth.uid());

create table if not exists public.tech_market_reports (
  id uuid primary key default gen_random_uuid(),
  listing_id uuid not null references public.tech_market_listings(id) on delete cascade,
  reporter_user_id uuid not null references public.users(id) on delete cascade,
  reason text not null check(reason in ('impersonation','copied_work','misleading_claim','fraud_suspicion','other')),
  details text not null check(length(details) between 10 and 3000),
  status text not null default 'open' check(status in ('open','reviewing','resolved','dismissed')),
  created_at timestamptz not null default now(),
  unique(listing_id,reporter_user_id)
);
alter table public.tech_market_reports enable row level security;
grant select,insert on public.tech_market_reports to authenticated;
drop policy if exists tech_market_reports_reporter_read on public.tech_market_reports;
create policy tech_market_reports_reporter_read on public.tech_market_reports for select to authenticated using(reporter_user_id=auth.uid());
drop policy if exists tech_market_reports_insert on public.tech_market_reports;
create policy tech_market_reports_insert on public.tech_market_reports for insert to authenticated with check(reporter_user_id=auth.uid());

-- Enforce the five-offering / five-shop limits at the database boundary as well as the API.
create or replace function public.enforce_professional_child_limit()
returns trigger language plpgsql security definer set search_path=public as $$
declare n integer; parent_key uuid;
begin
  if tg_table_name='professional_services' then parent_key:=new.professional_id;
  else parent_key:=new.professional_id; end if;
  perform pg_advisory_xact_lock(hashtextextended(parent_key::text,0));
  if tg_table_name='professional_services' then select count(*) into n from public.professional_services where professional_id=parent_key;
  else select count(*) into n from public.professional_shops where professional_id=parent_key; end if;
  if n>=5 then raise exception 'A Professional Identity supports a maximum of five %',case when tg_table_name='professional_services' then 'service offerings' else 'shops' end; end if;
  return new;
end $$;
drop trigger if exists professional_services_max_five on public.professional_services;
create trigger professional_services_max_five before insert on public.professional_services for each row execute function public.enforce_professional_child_limit();
drop trigger if exists professional_shops_max_five on public.professional_shops;
create trigger professional_shops_max_five before insert on public.professional_shops for each row execute function public.enforce_professional_child_limit();

-- Owners cannot self-approve listings or sponsored campaigns.
create or replace function public.protect_market_moderation_fields()
returns trigger language plpgsql security definer set search_path=public as $$
begin
  if coalesce(auth.role(),'')<>'service_role' then
    if tg_table_name='tech_market_listings' and new.moderation_status is distinct from old.moderation_status then
      raise exception 'Only platform moderation can change listing moderation status';
    end if;
    if tg_table_name='ad_campaigns' and (
      new.moderation_status is distinct from old.moderation_status or
      new.campaign_status is distinct from old.campaign_status or
      new.billing_status is distinct from old.billing_status
    ) then raise exception 'Only platform operations can activate or approve advertising campaigns'; end if;
  end if;
  return new;
end $$;
drop trigger if exists tech_market_moderation_guard on public.tech_market_listings;
create trigger tech_market_moderation_guard before update on public.tech_market_listings for each row execute function public.protect_market_moderation_fields();
drop trigger if exists ad_campaign_moderation_guard on public.ad_campaigns;
create trigger ad_campaign_moderation_guard before update on public.ad_campaigns for each row execute function public.protect_market_moderation_fields();

drop policy if exists ad_campaigns_owner_write on public.ad_campaigns;
drop policy if exists ad_campaigns_owner_insert on public.ad_campaigns;
create policy ad_campaigns_owner_insert on public.ad_campaigns for insert to authenticated with check(owner_user_id=auth.uid() and moderation_status='pending' and campaign_status='draft' and billing_status='externally_arranged');
drop policy if exists ad_campaigns_owner_update on public.ad_campaigns;
create policy ad_campaigns_owner_update on public.ad_campaigns for update to authenticated using(owner_user_id=auth.uid()) with check(owner_user_id=auth.uid() and moderation_status='pending' and campaign_status='draft' and billing_status='externally_arranged');
drop policy if exists ad_campaigns_owner_delete on public.ad_campaigns;
create policy ad_campaigns_owner_delete on public.ad_campaigns for delete to authenticated using(owner_user_id=auth.uid() and campaign_status='draft');

-- Close direct-PostgREST privilege escalations: verification and moderation are server-owned.
drop policy if exists tech_market_listings_owner on public.tech_market_listings;
drop policy if exists tech_market_listings_owner_insert on public.tech_market_listings;
create policy tech_market_listings_owner_insert on public.tech_market_listings for insert to authenticated with check(owner_user_id=auth.uid() and moderation_status='pending');
drop policy if exists tech_market_listings_owner_update on public.tech_market_listings;
create policy tech_market_listings_owner_update on public.tech_market_listings for update to authenticated using(owner_user_id=auth.uid()) with check(owner_user_id=auth.uid());
drop policy if exists tech_market_listings_owner_delete on public.tech_market_listings;
create policy tech_market_listings_owner_delete on public.tech_market_listings for delete to authenticated using(owner_user_id=auth.uid() and moderation_status='pending');

create or replace function public.protect_channel_verification_fields()
returns trigger language plpgsql security definer set search_path=public as $$
begin
  if coalesce(auth.role(),'')<>'service_role' then
    if tg_table_name='channels' then
      if new.verification_status is distinct from 'pending' or new.verified_at is not null or new.badge is not null then
        raise exception 'Only Channel verification operations can set verification status or badge';
      end if;
    elsif tg_table_name='channel_verification_applications' then
      if new.status is distinct from 'pending' or new.domain_verified_at is not null or new.official_link_verified_at is not null then
        raise exception 'Only Channel verification operations can advance an application';
      end if;
    end if;
  end if;
  return new;
end $$;
drop trigger if exists channels_verification_guard on public.channels;
create trigger channels_verification_guard before insert or update on public.channels for each row execute function public.protect_channel_verification_fields();
drop trigger if exists channel_verification_application_guard on public.channel_verification_applications;
create trigger channel_verification_application_guard before insert or update on public.channel_verification_applications for each row execute function public.protect_channel_verification_fields();

create or replace function public.enforce_channel_staff_appointment()
returns trigger language plpgsql security definer set search_path=public as $$
begin
  if coalesce(auth.role(),'')<>'service_role' and not exists(select 1 from public.channels c where c.id=new.channel_id and c.creator_user_id=auth.uid()) then
    raise exception 'Only the main Channel owner can appoint staff';
  end if;
  if new.appointed_by is distinct from auth.uid() and coalesce(auth.role(),'')<>'service_role' then
    raise exception 'Staff appointment must be made by the authenticated Channel owner';
  end if;
  return new;
end $$;
drop trigger if exists channel_staff_appointment_guard on public.channel_subaccount_staff;
create trigger channel_staff_appointment_guard before insert or update on public.channel_subaccount_staff for each row execute function public.enforce_channel_staff_appointment();

create or replace function public.enforce_public_figure_request_response()
returns trigger language plpgsql security definer set search_path=public as $$
begin
  if tg_op='INSERT' and new.status<>'pending' then raise exception 'Public Figure connection requests must begin pending'; end if;
  if tg_op='UPDATE' and new.status is distinct from old.status and coalesce(auth.role(),'')<>'service_role' and auth.uid() is distinct from old.public_figure_id then
    raise exception 'Only the Public Figure can accept or reject this request';
  end if;
  return new;
end $$;
drop trigger if exists public_figure_connection_request_guard on public.public_figure_connection_requests;
create trigger public_figure_connection_request_guard before insert or update on public.public_figure_connection_requests for each row execute function public.enforce_public_figure_request_response();

alter table public.public_figure_connection_requests drop constraint if exists public_figure_connection_requests_public_figure_id_requester_id_key;
drop index if exists public.public_figure_connection_requests_pending_unique;
create unique index public_figure_connection_requests_pending_unique on public.public_figure_connection_requests(public_figure_id,requester_id) where status='pending';

create table if not exists public.ad_impressions (
  id uuid primary key default gen_random_uuid(),
  campaign_id uuid not null references public.ad_campaigns(id) on delete cascade,
  user_id uuid not null references public.users(id) on delete cascade,
  placement text not null check(placement in ('feed','comment','status','business_space')),
  impression_date date not null default current_date,
  viewed_at timestamptz not null default now(),
  unique(campaign_id,user_id,placement,impression_date)
);
create index if not exists ad_impressions_user_date_idx on public.ad_impressions(user_id,impression_date desc);
alter table public.ad_impressions enable row level security;
grant select,insert on public.ad_impressions to authenticated;
drop policy if exists ad_impressions_self_read on public.ad_impressions;
create policy ad_impressions_self_read on public.ad_impressions for select to authenticated using(user_id=auth.uid());
drop policy if exists ad_impressions_self_insert on public.ad_impressions;
create policy ad_impressions_self_insert on public.ad_impressions for insert to authenticated with check(user_id=auth.uid() and exists(select 1 from public.ad_campaigns c where c.id=campaign_id and c.moderation_status='approved' and c.campaign_status='active'));

alter table public.channel_cs_requests add column if not exists response_message text;
alter table public.channel_cs_requests add column if not exists chat_id uuid references public.chats(id) on delete set null;
alter table public.channel_cs_requests add column if not exists responded_by uuid references public.users(id) on delete set null;
alter table public.channel_cs_requests add column if not exists responded_at timestamptz;

create or replace function public.validate_business_ad_campaign()
returns trigger language plpgsql security definer set search_path=public as $$
declare shop_category text; shop_owner uuid;
begin
  if new.placement='business_space' then
    select s.category,p.user_id into shop_category,shop_owner
    from public.professional_shops s join public.professional_profiles p on p.id=s.professional_id
    where s.id=new.shop_id;
    if shop_owner is null or shop_owner<>new.owner_user_id or shop_category is distinct from new.category then
      raise exception 'Business Space campaign must belong to the selected shop owner and category';
    end if;
    if new.country_code='NG' then
      if new.currency<>'NGN' or new.price_amount<>500*new.duration_days then raise exception 'Nigeria Business Space ads cost NGN 500 per day'; end if;
    else
      if new.currency<>'USD' or new.duration_days%2<>0 or new.price_amount<>new.duration_days/2 then raise exception 'International Business Space ads cost USD 1 per two-day period'; end if;
    end if;
  end if;
  return new;
end $$;
drop trigger if exists business_ad_campaign_validation on public.ad_campaigns;
create trigger business_ad_campaign_validation before insert or update on public.ad_campaigns for each row execute function public.validate_business_ad_campaign();
