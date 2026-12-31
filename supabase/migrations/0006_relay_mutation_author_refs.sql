-- Opaque author references only; no message content is persisted.


-- Opaque author references let the relay restore edit/delete ownership after a process restart.
-- No body, ciphertext, attachment or message history is stored.
create or replace function public.register_relay_message_ref(p_chat_id uuid,p_msg_id uuid)
returns jsonb language plpgsql security definer set search_path=public as $$
declare me uuid:=auth.uid();
begin
  if me is null then raise exception 'Authentication required'; end if;
  if not public.is_chat_member(p_chat_id,me) then raise exception 'Chat membership required'; end if;
  insert into public.relay_message_refs(chat_id,sender_id,msg_id,expires_at)
  values(p_chat_id,me,p_msg_id,now()+interval '30 days')
  on conflict(chat_id,msg_id) do nothing;
  if not exists(select 1 from public.relay_message_refs where chat_id=p_chat_id and msg_id=p_msg_id and sender_id=me) then
    raise exception 'Message ID already belongs to another sender';
  end if;
  return jsonb_build_object('registered',true,'message_id',p_msg_id);
end; $$;

create or replace function public.get_relay_message_origin(p_chat_id uuid,p_msg_id uuid)
returns uuid language plpgsql stable security definer set search_path=public as $$
declare me uuid:=auth.uid(); owner_id uuid;
begin
  if me is null then raise exception 'Authentication required'; end if;
  if not public.is_chat_member(p_chat_id,me) then raise exception 'Chat membership required'; end if;
  select sender_id into owner_id from public.relay_message_refs
   where chat_id=p_chat_id and msg_id=p_msg_id and expires_at>now();
  return owner_id;
end; $$;
revoke all on function public.register_relay_message_ref(uuid,uuid) from public,anon;
revoke all on function public.get_relay_message_origin(uuid,uuid) from public,anon;
grant execute on function public.register_relay_message_ref(uuid,uuid) to authenticated;
grant execute on function public.get_relay_message_origin(uuid,uuid) to authenticated;
