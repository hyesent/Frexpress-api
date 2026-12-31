-- Phase 6: generated character avatar storage and profile exposure.
alter table public.users add column if not exists avatar_url text;
create or replace view public.public_profiles with (security_invoker=false, security_barrier=true) as
select id, username, display_name, bio, web_link, location, gender, job, age_class,
       is_private, verified_tier, joined_at, created_at,
       ceo_designation, ceo_business_name, ceo_verified_at, account_identity_type, avatar_url
from public.users u
where deleted_at is null and (
  u.id=auth.uid() or u.is_private=false or public.is_friend(auth.uid(),u.id)
  or exists(select 1 from public.follows f where f.follower_id=auth.uid() and f.target_id=u.id and f.state='accepted')
);
grant select on public.public_profiles to authenticated;

insert into storage.buckets(id,name,public,file_size_limit,allowed_mime_types)
values('profile-avatars','profile-avatars',true,2097152,array['image/png','image/webp'])
on conflict(id) do update set public=true,file_size_limit=2097152,allowed_mime_types=array['image/png','image/webp'];

drop policy if exists profile_avatars_public_read on storage.objects;
create policy profile_avatars_public_read on storage.objects for select to public
using(bucket_id='profile-avatars');
drop policy if exists profile_avatars_owner_insert on storage.objects;
create policy profile_avatars_owner_insert on storage.objects for insert to authenticated
with check(bucket_id='profile-avatars' and (storage.foldername(name))[1]=auth.uid()::text);
drop policy if exists profile_avatars_owner_update on storage.objects;
create policy profile_avatars_owner_update on storage.objects for update to authenticated
using(bucket_id='profile-avatars' and (storage.foldername(name))[1]=auth.uid()::text)
with check(bucket_id='profile-avatars' and (storage.foldername(name))[1]=auth.uid()::text);
drop policy if exists profile_avatars_owner_delete on storage.objects;
create policy profile_avatars_owner_delete on storage.objects for delete to authenticated
using(bucket_id='profile-avatars' and (storage.foldername(name))[1]=auth.uid()::text);
