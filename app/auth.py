"""Frexpress-owned password + security-question authentication (no Supabase Auth/OTP)."""
from datetime import datetime, timedelta, timezone
import hashlib, hmac, re, secrets, uuid
import jwt
import phonenumbers
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator
from .config import settings
import httpx

router = APIRouter(prefix='/v1/auth', tags=['authentication'])
QUESTIONS = {
 'first_school':'What was the name of your first school?',
 'childhood_friend':'What was the first name of your childhood best friend?',
 'first_pet':'What was the name of your first pet?',
 'birth_city':'In what city were you born?',
 'favourite_teacher':'What was the surname of a favourite teacher?',
 'memorable_place':'What was the name of a memorable place from your childhood?',
 'favourite_food':'What was your favourite food as a child?',
 'parent_middle':'What is your mother’s middle name?'
}
def _hash(value: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(value.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()
    return f'{salt}${digest}'
def _verify(value: str, encoded: str) -> bool:
    try:
        salt, expected = encoded.split('$',1)
        actual = hashlib.scrypt(value.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()
        return hmac.compare_digest(actual, expected)
    except Exception: return False
def _norm_answer(v: str) -> str: return ' '.join(v.casefold().strip().split())
def _phone(raw: str, country: str) -> str:
    try:
        parsed = phonenumbers.parse(raw, country.upper())
        if not phonenumbers.is_valid_number(parsed): raise ValueError()
        region=phonenumbers.region_code_for_number(parsed)
        if region and region not in {country.upper(), '001'}: raise ValueError()
        return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
    except Exception: raise HTTPException(422, 'Enter a valid phone number for the selected country.')
async def _issue_session(uid: str) -> str:
    now=datetime.now(timezone.utc); expires=now+timedelta(days=30); jti=str(uuid.uuid4())
    token=jwt.encode({'sub':uid,'jti':jti,'role':'authenticated','aud':'authenticated','iat':int(now.timestamp()),'exp':int(expires.timestamp())}, settings.supabase_jwt_secret, algorithm='HS256')
    await _rest('POST','auth_sessions',body={'jti':jti,'account_id':uid,'expires_at':expires.isoformat()})
    return token
async def _rest(method: str, table: str, *, params=None, body=None):
    if not settings.supabase_service_role_key or not settings.supabase_jwt_secret:
        raise HTTPException(503, 'Custom authentication is not configured on the backend.')
    headers={'apikey':settings.supabase_service_role_key,'Authorization':f'Bearer {settings.supabase_service_role_key}','Content-Type':'application/json','Prefer':'return=representation'}
    async with httpx.AsyncClient(timeout=20) as c:
        r=await c.request(method,f"{settings.supabase_url.rstrip('/')}/rest/v1/{table}",params=params,json=body,headers=headers)
    if r.status_code>=400:
        detail='Account operation failed'
        try: detail=r.json().get('message') or detail
        except Exception: pass
        raise HTTPException(409 if r.status_code==409 else 400,detail)
    return r.json() if r.content else None
class SecurityAnswer(BaseModel): question: str; answer: str=Field(min_length=2,max_length=200)
class Register(BaseModel):
    phone: str; country: str=Field(min_length=2,max_length=2); email: str; password: str=Field(min_length=10,max_length=128); questions: list[SecurityAnswer]=Field(min_length=3,max_length=3)
    @field_validator('questions')
    @classmethod
    def validate_questions(cls, values):
        if len({x.question for x in values}) != 3 or any(x.question not in QUESTIONS for x in values): raise ValueError('Choose three different supported security questions.')
        return values
class LoginStart(BaseModel): identifier: str; password: str
class Login(BaseModel): identifier: str; password: str; answers: list[str]=Field(min_length=3,max_length=3)
@router.get('/questions')
async def questions(): return [{'id':k,'label':v} for k,v in QUESTIONS.items()]
@router.post('/register')
async def register(data:Register):
    phone=_phone(data.phone,data.country); email=str(data.email).strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email): raise HTTPException(422,'Enter a valid email address.')
    existing=await _rest('GET','auth_accounts',params={'select':'id','or':f'(phone_e164.eq.{phone},email.eq.{email})','limit':'1'})
    if existing: raise HTTPException(409,'That phone number or email is already registered.')
    uid=str(uuid.uuid4())
    answers=[{'question':x.question,'answer_hash':_hash(_norm_answer(x.answer))} for x in data.questions]
    try:
        await _rest('POST','auth_accounts',body={'id':uid,'phone_e164':phone,'email':email,'password_hash':_hash(data.password),'security_answers':answers})
    except HTTPException as exc:
        if exc.status_code==409: raise HTTPException(409,'That phone number or email is already registered.')
        raise
    token=await _issue_session(uid)
    return {'access_token':token,'token_type':'bearer','user':{'id':uid,'phone_e164':phone,'email':email},'needs_profile':True}
@router.post('/login/questions')
async def login_questions(data: LoginStart):
    payload=data.model_dump(); identifier=str(payload.get('identifier','')).strip(); password=str(payload.get('password',''))
    if '@' in identifier: params={'select':'*','email':f'eq.{identifier.lower()}','limit':'1'}
    else:
        if not re.fullmatch(r'\+[1-9]\d{7,14}',identifier): raise HTTPException(422,'Enter your phone number with its country code, or your email.')
        params={'select':'*','phone_e164':f'eq.{identifier}','limit':'1'}
    rows=await _rest('GET','auth_accounts',params=params)
    if not rows or not _verify(password,rows[0]['password_hash']): raise HTTPException(401,'Incorrect login details.')
    return {'questions':[x['question'] for x in rows[0].get('security_answers',[])]}

@router.post('/login')
async def login(data:Login):
    identifier=data.identifier.strip()
    if '@' in identifier: params={'select':'*','email':f'eq.{identifier.lower()}','limit':'1'}
    else:
        # Login phone input is expected in E.164; country selector normalization occurs in the frontend.
        if not re.fullmatch(r'\+[1-9]\d{7,14}',identifier): raise HTTPException(422,'Enter your phone number with its country code, or your email.')
        params={'select':'*','phone_e164':f'eq.{identifier}','limit':'1'}
    rows=await _rest('GET','auth_accounts',params=params)
    if not rows or not _verify(data.password,rows[0]['password_hash']): raise HTTPException(401,'Incorrect login details.')
    stored=rows[0].get('security_answers') or []
    if len(stored)!=3 or len(data.answers)!=3: raise HTTPException(401,'Security-question verification failed.')
    if not all(_verify(_norm_answer(answer),stored[i]['answer_hash']) for i,answer in enumerate(data.answers)):
        raise HTTPException(401,'One or more security answers are incorrect.')
    token=await _issue_session(rows[0]['id'])
    profile=await _rest('GET','users',params={'select':'*','id':f"eq.{rows[0]['id']}",'limit':'1'})
    return {'access_token':token,'token_type':'bearer','user':{'id':rows[0]['id'],'phone_e164':rows[0]['phone_e164'],'email':rows[0]['email']},'needs_profile':not bool(profile),'profile':profile[0] if profile else None}

@router.post('/logout')
async def logout(data: dict):
    jti=str(data.get('jti',''))
    if not jti: return {'status':'ok'}
    await _rest('PATCH','auth_sessions',params={'jti':f'eq.{jti}','revoked_at':'is.null'},body={'revoked_at':datetime.now(timezone.utc).isoformat()})
    return {'status':'ok'}
