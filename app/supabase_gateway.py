"""User-scoped Supabase REST gateway. All ordinary writes retain caller JWT/RLS."""
import httpx
import jwt
import uuid
from fastapi import HTTPException
from .config import settings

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
    async def rpc(self, fn: str, jwt: str, body: dict):
        async with httpx.AsyncClient(timeout=20) as c:
            r=await c.post(f"{self.base}/rest/v1/rpc/{fn}",json=body,headers=self.headers(jwt))
        if r.status_code>=400: raise HTTPException(status_code=400,detail=r.text)
        return r.json() if r.content else None
    async def user_id(self,jwt_token:str)->str:
        try:
            claims=jwt.decode(jwt_token, settings.supabase_jwt_secret, algorithms=["HS256"], audience="authenticated", options={"require":["sub","exp","iat"]})
            uid=claims.get("sub"); jti=claims.get("jti")
            if not uid or not jti or claims.get("role") != "authenticated": raise ValueError("missing authenticated identity")
            uuid.UUID(str(uid))
            uuid.UUID(str(jti))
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
    async def chat_anonymous_enabled(self,jwt,chat_id):
        rows=await self.request("GET","chats",jwt,params={"select":"kind,allow_anonymous_messages","id":f"eq.{chat_id}","limit":"1"})
        return bool(rows and rows[0].get("kind")=="group" and rows[0].get("allow_anonymous_messages"))
    async def chat_member_ids(self,jwt,chat_id):
        rows=await self.request("GET","chat_members",jwt,params={"select":"user_id","chat_id":f"eq.{chat_id}"})
        return [x["user_id"] for x in rows]

gateway=SupabaseGateway()
