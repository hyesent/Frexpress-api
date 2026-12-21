-- Enable RLS on every application table. Policies intentionally keep sensitive records private.
alter table public.users enable row level security;
alter table public.recovery_methods enable row level security;
alter table public.devices enable row level security;
alter table public.sessions enable row level security;
alter table public.celebrity_profiles enable row level security;
alter table public.fan_accounts enable row level security;
alter table public.follows enable row level security;
alter table public.friends enable row level security;
alter table public.relationship_blocks enable row level security;
alter table public.chats enable row level security;
alter table public.chat_members enable row level security;
alter table public.chat_overrides enable row level security;
alter table public.chat_announcements enable row level security;
alter table public.relay_message_refs enable row level security;
alter table public.chat_requests enable row level security;
alter table public.stories enable row level security;
alter table public.story_views enable row level security;
alter table public.story_comments enable row level security;
alter table public.story_likes enable row level security;
alter table public.story_analytics enable row level security;
alter table public.posts enable row level security;
alter table public.post_versions enable row level security;
alter table public.post_engagement enable row level security;
alter table public.comments enable row level security;
alter table public.comment_allowlist enable row level security;
alter table public.post_quotes enable row level security;
alter table public.post_comment_settings enable row level security;
alter table public.channels enable row level security;
alter table public.channel_admins enable row level security;
alter table public.communities enable row level security;
alter table public.community_groups enable row level security;
alter table public.community_admins enable row level security;

-- Profiles: public profile fields may be read; writes are self-only.
create policy users_read_self on public.users for select to authenticated using (id=auth.uid());
create policy users_insert_self on public.users for insert to authenticated with check (id=auth.uid());
create policy users_update_self on public.users for update to authenticated using (id=auth.uid()) with check (id=auth.uid());

create policy recovery_self_all on public.recovery_methods for all to authenticated using(user_id=auth.uid()) with check(user_id=auth.uid());
create policy devices_self_all on public.devices for all to authenticated using(user_id=auth.uid()) with check(user_id=auth.uid());
create policy sessions_self_read on public.sessions for select to authenticated using(user_id=auth.uid());
create policy celebrity_profiles_read on public.celebrity_profiles for select to authenticated using(true);
create policy celebrity_profiles_self_insert on public.celebrity_profiles for insert to authenticated with check(user_id=auth.uid());
create policy fan_accounts_read on public.fan_accounts for select to authenticated using(owner_user_id=auth.uid() or celebrity_user_id=auth.uid());
create policy fan_accounts_owner_insert on public.fan_accounts for insert to authenticated with check(owner_user_id=auth.uid());

-- Relationships: either participant can inspect; actor controls their own follow/block edges.
create policy follows_participant_read on public.follows for select to authenticated using(follower_id=auth.uid() or target_id=auth.uid());
create policy follows_actor_write on public.follows for insert to authenticated with check(follower_id=auth.uid());
create policy follows_actor_update on public.follows for update to authenticated using(follower_id=auth.uid() or target_id=auth.uid()) with check(follower_id=auth.uid() or target_id=auth.uid());
create policy follows_actor_delete on public.follows for delete to authenticated using(follower_id=auth.uid() or target_id=auth.uid());
create policy friends_participant_read on public.friends for select to authenticated using(user_a=auth.uid() or user_b=auth.uid());
create policy friends_participant_write on public.friends for all to authenticated using(user_a=auth.uid() or user_b=auth.uid()) with check(user_a=auth.uid() or user_b=auth.uid());
create policy blocks_actor_read on public.relationship_blocks for select to authenticated using(actor_id=auth.uid() or target_id=auth.uid());
create policy blocks_actor_write on public.relationship_blocks for all to authenticated using(actor_id=auth.uid()) with check(actor_id=auth.uid());

-- Chats: only members can see chat metadata. No message body table exists.
create policy chats_member_read on public.chats for select to authenticated using(public.is_chat_member(id,auth.uid()));
create policy chats_creator_insert on public.chats for insert to authenticated with check(created_by=auth.uid());
create policy chat_members_member_read on public.chat_members for select to authenticated using(public.is_chat_member(chat_id,auth.uid()));
create policy chat_members_admin_write on public.chat_members for all to authenticated using(public.is_chat_admin(chat_id,auth.uid())) with check(public.is_chat_admin(chat_id,auth.uid()) or (user_id=auth.uid() and public.is_chat_member(chat_id,auth.uid())));
create policy chat_overrides_self_all on public.chat_overrides for all to authenticated using(user_id=auth.uid()) with check(user_id=auth.uid());
create policy chat_announcements_member_read on public.chat_announcements for select to authenticated using(public.is_chat_member(chat_id,auth.uid()));
create policy chat_announcements_admin_insert on public.chat_announcements for insert to authenticated with check(author_id=auth.uid() and public.is_chat_admin(chat_id,auth.uid()));
create policy relay_refs_sender_read on public.relay_message_refs for select to authenticated using(sender_id=auth.uid() or public.is_chat_member(chat_id,auth.uid()));
create policy chat_requests_participant_read on public.chat_requests for select to authenticated using(sender_id=auth.uid() or recipient_id=auth.uid());
create policy chat_requests_sender_insert on public.chat_requests for insert to authenticated with check(sender_id=auth.uid());
create policy chat_requests_recipient_update on public.chat_requests for update to authenticated using(recipient_id=auth.uid()) with check(recipient_id=auth.uid());

-- Stories: audience visibility uses the shared predicate; comments are author-readable only.
create policy stories_audience_read on public.stories for select to authenticated using(expires_at>now() and public.can_see_story(auth.uid(),author_id,audience_type,audience));
create policy stories_author_insert on public.stories for insert to authenticated with check(author_id=auth.uid());
create policy stories_author_update on public.stories for update to authenticated using(author_id=auth.uid()) with check(author_id=auth.uid());
create policy stories_author_delete on public.stories for delete to authenticated using(author_id=auth.uid());
create policy story_views_author_read on public.story_views for select to authenticated using(exists(select 1 from public.stories s where s.id=story_id and s.author_id=auth.uid()));
create policy story_views_viewer_insert on public.story_views for insert to authenticated with check(viewer_id=auth.uid() and exists(select 1 from public.stories s where s.id=story_id and s.expires_at>now() and public.can_see_story(auth.uid(),s.author_id,s.audience_type,s.audience)));
create policy story_comments_author_read on public.story_comments for select to authenticated using(exists(select 1 from public.stories s where s.id=story_id and s.author_id=auth.uid()));
create policy story_comments_interactor_insert on public.story_comments for insert to authenticated with check(author_id=auth.uid() and exists(select 1 from public.stories s where s.id=story_id and s.comments_enabled and s.expires_at>now() and public.can_see_story(auth.uid(),s.author_id,s.audience_type,s.audience) and public.can_interact(auth.uid(),s.author_id)));
create policy story_likes_author_or_self_read on public.story_likes for select to authenticated using(user_id=auth.uid() or exists(select 1 from public.stories s where s.id=story_id and s.author_id=auth.uid()));
create policy story_likes_self_write on public.story_likes for insert to authenticated with check(user_id=auth.uid() and exists(select 1 from public.stories s where s.id=story_id and s.likes_enabled and s.expires_at>now() and public.can_see_story(auth.uid(),s.author_id,s.audience_type,s.audience) and public.can_interact(auth.uid(),s.author_id)));
create policy story_likes_self_delete on public.story_likes for delete to authenticated using(user_id=auth.uid());
create policy story_analytics_author_read on public.story_analytics for select to authenticated using(author_id=auth.uid());

-- Posts and feed: only visible posts can be read; authors control edits/deletes.
create policy posts_visible_read on public.posts for select to authenticated using(deleted_at is null and public.can_see_post(auth.uid(),author_id,visibility,excluded_ids));
create policy posts_author_insert on public.posts for insert to authenticated with check(author_id=auth.uid());
create policy posts_author_update on public.posts for update to authenticated using(author_id=auth.uid()) with check(author_id=auth.uid());
create policy posts_author_delete on public.posts for delete to authenticated using(author_id=auth.uid());
create policy post_versions_author_read on public.post_versions for select to authenticated using(exists(select 1 from public.posts p where p.id=post_id and p.author_id=auth.uid()));
create policy post_engagement_visible_read on public.post_engagement for select to authenticated using(exists(select 1 from public.posts p where p.id=post_id and public.can_see_post(auth.uid(),p.author_id,p.visibility,p.excluded_ids)));
create policy post_engagement_self_write on public.post_engagement for insert to authenticated with check(user_id=auth.uid() and exists(select 1 from public.posts p where p.id=post_id and public.can_see_post(auth.uid(),p.author_id,p.visibility,p.excluded_ids) and public.can_interact(auth.uid(),p.author_id)));
create policy post_engagement_self_delete on public.post_engagement for delete to authenticated using(user_id=auth.uid());
create policy comments_visible_read on public.comments for select to authenticated using(deleted_at is null and exists(select 1 from public.posts p where p.id=post_id and public.can_see_post(auth.uid(),p.author_id,p.visibility,p.excluded_ids)));
create policy comments_interactor_insert on public.comments for insert to authenticated with check(author_id=auth.uid() and exists(select 1 from public.posts p join public.post_comment_settings cs on cs.post_id=p.id where p.id=post_id and cs.comments_enabled and public.can_see_post(auth.uid(),p.author_id,p.visibility,p.excluded_ids) and public.can_interact(auth.uid(),p.author_id) and (not cs.allowlist_enabled or exists(select 1 from public.comment_allowlist ca where ca.post_id=p.id and ca.user_id=auth.uid()))));
create policy comments_author_or_post_author_update on public.comments for update to authenticated using(author_id=auth.uid() or exists(select 1 from public.posts p where p.id=post_id and p.author_id=auth.uid())) with check(author_id=auth.uid() or exists(select 1 from public.posts p where p.id=post_id and p.author_id=auth.uid()));
create policy comment_allowlist_post_author_all on public.comment_allowlist for all to authenticated using(exists(select 1 from public.posts p where p.id=post_id and p.author_id=auth.uid())) with check(exists(select 1 from public.posts p where p.id=post_id and p.author_id=auth.uid()));
create policy post_quotes_visible_read on public.post_quotes for select to authenticated using(exists(select 1 from public.posts p where p.id=post_id and public.can_see_post(auth.uid(),p.author_id,p.visibility,p.excluded_ids)));
create policy post_quotes_self_write on public.post_quotes for all to authenticated using(user_id=auth.uid()) with check(user_id=auth.uid());
create policy post_comment_settings_read on public.post_comment_settings for select to authenticated using(exists(select 1 from public.posts p where p.id=post_id and public.can_see_post(auth.uid(),p.author_id,p.visibility,p.excluded_ids)));
create policy post_comment_settings_author_write on public.post_comment_settings for all to authenticated using(exists(select 1 from public.posts p where p.id=post_id and p.author_id=auth.uid())) with check(exists(select 1 from public.posts p where p.id=post_id and p.author_id=auth.uid()));

-- Channels and communities: public metadata; administration is restricted to assigned admins/creator.
create policy channels_read on public.channels for select to authenticated using(true);
create policy channels_creator_insert on public.channels for insert to authenticated with check(creator_user_id=auth.uid());
create policy channel_admins_read on public.channel_admins for select to authenticated using(user_id=auth.uid() or exists(select 1 from public.channels c where c.id=channel_id and c.creator_user_id=auth.uid()));
create policy channel_admins_owner_manage on public.channel_admins for all to authenticated using(exists(select 1 from public.channels c where c.id=channel_id and c.creator_user_id=auth.uid())) with check(exists(select 1 from public.channels c where c.id=channel_id and c.creator_user_id=auth.uid()));
create policy communities_read on public.communities for select to authenticated using(true);
create policy communities_creator_insert on public.communities for insert to authenticated with check(created_by=auth.uid());
create policy community_groups_read on public.community_groups for select to authenticated using(true);
create policy community_groups_admin_write on public.community_groups for all to authenticated using(exists(select 1 from public.communities c where c.id=community_id and c.created_by=auth.uid()) or exists(select 1 from public.community_admins ca where ca.community_id=community_id and ca.user_id=auth.uid())) with check(exists(select 1 from public.communities c where c.id=community_id and c.created_by=auth.uid()) or exists(select 1 from public.community_admins ca where ca.community_id=community_id and ca.user_id=auth.uid()));
create policy community_admins_read on public.community_admins for select to authenticated using(true);
create policy community_admins_creator_manage on public.community_admins for all to authenticated using(exists(select 1 from public.communities c where c.id=community_id and c.created_by=auth.uid())) with check(exists(select 1 from public.communities c where c.id=community_id and c.created_by=auth.uid()));

-- Safe profile projection: phone number and DOB are never exposed through this view.
create or replace view public.public_profiles with (security_invoker=false, security_barrier=true) as
select id, username, display_name, bio, web_link, location, gender, job, age_class, is_private, verified_tier, joined_at, created_at
from public.users u where deleted_at is null and (u.id=auth.uid() or u.is_private=false or public.is_friend(auth.uid(),u.id) or exists(select 1 from public.follows f where f.follower_id=auth.uid() and f.target_id=u.id and f.state='accepted'));
grant select on public.public_profiles to authenticated;
