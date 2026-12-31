-- Profile avatar modes and optimized WebP uploads. Existing character/photo users keep their current presentation.
alter table public.users add column if not exists avatar_mode text;
update public.users set avatar_mode = case when avatar_url is not null then 'photo' when avatar_features is not null then 'character' else 'wordmark' end where avatar_mode is null;
alter table public.users alter column avatar_mode set default 'wordmark';
alter table public.users alter column avatar_mode set not null;
do $$ begin
  if not exists (select 1 from pg_constraint where conname='users_avatar_mode_check' and conrelid='public.users'::regclass) then
    alter table public.users add constraint users_avatar_mode_check check (avatar_mode in ('wordmark','character','photo'));
  end if;
end $$;

insert into storage.buckets(id,name,public,file_size_limit,allowed_mime_types)
values('avatars','avatars',true,25600,array['image/webp'])
on conflict(id) do update set public=true,file_size_limit=25600,allowed_mime_types=array['image/webp'];

drop policy if exists avatars_public_read on storage.objects;
create policy avatars_public_read on storage.objects for select to public using(bucket_id='avatars');
drop policy if exists avatars_owner_insert on storage.objects;
create policy avatars_owner_insert on storage.objects for insert to authenticated with check(bucket_id='avatars' and name=auth.uid()::text||'.webp');
drop policy if exists avatars_owner_update on storage.objects;
create policy avatars_owner_update on storage.objects for update to authenticated using(bucket_id='avatars' and name=auth.uid()::text||'.webp') with check(bucket_id='avatars' and name=auth.uid()::text||'.webp');
drop policy if exists avatars_owner_delete on storage.objects;
create policy avatars_owner_delete on storage.objects for delete to authenticated using(bucket_id='avatars' and name=auth.uid()::text||'.webp');

create or replace view public.public_profiles
with (security_invoker=false, security_barrier=true) as
select
  u.id, u.username, u.display_name,
  case when public.has_active_frexpress_session() and (u.id=auth.uid() or not u.is_private or public.is_friend(auth.uid(),u.id) or exists(select 1 from public.follows f where f.follower_id=auth.uid() and f.target_id=u.id and f.state='accepted')) then u.bio else null end as bio,
  case when public.has_active_frexpress_session() and (u.id=auth.uid() or not u.is_private or public.is_friend(auth.uid(),u.id) or exists(select 1 from public.follows f where f.follower_id=auth.uid() and f.target_id=u.id and f.state='accepted')) then u.web_link else null end as web_link,
  case when public.has_active_frexpress_session() and (u.id=auth.uid() or not u.is_private or public.is_friend(auth.uid(),u.id) or exists(select 1 from public.follows f where f.follower_id=auth.uid() and f.target_id=u.id and f.state='accepted')) then u.location else null end as location,
  case when public.has_active_frexpress_session() and (u.id=auth.uid() or not u.is_private or public.is_friend(auth.uid(),u.id) or exists(select 1 from public.follows f where f.follower_id=auth.uid() and f.target_id=u.id and f.state='accepted')) then u.country else null end as country,
  case when public.has_active_frexpress_session() and (u.id=auth.uid() or not u.is_private or public.is_friend(auth.uid(),u.id) or exists(select 1 from public.follows f where f.follower_id=auth.uid() and f.target_id=u.id and f.state='accepted')) then u.gender else null end as gender,
  case when public.has_active_frexpress_session() and (u.id=auth.uid() or not u.is_private or public.is_friend(auth.uid(),u.id) or exists(select 1 from public.follows f where f.follower_id=auth.uid() and f.target_id=u.id and f.state='accepted')) then u.job else null end as job,
  u.age_class, u.is_private, u.verified_tier, u.liked_posts_public, u.bookmarks_public, u.comments_public,
  u.joined_at, u.created_at, u.ceo_designation, u.ceo_business_name, u.ceo_verified_at, u.account_identity_type,
  case when u.avatar_mode='photo' then u.avatar_url else null end as avatar_url,
  case when u.avatar_mode='character' then u.avatar_features else null end as avatar_features,
  u.avatar_background_id, u.avatar_mode
from public.users u
where u.deleted_at is null and public.has_active_frexpress_session() and not public.has_hard_block(auth.uid(),u.id);

grant select on public.public_profiles to authenticated;
