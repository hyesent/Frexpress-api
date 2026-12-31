"""Ephemeral Frexpress Spaces state and opaque complete-recording relay.

No database, disk, or server-side transcript/audio persistence is used here.
"""
from __future__ import annotations
import asyncio, time, uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Any
from fastapi import WebSocket

ROOM_TYPES = {"private", "open", "public", "multi_speaker"}
MAX_AUDIO_FILE_BYTES = 12 * 1024 * 1024
MAX_DURATION_MS = 120_000
MAX_SPACE_PARTICIPANTS = 5000
DEPARTURE_GRACE_SECONDS = 300

@dataclass
class Participant:
    user_id: str
    joined_at: str
    role: str = "audience"
    temp_expires: float | None = None
    temp_label: str | None = None

@dataclass
class Space:
    id: str
    owner_id: str
    room_type: str
    title: str
    is_public: bool
    created_at: str
    host_start_at: str
    invited_ids: set[str] = field(default_factory=set)
    designated_speakers: set[str] = field(default_factory=set)
    participants: dict[str, Participant] = field(default_factory=dict)
    requests: dict[str, str] = field(default_factory=dict)
    sockets: dict[str, set[WebSocket]] = field(default_factory=dict)  # signaling sockets only
    audio_sockets: dict[str, set[WebSocket]] = field(default_factory=dict)
    subscriptions: dict[str, set[str]] = field(default_factory=dict)
    public_keys: dict[str, dict[str, Any]] = field(default_factory=dict)
    seen_audio_files: dict[str, float] = field(default_factory=dict)
    last_audio_seq: dict[str, int] = field(default_factory=dict)
    ptt_state: dict[str, Any] = field(default_factory=lambda: {"active_speaker": None, "queue": [], "grants": [], "updated_at": None})
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    last_activity: float = field(default_factory=time.time)
    pending_departures: dict[str, asyncio.Task] = field(default_factory=dict)
    reconnecting_ids: set[str] = field(default_factory=set)
    closed: bool = False
    recurring_id: str | None = None
    scheduled_end_at: str | None = None

class SpacesHub:
    def __init__(self):
        self.spaces: dict[str, Space] = {}
        self.scheduled_end_tasks: dict[str, asyncio.Task] = {}

    def _expire(self, s: Space):
        now = time.time()
        expired=[]
        for uid,p in s.participants.items():
            if p.temp_expires and p.temp_expires <= now:
                p.temp_expires=None; p.temp_label=None
                if p.role == "temp_speaker": p.role="audience"
                expired.append(uid)
        if expired:
            s.ptt_state["grants"]=[g for g in s.ptt_state["grants"] if g["speaker_id"] not in expired]
            s.ptt_state["queue"]=[uid for uid in s.ptt_state["queue"] if uid not in expired]
            if s.ptt_state["active_speaker"] in expired:
                s.ptt_state["active_speaker"]=s.ptt_state["queue"].pop(0) if s.ptt_state["queue"] else None
            s.ptt_state["updated_at"]=datetime.now(timezone.utc).isoformat()

    def prune_idle(self, idle_seconds: int = 1800):
        # Do not silently delete a room just because its sockets are temporarily
        # absent. Departure lifecycle is governed by the five-minute grace task.
        now=time.time()
        for sid,s in list(self.spaces.items()):
            if s.closed or (not s.scheduled_end_at and not s.participants and not s.pending_departures and now-s.last_activity>idle_seconds):
                self.spaces.pop(sid,None)

    def schedule_end(self, s: Space, end_at: datetime):
        old=self.scheduled_end_tasks.pop(s.id,None)
        if old: old.cancel()
        async def close_at_time():
            try:
                delay=max(0,(end_at.astimezone(timezone.utc)-datetime.now(timezone.utc)).total_seconds())
                await asyncio.sleep(delay)
                await self._finish_room(s, "scheduled_end")
            except asyncio.CancelledError: return
        self.scheduled_end_tasks[s.id]=asyncio.create_task(close_at_time())

    async def _finish_room(self, s: Space, reason: str):
        if s.closed: return
        s.closed=True
        task=self.scheduled_end_tasks.pop(s.id,None)
        if task and task is not asyncio.current_task(): task.cancel()
        for pending in list(s.pending_departures.values()):
            if pending is not asyncio.current_task(): pending.cancel()
        s.pending_departures.clear()
        await self.broadcast(s, {"type":"space_closed", "space_id":s.id, "reason":reason})
        for target in (s.sockets, s.audio_sockets):
            for sockets in list(target.values()):
                for ws in list(sockets):
                    try: await ws.close(code=1000, reason="Space ended")
                    except Exception: pass
        self.spaces.pop(s.id, None)

    async def _finalize_departure(self, s: Space, uid: str):
        try:
            await asyncio.sleep(DEPARTURE_GRACE_SECONDS)
            async with s.lock:
                if s.closed or s.sockets.get(uid): return
                s.participants.pop(uid, None)
                s.public_keys.pop(uid, None)
                s.subscriptions.pop(uid, None)
                s.requests.pop(uid, None)
                s.audio_sockets.pop(uid, None)
                s.pending_departures.pop(uid, None)
                s.reconnecting_ids.discard(uid)
                remaining = set(s.participants)
                connected = {pid for pid in remaining if s.sockets.get(pid)}
                if s.recurring_id:
                    # A scheduled venue remains joinable through its published
                    # window even when nobody is currently inside.
                    should_close = False
                elif s.room_type == "private":
                    should_close = uid == s.owner_id
                elif s.room_type in ("public", "multi_speaker"):
                    # Host departure is survivable only while another authorised
                    # speaker remains connected. The host still counts if present.
                    should_close = not any(self.can_speak(s, pid) for pid in connected)
                else:  # Open Spaces live while at least one participant remains.
                    should_close = not bool(connected)
                s.last_activity=time.time()
            await self.broadcast(s, {"type":"participant_left", "user_id":uid, "participants_count":len(s.participants)})
            if should_close:
                await self._finish_room(s, "host_left" if uid == s.owner_id else "empty")
        except asyncio.CancelledError:
            return

    def _schedule_departure(self, s: Space, uid: str):
        old=s.pending_departures.pop(uid, None)
        if old: old.cancel()
        s.pending_departures[uid]=asyncio.create_task(self._finalize_departure(s,uid))

    def get(self, space_id: str) -> Space:
        self.prune_idle()
        s=self.spaces.get(space_id)
        if not s: raise KeyError("Space not found or no longer active")
        if s.scheduled_end_at:
            end=datetime.fromisoformat(s.scheduled_end_at.replace('Z','+00:00'))
            if datetime.now(timezone.utc) >= end.astimezone(timezone.utc):
                try: asyncio.get_running_loop().create_task(self._finish_room(s, "scheduled_end"))
                except RuntimeError: pass
                raise KeyError("This scheduled Space session has ended")
        s.last_activity=time.time(); self._expire(s); return s

    def can_speak(self,s:Space,uid:str)->bool:
        self._expire(s); p=s.participants.get(uid)
        if not p: return False
        if s.room_type in ("private","open"): return True
        if s.room_type=="public": return uid==s.owner_id or p.role=="temp_speaker"
        return uid==s.owner_id or uid in s.designated_speakers or p.role=="temp_speaker"

    async def create(self,uid:str,room_type:str,title:str,is_public:bool,invited:list[str],speakers:list[str],host_start_at:str|None,space_id:str|None=None):
        self.prune_idle()
        if room_type not in ROOM_TYPES: raise ValueError("Unsupported room type")
        if room_type=="private": is_public=False
        if room_type=="public": is_public=True
        now=datetime.now(timezone.utc)
        anchor=host_start_at or now.isoformat()
        # Require a parseable absolute timestamp; preserve the supplied UTC offset.
        try: datetime.fromisoformat(anchor.replace('Z','+00:00'))
        except ValueError: raise ValueError("host_start_at must be an ISO-8601 timestamp")
        sid=space_id or str(uuid.uuid4()); s=Space(sid,uid,room_type,title,is_public,now.isoformat(),anchor,set(invited),set(speakers))
        s.participants[uid]=Participant(uid,now.isoformat(),"owner")
        for x in speakers:
            if x!=uid and room_type=="multi_speaker": s.designated_speakers.add(x)
        s.ptt_state["updated_at"]=now.isoformat(); self.spaces[sid]=s
        return self.snapshot(s,uid)

    def snapshot(self,s:Space,uid:str):
        self._expire(s)
        return {"space_id":s.id,"owner_id":s.owner_id,"room_type":s.room_type,"title":s.title,"is_public":s.is_public,
          "lifecycle":"host_dependent" if s.room_type=="private" else ("speaker_dependent" if s.room_type in ("public","multi_speaker") else "participant_dependent"),
          "reconnect_grace_seconds":300,"owner_present":bool(s.sockets.get(s.owner_id)),"reconnecting_ids":list(s.reconnecting_ids),
          "created_at":s.created_at,"host_start_at":s.host_start_at,"room_timer_position_ms":self.timer_position(s),
          "role":s.participants[uid].role if uid in s.participants else None,
          "can_speak":self.can_speak(s,uid),"participants":[{"user_id":p.user_id,"role":p.role,"temp_label":p.temp_label} for p in s.participants.values()],
          "speaker_requests":[{"user_id":x,"requested_at":t} for x,t in s.requests.items()] if uid==s.owner_id else [],
          "ptt_state":s.ptt_state}

    def timer_position(self,s:Space)->int:
        anchor=datetime.fromisoformat(s.host_start_at.replace('Z','+00:00'))
        return max(0,int((datetime.now(timezone.utc)-anchor.astimezone(timezone.utc)).total_seconds()*1000))

    async def broadcast(self,s:Space,event:dict[str,Any],exclude:str|None=None):
        s.last_activity=time.time()
        dead=[]
        for uid,socks in list(s.sockets.items()):
            if uid==exclude: continue
            for ws in list(socks):
                try: await ws.send_json(event)
                except Exception: dead.append((uid,ws))
        for uid,ws in dead: await self.disconnect(s,uid,ws)

    async def connect(self,s:Space,uid:str,ws:WebSocket,audio:bool=False):
        await ws.accept()
        s.last_activity=time.time()
        async with s.lock:
            if uid not in s.participants: raise PermissionError("Join the Space before opening its socket")
            if not audio:
                pending=s.pending_departures.pop(uid,None)
                if pending: pending.cancel()
                was_reconnecting=uid in s.reconnecting_ids
                s.reconnecting_ids.discard(uid)
            else: was_reconnecting=False
            target=s.audio_sockets if audio else s.sockets
            target.setdefault(uid,set()).add(ws)
        if not audio:
            await ws.send_json({"type":"space_state","space":self.snapshot(s,uid)})
            await self.broadcast(s,{"type":"participant_joined","user_id":uid},exclude=uid)
            if was_reconnecting:
                await self.broadcast(s,{"type":"participant_reconnected","user_id":uid,"owner_present":uid==s.owner_id})

    async def disconnect(self,s:Space,uid:str,ws:WebSocket,audio:bool=False):
        changed=False
        async with s.lock:
            target=s.audio_sockets if audio else s.sockets
            target.get(uid,set()).discard(ws)
            if not target.get(uid): target.pop(uid,None)
            if not audio and not s.sockets.get(uid) and not s.closed:
                self._schedule_departure(s,uid)
                s.reconnecting_ids.add(uid)
                if s.ptt_state.get("active_speaker")==uid:
                    s.ptt_state["active_speaker"]=s.ptt_state["queue"].pop(0) if s.ptt_state["queue"] else None
                    changed=True
                if uid in s.ptt_state["queue"]:
                    s.ptt_state["queue"].remove(uid); changed=True
            s.last_activity=time.time()
            if changed: s.ptt_state["updated_at"]=datetime.now(timezone.utc).isoformat()
        if changed: await self.broadcast(s,{"type":"ptt_state","ptt_state":s.ptt_state})
        if not audio and not s.closed and not s.sockets.get(uid):
            await self.broadcast(s,{"type":"participant_reconnecting","user_id":uid,"grace_seconds":DEPARTURE_GRACE_SECONDS,"owner_present":bool(s.sockets.get(s.owner_id))})

    async def join(self,s:Space,uid:str):
        if uid not in s.participants:
            if len(s.participants) >= MAX_SPACE_PARTICIPANTS: raise ValueError("This Space has reached its participant capacity")
            if s.room_type=="private" and uid not in s.invited_ids and uid!=s.owner_id: raise PermissionError("Private Space is invite-only")
            now=datetime.now(timezone.utc).isoformat(); role="owner" if uid==s.owner_id else ("designated_speaker" if uid in s.designated_speakers else "audience")
            s.participants[uid]=Participant(uid,now,role)
            await self.broadcast(s,{"type":"participant_joined","user_id":uid,"role":role})
        return self.snapshot(s,uid)

    async def request_speaker(self,s:Space,uid:str):
        if uid not in s.participants: raise PermissionError("Not a participant")
        if s.room_type not in ("public","multi_speaker"): raise ValueError("Speaker requests are only used in Public and Multi-Speaker Spaces")
        if self.can_speak(s,uid): raise ValueError("You already have speaking permission")
        s.requests[uid]=datetime.now(timezone.utc).isoformat()
        await self.broadcast(s,{"type":"speaker_request","user_id":uid,"requested_at":s.requests[uid]})
        return {"status":"pending","user_id":uid}

    async def grant(self,s:Space,actor:str,target:str,ttl:int,label:str):
        if actor!=s.owner_id: raise PermissionError("Only the owner/host can grant speakers")
        if target not in s.participants: raise ValueError("Target must join the Space first")
        if not 5<=ttl<=3600: raise ValueError("Temporary speaker duration must be 5–3600 seconds")
        p=s.participants[target]; p.role="temp_speaker"; p.temp_expires=time.time()+ttl; p.temp_label=label or "Temp speaker"
        s.requests.pop(target,None)
        grant={"speaker_id":target,"expires_at":datetime.fromtimestamp(p.temp_expires,timezone.utc).isoformat(),"label":p.temp_label}
        s.ptt_state["grants"]=[g for g in s.ptt_state["grants"] if g["speaker_id"]!=target]+[grant]
        s.ptt_state["updated_at"]=datetime.now(timezone.utc).isoformat()
        await self.broadcast(s,{"type":"speaker_granted",**grant,"ptt_state":s.ptt_state})
        return grant

    async def revoke(self,s:Space,actor:str,target:str):
        if actor!=s.owner_id: raise PermissionError("Only the owner/host can revoke speakers")
        p=s.participants.get(target)
        if not p: raise ValueError("Target is not a participant")
        p.role="audience"; p.temp_expires=None; p.temp_label=None; s.requests.pop(target,None)
        s.ptt_state["grants"]=[g for g in s.ptt_state["grants"] if g["speaker_id"]!=target]
        if s.ptt_state["active_speaker"]==target: s.ptt_state["active_speaker"]=None
        s.ptt_state["updated_at"]=datetime.now(timezone.utc).isoformat()
        await self.broadcast(s,{"type":"speaker_revoked","user_id":target,"ptt_state":s.ptt_state})
        return {"status":"revoked","user_id":target}

    async def audio_file(self,s:Space,uid:str,header:dict[str,Any],encrypted_file:bytes):
        """Fan out one complete, opaque encrypted recording for a single PTT turn."""
        s.last_activity=time.time()
        if not self.can_speak(s,uid): raise PermissionError("Speaking permission is not active")
        if s.ptt_state.get("active_speaker") != uid: raise PermissionError("Press-to-talk must be active before sending an audio file")
        required={"file_id","room_timer_position","seq","timestamp","duration_ms","codec"}
        if not required.issubset(header): raise ValueError("Audio file is missing required header fields")
        file_id=str(header["file_id"])
        try: uuid.UUID(file_id)
        except Exception: raise ValueError("file_id must be a UUID")
        now=time.monotonic()
        if s.seen_audio_files.get(file_id,0)>now:
            return {"type":"audio_ack","file_id":file_id,"duplicate":True,"forwarded_to":0}
        pos=header["room_timer_position"]; seq=header["seq"]; duration=header["duration_ms"]
        if not isinstance(pos,int) or pos<0 or pos>2**53: raise ValueError("Invalid room_timer_position")
        if not isinstance(seq,int) or seq<0: raise ValueError("Invalid sequence number")
        if seq <= s.last_audio_seq.get(uid,-1): raise ValueError("Audio sequence must increase monotonically for each speaker")
        if not isinstance(duration,int) or not 1<=duration<=MAX_DURATION_MS: raise ValueError("Invalid duration_ms")
        codec=header["codec"]
        if not isinstance(codec,str) or len(codec)>64: raise ValueError("Invalid codec")
        if not encrypted_file or len(encrypted_file)>MAX_AUDIO_FILE_BYTES: raise ValueError("Encrypted audio file exceeds 12 MiB limit")
        # Binary frame: uint32 header length + UTF-8 JSON header + IV + AES-GCM ciphertext.
        import json, struct
        safe_header={"type":"audio_file","space_id":s.id,"speaker_id":uid,"file_id":file_id,
                     "room_timer_position":pos,"seq":seq,"timestamp":str(header["timestamp"]),
                     "duration_ms":duration,"codec":codec}
        encoded=json.dumps(safe_header,separators=(",",":" )).encode("utf-8")
        frame=struct.pack("!I",len(encoded))+encoded+encrypted_file
        s.last_audio_seq[uid]=seq
        s.seen_audio_files={key:expiry for key,expiry in s.seen_audio_files.items() if expiry>now}
        s.seen_audio_files[file_id]=now+120
        if len(s.seen_audio_files)>5000:
            for key in list(s.seen_audio_files)[:1000]: s.seen_audio_files.pop(key,None)
        recipients=[]
        for rid,socks in s.audio_sockets.items():
            if rid==uid: continue
            wanted=s.subscriptions.get(rid)
            if wanted is None or uid in wanted: recipients.extend(socks)
        async def deliver(ws):
            try: await asyncio.wait_for(ws.send_bytes(frame),timeout=8.0); return True
            except Exception: return False
        results=[]
        for offset in range(0,len(recipients),100):
            results.extend(await asyncio.gather(*(deliver(ws) for ws in recipients[offset:offset+100])))
        return {"type":"audio_ack","file_id":file_id,"forwarded_to":sum(1 for ok in results if ok),"bytes":len(encrypted_file)}


hub=SpacesHub()
