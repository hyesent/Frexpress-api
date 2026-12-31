-- Public profile follower/following lists with private-account visibility preserved.
create or replace function public.can_view_profile_relationships(p_profile_id uuid)
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select p_profile_id = auth.uid()
    or exists (
      select 1 from public.users u
      where u.id = p_profile_id
        and (
          not coalesce(u.is_private, false)
          or public.is_friend(auth.uid(), p_profile_id)
          or exists (
            select 1 from public.follows f
            where f.follower_id = auth.uid()
              and f.target_id = p_profile_id
              and f.state = 'accepted'
          )
        )
    );
$$;
revoke all on function public.can_view_profile_relationships(uuid) from public, anon;
grant execute on function public.can_view_profile_relationships(uuid) to authenticated;

drop policy if exists follows_visible_profile_lists_read on public.follows;
create policy follows_visible_profile_lists_read on public.follows
for select to authenticated
using (
  state = 'accepted'
  and (
    public.can_view_profile_relationships(follower_id)
    or public.can_view_profile_relationships(target_id)
  )
);
