from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Query, Header, HTTPException
from datetime import datetime, timezone
from fastapi.middleware.cors import CORSMiddleware
from .config import settings
from .supabase_gateway import gateway
from .relay import relay
from .api import router
from .auth import router as auth_router

app=FastAPI(title='Frexpress² Backend API',version='1.1.0',description='V1 social backend: identity, relationships, chats, text Stories, text Posts, channels and communities.')
app.add_middleware(CORSMiddleware,allow_origins=settings.origins,allow_credentials=True,allow_methods=['GET','POST','PATCH','PUT','DELETE','OPTIONS'],allow_headers=['Authorization','Content-Type'])
app.include_router(router)
app.include_router(auth_router)
@app.get('/health')
async def health(): return {'status':'ok','service':'frexpress-v1.1','message_persistence':False,'relay_mode':'in-memory'}
@app.websocket('/relay/chats/{chat_id}')
async def chat_relay(socket:WebSocket,chat_id:str,token:str=Query(...,min_length=20)):
    try:
        uid=await gateway.user_id(token)
        if not await gateway.is_chat_member(token,chat_id,uid):
            await socket.close(code=4403,reason='Not a chat member'); return
        await relay.connect(chat_id,socket)
        anonymous_enabled=await gateway.chat_anonymous_enabled(token,chat_id)
        await socket.send_json({'type':'ready','chat_id':chat_id,'anonymous_enabled':anonymous_enabled})
        while True:
            raw=await socket.receive_text()
            # Re-read the group switch so an admin change takes effect for already-connected members.
            anonymous_enabled=await gateway.chat_anonymous_enabled(token,chat_id)
            await relay.publish(chat_id,socket,raw,uid,anonymous_enabled)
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
    designated_speakers: list[str] = Field(default_factory=list, max_length=100)
    host_start_at: str | None = None

class SpeakerGrant(BaseModel):
    user_id: str
    ttl: int = Field(default=300, ge=5, le=3600)
    label: str = Field(default='Temp speaker', min_length=1, max_length=40)

class SpaceInvite(BaseModel): user_ids: list[str] = Field(min_length=1, max_length=500)

async def space_auth(token: str): return await gateway.user_id(token)

def _space_error(exc: Exception):
    from fastapi import HTTPException
    if isinstance(exc, KeyError): raise HTTPException(404, str(exc))
    if isinstance(exc, PermissionError): raise HTTPException(403, str(exc))
    if isinstance(exc, ValueError): raise HTTPException(400, str(exc))
    raise exc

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
    return [{"space_id":s.id,"owner_id":s.owner_id,"room_type":s.room_type,"title":s.title,"created_at":s.created_at,"participants_count":len(s.participants)} for s in list(hub.spaces.values()) if s.is_public and s.room_type!='private']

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
            msg=await socket.receive_json(); kind=msg.get('type')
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
            elif kind=='subscribe_speakers':
                ids=msg.get('speaker_ids',[])
                if not isinstance(ids,list) or len(ids)>500 or any(not isinstance(x,str) for x in ids):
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
    try:
        uid=await gateway.user_id(token); s=hub.get(space_id)
        await hub.connect(s,uid,socket)
        await socket.send_json({'type':'relay_ready','space_id':space_id,'max_unit_bytes':256*1024})
        while True:
            packet=await socket.receive_json()
            if packet.get('type')!='audio_unit':
                await socket.send_json({'type':'error','code':'audio_unit_required'}); continue
            try: result=await hub.audio_unit(s,uid,packet)
            except PermissionError as e: await socket.send_json({'type':'error','code':'speaker_permission_required','detail':str(e)}); continue
            except ValueError as e: await socket.send_json({'type':'error','code':'invalid_audio_unit','detail':str(e)}); continue
            await socket.send_json(result)
    except WebSocketDisconnect: pass
    except Exception as e:
        try: await socket.close(code=4403 if isinstance(e,PermissionError) else 1011,reason=str(e)[:120])
        except Exception: pass
    finally:
        try:
            if 's' in locals() and 'uid' in locals(): await hub.disconnect(s,uid,socket)
        except Exception: pass
