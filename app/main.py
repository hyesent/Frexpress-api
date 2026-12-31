from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query, Header, HTTPException
from contextlib import asynccontextmanager
import asyncio
from datetime import datetime, timezone, date, time as dt_time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi.middleware.cors import CORSMiddleware
from .config import settings
from .supabase_gateway import gateway
from .relay import relay
from .api import router
from .b2_storage import delete as delete_b2_object
from .auth import router as auth_router, _rest as auth_rest

@asynccontextmanager
async def lifespan(app: FastAPI):
    async def run_schedule_loop():
        while True:
            try:
                await _ensure_recurring_occurrences('scheduler')
            except Exception:
                pass
            await asyncio.sleep(30)
    async def run_media_cleanup():
        while True:
            try:
                now=datetime.now(timezone.utc).isoformat()
                await gateway.service_request('DELETE','chat_delivery_queue',params={'expires_at':f'lt.{now}'})
                await gateway.service_request('DELETE','chat_message_delivery_receipts',params={'delivered_at':f'lt.{(datetime.now(timezone.utc)-timedelta(days=30)).isoformat()}'})
                await gateway.service_request('DELETE','chat_key_exchange_requests',params={'created_at':f'lt.{(datetime.now(timezone.utc)-timedelta(days=30)).isoformat()}'})
                # New single-object transfers: delete expired and fully-consumed B2 objects.
                expired=await gateway.service_request('GET','chat_media_transfers',params={'select':'id,object_key,object_version_id','status':'in.(ready,expired)','expires_at':f'lt.{now}','limit':'200'})
                for item in expired or []:
                    key=item.get('object_key')
                    if key and delete_b2_object(key,item.get('object_version_id')):
                        await gateway.service_request('PATCH','chat_media_transfers',params={'id':f"eq.{item['id']}"},body={'status':'expired','object_key':None,'object_version_id':None})
                    else:
                        await gateway.service_request('PATCH','chat_media_transfers',params={'id':f"eq.{item['id']}"},body={'status':'expired'})
                consumed=await gateway.service_request('GET','chat_media_transfers',params={'select':'id,object_key,object_version_id','status':'eq.deleted','object_key':'not.is.null','limit':'200'})
                for item in consumed or []:
                    if item.get('object_key') and delete_b2_object(item['object_key'],item.get('object_version_id')):
                        await gateway.service_request('PATCH','chat_media_transfers',params={'id':f"eq.{item['id']}"},body={'object_key':None,'object_version_id':None})
                stale=await gateway.service_request('GET','chat_media_transfers',params={'select':'id,object_key,object_version_id','status':'eq.uploading','created_at':f'lt.{(datetime.now(timezone.utc)-timedelta(hours=2)).isoformat()}','limit':'200'})
                for item in stale or []:
                    key=item.get('object_key')
                    removed=delete_b2_object(key,item.get('object_version_id')) if key else True
                    await gateway.service_request('PATCH','chat_media_transfers',params={'id':f"eq.{item['id']}"},body={'status':'deleted','object_key':None if removed else key,'object_version_id':None if removed else item.get('object_version_id')})
                # Legacy chunk rows from pre-rewrite transfers are cleaned too.
                legacy=await gateway.service_request('GET','chat_media_transfers',params={'select':'id','status':'in.(expired,deleted)','limit':'200'})
                for item in legacy or []:
                    chunks=await gateway.service_request('GET','chat_media_chunks',params={'select':'object_key','transfer_id':f"eq.{item['id']}"})
                    for chunk in chunks or []:
                        if delete_b2_object(chunk['object_key']):
                            await gateway.service_request('DELETE','chat_media_chunks',params={'object_key':f"eq.{chunk['object_key']}"})
            except Exception:
                pass
            await asyncio.sleep(900)
    task=asyncio.create_task(run_schedule_loop())
    media_task=asyncio.create_task(run_media_cleanup())
    app.state.recurring_spaces_task=task
    app.state.chat_media_cleanup_task=media_task
    try:
        yield
    finally:
        task.cancel(); media_task.cancel()
        try: await task
        except asyncio.CancelledError: pass
        try: await media_task
        except asyncio.CancelledError: pass

app=FastAPI(title='Frexpress² Backend API',version='1.3.0',description='Frexpress-owned authentication, shared-key encrypted chat, durable ciphertext delivery, Backblaze B2 encrypted media and Spaces.',lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=settings.origins,allow_credentials=True,allow_methods=['GET','POST','PATCH','PUT','DELETE','OPTIONS'],allow_headers=['Authorization','Content-Type'])
app.include_router(router)
app.include_router(auth_router)
recurring_materialize_lock=__import__('asyncio').Lock()
@app.get('/health')
async def health(): return {'status':'ok','service':'frexpress-v1.3','message_content_persistence':'ciphertext-only delivery buffer; no plaintext chat history','chat_read_receipt_metadata':True,'relay_mode':'live plus durable ciphertext queue','spaces_state_scope':'single-process','spaces_audio_persistence':False}
@app.websocket('/relay/chats/{chat_id}')
async def chat_relay(socket:WebSocket,chat_id:str,token:str=Query(...,min_length=20)):
    try:
        uid=await gateway.user_id(token)
        if not await gateway.is_chat_member(token,chat_id,uid):
            await socket.close(code=4403,reason='Not a chat member'); return
        await relay.connect(chat_id,socket,uid)
        anonymous_enabled=await gateway.chat_anonymous_enabled(token,chat_id)
        await socket.send_json({'type':'ready','chat_id':chat_id,'anonymous_enabled':anonymous_enabled})
        # Durable queue stores ciphertext only; chat history is never synchronized here.
        pending=await gateway.service_rpc('get_pending_chat_messages',{'p_chat_id':chat_id,'p_user_id':uid})
        for queued in (pending or []):
            await socket.send_json(queued)
        receipts=await gateway.service_rpc('get_chat_delivery_receipts',{'p_chat_id':chat_id,'p_sender_id':uid})
        for receipt in (receipts or []):
            await socket.send_json(receipt)
        while True:
            raw=await socket.receive_text()
            # Re-read group policy so admin changes take effect for already-connected members.
            chat_meta=await gateway.chat_kind(token,chat_id)
            anonymous_enabled=bool(chat_meta and chat_meta.get('kind')=='group' and chat_meta.get('allow_anonymous_messages'))
            try:
                blocked_ids=await gateway.chat_blocked_member_ids(token,chat_id,uid)
            except Exception:
                await socket.send_json({'type':'error','code':'interaction_check_unavailable'})
                continue
            packet={}
            try: packet=__import__('json').loads(raw)
            except Exception: packet={}
            # Restore author-only mutation authority from opaque database metadata after a relay restart.
            if packet.get('type') in {'edit','delete'} and packet.get('message_id'):
                try:
                    origin=await gateway.rpc('get_relay_message_origin',token,{'p_chat_id':chat_id,'p_msg_id':packet['message_id']})
                    if origin==uid: relay.remember_origin(chat_id,packet['message_id'],uid)
                except Exception:
                    pass  # Recent messages still have the process-local author reference.
            async def persist_encrypted_message(packet):
                await gateway.service_rpc('enqueue_chat_message',{'p_chat_id':chat_id,'p_message_id':packet['message_id'],'p_sender_id':uid,'p_ciphertexts':packet['ciphertexts'],'p_epoch':packet['epoch'],'p_payload_kind':packet['payload_kind'],'p_key_scheme':packet['key_scheme'],'p_anonymous':packet['anonymous'],'p_sender_public_key':packet.get('sender_public_key'),'p_media_transfer_ids':packet.get('media_transfer_ids',[]),'p_blocked_user_ids':list(blocked_ids)})
            if packet.get('type')=='delivered' and packet.get('message_id'):
                try:
                    receipt=await gateway.service_rpc('ack_chat_message_delivery',{'p_chat_id':chat_id,'p_message_id':packet['message_id'],'p_user_id':uid})
                    if isinstance(receipt,dict) and receipt.get('acked'):
                        await relay.notify_user(chat_id,str(receipt.get('sender_id') or ''),{'type':'delivered','message_id':packet['message_id'],'reader_id':receipt.get('reader_id'),'anonymous':bool(receipt.get('anonymous'))})
                except Exception: await socket.send_json({'type':'delivery_ack_persistence_unavailable','message_id':packet.get('message_id')})
                continue
            accepted=await relay.publish(chat_id,socket,raw,uid,anonymous_enabled,blocked_ids,allow_edit=bool(chat_meta and chat_meta.get('kind')!='business'),persist_message=persist_encrypted_message)
            # Persist only opaque author/message identifiers for edit/delete authority; ciphertext queue is separate.
            if accepted and packet.get('type','message')=='message' and packet.get('message_id'):
                try:
                    await gateway.rpc('register_relay_message_ref',token,{'p_chat_id':chat_id,'p_msg_id':packet['message_id']})
                except Exception:
                    await socket.send_json({'type':'origin_reference_unavailable','message_id':packet.get('message_id')})
            if accepted and chat_meta and chat_meta.get('kind')=='group':
                try:
                    await gateway.rpc('register_group_message',token,{'p_chat_id':chat_id,'p_message_id':packet['message_id']})
                except Exception:
                    await socket.send_json({'type':'view_count_unavailable','message_id':packet.get('message_id')})
    except WebSocketDisconnect: await relay.disconnect(chat_id,socket)
    except Exception:
        await relay.disconnect(chat_id,socket)
        try: await socket.close(code=1011,reason='Relay error')
        except Exception: pass

# Spaces: ephemeral in-memory signaling and encrypted discrete-audio forwarding.
from pydantic import BaseModel, Field
from typing import Any
from .spaces import hub
from fastapi import Body, status

class SpaceCreate(BaseModel):
    room_type: str = Field(pattern=r'^(private|open|public|multi_speaker)$')
    title: str = Field(default='Live Space', min_length=1, max_length=120)
    is_public: bool = False
    invited_ids: list[str] = Field(default_factory=list, max_length=500)
    designated_speakers: list[str] = Field(default_factory=list, max_length=1000)
    host_start_at: str | None = None

class SpeakerGrant(BaseModel):
    user_id: str
    ttl: int = Field(default=300, ge=5, le=3600)
    label: str = Field(default='Temp speaker', min_length=1, max_length=40)

class SpaceInvite(BaseModel): user_ids: list[str] = Field(min_length=1, max_length=500)

class RecurringSpaceCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    room_type: str = Field(pattern=r'^(open|public|multi_speaker)$')
    start_time: str = Field(pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    end_time: str = Field(pattern=r'^([01]\d|2[0-3]):[0-5]\d$')
    days: list[int] = Field(min_length=1, max_length=7)
    timezone: str = Field(min_length=1, max_length=80)
    group_id: str | None = None
    designated_speakers: list[str] = Field(default_factory=list, max_length=1000)

async def space_auth(token: str): return await gateway.user_id(token)

def _space_error(exc: Exception):
    from fastapi import HTTPException
    if isinstance(exc, KeyError): raise HTTPException(404, str(exc))
    if isinstance(exc, PermissionError): raise HTTPException(403, str(exc))
    if isinstance(exc, ValueError): raise HTTPException(400, str(exc))
    raise exc

async def _ensure_recurring_occurrences_locked(uid: str):
    """Materialise today's scheduled occurrence when its configured window is active."""
    now=datetime.now(timezone.utc)
    try: rows=await auth_rest('GET','spaces_recurring',params={'select':'*','active':'eq.true'}) or []
    except Exception: return  # Existing instant Spaces remain usable before the optional schedule migration is applied.
    for row in rows:
        try:
            tz=ZoneInfo(row['timezone']); local=now.astimezone(tz)
            if local.weekday() not in row['days']: continue
            start=dt_time.fromisoformat(row['start_time']); end=dt_time.fromisoformat(row['end_time'])
            if end <= start: continue  # overnight windows are deliberately not accepted in v1
            if not (start <= local.time().replace(tzinfo=None) < end): continue
            occurrence_date=local.date().isoformat()
            existing=await auth_rest('GET','spaces_recurring_occurrences',params={'select':'*','recurring_id':f"eq.{row['id']}",'occurrence_date':f'eq.{occurrence_date}','limit':'1'}) or []
            start_local=datetime.combine(local.date(),start,tzinfo=tz)
            end_local=datetime.combine(local.date(),end,tzinfo=tz)
            if existing:
                occurrence=existing[0]
                if occurrence['space_id'] in hub.spaces: continue
                # Rehydrate the scheduled room identity after a single-worker restart.
                starts_at=occurrence.get('starts_at') or start_local.astimezone(timezone.utc).isoformat()
                snapshot=await hub.create(row['owner_id'],row['room_type'],row['title'],row['room_type']!='private',[],row.get('designated_speakers') or [],starts_at,space_id=occurrence['space_id'])
            else:
                snapshot=await hub.create(row['owner_id'],row['room_type'],row['title'],row['room_type']!='private',[],row.get('designated_speakers') or [],start_local.astimezone(timezone.utc).isoformat())
                await auth_rest('POST','spaces_recurring_occurrences',body={'recurring_id':row['id'],'occurrence_date':occurrence_date,'space_id':snapshot['space_id'],'starts_at':start_local.astimezone(timezone.utc).isoformat(),'ends_at':end_local.astimezone(timezone.utc).isoformat()})
            room=hub.get(snapshot['space_id']); room.participants.pop(row['owner_id'],None)  # creator owns the schedule but is not auto-joined
            room.recurring_id=row['id']; room.scheduled_end_at=end_local.astimezone(timezone.utc).isoformat(); hub.schedule_end(room,end_local)
        except (KeyError,ValueError,ZoneInfoNotFoundError):
            continue

async def _ensure_recurring_occurrences(uid: str):
    async with recurring_materialize_lock:
        await _ensure_recurring_occurrences_locked(uid)

@app.post('/v1/spaces/recurring')
async def create_recurring_space(data: RecurringSpaceCreate, authorization: str=Header(...)):
    token=authorization.split(' ',1)[1] if authorization.lower().startswith('bearer ') else ''
    if not token: raise HTTPException(401,'Bearer token required')
    uid=await space_auth(token)
    if len(set(data.days)) != len(data.days) or any(day<0 or day>6 for day in data.days): raise HTTPException(422,'Choose valid, non-duplicate weekdays.')
    if dt_time.fromisoformat(data.end_time) <= dt_time.fromisoformat(data.start_time): raise HTTPException(422,'End time must be later than start time. Overnight schedules are not supported yet.')
    try: ZoneInfo(data.timezone)
    except ZoneInfoNotFoundError: raise HTTPException(422,'Choose a valid time zone.')
    row={'owner_id':uid,'title':data.title.strip(),'room_type':data.room_type,'start_time':data.start_time,'end_time':data.end_time,'days':data.days,'timezone':data.timezone,'group_id':data.group_id,'designated_speakers':data.designated_speakers,'active':True}
    try:
        created=await auth_rest('POST','spaces_recurring',body=row)
        return created[0] if isinstance(created,list) and created else created
    except Exception as e: raise HTTPException(503,'Recurring Spaces storage is unavailable. Apply the Spaces recurring migration and retry.') from e

@app.get('/v1/spaces/recurring')
async def list_recurring_spaces(authorization: str=Header(...)):
    token=authorization.split(' ',1)[1] if authorization.lower().startswith('bearer ') else ''
    if not token: raise HTTPException(401,'Bearer token required')
    uid=await space_auth(token)
    try:
        await _ensure_recurring_occurrences(uid)
        rows=await auth_rest('GET','spaces_recurring',params={'select':'*','owner_id':f'eq.{uid}','order':'created_at.desc'}) or []
        for row in rows:
            active=await auth_rest('GET','spaces_recurring_occurrences',params={'select':'space_id,starts_at,ends_at','recurring_id':f"eq.{row['id']}",'ends_at':f'gt.{datetime.now(timezone.utc).isoformat()}','order':'starts_at.desc','limit':'1'}) or []
            row['active_occurrence']=active[0] if active else None
        return rows
    except Exception as e: raise HTTPException(503,'Could not load recurring Spaces. Check the Spaces recurring migration.') from e

@app.delete('/v1/spaces/recurring/{recurring_id}')
async def delete_recurring_space(recurring_id:str,authorization: str=Header(...)):
    token=authorization.split(' ',1)[1] if authorization.lower().startswith('bearer ') else ''
    if not token: raise HTTPException(401,'Bearer token required')
    uid=await space_auth(token)
    rows=await auth_rest('GET','spaces_recurring',params={'select':'id','id':f'eq.{recurring_id}','owner_id':f'eq.{uid}','limit':'1'}) or []
    if not rows: raise HTTPException(404,'Recurring Space not found.')
    await auth_rest('PATCH','spaces_recurring',params={'id':f'eq.{recurring_id}'},body={'active':False})
    return {'status':'disabled','id':recurring_id}

@app.post('/v1/spaces')
async def create_space(data: SpaceCreate, authorization: str=Header(...)):
    token=authorization.split(' ',1)[1] if authorization.lower().startswith('bearer ') else ''
    if not token: raise HTTPException(401,'Bearer token required')
    uid=await space_auth(token)
    try: return await hub.create(uid,data.room_type,data.title,data.is_public,data.invited_ids,data.designated_speakers,data.host_start_at)
    except Exception as e: _space_error(e)

@app.get('/v1/spaces')
async def discover_spaces(authorization: str=Header(...)):
    token=authorization.split(' ',1)[1] if authorization.lower().startswith('bearer ') else ''
    if not token: raise HTTPException(401,'Bearer token required')
    uid=await space_auth(token)
    await _ensure_recurring_occurrences(uid)
    hub.prune_idle()
    return [{"space_id":s.id,"owner_id":s.owner_id,"room_type":s.room_type,"title":s.title,"is_public":s.is_public,"is_participant":uid in s.participants,"is_invited":uid in s.invited_ids,"created_at":s.created_at,"participants_count":len(s.participants),"owner_present":bool(s.sockets.get(s.owner_id)),"recurring_id":s.recurring_id,"scheduled_end_at":s.scheduled_end_at} for s in list(hub.spaces.values()) if (s.is_public and s.room_type!='private') or uid==s.owner_id or uid in s.participants or uid in s.invited_ids]

@app.post('/v1/spaces/{space_id}/join')
async def join_space(space_id:str,authorization: str=Header(...)):
    token=authorization.split(' ',1)[1] if authorization.lower().startswith('bearer ') else ''
    if not token: raise HTTPException(401,'Bearer token required')
    uid=await space_auth(token)
    try: return await hub.join(hub.get(space_id),uid)
    except Exception as e: _space_error(e)

@app.get('/v1/spaces/{space_id}')
async def get_space(space_id:str,authorization: str=Header(...)):
    token=authorization.split(' ',1)[1] if authorization.lower().startswith('bearer ') else ''
    if not token: raise HTTPException(401,'Bearer token required')
    uid=await space_auth(token)
    try:
        s=hub.get(space_id)
        if uid not in s.participants: raise PermissionError('Join the Space to view its live state')
        return hub.snapshot(s,uid)
    except Exception as e: _space_error(e)

@app.post('/v1/spaces/{space_id}/invites')
async def invite_to_space(space_id:str,data:SpaceInvite,authorization: str=Header(...)):
    token=authorization.split(' ',1)[1] if authorization.lower().startswith('bearer ') else ''
    if not token: raise HTTPException(401,'Bearer token required')
    uid=await space_auth(token)
    try:
        s=hub.get(space_id)
        if uid!=s.owner_id: raise PermissionError('Only the owner can invite participants')
        if s.room_type!='private': raise ValueError('Invites are only needed for Private Spaces')
        s.invited_ids.update(data.user_ids)
        await hub.broadcast(s,{"type":"invites_updated","count":len(s.invited_ids)})
        return {"invited_count":len(data.user_ids)}
    except Exception as e: _space_error(e)

@app.post('/v1/spaces/{space_id}/speaker-request')
async def request_space_speaker(space_id:str,authorization: str=Header(...)):
    token=authorization.split(' ',1)[1] if authorization.lower().startswith('bearer ') else ''
    if not token: raise HTTPException(401,'Bearer token required')
    uid=await space_auth(token)
    try: return await hub.request_speaker(hub.get(space_id),uid)
    except Exception as e: _space_error(e)

@app.post('/v1/spaces/{space_id}/speaker-grant')
async def grant_space_speaker(space_id:str,data:SpeakerGrant,authorization: str=Header(...)):
    token=authorization.split(' ',1)[1] if authorization.lower().startswith('bearer ') else ''
    if not token: raise HTTPException(401,'Bearer token required')
    uid=await space_auth(token)
    try: return await hub.grant(hub.get(space_id),uid,data.user_id,data.ttl,data.label)
    except Exception as e: _space_error(e)

@app.post('/v1/spaces/{space_id}/speaker-revoke/{user_id}')
async def revoke_space_speaker(space_id:str,user_id:str,authorization: str=Header(...)):
    token=authorization.split(' ',1)[1] if authorization.lower().startswith('bearer ') else ''
    if not token: raise HTTPException(401,'Bearer token required')
    uid=await space_auth(token)
    try: return await hub.revoke(hub.get(space_id),uid,user_id)
    except Exception as e: _space_error(e)

@app.delete('/v1/spaces/{space_id}')
async def close_space(space_id:str,authorization: str=Header(...)):
    token=authorization.split(' ',1)[1] if authorization.lower().startswith('bearer ') else ''
    if not token: raise HTTPException(401,'Bearer token required')
    uid=await space_auth(token)
    try:
        s=hub.get(space_id)
        if uid!=s.owner_id: raise PermissionError('Only the owner can close this Space')
        await hub.broadcast(s,{"type":"space_closed","space_id":space_id})
        for socks in list(s.sockets.values()):
            for ws in list(socks):
                try: await ws.close(code=1000,reason='Space closed')
                except Exception: pass
        hub.spaces.pop(space_id,None)
        return {"status":"closed","space_id":space_id}
    except Exception as e: _space_error(e)

@app.websocket('/spaces/{space_id}/signaling')
async def spaces_signaling(socket:WebSocket,space_id:str,token:str=Query(...,min_length=20)):
    try:
        uid=await gateway.user_id(token); s=hub.get(space_id)
        await hub.connect(s,uid,socket)
        while True:
            msg=await socket.receive_json(); s.last_activity=__import__('time').time(); kind=msg.get('type')
            if kind=='ptt_start':
                if not hub.can_speak(s,uid): await socket.send_json({'type':'error','code':'speaker_permission_required'}); continue
                async with s.lock:
                    active=s.ptt_state.get('active_speaker')
                    if active not in (None,uid):
                        if uid not in s.ptt_state['queue']: s.ptt_state['queue'].append(uid)
                        await socket.send_json({'type':'ptt_queued','position':s.ptt_state['queue'].index(uid)+1})
                    else: s.ptt_state['active_speaker']=uid
                    s.ptt_state['updated_at']=datetime.now(timezone.utc).isoformat()
                await hub.broadcast(s,{'type':'ptt_state','ptt_state':s.ptt_state})
            elif kind=='ptt_stop':
                async with s.lock:
                    if s.ptt_state.get('active_speaker')==uid:
                        queue=s.ptt_state['queue']; s.ptt_state['active_speaker']=queue.pop(0) if queue else None
                    elif uid in s.ptt_state['queue']: s.ptt_state['queue'].remove(uid)
                    s.ptt_state['updated_at']=datetime.now(timezone.utc).isoformat()
                await hub.broadcast(s,{'type':'ptt_state','ptt_state':s.ptt_state})
            elif kind=='key_hello':
                public_jwk=msg.get('public_jwk')
                if not isinstance(public_jwk,dict) or public_jwk.get('kty')!='EC' or public_jwk.get('crv')!='P-256' or not all(isinstance(public_jwk.get(k),str) for k in ('x','y')):
                    await socket.send_json({'type':'error','code':'invalid_ephemeral_public_key'}); continue
                existing=[{'user_id':peer_id,'public_jwk':peer_key} for peer_id,peer_key in s.public_keys.items() if peer_id!=uid]
                s.public_keys[uid]=public_jwk
                for peer in existing:
                    await socket.send_json({'type':'peer_key',**peer})
                await hub.broadcast(s,{'type':'peer_key','user_id':uid,'public_jwk':public_jwk},exclude=uid)
            elif kind=='key_share':
                target=msg.get('to_user_id'); iv=msg.get('iv'); ciphertext=msg.get('ciphertext')
                if target not in s.participants or not isinstance(iv,str) or len(iv)>64 or not isinstance(ciphertext,str) or len(ciphertext)>512:
                    await socket.send_json({'type':'error','code':'invalid_key_share'}); continue
                if uid!=s.owner_id:
                    await socket.send_json({'type':'error','code':'only_host_can_share_room_key'}); continue
                for peer_socket in list(s.sockets.get(target,set())):
                    try: await peer_socket.send_json({'type':'key_share','from_user_id':uid,'iv':iv,'ciphertext':ciphertext})
                    except Exception: pass
            elif kind=='subscribe_speakers':
                ids=msg.get('speaker_ids',[])
                if not isinstance(ids,list) or len(ids)>5000 or any(not isinstance(x,str) for x in ids):
                    await socket.send_json({'type':'error','code':'invalid_subscription'}); continue
                s.subscriptions[uid]=set(ids)
                await socket.send_json({'type':'subscription_updated','speaker_ids':ids})
            elif kind=='ping': await socket.send_json({'type':'pong','server_time':datetime.now(timezone.utc).isoformat(),'timer_position_ms':hub.timer_position(s)})
            else: await socket.send_json({'type':'error','code':'unknown_signaling_event'})
    except WebSocketDisconnect: pass
    except Exception as e:
        try: await socket.close(code=4403 if isinstance(e,PermissionError) else 1011,reason=str(e)[:120])
        except Exception: pass
    finally:
        try:
            if 's' in locals() and 'uid' in locals(): await hub.disconnect(s,uid,socket)
        except Exception: pass

@app.websocket('/spaces/{space_id}/relay')
async def spaces_audio_relay(socket:WebSocket,space_id:str,token:str=Query(...,min_length=20)):
    import json, struct
    try:
        uid=await gateway.user_id(token); s=hub.get(space_id)
        await hub.connect(s,uid,socket,audio=True)
        await socket.send_json({'type':'relay_ready','space_id':space_id,'max_audio_file_bytes':12*1024*1024,'format':'single-encrypted-file'})
        while True:
            message=await socket.receive()
            if message.get('type')=='websocket.disconnect': break
            frame=message.get('bytes')
            if frame is None:
                await socket.send_json({'type':'error','code':'binary_audio_file_required','detail':'Spaces now accepts one encrypted audio file per press-to-talk turn.'}); continue
            try:
                if len(frame)<4: raise ValueError('Audio frame is incomplete')
                header_size=struct.unpack('!I',frame[:4])[0]
                if header_size<2 or header_size>4096 or len(frame)<4+header_size+28: raise ValueError('Audio frame header or encrypted payload is invalid')
                header=json.loads(frame[4:4+header_size].decode('utf-8'))
                if header.get('type')!='audio_file': raise ValueError('Expected one complete audio_file frame')
                result=await hub.audio_file(s,uid,header,frame[4+header_size:])
            except PermissionError as e: await socket.send_json({'type':'error','code':'speaker_permission_required','detail':str(e)}); continue
            except (ValueError,UnicodeDecodeError,json.JSONDecodeError,struct.error) as e: await socket.send_json({'type':'error','code':'invalid_audio_file','detail':str(e)}); continue
            await socket.send_json(result)
    except WebSocketDisconnect: pass
    except Exception as e:
        try: await socket.close(code=4403 if isinstance(e,PermissionError) else 1011,reason=str(e)[:120])
        except Exception: pass
    finally:
        try:
            if 's' in locals() and 'uid' in locals(): await hub.disconnect(s,uid,socket,audio=True)
        except Exception: pass

# BuizHub 1:1 WebRTC signaling only. SDP/ICE is transient; media must remain on the peers.
from collections import defaultdict
_buiz_call_peers: dict[str, dict[str, WebSocket]] = defaultdict(dict)
_buiz_call_started: dict[str, float] = {}
_buiz_call_ended_at: dict[str, float] = {}
_buiz_call_unlimited: set[str] = set()
_BUIS_FREE_CALL_SECONDS = 600

@app.websocket('/buizhub/calls/{transaction_id}')
async def buizhub_peer_call(socket: WebSocket, transaction_id: str, token: str = Query(..., min_length=20)):
    uid = None
    joined = False
    try:
        uid = await gateway.user_id(token)
        members = await gateway.request('GET', 'business_transaction_members', token, params={
            'select': 'user_id,transaction_id', 'transaction_id': f'eq.{transaction_id}', 'user_id': f'eq.{uid}'
        })
        if not members:
            await socket.close(code=4403, reason='Only transaction participants can join this business call')
            return
        peers = _buiz_call_peers[transaction_id]
        loop_now = asyncio.get_running_loop().time()
        ended_at = _buiz_call_ended_at.get(transaction_id)
        if not peers and ended_at is not None and loop_now - ended_at > 300:
            _buiz_call_started.pop(transaction_id, None)
            _buiz_call_ended_at.pop(transaction_id, None)
            _buiz_call_unlimited.discard(transaction_id)
        # Premium Cam-Room access is an explicit server-managed entitlement.
        entitlement_rows = await gateway.request('GET', 'access_entitlements', token, params={
            'select': 'id', 'user_id': f'eq.{uid}', 'entitlement': 'eq.business_cam_room_plus',
            'status': 'eq.active', 'starts_at': f'lte.{datetime.now(timezone.utc).isoformat()}',
            'expires_at': f'gt.{datetime.now(timezone.utc).isoformat()}', 'limit': '1'
        })
        if entitlement_rows:
            _buiz_call_unlimited.add(transaction_id)
        if transaction_id not in _buiz_call_started:
            _buiz_call_started[transaction_id] = asyncio.get_running_loop().time()
        elapsed = asyncio.get_running_loop().time() - _buiz_call_started[transaction_id]
        if transaction_id not in _buiz_call_unlimited and elapsed >= _BUIS_FREE_CALL_SECONDS:
            await socket.close(code=4408, reason='Free Cam-Room limit reached (10 minutes)')
            return
        if uid in peers:
            await socket.close(code=4409, reason='This user already has an active call connection')
            return
        if len(peers) >= 2:
            await socket.close(code=4403, reason='Business video calls are one-to-one')
            return
        await socket.accept()
        existing_peers = list(peers.items())
        peers[uid] = socket
        joined = True
        for other_id, other in existing_peers:
            await other.send_json({'type': 'peer-joined', 'from': uid})
            await socket.send_json({'type': 'peer-present', 'from': other_id})
        while True:
            if transaction_id in _buiz_call_unlimited:
                packet = await socket.receive_json()
            else:
                remaining = max(0.0, _BUIS_FREE_CALL_SECONDS - (asyncio.get_running_loop().time() - _buiz_call_started[transaction_id]))
                if remaining <= 0:
                    for active_socket in list(peers.values()):
                        try:
                            await active_socket.send_json({'type': 'error', 'code': 'cam_room_time_limit', 'message': 'The free Cam-Room session has reached its 10-minute limit.'})
                            await active_socket.close(code=4408, reason='Free Cam-Room limit reached (10 minutes)')
                        except Exception:
                            pass
                    break
                try:
                    packet = await asyncio.wait_for(socket.receive_json(), timeout=remaining)
                except asyncio.TimeoutError:
                    for active_socket in list(peers.values()):
                        try:
                            await active_socket.send_json({'type': 'error', 'code': 'cam_room_time_limit', 'message': 'The free Cam-Room session has reached its 10-minute limit.'})
                            await active_socket.close(code=4408, reason='Free Cam-Room limit reached (10 minutes)')
                        except Exception:
                            pass
                    break
            kind = packet.get('type')
            if kind not in {'offer', 'answer', 'ice'}:
                await socket.send_json({'type': 'error', 'message': 'Unsupported signaling packet'})
                continue
            # Signaling payload is forwarded in memory only; no media packets are accepted here.
            for other_id, other in list(peers.items()):
                if other_id != uid:
                    await other.send_json({**packet, 'from': uid})
    except WebSocketDisconnect:
        pass
    except Exception:
        try:
            await socket.close(code=1011, reason='Business call signaling error')
        except Exception:
            pass
    finally:
        if uid:
            peers = _buiz_call_peers.get(transaction_id, {})
            peers.pop(uid, None)
            for other in list(peers.values()):
                try:
                    await other.send_json({'type': 'peer-left'})
                except Exception:
                    pass
            if not peers:
                _buiz_call_peers.pop(transaction_id, None)

