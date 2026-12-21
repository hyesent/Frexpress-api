-- Atomic workflows used by the API. All functions execute as caller and validate auth.uid().
create or replace function public.create_friendship(p_other_id uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); a uuid; b uuid;
begin
 if me is null or me=p_other_id then raise exception 'Invalid friendship'; end if;
 if not public.can_interact(me,p_other_id) then raise exception 'Interaction not permitted'; end if;
 a:=least(me,p_other_id); b:=greatest(me,p_other_id);
 insert into public.friends(user_a,user_b) values(a,b) on conflict do nothing;
 return jsonb_build_object('status','friends','user_a',a,'user_b',b);
end $$;

create or replace function public.accept_follow_request(p_follower_id uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid();
begin
 if me is null or me=p_follower_id then raise exception 'Invalid follow request'; end if;
 update public.follows set state='accepted' where follower_id=p_follower_id and target_id=me and state='pending';
 if not found then raise exception 'Pending follow request not found'; end if;
 insert into public.friends(user_a,user_b) values(least(me,p_follower_id),greatest(me,p_follower_id)) on conflict do nothing;
 return jsonb_build_object('status','accepted');
end $$;

create or replace function public.create_chat_with_members(p_kind text,p_member_ids uuid[])
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); cid uuid; mid uuid;
begin
 if me is null or p_kind not in ('direct','group') or cardinality(p_member_ids)<1 or cardinality(p_member_ids)>100 then raise exception 'Invalid chat'; end if;
 if not (me=any(p_member_ids)) then p_member_ids:=array_append(p_member_ids,me); end if;
 if (select count(distinct x) from unnest(p_member_ids) x)<>cardinality(p_member_ids) then raise exception 'Duplicate chat member'; end if;
 if exists(select 1 from unnest(p_member_ids) x where x<>me and not public.can_interact(me,x)) then raise exception 'A chat participant cannot be contacted'; end if;
 insert into public.chats(kind,created_by) values(p_kind,me) returning id into cid;
 foreach mid in array p_member_ids loop
  insert into public.chat_members(chat_id,user_id,role) values(cid,mid,case when mid=me then 'owner' else 'member' end);
 end loop;
 return jsonb_build_object('chat_id',cid,'kind',p_kind,'member_ids',p_member_ids);
end $$;

create or replace function public.add_chat_member(p_chat_id uuid,p_user_id uuid)
returns jsonb language plpgsql security invoker set search_path=public as $$
begin
 if not public.is_chat_admin(p_chat_id) then raise exception 'Chat admin required'; end if;
 if not public.can_interact(auth.uid(),p_user_id) then raise exception 'Interaction not permitted'; end if;
 insert into public.chat_members(chat_id,user_id,role) values(p_chat_id,p_user_id,'member') on conflict do nothing;
 return jsonb_build_object('status','added');
end $$;
create or replace function public.remove_chat_member(p_chat_id uuid,p_user_id uuid)
returns jsonb language plpgsql security invoker set search_path=public as $$
begin
 if not public.is_chat_admin(p_chat_id) and auth.uid()<>p_user_id then raise exception 'Chat admin required'; end if;
 delete from public.chat_members where chat_id=p_chat_id and user_id=p_user_id;
 return jsonb_build_object('status','removed');
end $$;

-- Ensure every post has a comment-settings row, so comment policies never depend on client-side setup.
create or replace function public.create_post_comment_settings()
returns trigger language plpgsql security definer set search_path=public as $$
begin insert into public.post_comment_settings(post_id) values(new.id) on conflict do nothing; return new; end $$;
drop trigger if exists posts_create_comment_settings on public.posts;
create trigger posts_create_comment_settings after insert on public.posts for each row execute function public.create_post_comment_settings();

-- PostgreSQL primary keys cannot contain nullable group_id. Replace with a surrogate key and NULL-safe uniqueness.
alter table public.community_admins drop constraint if exists community_admins_pkey;
alter table public.community_admins add column if not exists id uuid default gen_random_uuid();
update public.community_admins set id=gen_random_uuid() where id is null;
alter table public.community_admins alter column id set not null;
alter table public.community_admins add constraint community_admins_pkey primary key(id);
create unique index if not exists community_admins_scope_user_uidx on public.community_admins(community_id,coalesce(group_id,'00000000-0000-0000-0000-000000000000'::uuid),user_id);

-- Restrict direct table mutation of friendships; use the atomic RPCs above.
drop policy if exists friends_insert on public.friends;
drop policy if exists friends_delete on public.friends;
revoke insert, update, delete on public.friends from authenticated;
grant execute on function public.create_friendship(uuid) to authenticated;
grant execute on function public.accept_follow_request(uuid) to authenticated;
grant execute on function public.create_chat_with_members(text,uuid[]) to authenticated;
grant execute on function public.add_chat_member(uuid,uuid) to authenticated;
grant execute on function public.remove_chat_member(uuid,uuid) to authenticated;
