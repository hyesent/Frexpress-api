-- Phase 6 follow-up: keep avatar_url available through the public profile projection.
-- Ensure the source field exists, then append it without changing the existing profile field order.
alter table public.users add column if not exists avatar_url text;
drop view if exists public.public_profiles;
create view public.public_profiles
with (security_invoker=false, security_barrier=true) as
select
  u.id,
  u.username,
  u.display_name,
  case when public.has_active_frexpress_session() and
      (u.id=auth.uid() or not u.is_private or public.is_friend(auth.uid(),u.id)
       or exists(select 1 from public.follows f where f.follower_id=auth.uid() and f.target_id=u.id and f.state='accepted'))
    then u.bio else null end as bio,
  case when public.has_active_frexpress_session() and
      (u.id=auth.uid() or not u.is_private or public.is_friend(auth.uid(),u.id)
       or exists(select 1 from public.follows f where f.follower_id=auth.uid() and f.target_id=u.id and f.state='accepted'))
    then u.web_link else null end as web_link,
  case when public.has_active_frexpress_session() and
      (u.id=auth.uid() or not u.is_private or public.is_friend(auth.uid(),u.id)
       or exists(select 1 from public.follows f where f.follower_id=auth.uid() and f.target_id=u.id and f.state='accepted'))
    then u.location else null end as location,
  case when public.has_active_frexpress_session() and
      (u.id=auth.uid() or not u.is_private or public.is_friend(auth.uid(),u.id)
       or exists(select 1 from public.follows f where f.follower_id=auth.uid() and f.target_id=u.id and f.state='accepted'))
    then u.country else null end as country,
  case when public.has_active_frexpress_session() and
      (u.id=auth.uid() or not u.is_private or public.is_friend(auth.uid(),u.id)
       or exists(select 1 from public.follows f where f.follower_id=auth.uid() and f.target_id=u.id and f.state='accepted'))
    then u.gender else null end as gender,
  case when public.has_active_frexpress_session() and
      (u.id=auth.uid() or not u.is_private or public.is_friend(auth.uid(),u.id)
       or exists(select 1 from public.follows f where f.follower_id=auth.uid() and f.target_id=u.id and f.state='accepted'))
    then u.job else null end as job,
  u.age_class,
  u.is_private,
  u.verified_tier,
  u.liked_posts_public,
  u.bookmarks_public,
  u.comments_public,
  u.joined_at,
  u.created_at,
  u.ceo_designation,
  u.ceo_business_name,
  u.ceo_verified_at,
  u.account_identity_type,
  u.avatar_url
from public.users u
where u.deleted_at is null
  and public.has_active_frexpress_session()
  and not public.has_hard_block(auth.uid(),u.id);

grant select on public.public_profiles to authenticated;
