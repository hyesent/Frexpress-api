-- The 30-person cap applies only to ordinary Chat-tab group chats.
create or replace function public.create_chat_with_members(p_kind text,p_member_ids uuid[])
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid(); cid uuid; mid uuid; ids uuid[];
begin
 if me is null or p_kind not in ('direct','group') or p_member_ids is null then raise exception 'Invalid chat'; end if;
 ids:=array(select distinct x from unnest(array_append(p_member_ids,me)) x);
 if cardinality(ids)<2 then raise exception 'A chat needs at least two members'; end if;
 if p_kind='group' and cardinality(ids)>30 then raise exception 'Normal chat groups are limited to 30 members, including the creator'; end if;
 if p_kind='direct' and cardinality(ids)<>2 then raise exception 'Direct chats must have exactly two members'; end if;
 if exists(select 1 from unnest(ids) x where x<>me and not public.can_interact(me,x)) then raise exception 'A chat participant cannot be contacted'; end if;
 insert into public.chats(kind,created_by) values(p_kind,me) returning id into cid;
 foreach mid in array ids loop
  insert into public.chat_members(chat_id,user_id,role) values(cid,mid,case when mid=me then 'owner' else 'member' end);
 end loop;
 return jsonb_build_object('chat_id',cid,'kind',p_kind,'member_ids',ids);
end $$;

create or replace function public.add_chat_member(p_chat_id uuid,p_user_id uuid)
returns jsonb language plpgsql security invoker set search_path=public as $$
declare c public.chats; current_count integer;
begin
 if not public.has_active_frexpress_session() or not public.is_chat_admin(p_chat_id) then raise exception 'Chat admin required'; end if;
 select * into c from public.chats where id=p_chat_id for update;
 if not found or c.kind<>'group' then raise exception 'Only normal group chats can add members'; end if;
 if c.kind='group' and not public.is_friend(auth.uid(),p_user_id) then raise exception 'Group chats are for friends only'; end if;
 if not public.can_interact(auth.uid(),p_user_id) then raise exception 'Interaction not permitted'; end if;
 if exists(select 1 from public.chat_members where chat_id=p_chat_id and user_id=p_user_id) then return jsonb_build_object('status','already_member'); end if;
 select count(*) into current_count from public.chat_members where chat_id=p_chat_id;
 if current_count>=30 then raise exception 'Normal chat groups are limited to 30 members, including the creator'; end if;
 insert into public.chat_members(chat_id,user_id,role) values(p_chat_id,p_user_id,'member');
 return jsonb_build_object('status','added');
end $$;
revoke all on function public.create_chat_with_members(text,uuid[]) from public,anon;
revoke all on function public.add_chat_member(uuid,uuid) from public,anon;
grant execute on function public.create_chat_with_members(text,uuid[]) to authenticated;
grant execute on function public.add_chat_member(uuid,uuid) to authenticated;

-- Defense in depth: even a future RPC or direct privileged insert cannot exceed the cap.
create or replace function public.enforce_normal_chat_group_member_cap()
returns trigger language plpgsql security definer set search_path=public as $$
declare chat_kind text; member_count integer;
begin
 select kind into chat_kind from public.chats where id=new.chat_id;
 if chat_kind='group' then
   perform pg_advisory_xact_lock(hashtextextended(new.chat_id::text,1));
   select count(*) into member_count from public.chat_members where chat_id=new.chat_id;
   if member_count>=30 then raise exception 'Normal chat groups are limited to 30 members, including the creator'; end if;
 end if;
 return new;
end $$;
drop trigger if exists normal_chat_group_member_cap on public.chat_members;
create trigger normal_chat_group_member_cap before insert on public.chat_members
for each row execute function public.enforce_normal_chat_group_member_cap();
revoke all on function public.enforce_normal_chat_group_member_cap() from public,anon,authenticated;
