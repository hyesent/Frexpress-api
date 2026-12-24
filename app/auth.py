"""Frexpress-owned password + security-question authentication (no Supabase Auth/OTP)."""
from datetime import datetime, timedelta, timezone
import hashlib, hmac, re, secrets, uuid
import jwt
import phonenumbers
from fastapi import APIRouter, HTTPException, Header
from pydantic import BaseModel, Field, field_validator
from .config import settings
from .supabase_gateway import gateway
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

async def _service_rpc(function: str, body: dict):
    if not settings.supabase_service_role_key or not settings.supabase_jwt_secret:
        raise HTTPException(503, 'Custom authentication is not configured on the backend.')
    headers={'apikey':settings.supabase_service_role_key,'Authorization':f'Bearer {settings.supabase_service_role_key}','Content-Type':'application/json'}
    async with httpx.AsyncClient(timeout=20) as c:
        r=await c.post(f"{settings.supabase_url.rstrip('/')}/rest/v1/rpc/{function}",json=body,headers=headers)
    if r.status_code>=400:
        detail='Account operation failed'
        try: detail=r.json().get('message') or detail
        except Exception: pass
        raise HTTPException(409 if r.status_code==409 else 400,detail)
    return r.json() if r.content else None

async def _rate_limit(identifier: str, action: str, limit: int, window_seconds: int):
    digest=hashlib.sha256(identifier.strip().casefold().encode()).hexdigest()
    allowed=await _service_rpc('consume_auth_attempt',{'p_identifier_hash':digest,'p_action':action,'p_limit':limit,'p_window_seconds':window_seconds})
    if allowed is not True:
        raise HTTPException(429,'Too many attempts. Please wait before trying again.')

def _identifier_params(identifier: str):
    value=identifier.strip()
    if '@' in value: return {'select':'*','email':f'eq.{value.lower()}','limit':'1'}
    if not re.fullmatch(r'\+[1-9]\d{7,14}',value): raise HTTPException(422,'Enter your phone number with its country code, or your email.')
    return {'select':'*','phone_e164':f'eq.{value}','limit':'1'}

async def _revoke_sessions(uid: str):
    await _rest('PATCH','auth_sessions',params={'account_id':f'eq.{uid}','revoked_at':'is.null'},body={'revoked_at':datetime.now(timezone.utc).isoformat()})

class SecurityAnswer(BaseModel): question: str; answer: str=Field(min_length=2,max_length=200)
class Register(BaseModel):
    phone: str; country: str=Field(min_length=2,max_length=2); email: str; password: str=Field(min_length=10,max_length=128); questions: list[SecurityAnswer]=Field(min_length=3,max_length=3); identity_type: str=Field(default='personal',pattern='^(personal|public_figure|channel)$'); public_figure_application_id: str|None=None; public_figure_application_token: str|None=None
    @field_validator('questions')
    @classmethod
    def validate_questions(cls, values):
        if len({x.question for x in values}) != 3 or any(x.question not in QUESTIONS for x in values): raise ValueError('Choose three different supported security questions.')
        return values
class LoginStart(BaseModel): identifier: str; password: str
class Login(BaseModel): identifier: str; password: str; answers: list[str]=Field(min_length=3,max_length=3)
class RecoveryStart(BaseModel): identifier:str
class Recovery(BaseModel): identifier:str; answers:list[str]=Field(min_length=3,max_length=3); new_password:str=Field(min_length=10,max_length=128)
class RecoveryIdentity(BaseModel): username:str=Field(min_length=3,max_length=30,pattern=r'^[A-Za-z0-9_.]+$'); phone:str=Field(min_length=9,max_length=16,pattern=r'^\+[1-9]\d{7,14}$'); email:str=Field(min_length=5,max_length=254,pattern=r'^[^@\s]+@[^@\s]+\.[^@\s]+$')
class RecoveryComplete(RecoveryIdentity): question:str=Field(min_length=3,max_length=64); answer:str=Field(min_length=2,max_length=200); new_password:str=Field(min_length=10,max_length=128)
class PasswordChange(BaseModel): current_password:str=Field(min_length=1,max_length=128); new_password:str=Field(min_length=10,max_length=128)
class SecurityQuestionChange(BaseModel): current_password:str=Field(min_length=1,max_length=128); questions:list[SecurityAnswer]=Field(min_length=3,max_length=3)
@router.get('/questions')
async def questions(): return [{'id':k,'label':v} for k,v in QUESTIONS.items()]
@router.post('/register')
async def register(data:Register):
    phone=_phone(data.phone,data.country); email=str(data.email).strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email): raise HTTPException(422,'Enter a valid email address.')
    existing=await _rest('GET','auth_accounts',params={'select':'id','or':f'(phone_e164.eq.{phone},email.eq.{email})','limit':'1'})
    if existing: raise HTTPException(409,'That phone number or email is already registered.')
    figure_application=None
    if data.identity_type=='public_figure':
        if not data.public_figure_application_id or not data.public_figure_application_token: raise HTTPException(422,'Complete Public Figure verification before creating this account.')
        digest=hashlib.sha256(data.public_figure_application_token.encode()).hexdigest()
        figure_rows=await _rest('GET','public_figure_verification_applications',params={'select':'*','id':f'eq.{data.public_figure_application_id}','application_token_hash':f'eq.{digest}','status':'eq.verified','claimed_user_id':'is.null','limit':'1'})
        if not figure_rows: raise HTTPException(403,'Your Public Figure verification has not been approved or has expired.')
        figure_application=figure_rows[0]
    uid=str(uuid.uuid4()); jti=str(uuid.uuid4())
    now=datetime.now(timezone.utc); expires=now+timedelta(days=30)
    answers=[{'question':x.question,'answer_hash':_hash(_norm_answer(x.answer))} for x in data.questions]
    try:
        await _service_rpc('register_frexpress_account',{
            'p_id':uid,'p_phone_e164':phone,'p_email':email,'p_password_hash':_hash(data.password),
            'p_security_answers':answers,'p_jti':jti,'p_expires_at':expires.isoformat()
        })
    except HTTPException as exc:
        if exc.status_code in (400,409): raise HTTPException(409,'That phone number or email is already registered.')
        raise
    await _rest('PATCH','auth_accounts',params={'id':f'eq.{uid}'},body={'identity_type':data.identity_type})
    if figure_application:
        await _rest('PATCH','auth_accounts',params={'id':f'eq.{uid}'},body={'public_figure_application_id':figure_application['id']})
    token=jwt.encode({'sub':uid,'jti':jti,'role':'authenticated','aud':'authenticated','iat':int(now.timestamp()),'exp':int(expires.timestamp())},settings.supabase_jwt_secret,algorithm='HS256')
    return {'access_token':token,'token_type':'bearer','user':{'id':uid,'phone_e164':phone,'email':email,'identity_type':data.identity_type},'needs_profile':True}
@router.post('/login/questions')
async def login_questions(data: LoginStart):
    payload=data.model_dump(); identifier=str(payload.get('identifier','')).strip(); password=str(payload.get('password',''))
    await _rate_limit(identifier,'login',10,600)
    params=_identifier_params(identifier)
    rows=await _rest('GET','auth_accounts',params=params)
    if not rows or not _verify(password,rows[0]['password_hash']): raise HTTPException(401,'Incorrect login details.')
    return {'questions':[x['question'] for x in rows[0].get('security_answers',[])],'identity_type':rows[0].get('identity_type','personal')}

@router.post('/login')
async def login(data:Login):
    identifier=data.identifier.strip()
    await _rate_limit(identifier,'login',10,600)
    params=_identifier_params(identifier)
    rows=await _rest('GET','auth_accounts',params=params)
    if not rows or not _verify(data.password,rows[0]['password_hash']): raise HTTPException(401,'Incorrect login details.')
    stored=rows[0].get('security_answers') or []
    if len(stored)!=3 or len(data.answers)!=3: raise HTTPException(401,'Security-question verification failed.')
    if not all(_verify(_norm_answer(answer),stored[i]['answer_hash']) for i,answer in enumerate(data.answers)):
        raise HTTPException(401,'One or more security answers are incorrect.')
    token=await _issue_session(rows[0]['id'])
    profile=await _rest('GET','users',params={'select':'*','id':f"eq.{rows[0]['id']}",'limit':'1'})
    return {'access_token':token,'token_type':'bearer','user':{'id':rows[0]['id'],'phone_e164':rows[0]['phone_e164'],'email':rows[0]['email'],'identity_type':rows[0].get('identity_type','personal')},'needs_profile':not bool(profile),'profile':profile[0] if profile else None}

@router.post('/recovery/identity')
async def recovery_identity(data:RecoveryIdentity):
    # Bind all three identifiers before revealing which original security questions exist.
    await _rate_limit(data.username,'recovery_identity_username',5,3600)
    await _rate_limit(data.phone,'recovery_identity_phone',5,3600)
    await _rate_limit(data.email,'recovery_identity_email',5,3600)
    users=await _rest('GET','users',params={'select':'id,username','username':f"eq.{data.username.strip()}",'limit':'1'})
    if not users:
        raise HTTPException(401,'Account recovery details could not be verified.')
    account_rows=await _rest('GET','auth_accounts',params={'select':'id,email,phone_e164,security_answers','id':f"eq.{users[0]['id']}",'limit':'1'})
    if not account_rows:
        raise HTTPException(401,'Account recovery details could not be verified.')
    account=account_rows[0]
    if not hmac.compare_digest(str(account.get('email','')).casefold(),data.email.strip().casefold()) or not hmac.compare_digest(str(account.get('phone_e164','')),data.phone.strip()):
        raise HTTPException(401,'Account recovery details could not be verified.')
    stored=account.get('security_answers') or []
    if not stored or any(x.get('question') not in QUESTIONS for x in stored):
        raise HTTPException(409,'This account has no supported recovery questions configured.')
    return {'questions':[{'id':x['question'],'label':QUESTIONS[x['question']]} for x in stored]}

@router.post('/recovery/complete')
async def recovery_complete(data:RecoveryComplete):
    await _rate_limit(data.username,'recovery_complete_username',5,3600)
    await _rate_limit(data.phone,'recovery_complete_phone',5,3600)
    await _rate_limit(data.email,'recovery_complete_email',5,3600)
    users=await _rest('GET','users',params={'select':'id,username','username':f"eq.{data.username.strip()}",'limit':'1'})
    if not users:
        raise HTTPException(401,'Account recovery could not be verified.')
    account_rows=await _rest('GET','auth_accounts',params={'select':'id,email,phone_e164,security_answers','id':f"eq.{users[0]['id']}",'limit':'1'})
    if not account_rows:
        raise HTTPException(401,'Account recovery could not be verified.')
    account=account_rows[0]
    valid_identity=(hmac.compare_digest(str(account.get('email','')).casefold(),data.email.strip().casefold())
        and hmac.compare_digest(str(account.get('phone_e164','')),data.phone.strip()))
    stored=account.get('security_answers') or []
    selected=next((x for x in stored if x.get('question')==data.question),None)
    if not valid_identity or not selected or not _verify(_norm_answer(data.answer),selected.get('answer_hash','')):
        raise HTTPException(401,'Account recovery could not be verified.')
    await _rest('PATCH','auth_accounts',params={'id':f"eq.{account['id']}"},body={'password_hash':_hash(data.new_password),'updated_at':datetime.now(timezone.utc).isoformat()})
    await _revoke_sessions(account['id'])
    token=await _issue_session(account['id'])
    profile=await _rest('GET','users',params={'select':'*','id':f"eq.{account['id']}",'limit':'1'})
    return {'access_token':token,'token_type':'bearer','user':{'id':account['id'],'phone_e164':account['phone_e164'],'email':account['email'],'identity_type':account.get('identity_type','personal')},'needs_profile':not bool(profile),'profile':profile[0] if profile else None}

@router.post('/recovery/questions')
async def recovery_questions(data:RecoveryStart):
    await _rate_limit(data.identifier,'recovery_questions',10,3600)
    rows=await _rest('GET','auth_accounts',params=_identifier_params(data.identifier))
    if not rows: raise HTTPException(404,'No recovery questions are available for these account details.')
    return {'questions':[x['question'] for x in rows[0].get('security_answers',[])],'identity_type':rows[0].get('identity_type','personal')}

@router.post('/recover')
async def recover_account(data:Recovery):
    await _rate_limit(data.identifier,'recovery',5,3600)
    rows=await _rest('GET','auth_accounts',params=_identifier_params(data.identifier))
    if not rows: raise HTTPException(401,'Account recovery could not be verified.')
    account=rows[0]; stored=account.get('security_answers') or []
    if len(stored)!=3 or len(data.answers)!=3 or not all(_verify(_norm_answer(data.answers[i]),stored[i]['answer_hash']) for i in range(3)):
        raise HTTPException(401,'Account recovery could not be verified.')
    await _rest('PATCH','auth_accounts',params={'id':f"eq.{account['id']}"},body={'password_hash':_hash(data.new_password),'updated_at':datetime.now(timezone.utc).isoformat()})
    await _revoke_sessions(account['id'])
    token=await _issue_session(account['id'])
    return {'access_token':token,'token_type':'bearer','user':{'id':account['id'],'phone_e164':account['phone_e164'],'email':account['email']}}

@router.post('/password')
async def change_password(data:PasswordChange,authorization:str=Header(...)):
    if not authorization.lower().startswith('bearer '): raise HTTPException(401,'Bearer token required')
    token=authorization.split(' ',1)[1]; uid=await gateway.user_id(token)
    rows=await _rest('GET','auth_accounts',params={'select':'*','id':f'eq.{uid}','limit':'1'})
    if not rows or not _verify(data.current_password,rows[0]['password_hash']): raise HTTPException(401,'Current password is incorrect.')
    await _rest('PATCH','auth_accounts',params={'id':f'eq.{uid}'},body={'password_hash':_hash(data.new_password),'updated_at':datetime.now(timezone.utc).isoformat()})
    await _revoke_sessions(uid)
    new_token=await _issue_session(uid)
    return {'access_token':new_token,'token_type':'bearer'}

@router.post('/security-questions')
async def change_security_questions(data:SecurityQuestionChange,authorization:str=Header(...)):
    if len({x.question for x in data.questions})!=3 or any(x.question not in QUESTIONS for x in data.questions):
        raise HTTPException(422,'Choose three different supported security questions.')
    if not authorization.lower().startswith('bearer '): raise HTTPException(401,'Bearer token required')
    token=authorization.split(' ',1)[1]; uid=await gateway.user_id(token)
    rows=await _rest('GET','auth_accounts',params={'select':'*','id':f'eq.{uid}','limit':'1'})
    if not rows or not _verify(data.current_password,rows[0]['password_hash']): raise HTTPException(401,'Current password is incorrect.')
    answers=[{'question':x.question,'answer_hash':_hash(_norm_answer(x.answer))} for x in data.questions]
    await _rest('PATCH','auth_accounts',params={'id':f'eq.{uid}'},body={'security_answers':answers,'updated_at':datetime.now(timezone.utc).isoformat()})
    return {'status':'updated'}

@router.post('/logout')
async def logout(data: dict, authorization: str=Header(...)):
    if not authorization.lower().startswith('bearer '):
        raise HTTPException(401,'Bearer token required')
    token=authorization.split(' ',1)[1]
    try:
        claims=jwt.decode(token,settings.supabase_jwt_secret,algorithms=['HS256'],audience='authenticated',options={'require':['sub','jti','exp','iat']})
        account_id=str(claims['sub']); jti=str(claims['jti'])
    except Exception:
        raise HTTPException(401,'Invalid or expired Frexpress session')
    supplied_jti=str(data.get('jti',''))
    if supplied_jti and supplied_jti!=jti:
        raise HTTPException(403,'Session token does not match the session being revoked')
    await _rest('PATCH','auth_sessions',params={'jti':f'eq.{jti}','account_id':f'eq.{account_id}','revoked_at':'is.null'},body={'revoked_at':datetime.now(timezone.utc).isoformat()})
    return {'status':'ok'}
