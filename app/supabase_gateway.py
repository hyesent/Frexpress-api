"""User-scoped Supabase REST gateway. All ordinary writes retain caller JWT/RLS."""
import httpx
import jwt
import logging
from fastapi import HTTPException
from .config import settings

logger = logging.getLogger(__name__)

class SupabaseGateway:
    def __init__(self): self.base = settings.supabase_url.rstrip("/")
    def headers(self, jwt: str, prefer: str | None = None):
        h={"apikey":settings.supabase_anon_key,"Authorization":f"Bearer {jwt}","Accept":"application/json","Content-Type":"application/json"}
        if prefer: h["Prefer"]=prefer
        return h
    async def request(self, method: str, table: str, jwt: str, *, params=None, body=None, headers=None):
        async with httpx.AsyncClient(timeout=20) as c:
            r=await c.request(method,f"{self.base}/rest/v1/{table}",params=params,json=body,headers={**self.headers(jwt, "return=representation"),**(headers or {})})
        if r.status_code >= 400:
            try: detail=r.json().get("message") or r.json().get("details") or r.text
            except Exception: detail=r.text
            raise HTTPException(status_code=409 if r.status_code==409 else (403 if r.status_code==403 else 400),detail=detail)
        if not r.content: return None
        try: return r.json()
        except ValueError: return None

    async def service_request(self,method,table,*,params=None,body=None):
        headers={"apikey":settings.supabase_service_role_key,"Authorization":f"Bearer {settings.supabase_service_role_key}","Content-Type":"application/json","Prefer":"return=representation"}
        async with httpx.AsyncClient(timeout=20) as c:
            r=await c.request(method,f"{self.base}/rest/v1/{table}",params=params,json=body,headers=headers)
        if r.status_code>=400: raise HTTPException(503,"The secure verification service is temporarily unavailable")
        return r.json() if r.content else None
    async def rpc(self, fn: str, jwt: str, body: dict):
        async with httpx.AsyncClient(timeout=20) as c:
            r=await c.post(f"{self.base}/rest/v1/rpc/{fn}",json=body,headers=self.headers(jwt))
        if r.status_code>=400: raise HTTPException(status_code=400,detail=r.text)
        return r.json() if r.content else None
    async def service_rpc(self, fn: str, body: dict):
        headers={"apikey":settings.supabase_service_role_key,"Authorization":f"Bearer {settings.supabase_service_role_key}","Content-Type":"application/json"}
        async with httpx.AsyncClient(timeout=20) as c:
            r=await c.post(f"{self.base}/rest/v1/rpc/{fn}",json=body,headers=headers)
        if r.status_code>=400:
            # PostgREST error metadata helps distinguish a missing migration, FK mismatch,
            # permission failure, or RPC signature mismatch. Never log request headers,
            # service-role credentials, or message ciphertext.
            try:
                payload = r.json()
                diagnostic = {key: payload.get(key) for key in ("code", "message", "details", "hint") if payload.get(key)}
            except Exception:
                diagnostic = {"response": (r.text or "")[:500]}
            logger.error("Supabase service RPC failed: function=%s status=%s diagnostic=%s", fn, r.status_code, diagnostic)
            if fn in {"reserve_chat_media_download", "finish_chat_media_download", "abort_chat_media_download"}:
                safe_messages={
                    "Media is unavailable",
                    "Media has expired",
                    "Not a chat member",
                    "This account is not an intended media recipient",
                    "Media download limit has been reached",
                    "A download is already in progress",
                    "Download authorization expired",
                }
                message=diagnostic.get("message")
                if message in safe_messages:
                    raise HTTPException(409,message)
            raise HTTPException(503,"Secure media authorization could not be completed")
        return r.json() if r.content else None

    async def user_id(self,jwt_token:str)->str:
        try:
            claims=jwt.decode(jwt_token, settings.supabase_jwt_secret, algorithms=["HS256"], audience="authenticated", options={"require":["sub","exp","iat"]})
            uid=claims.get("sub"); jti=claims.get("jti")
            if not uid or not jti: raise ValueError("missing identity")
            headers={"apikey":settings.supabase_service_role_key,"Authorization":f"Bearer {settings.supabase_service_role_key}"}
            async with httpx.AsyncClient(timeout=8) as c:
                r=await c.get(f"{self.base}/rest/v1/auth_sessions",params={"select":"jti","jti":f"eq.{jti}","account_id":f"eq.{uid}","revoked_at":"is.null","expires_at":f"gt.{__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()}","limit":"1"},headers=headers)
            if r.status_code!=200 or not r.json(): raise ValueError("session revoked or missing")
            return uid
        except Exception:
            raise HTTPException(status_code=401,detail="Invalid or expired Frexpress session")
    async def is_chat_member(self,jwt,chat_id,user_id):
        rows=await self.request("GET","chat_members",jwt,params={"select":"user_id","chat_id":f"eq.{chat_id}","user_id":f"eq.{user_id}","limit":"1"})
        return bool(rows)
    async def chat_kind(self,jwt,chat_id):
        rows=await self.request("GET","chats",jwt,params={"select":"kind,allow_anonymous_messages","id":f"eq.{chat_id}","limit":"1"})
        return rows[0] if rows else None
    async def chat_anonymous_enabled(self,jwt,chat_id):
        row=await self.chat_kind(jwt,chat_id)
        return bool(row and row.get("kind")=="group" and row.get("allow_anonymous_messages"))
    async def chat_member_ids(self,jwt,chat_id):
        rows=await self.request("GET","chat_members",jwt,params={"select":"user_id","chat_id":f"eq.{chat_id}"})
        return [x["user_id"] for x in rows]

    async def chat_blocked_member_ids(self,jwt,chat_id,user_id):
        members=await self.chat_member_ids(jwt,chat_id)
        rows=await self.request("GET","relationship_blocks",jwt,params={"select":"actor_id,target_id,kind","or":f"(actor_id.eq.{user_id},target_id.eq.{user_id})"})
        blocked=set()
        for row in rows:
            if row.get('actor_id')==user_id: blocked.add(row.get('target_id'))
            elif row.get('target_id')==user_id: blocked.add(row.get('actor_id'))
        return blocked.intersection(set(members)-{user_id})

    async def attach_device_to_session(self,jwt_token,device_pk):
        claims=jwt.decode(jwt_token,settings.supabase_jwt_secret,algorithms=["HS256"],audience="authenticated",options={"require":["sub","jti","exp","iat"]})
        headers={"apikey":settings.supabase_service_role_key,"Authorization":f"Bearer {settings.supabase_service_role_key}","Content-Type":"application/json","Prefer":"return=representation"}
        async with httpx.AsyncClient(timeout=10) as c:
            r=await c.patch(f"{self.base}/rest/v1/auth_sessions",params={"jti":f"eq.{claims['jti']}","account_id":f"eq.{claims['sub']}","revoked_at":"is.null"},json={"device_id":device_pk},headers=headers)
        if r.status_code>=400: raise HTTPException(503,"Could not link this device to its active session")

    async def revoke_device_sessions(self,device_pk,user_id):
        headers={"apikey":settings.supabase_service_role_key,"Authorization":f"Bearer {settings.supabase_service_role_key}","Content-Type":"application/json","Prefer":"return=minimal"}
        async with httpx.AsyncClient(timeout=10) as c:
            r=await c.patch(f"{self.base}/rest/v1/auth_sessions",params={"device_id":f"eq.{device_pk}","account_id":f"eq.{user_id}","revoked_at":"is.null"},json={"revoked_at":__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()},headers=headers)
        if r.status_code>=400: raise HTTPException(503,"Device was revoked but its active sessions could not be invalidated")

gateway=SupabaseGateway()
