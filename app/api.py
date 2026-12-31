"""V1 REST API. Supabase RLS remains the authorization boundary for persistent data."""
from typing import Any
import secrets
from datetime import date, datetime, timedelta
from uuid import UUID
from urllib.parse import urlsplit
from fastapi import APIRouter, Depends, Header, HTTPException, Query, UploadFile, File
from pydantic import BaseModel, Field
from .supabase_gateway import gateway
from .config import settings
from .b2_storage import upload_fileobj,head,get_stream,delete as delete_b2_object

router=APIRouter(prefix="/v1")
async def auth(authorization: str=Header(...)):
    if not authorization.lower().startswith('bearer '): raise HTTPException(401,"Bearer token required")
    token=authorization.split(' ',1)[1]
    return token, await gateway.user_id(token)

class ProfileCreate(BaseModel): username:str=Field(min_length=3,max_length=30,pattern=r'^[A-Za-z0-9_.]+$'); display_name:str|None=None; dob:str; age_class:str|None=None; is_private:bool=True; bio:str|None=None; web_link:str|None=None; location:str|None=None; country:str|None=None; gender:str|None=None; job:str|None=None; account_identity_type:str=Field(default='personal',pattern='^(personal|public_figure|channel)$')
class ProfilePatch(BaseModel): display_name:str|None=None; bio:str|None=None; web_link:str|None=None; location:str|None=None; country:str|None=None; gender:str|None=None; job:str|None=None; is_private:bool|None=None; liked_posts_public:bool|None=None; bookmarks_public:bool|None=None; comments_public:bool|None=None; profile_visits_enabled:bool|None=None; avatar_url:str|None=Field(default=None,max_length=1000); avatar_features:dict[str,Any]|None=None; avatar_background_id:int|None=Field(default=None,ge=1,le=8); avatar_mode:str|None=Field(default=None,pattern='^(wordmark|character|photo)$')
class FollowAction(BaseModel): target_id:str
class BlockAction(BaseModel): target_id:str; kind:str=Field(pattern='^(soft|hard)$')
class ChatCreate(BaseModel): kind:str=Field(pattern='^(direct|group)$'); member_ids:list[str]=Field(min_length=1,max_length=100)
class ChatAnnouncement(BaseModel): body:str=Field(min_length=1,max_length=2000)
class MediaTransferCreate(BaseModel):
    message_id: UUID
    is_view_once: bool = False
    expires_at: datetime | None = None
    total_cipher_bytes: int = Field(gt=16,le=100*1024*1024+16)
    mime_type: str = Field(default="application/octet-stream",max_length=160)
    original_name: str = Field(default="attachment",max_length=255)
class ChatMemberNickname(BaseModel): nickname:str=Field(min_length=1,max_length=40)
class ChatRename(BaseModel): name:str=Field(min_length=1,max_length=80)
class MessageReference(BaseModel): message_id:UUID
class StoryCreate(BaseModel): body:str=Field(min_length=1,max_length=10000); audience_type:str=Field(pattern='^(public|private)$'); audience:dict[str,Any]=Field(default_factory=dict); ttl_seconds:int=Field(ge=1800); comments_enabled:bool=True; likes_enabled:bool=True; location:str|None=Field(default=None,max_length=120)
class PostCreate(BaseModel): body:str=Field(min_length=1,max_length=10000); visibility:str=Field(pattern='^(friends|followers|global|custom)$'); excluded_ids:list[str]=[]; location:str|None=None; hashtags:list[str]=[]; category_pills:list[str]=[]; community_id:str|None=None; origin_group_id:str|None=None
class BodyCreate(BaseModel): body:str=Field(min_length=1,max_length=5000)
class CommentCreate(BaseModel): body:str=Field(min_length=1,max_length=5000); parent_comment_id:UUID|None=None
class CommentSettings(BaseModel): comments_enabled:bool=True; allowlist_enabled:bool=False
class StorySettings(BaseModel): comments_enabled:bool=True; likes_enabled:bool=True
class AnonymousMode(BaseModel): enabled:bool
class FeedbackCreate(BaseModel): kind:str=Field(pattern='^(interested|not_interested)$')

class CommunityNickname(BaseModel):
    nickname:str|None=Field(default=None,max_length=40)
    tag_color:str|None=Field(default=None,pattern=r'^#[0-9A-Fa-f]{6}$')
class CommunityAdminAppointment(BaseModel):
    user_id:UUID
    group_id:UUID|None=None
    position_tag:str|None=Field(default=None,max_length=60)
class CommunityInvite(BaseModel):
    user_id:UUID
    relation:str=Field(default='friend',pattern='^(friend|follower)$')
class CommunityCreate(BaseModel):
    name:str=Field(min_length=2,max_length=80)
    bio:str=Field(min_length=1,max_length=1000)
    visibility:str=Field(default='public',pattern='^(public|private)$')
class CommunityGroupCreate(BaseModel):
    name:str=Field(min_length=2,max_length=80)
    bio:str=Field(min_length=1,max_length=1000)
    parent_group_id:UUID|None=None
class ChatRequestCreate(BaseModel):
    target_id:UUID
    message:str=Field(min_length=1)
class CommunityAnnouncementCreate(BaseModel):
    body:str=Field(min_length=1,max_length=4000)
    group_id:UUID|None=None
class CommunityGroupMessaging(BaseModel):
    manual_admin_only:bool=False
    schedule_enabled:bool=False
    schedule_days:list[int]=[]
    lock_time:str|None=None
    reopen_time:str|None=None
    timezone:str='UTC'
class CommunityPollCreate(BaseModel):
    question:str=Field(min_length=3,max_length=500)
    options:list[dict[str,str]]=Field(min_length=2,max_length=12)
    results_visibility:str=Field(default='after_vote',pattern='^(live|after_vote)$')
    lifecycle:str=Field(default='24_hours',pattern='^(1_hour|6_hours|12_hours|24_hours|3_days|7_days|custom)$')
    expires_at:str
class CelebrityVerificationCreate(BaseModel):
    document_refs:list[str]=Field(min_length=2,max_length=10)
class FanAccountCreate(BaseModel):
    celebrity_user_id:UUID
    handle:str=Field(min_length=3,max_length=30,pattern=r'^[A-Za-z0-9_.]+$')

class ChannelExecutiveCreate(BaseModel):
    username: str = Field(min_length=3,max_length=32,pattern=r'^[A-Za-z0-9_.]+$')
    role: str = Field(pattern='^(ceo|admin|manager)$')
    title: str | None = Field(default=None,max_length=100)

async def rows(token, table, params=None): return await gateway.request('GET',table,token,params=params or {'select':'*'})
async def insert(token,table,body): return await gateway.request('POST',table,token,body=body)
async def patch(token,table,params,body): return await gateway.request('PATCH',table,token,params=params,body=body)
async def delete(token,table,params): return await gateway.request('DELETE',table,token,params=params)

async def can_manage_post(token,user_id,post_id):
    post=await rows(token,'posts',{'select':'id,author_id,channel_id','id':f'eq.{post_id}','limit':'1'})
    if not post: return False
    if post[0].get('author_id')==user_id: return True
    channel_id=post[0].get('channel_id')
    if not channel_id: return False
    channel=await rows(token,'channels',{'select':'creator_user_id','id':f'eq.{channel_id}','limit':'1'})
    if channel and channel[0].get('creator_user_id')==user_id: return True
    admins=await rows(token,'channel_admins',{'select':'user_id','channel_id':f'eq.{channel_id}','user_id':f'eq.{user_id}','limit':'1'})
    staff=await rows(token,'channel_subaccount_staff',{'select':'user_id,role,permissions','channel_id':f'eq.{channel_id}','user_id':f'eq.{user_id}','limit':'1'})
    return bool(admins or (staff and (staff[0].get('role') in {'branch_admin','social_media_manager'} or staff[0].get('permissions',{}).get('can_publish'))))

@router.post('/me/celebrity/verify')
async def submit_celebrity_verification(data:CelebrityVerificationCreate,ctx=Depends(auth)):
    t,u=ctx
    refs=[x.strip() for x in data.document_refs]
    if any(not x or len(x)>1000 for x in refs): raise HTTPException(422,'Each verification document reference must be valid')
    existing=await gateway.service_request('GET','celebrity_verification_requests',params={'select':'id,status','user_id':f'eq.{u}','status':'eq.pending','limit':'1'})
    if existing: raise HTTPException(409,'A celebrity verification request is already pending')
    result=await gateway.service_request('POST','celebrity_verification_requests',body={'user_id':u,'document_refs':refs})
    return result[0] if isinstance(result,list) and result else result

@router.get('/me/celebrity/verification')
async def celebrity_verification_status(ctx=Depends(auth)):
    t,u=ctx
    return await gateway.service_request('GET','celebrity_verification_requests',params={'select':'id,status,submitted_at,reviewed_at,reviewer_note','user_id':f'eq.{u}','order':'submitted_at.desc','limit':'10'})

@router.get('/profiles/{user_id}/celebrity-badge')
async def celebrity_badge(user_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'celebrity_badges',{'select':'user_id,verified_at,badge','user_id':f'eq.{user_id}','limit':'1'})

@router.post('/me/fan-accounts')
async def create_fan_account(data:FanAccountCreate,ctx=Depends(auth)):
    t,u=ctx
    badge=await rows(t,'celebrity_badges',{'select':'user_id','user_id':f'eq.{data.celebrity_user_id}','limit':'1'})
    if not badge: raise HTTPException(409,'Fan accounts can only link to a verified celebrity profile')
    return await insert(t,'fan_accounts',{'owner_user_id':u,'celebrity_user_id':str(data.celebrity_user_id),'handle':data.handle})

@router.get('/me/fan-accounts/requests')
async def fan_account_requests(ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'fan_accounts',{'select':'id,owner_user_id,celebrity_user_id,handle,approved_at,created_at','celebrity_user_id':f'eq.{u}','approved_at':'is.null','order':'created_at.desc'})

@router.post('/fan-accounts/{fan_account_id}/approve')
async def approve_fan_account(fan_account_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('approve_fan_account',t,{'p_fan_account_id':str(fan_account_id)})

@router.get('/me/fan-accounts')
async def my_fan_accounts(ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'fan_accounts',{'select':'id,owner_user_id,celebrity_user_id,handle,approved_at,created_at','owner_user_id':f'eq.{u}','order':'created_at.desc'})

@router.post('/profile')
async def create_profile(data:ProfileCreate,ctx=Depends(auth)):
    t,u=ctx
    created=await insert(t,'users',{'id':u,**data.model_dump()})
    account=await gateway.service_request('GET','auth_accounts',params={'select':'identity_type,public_figure_application_id','id':f'eq.{u}','limit':'1'})
    if account and account[0].get('identity_type')=='public_figure' and account[0].get('public_figure_application_id'):
        app_id=account[0]['public_figure_application_id']
        app=await gateway.service_request('GET','public_figure_verification_applications',params={'select':'id,full_name,social_links,status,claimed_user_id','id':f'eq.{app_id}','limit':'1'})
        if not app or app[0]['status']!='verified' or app[0].get('claimed_user_id'): raise HTTPException(409,'Public Figure verification application is no longer available.')
        await gateway.service_request('POST','public_figure_profiles',body={'user_id':u,'full_name':app[0]['full_name'],'social_links':app[0]['social_links'],'verified_at':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),'badge':'purple_tick'})
        await gateway.service_request('PATCH','public_figure_verification_applications',params={'id':f'eq.{app_id}'},body={'claimed_user_id':u,'status':'claimed'})
    return created
@router.get('/profile/me')
async def my_profile(ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'users',{'select':'*','id':f'eq.{u}','limit':'1'})
@router.patch('/profile/me')
async def update_profile(data:ProfilePatch,ctx=Depends(auth)):
    t,u=ctx
    if data.avatar_url not in (None,''):
        allowed_prefixes=(
            f"{settings.supabase_url.rstrip('/')}/storage/v1/object/public/avatars/{u}.webp",
            f"{settings.supabase_url.rstrip('/')}/storage/v1/object/public/profile-avatars/{u}/",
        )
        if not any(data.avatar_url.startswith(prefix) for prefix in allowed_prefixes):
            raise HTTPException(422,'Profile pictures must be stored in your own Frexpress avatar object.')
    if data.avatar_features is not None:
        required={'version','faceWidth','faceHeight','jawWidth','eyeSpacing','eyeSize','eyeTilt','browHeight','noseLength','noseWidth','mouthWidth','lipFullness','skinTone','hairStyle','hairColor','eyeColor'}
        optional={'eyeToNose','noseToMouth','foreheadWidth','cheekboneWidth','chinWidth','leftEyeWidth','rightEyeWidth','leftEyeHeight','rightEyeHeight','noseBridgeWidth','nostrilWidth','upperLipHeight','lowerLipHeight','cupidBow','mouthAngle','faceAsymmetry','leftEyeAngle','rightEyeAngle','leftBrowHeight','rightBrowHeight','leftBrowAngle','rightBrowAngle','noseTipWidth','philtrumLength','noseProjection'}
        if not required.issubset(data.avatar_features) or set(data.avatar_features)-required-optional or data.avatar_features.get('version') != 1 or len(str(data.avatar_features)) > 4096:
            raise HTTPException(422,'Character avatar measurements are incomplete or invalid.')
        for key,value in data.avatar_features.items():
            if key=='version': continue
            if not isinstance(value,(int,float)) or isinstance(value,bool):
                raise HTTPException(422,f'Invalid character measurement: {key}.')
    return await patch(t,'users',{'id':f'eq.{u}'},data.model_dump(exclude_unset=True))
@router.get('/profiles/{user_id}')
async def public_profile(user_id:str,ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'public_profiles',{'select':'*','id':f'eq.{user_id}','limit':'1'})

@router.post('/profiles/{user_id}/visit')
async def record_profile_visit(user_id:str,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('record_profile_visit',t,{'p_profile_id':user_id})

@router.get('/profile/me/visitors')
async def profile_visitors(limit:int=Query(100,ge=1,le=100),ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'profile_visits',{'select':'visitor_id,first_visited_at,last_visited_at,visit_count','profile_owner_id':f'eq.{u}','order':'last_visited_at.desc','limit':str(limit)})

@router.post('/relationships/follow')
async def follow(data:FollowAction,ctx=Depends(auth)):
    t,u=ctx
    if u==data.target_id: raise HTTPException(400,'Cannot follow yourself')
    return await gateway.rpc('create_follow_request',t,{'p_target_id':data.target_id})
@router.post('/relationships/accept-follow/{follower_id}')
async def accept_follow(follower_id:str,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('accept_follow_request',t,{'p_follower_id':follower_id})
@router.delete('/relationships/follow-requests/{follower_id}')
async def decline_follow_request(follower_id:str,ctx=Depends(auth)):
    t,u=ctx
    return await delete(t,'follows',{'follower_id':f'eq.{follower_id}','target_id':f'eq.{u}','state':'eq.pending'})

@router.delete('/relationships/follow/{target_id}')
async def unfollow(target_id:str,ctx=Depends(auth)):
    t,u=ctx; return await delete(t,'follows',{'follower_id':f'eq.{u}','target_id':f'eq.{target_id}'})
@router.post('/relationships/friends/{other_id}')
async def add_friend(other_id:str,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('create_friendship',t,{'p_other_id':other_id})
@router.delete('/relationships/friends/{other_id}')
async def remove_friend(other_id:str,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('remove_friendship',t,{'p_other_id':other_id})
@router.post('/relationships/block')
async def block(data:BlockAction,ctx=Depends(auth)):
    t,u=ctx
    if u==data.target_id: raise HTTPException(400,'Cannot block yourself')
    return await insert(t,'relationship_blocks',{'actor_id':u,'target_id':data.target_id,'kind':data.kind})
@router.delete('/relationships/block/{target_id}')
async def unblock(target_id:str,ctx=Depends(auth)):
    t,u=ctx; return await delete(t,'relationship_blocks',{'actor_id':f'eq.{u}','target_id':f'eq.{target_id}'})
@router.get('/relationships')
async def relationships(kind:str=Query('following',pattern='^(following|followers|friends|blocks)$'),ctx=Depends(auth)):
    t,u=ctx
    table,params={'following':('follows',{'follower_id':f'eq.{u}'}),'followers':('follows',{'target_id':f'eq.{u}'}),'friends':('friends',{'or':f'(user_a.eq.{u},user_b.eq.{u})'}),'blocks':('relationship_blocks',{'actor_id':f'eq.{u}'})}[kind]
    return await rows(t,table,{'select':'*',**params})

@router.post('/chats')
async def create_chat(data:ChatCreate,ctx=Depends(auth)):
    t,u=ctx; ids=list(dict.fromkeys([u,*data.member_ids]))
    if len(ids)<2: raise HTTPException(400,'A chat needs at least two members')
    return await gateway.rpc('create_chat_with_members',t,{'p_kind':data.kind,'p_member_ids':ids})
@router.get('/chats')
async def list_chats(ctx=Depends(auth)):
    t,u=ctx; memberships=await rows(t,'chat_members',{'select':'chat_id,role,joined_at','user_id':f'eq.{u}'})
    return memberships
@router.patch('/chats/{chat_id}/name')
async def rename_chat(chat_id:str,data:ChatRename,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('rename_group_chat',t,{'p_chat_id':chat_id,'p_name':data.name.strip()})

@router.patch('/chats/{chat_id}/anonymous-mode')
async def set_anonymous_mode(chat_id:str,data:AnonymousMode,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('set_group_anonymous_messages',t,{'p_chat_id':chat_id,'p_enabled':data.enabled})

@router.get('/chats/{chat_id}/members')
async def chat_members(chat_id:str,ctx=Depends(auth)):
    t,u=ctx
    if not await gateway.is_chat_member(t,chat_id,u): raise HTTPException(403,'Not a chat member')
    return await rows(t,'chat_members',{'select':'chat_id,user_id,role,joined_at','chat_id':f'eq.{chat_id}'})

@router.post('/chats/{chat_id}/media/transfers')
async def create_media_transfer(chat_id:UUID,data:MediaTransferCreate,ctx=Depends(auth)):
    token,user_id=ctx; cid=str(chat_id)
    if not await gateway.is_chat_member(token,cid,user_id): raise HTTPException(403,'Not a chat member')
    now=datetime.now().astimezone()
    hard_expiry=now.replace(microsecond=0)+timedelta(hours=24)
    requested=data.expires_at
    if requested is not None:
        if requested.tzinfo is None: requested=requested.replace(tzinfo=now.tzinfo)
        if requested<=now: raise HTTPException(422,'Media expiry must be in the future')
        expires_at=min(requested,hard_expiry)
    else:
        expires_at=hard_expiry
    transfer_id=str(UUID(secrets.token_hex(16)))
    object_key=f"chat-media/{cid}/{transfer_id}/media.enc"
    row={'id':transfer_id,'chat_id':cid,'message_id':str(data.message_id),'owner_user_id':user_id,'is_view_once':data.is_view_once,'expires_at':expires_at.isoformat(),'status':'uploading','total_cipher_bytes':data.total_cipher_bytes,'mime_type':data.mime_type,'original_name':data.original_name,'download_limit':1,'expiry_seconds':max(1,min(86400,int((expires_at-now).total_seconds()))),'object_key':object_key,'cipher_bytes':data.total_cipher_bytes}
    await gateway.service_request('POST','chat_media_transfers',body=row)
    return {'transfer_id':transfer_id,'expires_at':expires_at.isoformat(),'download_limit':1}

@router.post('/chats/{chat_id}/media/transfers/{transfer_id}/upload')
async def upload_media_object(chat_id:UUID,transfer_id:UUID,file:UploadFile=File(...),ctx=Depends(auth)):
    token,user_id=ctx; cid=str(chat_id); tid=str(transfer_id)
    if not await gateway.is_chat_member(token,cid,user_id): raise HTTPException(403,'Not a chat member')
    rows_=await gateway.service_request('GET','chat_media_transfers',params={'select':'id,owner_user_id,total_cipher_bytes,object_key,status,expires_at,expiry_seconds','id':f'eq.{tid}','chat_id':f'eq.{cid}','limit':'1'})
    if not rows_ or rows_[0]['owner_user_id']!=user_id or rows_[0]['status']!='uploading': raise HTTPException(404,'Media upload is no longer active')
    expected=int(rows_[0]['total_cipher_bytes']); actual=int(file.size or 0)
    if actual!=expected: raise HTTPException(422,'Encrypted media size does not match the transfer declaration')
    if actual>100*1024*1024+16: raise HTTPException(413,'Each attachment must be 100 MB or smaller')
    try:
        from starlette.concurrency import run_in_threadpool
        uploaded_meta=await run_in_threadpool(upload_fileobj,rows_[0]['object_key'],file.file,actual)
        expires_at=(datetime.now().astimezone()+timedelta(seconds=max(1,min(86400,int(rows_[0].get('expiry_seconds') or 86400))))).isoformat()
        updated=await gateway.service_request('PATCH','chat_media_transfers',params={'id':f'eq.{tid}','owner_user_id':f'eq.{user_id}','status':'eq.uploading'},body={'status':'ready','completed_at':datetime.now().astimezone().isoformat(),'expires_at':expires_at,'object_version_id':uploaded_meta.get('VersionId')})
        if not updated: raise HTTPException(409,'Media transfer changed while the upload was finishing')
        return {'status':'ready','transfer_id':tid,'cipher_bytes':actual,'expires_at':expires_at}
    except Exception as exc:
        version_id=locals().get('uploaded_meta',{}).get('VersionId') or getattr(exc,'b2_version_id',None)
        removed=delete_b2_object(rows_[0]['object_key'],version_id)
        await gateway.service_request('PATCH','chat_media_transfers',params={'id':f'eq.{tid}','owner_user_id':f'eq.{user_id}','status':'eq.uploading'},body={'status':'deleted','object_key':None if removed else rows_[0]['object_key'],'object_version_id':None if removed else version_id})
        raise
    finally:
        await file.close()

@router.post('/chats/{chat_id}/media/transfers/{transfer_id}/download')
async def prepare_media_download(chat_id:UUID,transfer_id:UUID,ctx=Depends(auth)):
    token,user_id=ctx; cid=str(chat_id); tid=str(transfer_id); lease=str(UUID(secrets.token_hex(16)))
    if not await gateway.is_chat_member(token,cid,user_id): raise HTTPException(403,'Not a chat member')
    try: state=await gateway.service_rpc('reserve_chat_media_download',{'p_transfer_id':tid,'p_user_id':user_id,'p_lease':lease})
    except HTTPException as exc:
        detail=str(exc.detail or '')
        if 'expired' in detail.lower() or 'unavailable' in detail.lower(): raise HTTPException(410,'This file is no longer available. Ask the sender to send it again.')
        raise HTTPException(409,detail or 'This media is not available to download')
    return {'lease':lease,'expires_at':state.get('expires_at'),'cipher_bytes':int(state.get('cipher_bytes') or 0),'download_limit':int(state.get('download_limit') or 1),'downloads_remaining':max(0,int(state.get('download_limit') or 1)-int(state.get('download_count') or 0))}

@router.get('/chats/{chat_id}/media/transfers/{transfer_id}/download')
async def download_media_object(chat_id:UUID,transfer_id:UUID,lease:str=Query(...),ctx=Depends(auth)):
    token,user_id=ctx; cid=str(chat_id); tid=str(transfer_id)
    if not await gateway.is_chat_member(token,cid,user_id): raise HTTPException(403,'Not a chat member')
    try: UUID(lease)
    except Exception: raise HTTPException(422,'Invalid download lease')
    rows_=await gateway.service_request('GET','chat_media_transfers',params={'select':'id,object_key,cipher_bytes,status,expires_at','id':f'eq.{tid}','chat_id':f'eq.{cid}','status':'eq.ready','limit':'1'})
    if not rows_ or not rows_[0].get('object_key'): raise HTTPException(410,'This file is no longer available. Ask the sender to send it again.')
    leases=await gateway.service_request('GET','chat_media_recipient_downloads',params={'select':'download_lease,download_lease_until,download_count,download_limit','transfer_id':f'eq.{tid}','user_id':f'eq.{user_id}','limit':'1'})
    if not leases or leases[0].get('download_lease')!=lease: raise HTTPException(409,'Download authorization is no longer active')
    lease_until=leases[0].get('download_lease_until')
    if not lease_until or datetime.fromisoformat(lease_until.replace('Z','+00:00'))<=datetime.now().astimezone(): raise HTTPException(409,'Download authorization expired')
    if rows_[0].get('expires_at') and datetime.fromisoformat(rows_[0]['expires_at'].replace('Z','+00:00'))<=datetime.now().astimezone(): raise HTTPException(410,'This file is no longer available. Ask the sender to send it again.')
    started=await gateway.service_request('PATCH','chat_media_recipient_downloads',params={'transfer_id':f'eq.{tid}','user_id':f'eq.{user_id}','download_lease':f'eq.{lease}','download_started_at':'is.null','download_lease_until':f'gt.{datetime.now().astimezone().isoformat()}'},body={'download_started_at':datetime.now().astimezone().isoformat()})
    if not started: raise HTTPException(409,'This download has already started. Complete it or retry after the lease expires.')
    try:
        body,length=get_stream(rows_[0]['object_key'])
    except HTTPException as exc:
        if exc.status_code==404: raise HTTPException(410,'This file is no longer available. Ask the sender to send it again.')
        raise
    def stream_body():
        try:
            for block in body.iter_chunks(chunk_size=1024*1024):
                if block: yield block
        finally:
            body.close()
    from starlette.responses import StreamingResponse
    return StreamingResponse(stream_body(),media_type='application/octet-stream',headers={'Cache-Control':'no-store','Content-Length':str(length),'Content-Disposition':'attachment'})

@router.post('/chats/{chat_id}/media/transfers/{transfer_id}/download-complete')
async def finish_media_download(chat_id:UUID,transfer_id:UUID,data:dict,ctx=Depends(auth)):
    token,user_id=ctx
    if not await gateway.is_chat_member(token,str(chat_id),user_id): raise HTTPException(403,'Not a chat member')
    lease=str(data.get('lease') or '')
    try: UUID(lease)
    except Exception: raise HTTPException(422,'Invalid download lease')
    result=await gateway.service_rpc('finish_chat_media_download',{'p_transfer_id':str(transfer_id),'p_user_id':user_id,'p_lease':lease})
    if isinstance(result,dict) and result.get('object_consumed'):
        rows_=await gateway.service_request('GET','chat_media_transfers',params={'select':'object_key,object_version_id','id':f'eq.{transfer_id}','limit':'1'})
        object_key=(rows_ or [{}])[0].get('object_key')
        object_version_id=(rows_ or [{}])[0].get('object_version_id')
        if object_key and delete_b2_object(object_key,object_version_id):
            await gateway.service_request('PATCH','chat_media_transfers',params={'id':f'eq.{transfer_id}'},body={'object_key':None,'object_version_id':None})
    return result

@router.post('/chats/{chat_id}/media/transfers/{transfer_id}/download-abort')
async def abort_media_download(chat_id:UUID,transfer_id:UUID,data:dict,ctx=Depends(auth)):
    token,user_id=ctx
    if not await gateway.is_chat_member(token,str(chat_id),user_id): raise HTTPException(403,'Not a chat member')
    lease=str(data.get('lease') or '')
    try: UUID(lease)
    except Exception: raise HTTPException(422,'Invalid download lease')
    return await gateway.service_rpc('abort_chat_media_download',{'p_transfer_id':str(transfer_id),'p_user_id':user_id,'p_lease':lease})

@router.post('/chats/{chat_id}/messages/register')
async def register_group_message(chat_id:UUID,data:MessageReference,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('register_group_message',t,{'p_chat_id':str(chat_id),'p_message_id':str(data.message_id)})

@router.post('/chats/{chat_id}/messages/{message_id}/view')
async def record_group_message_view(chat_id:UUID,message_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('record_group_message_view',t,{'p_chat_id':str(chat_id),'p_message_id':str(message_id)})

@router.get('/chats/{chat_id}/messages/{message_id}/views')
async def group_message_view_count(chat_id:UUID,message_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('get_group_message_view_count',t,{'p_chat_id':str(chat_id),'p_message_id':str(message_id)})
@router.patch('/chats/{chat_id}/members/{user_id}/nickname')
async def set_chat_member_nickname(chat_id: UUID, user_id: UUID, data: ChatMemberNickname, ctx=Depends(auth)):
    t,u=ctx
    if not await gateway.is_chat_member(t,str(chat_id),u):
        raise HTTPException(403,'Not a member of this group')
    if str(user_id) == u:
        raise HTTPException(400,'Choose another member to nickname')
    member=await rows(t,'chat_members',{'select':'user_id','chat_id':f'eq.{chat_id}','user_id':f'eq.{user_id}','limit':'1'})
    if not member:
        raise HTTPException(404,'Group member not found')
    return await gateway.request('POST','chat_member_aliases',t,params={'on_conflict':'chat_id,owner_id,member_id'},body={'chat_id':str(chat_id),'owner_id':u,'member_id':str(user_id),'nickname':data.nickname.strip()},headers={'Prefer':'resolution=merge-duplicates,return=representation'})

@router.get('/chats/{chat_id}/nicknames')
async def get_chat_member_nicknames(chat_id: UUID, ctx=Depends(auth)):
    t,u=ctx
    if not await gateway.is_chat_member(t,str(chat_id),u):
        raise HTTPException(403,'Not a member of this group')
    return await rows(t,'chat_member_aliases',{'select':'chat_id,member_id,nickname,updated_at','chat_id':f'eq.{chat_id}','owner_id':f'eq.{u}'})

@router.post('/chats/{chat_id}/members')
async def add_chat_member(chat_id:str,data:FollowAction,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('add_chat_member',t,{'p_chat_id':chat_id,'p_user_id':data.target_id})
@router.delete('/chats/{chat_id}/members/{user_id}')
async def remove_chat_member(chat_id:str,user_id:str,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('remove_chat_member',t,{'p_chat_id':chat_id,'p_user_id':user_id})
@router.post('/chats/{chat_id}/announcements')
async def announcement(chat_id:str,data:ChatAnnouncement,ctx=Depends(auth)):
    t,u=ctx; return await insert(t,'chat_announcements',{'chat_id':chat_id,'author_id':u,'body':data.body})
@router.get('/chats/{chat_id}/announcements')
async def announcements(chat_id:str,ctx=Depends(auth)):
    t,u=ctx
    if not await gateway.is_chat_member(t,chat_id,u): raise HTTPException(403,'Not a chat member')
    return await rows(t,'chat_announcements',{'select':'*','chat_id':f'eq.{chat_id}','order':'created_at.desc'})
@router.patch('/chat-overrides/{target_id}')
async def chat_override(target_id:str,settings:dict[str,Any],ctx=Depends(auth)):
    t,u=ctx; allowed={'active_status','last_seen','is_archived','is_favourite','is_locked','category','labels'}
    if set(settings)-allowed: raise HTTPException(400,'Unsupported chat override field')
    return await gateway.request('POST','chat_overrides',t,params={'on_conflict':'user_id,target_id'},body={'user_id':u,'target_id':target_id,**settings},headers={'Prefer':'resolution=merge-duplicates,return=representation'})

@router.post('/stories')
async def create_story(data:StoryCreate,ctx=Depends(auth)):
    t,u=ctx; payload=data.model_dump(); ttl=payload.pop('ttl_seconds'); from datetime import timedelta,datetime,timezone; payload['chosen_ttl']=f'{ttl} seconds'; payload['expires_at']=(datetime.now(timezone.utc)+timedelta(seconds=ttl)).isoformat(); return await insert(t,'stories',{'author_id':u,**payload})
@router.patch('/stories/{story_id}/settings')
async def update_story_settings(story_id:str,data:StorySettings,ctx=Depends(auth)):
    t,u=ctx; return await patch(t,'stories',{'id':f'eq.{story_id}','author_id':f'eq.{u}'},data.model_dump())

@router.get('/stories')
async def get_stories(ctx=Depends(auth)):
    t,u=ctx; from datetime import datetime,timezone
    return await rows(t,'stories',{'select':'*','expires_at':f'gt.{datetime.now(timezone.utc).isoformat()}','order':'created_at.desc'})
@router.post('/stories/{story_id}/views')
async def view_story(story_id:str,ctx=Depends(auth)):
    t,u=ctx; return await insert(t,'story_views',{'story_id':story_id,'viewer_id':u})
@router.post('/stories/{story_id}/likes')
async def like_story(story_id:str,ctx=Depends(auth)):
    t,u=ctx; return await insert(t,'story_likes',{'story_id':story_id,'user_id':u})
@router.delete('/stories/{story_id}/likes')
async def unlike_story(story_id:str,ctx=Depends(auth)):
    t,u=ctx; return await delete(t,'story_likes',{'story_id':f'eq.{story_id}','user_id':f'eq.{u}'})
@router.post('/stories/{story_id}/comments')
async def comment_story(story_id:str,data:BodyCreate,ctx=Depends(auth)):
    t,u=ctx; return await insert(t,'story_comments',{'story_id':story_id,'author_id':u,'body':data.body})
@router.get('/stories/{story_id}/comments')
async def get_story_comments(story_id:str,ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'story_comments',{'select':'*','story_id':f'eq.{story_id}','order':'created_at.asc'})

@router.delete('/stories/{story_id}')
async def delete_story(story_id:str,ctx=Depends(auth)):
    t,u=ctx
    return await delete(t,'stories',{'id':f'eq.{story_id}','author_id':f'eq.{u}'})

@router.get('/stories/{story_id}/analytics')
async def story_analytics(story_id:str,ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'story_analytics',{'select':'*','story_id':f'eq.{story_id}'})

@router.post('/posts')
async def create_post(data:PostCreate,ctx=Depends(auth)):
    t,u=ctx; post=await insert(t,'posts',{'author_id':u,**data.model_dump()}); return post
@router.get('/feed')
async def feed(scope:str=Query('following',pattern='^(country|world|following|friends)$'),section:str=Query('All',pattern='^(Friends|Following|Trending|Channels|Community|All)$'),limit:int=Query(30,ge=1,le=100),offset:int=Query(0,ge=0),ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('get_feed_v2',t,{'p_scope':scope,'p_section':section,'p_limit':limit,'p_offset':offset})
@router.get('/posts/me/deleted')
async def my_deleted_posts(ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'posts',{'select':'*','author_id':f'eq.{u}','deleted_at':'not.is.null','order':'deleted_at.desc'})

@router.get('/posts/{post_id}/versions')
async def post_versions(post_id: UUID, ctx=Depends(auth)):
    t,u=ctx
    if not await can_manage_post(t,u,str(post_id)): raise HTTPException(404,'Post not found')
    owned=await rows(t,'posts',{'select':'id,author_id,created_at,edit_count','id':f'eq.{post_id}','limit':'1'})
    if not owned: raise HTTPException(404,'Post not found')
    return await rows(t,'post_versions',{'select':'id,post_id,body,created_at,purge_at','post_id':f'eq.{post_id}','order':'created_at.desc'})

@router.post('/posts/{post_id}/rollback/{version_id}')
async def rollback_post(post_id: UUID, version_id: UUID, ctx=Depends(auth)):
    t,u=ctx
    if not await can_manage_post(t,u,str(post_id)): raise HTTPException(404,'Post not found')
    owned=await rows(t,'posts',{'select':'id,created_at,edit_count,deleted_at','id':f'eq.{post_id}','limit':'1'})
    if not owned or owned[0].get('deleted_at'): raise HTTPException(404,'Editable post not found')
    from datetime import datetime,timezone,timedelta
    post=owned[0]
    created=datetime.fromisoformat(post['created_at'].replace('Z','+00:00'))
    if datetime.now(timezone.utc)>created+timedelta(minutes=60) or int(post.get('edit_count') or 0)>=2:
        raise HTTPException(409,'The post rollback window or edit limit has closed')
    versions=await rows(t,'post_versions',{'select':'body','id':f'eq.{version_id}','post_id':f'eq.{post_id}','purge_at':f'gt.{datetime.now(timezone.utc).isoformat()}','limit':'1'})
    if not versions: raise HTTPException(404,'That version is no longer available')
    return await patch(t,'posts',{'id':f'eq.{post_id}','deleted_at':'is.null'},{'body':versions[0]['body']})

@router.get('/posts/{post_id}')
async def get_post(post_id:str,ctx=Depends(auth)):
    t,u=ctx; result=await rows(t,'posts',{'select':'*','id':f'eq.{post_id}','deleted_at':'is.null','limit':'1'});
    if result: await gateway.rpc('record_post_view',t,{'p_post_id':post_id})
    return result
@router.patch('/posts/{post_id}')
async def edit_post(post_id:str,data:BodyCreate,ctx=Depends(auth)):
    t,u=ctx
    if not await can_manage_post(t,u,post_id): raise HTTPException(404,'Post not found')
    return await patch(t,'posts',{'id':f'eq.{post_id}','deleted_at':'is.null'},{'body':data.body})
@router.delete('/posts/{post_id}')
async def delete_post(post_id:str,ctx=Depends(auth)):
    t,u=ctx
    if not await can_manage_post(t,u,post_id): raise HTTPException(404,'Post not found')
    from datetime import datetime,timezone,timedelta
    now=datetime.now(timezone.utc); return await patch(t,'posts',{'id':f'eq.{post_id}'},{'deleted_at':now.isoformat(),'deleted_restorable_until':(now+timedelta(hours=24)).isoformat()})
@router.post('/posts/{post_id}/restore')
async def restore_post(post_id:str,ctx=Depends(auth)):
    t,u=ctx
    if not await can_manage_post(t,u,post_id): raise HTTPException(404,'Post not found')
    from datetime import datetime,timezone
    return await patch(t,'posts',{'id':f'eq.{post_id}','deleted_restorable_until':f'gt.{datetime.now(timezone.utc).isoformat()}'},{'deleted_at':None,'deleted_restorable_until':None})
@router.post('/posts/{post_id}/engagement/{kind}')
async def engage_post(post_id:str,kind:str,ctx=Depends(auth)):
    t,u=ctx
    if kind=='view': return await gateway.rpc('record_post_view',t,{'p_post_id':post_id})
    if kind not in {'like','repost','bookmark','share'}: raise HTTPException(400,'Invalid engagement kind')
    return await insert(t,'post_engagement',{'post_id':post_id,'user_id':u,'kind':kind})
@router.delete('/posts/{post_id}/engagement/{kind}')
async def remove_engagement(post_id:str,kind:str,ctx=Depends(auth)):
    t,u=ctx; return await delete(t,'post_engagement',{'post_id':f'eq.{post_id}','user_id':f'eq.{u}','kind':f'eq.{kind}'})
@router.get('/posts/{post_id}/analytics')
async def post_analytics(post_id:str,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('get_post_analytics',t,{'p_post_id':post_id})

@router.get('/profile/me/views')
async def profile_views(limit:int=Query(100,ge=1,le=100),ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'post_view_history',{'select':'post_id,first_viewed_at,last_viewed_at,recency_rank,posts(*)','user_id':f'eq.{u}','order':'recency_rank.desc','limit':str(limit)})

@router.post('/posts/{post_id}/feedback')
async def post_feedback(post_id:str,data:FeedbackCreate,ctx=Depends(auth)):
    t,u=ctx; return await gateway.request('POST','post_feedback',t,params={'on_conflict':'post_id,user_id'},body={'post_id':post_id,'user_id':u,'kind':data.kind},headers={'Prefer':'resolution=merge-duplicates,return=representation'})

@router.post('/posts/{post_id}/comments')
async def comment_post(post_id:str,data:CommentCreate,ctx=Depends(auth)):
    t,u=ctx
    payload={'post_id':post_id,'author_id':u,'body':data.body}
    if data.parent_comment_id:
        parent=await rows(t,'comments',{'select':'id,post_id','id':f'eq.{data.parent_comment_id}','deleted_at':'is.null','limit':'1'})
        if not parent or parent[0].get('post_id')!=post_id: raise HTTPException(400,'Reply target must belong to the same post')
        payload['parent_comment_id']=str(data.parent_comment_id)
    return await insert(t,'comments',payload)
@router.get('/posts/{post_id}/comments')
async def get_comments(post_id:str,ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'comments',{'select':'*','post_id':f'eq.{post_id}','deleted_at':'is.null','order':'created_at.asc'})
@router.patch('/comments/{comment_id}')
async def edit_comment(comment_id:UUID,data:BodyCreate,ctx=Depends(auth)):
    t,u=ctx
    own=await rows(t,'comments',{'select':'id,created_at','id':f'eq.{comment_id}','author_id':f'eq.{u}','deleted_at':'is.null','limit':'1'})
    if not own: raise HTTPException(404,'Comment not found')
    from datetime import datetime,timezone
    return await patch(t,'comments',{'id':f'eq.{comment_id}','author_id':f'eq.{u}','deleted_at':'is.null'},{'body':data.body,'updated_at':datetime.now(timezone.utc).isoformat()})

@router.delete('/comments/{comment_id}')
async def delete_comment(comment_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    own=await rows(t,'comments',{'select':'id,created_at','id':f'eq.{comment_id}','author_id':f'eq.{u}','deleted_at':'is.null','limit':'1'})
    if not own: raise HTTPException(404,'Comment not found')
    from datetime import datetime,timezone
    return await patch(t,'comments',{'id':f'eq.{comment_id}','author_id':f'eq.{u}'},{'deleted_at':datetime.now(timezone.utc).isoformat()})

@router.post('/comments/{comment_id}/likes')
async def like_comment(comment_id:str,ctx=Depends(auth)):
    t,u=ctx; return await gateway.request('POST','rpc/set_comment_like',t,body={'p_comment_id':comment_id,'p_active':True})
@router.delete('/comments/{comment_id}/likes')
async def unlike_comment(comment_id:str,ctx=Depends(auth)):
    t,u=ctx; return await gateway.request('POST','rpc/set_comment_like',t,body={'p_comment_id':comment_id,'p_active':False})

@router.put('/posts/{post_id}/comment-settings')
async def set_comment_settings(post_id:str,data:CommentSettings,ctx=Depends(auth)):
    t,u=ctx; return await gateway.request('POST','post_comment_settings',t,params={'on_conflict':'post_id'},body={'post_id':post_id,**data.model_dump()},headers={'Prefer':'resolution=merge-duplicates,return=representation'})
@router.post('/posts/{post_id}/quotes')
async def quote_post(post_id:str,data:BodyCreate,ctx=Depends(auth)):
    t,u=ctx; return await insert(t,'post_quotes',{'post_id':post_id,'user_id':u,'added_text':data.body})

@router.post('/devices')
async def register_device(data:dict[str,Any],ctx=Depends(auth)):
    t,u=ctx
    if not data.get('device_id'): raise HTTPException(400,'device_id required')
    from datetime import datetime,timezone
    result=await gateway.request('POST','devices',t,params={'on_conflict':'user_id,device_id'},body={'user_id':u,'device_id':data['device_id'],'label':data.get('label'),'last_seen_at':datetime.now(timezone.utc).isoformat(),'revoked_at':None},headers={'Prefer':'resolution=merge-duplicates,return=representation'})
    row=result[0] if isinstance(result,list) and result else result
    if row and row.get('id'): await gateway.attach_device_to_session(t,row['id'])
    return result
@router.get('/devices')
async def list_devices(ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'devices',{'select':'id,device_id,label,last_seen_at,revoked_at,created_at','user_id':f'eq.{u}'})
@router.post('/devices/{device_pk}/revoke')
async def revoke_device(device_pk:str,ctx=Depends(auth)):
    t,u=ctx
    from datetime import datetime,timezone
    result=await patch(t,'devices',{'id':f'eq.{device_pk}','user_id':f'eq.{u}'},{'revoked_at':datetime.now(timezone.utc).isoformat()})
    await gateway.revoke_device_sessions(device_pk,u)
    return result
@router.post('/chat-requests')
async def create_chat_request(data:ChatRequestCreate,ctx=Depends(auth)):
    t,u=ctx
    if len(data.message.strip().split())>100: raise HTTPException(422,'Message requests are limited to 100 words')
    return await gateway.rpc('create_chat_request',t,{'p_recipient_id':str(data.target_id),'p_initial_message':data.message.strip()})

@router.get('/chat-requests')
async def list_chat_requests(ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'chat_requests',{'select':'*','or':f'(recipient_id.eq.{u},sender_id.eq.{u})','order':'created_at.desc'})
@router.post('/chat-requests/{request_id}/resolve')
async def resolve_chat_request(request_id:str,accept:bool,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('resolve_chat_request',t,{'p_request_id':request_id,'p_accept':accept})

@router.get('/notifications')
async def get_notifications(limit:int=Query(50,ge=1,le=100),ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'notifications',{'select':'*','recipient_id':f'eq.{u}','order':'created_at.desc','limit':str(limit)})
@router.patch('/notifications/{notification_id}/read')
async def read_notification(notification_id:str,ctx=Depends(auth)):
    t,u=ctx; from datetime import datetime,timezone; return await patch(t,'notifications',{'id':f'eq.{notification_id}','recipient_id':f'eq.{u}'},{'read_at':datetime.now(timezone.utc).isoformat()})

@router.post('/communities')
async def create_community(data:CommunityCreate,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('create_community',t,{'p_name':data.name.strip(),'p_bio':data.bio.strip(),'p_visibility':data.visibility})

@router.post('/communities/{community_id}/invitations')
async def invite_community_member(community_id:UUID,data:CommunityInvite,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('invite_to_community',t,{'p_community_id':str(community_id),'p_user_id':str(data.user_id),'p_relation':data.relation})

@router.post('/communities/{community_id}/join')
async def join_community_member(community_id:UUID,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('join_community',t,{'p_community_id':str(community_id)})

@router.post('/community-invitations/{invitation_id}/resolve')
async def resolve_community_invitation(invitation_id:UUID,accept:bool,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('respond_community_invitation',t,{'p_invitation_id':str(invitation_id),'p_accept':accept})
@router.post('/communities/{community_id}/groups')
async def create_community_group(community_id:UUID,data:CommunityGroupCreate,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('create_community_group',t,{'p_community_id':str(community_id),'p_name':data.name.strip(),'p_bio':data.bio.strip(),'p_parent_group_id':str(data.parent_group_id) if data.parent_group_id else None})
@router.post('/channels')
async def create_channel(data:dict[str,Any],ctx=Depends(auth)):
    t,u=ctx
    if not data.get('business_name'): raise HTTPException(400,'business_name required')
    return await insert(t,'channels',{'business_name':data['business_name'],'creator_user_id':u,'login_phone_e164':data.get('login_phone_e164')})
@router.post('/channels/{channel_id}/posts')
async def create_channel_post(channel_id:UUID,data:PostCreate,ctx=Depends(auth)):
    t,u=ctx
    channel=await rows(t,'channels',{'select':'id,creator_user_id','id':f'eq.{channel_id}','limit':'1'})
    if not channel: raise HTTPException(404,'Channel not found')
    if channel[0]['creator_user_id']!=u:
        staff=await rows(t,'channel_subaccount_staff',{'select':'role,permissions','channel_id':f'eq.{channel_id}','user_id':f'eq.{u}','limit':'1'})
        admins=await rows(t,'channel_admins',{'select':'user_id','channel_id':f'eq.{channel_id}','user_id':f'eq.{u}','limit':'1'})
        allowed=bool(admins or (staff and (staff[0].get('role') in {'branch_admin','social_media_manager'} or staff[0].get('permissions',{}).get('can_publish'))))
        if not allowed: raise HTTPException(403,'Channel publishing permission required.')
    payload=data.model_dump(exclude={'community_id','origin_group_id'})
    return await insert(t,'posts',{'author_id':channel[0]['creator_user_id'],'author_kind':'channel','channel_id':str(channel_id),**payload})

@router.get('/channels/{channel_id}/admins')
async def channel_admin_list(channel_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    owner=await rows(t,'channels',{'select':'creator_user_id','id':f'eq.{channel_id}','limit':'1'})
    if not owner or owner[0]['creator_user_id']!=u: raise HTTPException(403,'Only the channel owner can view the administrator directory')
    return await rows(t,'channel_admins',{'select':'channel_id,user_id,role,created_at','channel_id':f'eq.{channel_id}','order':'created_at.asc'})

@router.get('/channels/{channel_id}/permissions')
async def channel_permissions(channel_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    channel=await rows(t,'channels',{'select':'id,creator_user_id','id':f'eq.{channel_id}','limit':'1'})
    if not channel: raise HTTPException(404,'Channel not found')
    owner=channel[0]['creator_user_id']==u
    admins=await rows(t,'channel_admins',{'select':'user_id','channel_id':f'eq.{channel_id}','user_id':f'eq.{u}','limit':'1'})
    staff=await rows(t,'channel_subaccount_staff',{'select':'role,permissions','channel_id':f'eq.{channel_id}','user_id':f'eq.{u}','limit':'1'})
    staff_permissions=(staff[0].get('permissions') or {}) if staff else {}
    can_publish=bool(owner or admins or (staff and (staff[0].get('role') in {'branch_admin','social_media_manager'} or staff_permissions.get('can_publish'))))
    return {'is_owner':owner,'is_admin':bool(admins),'can_publish':can_publish,'can_manage_admins':owner}

@router.delete('/channels/{channel_id}/admins/{user_id}')
async def remove_channel_admin(channel_id:UUID,user_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    owner=await rows(t,'channels',{'select':'creator_user_id','id':f'eq.{channel_id}','limit':'1'})
    if not owner or owner[0]['creator_user_id']!=u: raise HTTPException(403,'Only the channel owner can remove admins')
    return await delete(t,'channel_admins',{'channel_id':f'eq.{channel_id}','user_id':f'eq.{user_id}'})


@router.get('/channels/{channel_id}/executives')
async def channel_executive_directory(channel_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    channel=await rows(t,'channels',{'select':'id,creator_user_id,parent_channel_id','id':f'eq.{channel_id}','limit':'1'})
    if not channel or channel[0].get('creator_user_id')!=u: raise HTTPException(403,'Only the main account owner can view executive settings.')
    assignments=await rows(t,'channel_executive_assignments',{'select':'channel_id,user_id,role,title,assigned_by,created_at','channel_id':f'eq.{channel_id}','order':'created_at.asc'})
    ids=list(dict.fromkeys(x['user_id'] for x in assignments if x.get('user_id')))
    profiles=await gateway.service_request('GET','users',params={'select':'id,username,display_name','id':f"in.({','.join(ids)})"}) if ids else []
    by_id={x['id']:x for x in profiles}
    return [{**item,'profile':by_id.get(item['user_id'])} for item in assignments]

@router.post('/channels/{channel_id}/executives')
async def appoint_channel_executive(channel_id:UUID,data:ChannelExecutiveCreate,ctx=Depends(auth)):
    t,u=ctx
    channel=await rows(t,'channels',{'select':'id,creator_user_id,parent_channel_id,business_name','id':f'eq.{channel_id}','limit':'1'})
    if not channel or channel[0].get('creator_user_id')!=u: raise HTTPException(403,'Only the main account owner can appoint executives.')
    if data.role=='ceo' and channel[0].get('parent_channel_id'):
        raise HTTPException(400,'The CEO can only be assigned on the main Channel account.')
    username=data.username.strip().lstrip('@')
    people=await gateway.service_request('GET','users',params={'select':'id,username,display_name','username':f'ilike.{username}','deleted_at':'is.null','limit':'2'})
    if len(people)!=1: raise HTTPException(404,'That Frexpress username could not be found.')
    person=people[0]; target_id=str(person['id'])
    if data.role=='ceo':
        current=await rows(t,'channel_executive_assignments',{'select':'user_id','channel_id':f'eq.{channel_id}','role':'eq.ceo','limit':'1'})
        if current and current[0]['user_id']!=target_id:
            raise HTTPException(409,'A CEO is already assigned. Remove the current CEO before appointing another.')
        existing_user=await gateway.service_request('GET','users',params={'select':'id,ceo_channel_id','id':f'eq.{target_id}','limit':'1'})
        assigned_channel=(existing_user or [{}])[0].get('ceo_channel_id')
        if assigned_channel and str(assigned_channel)!=str(channel_id):
            raise HTTPException(409,'This user is already assigned as CEO of another main account.')
    await delete(t,'channel_executive_assignments',{'channel_id':f'eq.{channel_id}','user_id':f'eq.{target_id}'})
    await delete(t,'channel_admins',{'channel_id':f'eq.{channel_id}','user_id':f'eq.{target_id}'})
    await delete(t,'channel_subaccount_staff',{'channel_id':f'eq.{channel_id}','user_id':f'eq.{target_id}'})
    title=(data.title or '').strip() or {'ceo':'Chief Executive Officer','admin':'Administrator','manager':'Manager'}[data.role]
    assignment=await insert(t,'channel_executive_assignments',{'channel_id':str(channel_id),'user_id':target_id,'role':data.role,'title':title,'assigned_by':u})
    if data.role in {'ceo','admin'}:
        await insert(t,'channel_admins',{'channel_id':str(channel_id),'user_id':target_id,'role':'admin'})
    else:
        await insert(t,'channel_subaccount_staff',{'channel_id':str(channel_id),'user_id':target_id,'role':'social_media_manager','permissions':{'can_publish':True,'can_manage_customer_service':True},'appointed_by':u})
    if data.role=='ceo':
        now=datetime.now().astimezone().isoformat()
        await gateway.service_request('PATCH','users',params={'id':f'eq.{target_id}'},body={'ceo_designation':title,'ceo_business_name':channel[0]['business_name'],'ceo_verified_at':now,'ceo_channel_id':str(channel_id)})
    return {'status':'appointed','role':data.role,'title':title,'user_id':target_id,'username':person.get('username'),'assignment':assignment}

@router.delete('/channels/{channel_id}/executives/{user_id}')
async def revoke_channel_executive(channel_id:UUID,user_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    channel=await rows(t,'channels',{'select':'creator_user_id','id':f'eq.{channel_id}','limit':'1'})
    if not channel or channel[0].get('creator_user_id')!=u: raise HTTPException(403,'Only the main account owner can remove executives.')
    assignment=await rows(t,'channel_executive_assignments',{'select':'role','channel_id':f'eq.{channel_id}','user_id':f'eq.{user_id}','limit':'1'})
    if not assignment: raise HTTPException(404,'Executive assignment not found.')
    await delete(t,'channel_executive_assignments',{'channel_id':f'eq.{channel_id}','user_id':f'eq.{user_id}'})
    await delete(t,'channel_admins',{'channel_id':f'eq.{channel_id}','user_id':f'eq.{user_id}'})
    await delete(t,'channel_subaccount_staff',{'channel_id':f'eq.{channel_id}','user_id':f'eq.{user_id}'})
    if assignment[0].get('role')=='ceo':
        await gateway.service_request('PATCH','users',params={'id':f'eq.{user_id}','ceo_channel_id':f'eq.{channel_id}'},body={'ceo_designation':None,'ceo_business_name':None,'ceo_verified_at':None,'ceo_channel_id':None})
    return {'status':'removed','user_id':str(user_id),'role':assignment[0].get('role')}

@router.post('/channels/{channel_id}/admins')
async def add_channel_admin(channel_id:str,data:FollowAction,ctx=Depends(auth)):
    t,u=ctx; return await insert(t,'channel_admins',{'channel_id':channel_id,'user_id':data.target_id,'role':'admin'})
@router.post('/posts/{post_id}/comment-allowlist')
async def add_comment_allowlist(post_id:str,data:FollowAction,ctx=Depends(auth)):
    t,u=ctx; return await insert(t,'comment_allowlist',{'post_id':post_id,'user_id':data.target_id})
@router.delete('/posts/{post_id}/comment-allowlist/{user_id}')
async def remove_comment_allowlist(post_id:str,user_id:str,ctx=Depends(auth)):
    t,u=ctx; return await delete(t,'comment_allowlist',{'post_id':f'eq.{post_id}','user_id':f'eq.{user_id}'})

@router.patch('/community-groups/{group_id}/nickname')
async def set_community_nickname(group_id:UUID,data:CommunityNickname,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('set_community_group_nickname',t,{'p_group_id':str(group_id),'p_nickname':data.nickname,'p_tag_color':data.tag_color})

@router.post('/communities/{community_id}/admins')
async def appoint_community_admin(community_id:UUID,data:CommunityAdminAppointment,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('appoint_community_group_admin',t,{'p_community_id':str(community_id),'p_group_id':str(data.group_id) if data.group_id else None,'p_user_id':str(data.user_id),'p_position_tag':data.position_tag or ''})

@router.get('/communities/{community_id}/admins')
async def list_community_admins(community_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'community_admins',{'select':'id,community_id,group_id,user_id,admin_type,position_tag,appointed_by,created_at','community_id':f'eq.{community_id}','order':'created_at.asc'})

@router.delete('/communities/admins/{admin_id}')
async def remove_community_admin(admin_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('remove_community_group_admin',t,{'p_admin_id':str(admin_id)})

@router.get('/communities/{community_id}/announcements')
async def get_community_announcements(community_id:UUID,group_id:UUID|None=None,ctx=Depends(auth)):
    t,u=ctx
    params={'select':'*','community_id':f'eq.{community_id}','order':'is_pinned.desc,created_at.desc'}
    params['group_id']=f'eq.{group_id}' if group_id else 'is.null'
    return await rows(t,'community_announcements',params)

@router.post('/communities/{community_id}/announcements')
async def create_community_announcement(community_id:UUID,data:CommunityAnnouncementCreate,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('create_community_announcement',t,{'p_community_id':str(community_id),'p_group_id':str(data.group_id) if data.group_id else None,'p_body':data.body.strip()})

@router.post('/community-announcements/{announcement_id}/pin')
async def pin_community_announcement(announcement_id:UUID,pinned:bool,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('pin_community_announcement',t,{'p_announcement_id':str(announcement_id),'p_pinned':pinned})

@router.patch('/community-groups/{group_id}/anonymous-mode')
async def set_community_anonymous_mode(group_id:UUID,data:AnonymousMode,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('set_community_anonymous_enabled',t,{'p_group_id':str(group_id),'p_enabled':data.enabled})

@router.patch('/community-groups/{group_id}/messaging')
async def set_community_group_messaging_route(group_id:UUID,data:CommunityGroupMessaging,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('set_community_group_messaging',t,{'p_group_id':str(group_id),'p_manual_admin_only':data.manual_admin_only,'p_schedule_enabled':data.schedule_enabled,'p_schedule_days':data.schedule_days,'p_lock_time':data.lock_time,'p_reopen_time':data.reopen_time,'p_timezone':data.timezone})

@router.get('/channels')
async def channels(ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'channels',{'select':'*','order':'created_at.desc'})
@router.get('/channels/{channel_id}')
async def channel_detail(channel_id:str,ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'channels',{'select':'*','id':f'eq.{channel_id}','limit':'1'})
@router.get('/communities')
async def communities(ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'communities',{'select':'*','order':'created_at.desc'})
@router.get('/communities/{community_id}/groups')
async def community_groups(community_id:str,ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'community_groups',{'select':'*','community_id':f'eq.{community_id}','order':'created_at.asc'})

@router.get('/communities/{community_id}/feed')
async def community_feed(community_id:UUID,limit:int=Query(40,ge=1,le=100),offset:int=Query(0,ge=0),ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('get_community_feed',t,{'p_community_id':str(community_id),'p_scope':'world','p_limit':limit,'p_offset':offset})

@router.get('/community-groups/{group_id}/messages')
async def community_group_messages(group_id:UUID,ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'community_group_messages',{'select':'id,group_id,sender_id,body,is_pinned,pinned_at,created_at','group_id':f'eq.{group_id}','deleted_at':'is.null','order':'created_at.asc','limit':'200'})

@router.post('/community-groups/{group_id}/messages')
async def send_community_group_message(group_id:UUID,data:BodyCreate,ctx=Depends(auth)):
    t,u=ctx; return await insert(t,'community_group_messages',{'group_id':str(group_id),'sender_id':u,'body':data.body.strip()})

@router.post('/community-group-messages/{message_id}/pin')
async def pin_community_group_message(message_id:UUID,pinned:bool,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('pin_community_group_message',t,{'p_message_id':str(message_id),'p_pinned':pinned})

@router.delete('/community-group-messages/{message_id}')
async def delete_community_group_message(message_id:UUID,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('delete_community_group_message',t,{'p_message_id':str(message_id)})

@router.post('/community-groups/{group_id}/anonymous')
async def submit_community_anonymous(group_id:UUID,data:BodyCreate,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('submit_community_anonymous_text',t,{'p_group_id':str(group_id),'p_body':data.body.strip()})

@router.get('/community-groups/{group_id}/anonymous')
async def get_community_anonymous(group_id:UUID,ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'community_anonymous_submissions',{'select':'id,group_id,body,created_at','group_id':f'eq.{group_id}','order':'created_at.desc','limit':'500'})

@router.get('/community-groups/{group_id}/polls')
async def get_community_group_polls(group_id:UUID,ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'community_polls',{'select':'*','group_id':f'eq.{group_id}','order':'created_at.desc','limit':'100'})

@router.post('/community-group-messages/{message_id}/view')
async def record_community_group_message_view(message_id:UUID,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('record_community_group_message_view',t,{'p_message_id':str(message_id)})

@router.get('/community-group-messages/{message_id}/view-count')
async def community_group_message_view_count(message_id:UUID,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('get_community_group_message_view_count',t,{'p_message_id':str(message_id)})

@router.post('/community-polls/{poll_id}/close')
async def close_community_poll(poll_id:UUID,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('close_community_poll',t,{'p_poll_id':str(poll_id)})

@router.post('/community-groups/{group_id}/polls')
async def create_community_group_poll(group_id:UUID,data:CommunityPollCreate,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('create_community_poll',t,{'p_group_id':str(group_id),'p_question':data.question,'p_options':data.options,'p_results_visibility':data.results_visibility,'p_lifecycle':data.lifecycle,'p_expires_at':data.expires_at})

@router.post('/community-polls/{poll_id}/vote')
async def vote_community_poll(poll_id:UUID,data:dict[str,str],ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('cast_community_poll_vote',t,{'p_poll_id':str(poll_id),'p_option_id':data.get('option_id','')})

@router.get('/community-polls/{poll_id}/results')
async def community_poll_results(poll_id:UUID,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('get_community_poll_results',t,{'p_poll_id':str(poll_id)})

@router.post('/community-groups/{group_id}/join')
async def join_community_group(group_id: UUID, ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('join_community_group',t,{'p_group_id':str(group_id)})

@router.delete('/community-groups/{group_id}/leave')
async def leave_community_group(group_id: UUID, ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('leave_community_group',t,{'p_group_id':str(group_id)})

@router.get('/community-groups/{group_id}/members')
async def community_group_members(group_id: UUID, ctx=Depends(auth)):
    t,u=ctx
    group=await rows(t,'community_groups',{'select':'id','id':f'eq.{group_id}','limit':'1'})
    if not group: raise HTTPException(404,'Community group not found')
    return await rows(t,'community_group_members',{'select':'group_id,user_id,nickname,tag_color,joined_at','group_id':f'eq.{group_id}'})


# BuizHub: professional identity and business-only conversations are separate from ordinary Chats.
class BuizProfileUpsert(BaseModel):
    business_name: str = Field(default='', max_length=120)
    category: str = Field(default='', max_length=80)
    location: str = Field(default='', max_length=160)
    phone: str = Field(default='', max_length=40)
    contact_email: str = Field(default='', max_length=254)
    bio: str = Field(default='', max_length=1500)
    skills: list[str] = Field(default_factory=list, max_length=5)
    portfolio_url: str | None = Field(default=None, max_length=500)
    include_in_feed: bool = False
class BuizListingCreate(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    description: str = Field(min_length=1, max_length=4000)
    kind: str = Field(pattern='^(service|product)$')
    price_amount: float | None = Field(default=None, ge=0)
class BusinessTransactionCreate(BaseModel):
    professional_id: UUID
    listing_id: UUID | None = None
    request_text: str = Field(min_length=1, max_length=4000)
    request_kind: str = Field(default='service', pattern='^(goods|service)$')
    budget_amount: float | None = Field(default=None, ge=0)
class BusinessTransactionUpdate(BaseModel):
    status: str = Field(pattern='^(accepted|discussion|delivered|received|reviewed|declined|cancelled)$')
    agreed_amount: float | None = Field(default=None, ge=0)
    delivery_date: str | None = None
    delivery_note: str | None = Field(default=None, max_length=2000)
class BusinessReviewCreate(BaseModel):
    rating: int = Field(ge=1, le=5)
    body: str = Field(default='', max_length=2000)
class BusinessBroadcastCreate(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    body: str = Field(min_length=1, max_length=2000)
    recipient_ids: list[UUID] = Field(min_length=1)

@router.get('/buizhub/me')
async def buizhub_my_profile(ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    data=await rows(t,'business_profiles',{'select':'*','user_id':f'eq.{u}','limit':'1'})
    return data[0] if data else None

@router.put('/buizhub/me')
async def buizhub_upsert_profile(data:BuizProfileUpsert,ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    skills=list(dict.fromkeys(x.strip() for x in data.skills if x.strip()))[:5]
    if data.portfolio_url and not data.portfolio_url.startswith(('https://','http://')):
        raise HTTPException(422,'Portfolio URL must use HTTP or HTTPS')
    existing=await rows(t,'business_profiles',{'select':'id','user_id':f'eq.{u}','limit':'1'})
    payload={'user_id':u,'business_name':data.business_name.strip(),'category':data.category.strip(),'location':data.location.strip(),'phone':data.phone.strip(),'contact_email':data.contact_email.strip(),'bio':data.bio,'skills':skills,'portfolio_url':data.portfolio_url,'include_in_feed':data.include_in_feed}
    if existing:
        result=await patch(t,'business_profiles',{'user_id':f'eq.{u}'},payload)
        return result[0] if result else payload
    result=await insert(t,'business_profiles',payload)
    return result[0] if isinstance(result,list) and result else result

@router.get('/buizhub/gigs')
async def buizhub_listings(q:str|None=None,ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    params={'select':'*,business_profiles!inner(user_id,bio,business_name,category,location,include_in_feed)','status':'eq.active','order':'created_at.desc','limit':'60'}
    data=await rows(t,'business_listings',params)
    if q:
        term=q.casefold()
        data=[x for x in data if term in (x.get('title','')+' '+x.get('description','')).casefold()]
    return data

@router.post('/buizhub/gigs')
async def buizhub_create_listing(data:BuizListingCreate,ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    profile=await rows(t,'business_profiles',{'select':'user_id','user_id':f'eq.{u}','limit':'1'})
    if not profile: raise HTTPException(403,'Create your professional profile before publishing a BuizHub listing')
    result=await insert(t,'business_listings',{'user_id':u,'title':data.title,'description':data.description,'kind':data.kind,'price_amount':data.price_amount})
    return result[0] if isinstance(result,list) and result else result

@router.get('/buizhub/transactions')
async def buizhub_transactions(ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    rows_data=await rows(t,'business_transaction_members',{'select':'transaction_id,business_transactions(*)','user_id':f'eq.{u}','order':'created_at.desc','limit':'300'})
    counts={}
    for item in reversed(rows_data):
        tx=item.get('business_transactions') or {}; key=tx.get('professional_id'); counts[key]=counts.get(key,0)+1; tx['repeat_number']=counts[key]
    return rows_data

@router.post('/buizhub/transactions')
async def buizhub_create_transaction(data:BusinessTransactionCreate,ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    if str(data.professional_id)==u: raise HTTPException(400,'You cannot open a transaction with your own professional profile')
    prof=await rows(t,'business_profiles',{'select':'user_id','user_id':f'eq.{data.professional_id}','limit':'1'})
    if not prof: raise HTTPException(404,'Professional profile not found')
    if data.listing_id:
        listing=await rows(t,'business_listings',{'select':'id,user_id,kind,status','id':f'eq.{data.listing_id}','user_id':f'eq.{data.professional_id}','status':'eq.active','limit':'1'})
        if not listing: raise HTTPException(404,'This listing is no longer available')
        expected='goods' if listing[0].get('kind')=='product' else 'service'
        if data.request_kind!=expected: raise HTTPException(422,'The enquiry type does not match this listing')
    result=await insert(t,'business_transactions',{'customer_id':u,'professional_id':str(data.professional_id),'listing_id':str(data.listing_id) if data.listing_id else None,'request_text':data.request_text,'request_kind':data.request_kind,'budget_amount':data.budget_amount,'status':'requested'})
    tx=result[0] if isinstance(result,list) else result
    return tx

@router.get('/buizhub/inbox')
async def buizhub_inbox(ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    rows_data=await rows(t,'business_transaction_members',{'select':'transaction_id,business_transactions(id,customer_id,professional_id,status,request_text,request_kind,agreed_amount,delivery_date,delivery_note,chat_id,listing_id,created_at,delivered_at)','user_id':f'eq.{u}','order':'created_at.desc','limit':'300'})
    counts={}
    for item in reversed(rows_data):
        tx=item.get('business_transactions') or {}; key=tx.get('customer_id'); counts[key]=counts.get(key,0)+1; tx['repeat_number']=counts[key]
    return rows_data

@router.get('/buizhub/customers')
async def buizhub_customers(ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    contacts=await rows(t,'business_customer_contacts',{'select':'customer_id,first_contact_at','professional_id':f'eq.{u}','order':'first_contact_at.desc','limit':'5000'})
    ids=[x['customer_id'] for x in contacts]
    profiles=await rows(t,'public_profiles',{'select':'id,username,display_name','id':f'in.({",".join(ids)})','limit':'5000'}) if ids else []
    by_id={x['id']:x for x in profiles}
    return [{**x,'profile':by_id.get(x['customer_id'],{})} for x in contacts]

@router.get('/buizhub/broadcasts')
async def buizhub_broadcasts(ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    return await rows(t,'business_broadcasts',{'select':'*','professional_id':f'eq.{u}','order':'created_at.desc','limit':'300'})

@router.get('/buizhub/broadcast-messages')
async def buizhub_broadcast_messages(ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    deliveries=await rows(t,'business_broadcast_deliveries',{'select':'id,chat_id,transaction_id,delivered_at,business_broadcasts(title,body,professional_id,created_at)','customer_id':f'eq.{u}','order':'delivered_at.desc','limit':'500'})
    return deliveries

@router.post('/buizhub/broadcasts')
async def buizhub_broadcast(data:BusinessBroadcastCreate,ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    requested=list(dict.fromkeys(str(x) for x in data.recipient_ids))
    allowed=await rows(t,'business_customer_contacts',{'select':'customer_id','professional_id':f'eq.{u}','customer_id':f'in.({",".join(requested)})','limit':str(len(requested))})
    eligible={x['customer_id'] for x in allowed}
    if len(eligible)!=len(requested):
        raise HTTPException(403,'Broadcast recipients must be customers who previously initiated contact with this professional profile')
    result=await insert(t,'business_broadcasts',{'professional_id':u,'title':data.title,'body':data.body,'recipient_ids':list(eligible),'delivery_mode':'individual_business_threads'})
    broadcast=result[0] if isinstance(result,list) and result else result
    if broadcast and broadcast.get('id'):
        deliveries=[]
        for customer_id in eligible:
            threads=await rows(t,'business_transactions',{'select':'id,chat_id','professional_id':f'eq.{u}','customer_id':f'eq.{customer_id}','order':'created_at.desc','limit':'1'})
            deliveries.append({'broadcast_id':broadcast['id'],'professional_id':u,'customer_id':customer_id,'chat_id':threads[0].get('chat_id') if threads else None,'transaction_id':threads[0].get('id') if threads else None})
        if deliveries: await insert(t,'business_broadcast_deliveries',deliveries)
    return broadcast

@router.get('/buizhub/transactions/{transaction_id}')
async def buizhub_transaction_detail(transaction_id:UUID,ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    tx=await rows(t,'business_transactions',{'select':'id,customer_id,professional_id,request_text,request_kind,budget_amount,agreed_amount,status,created_at,delivery_date,delivery_note,chat_id','id':f'eq.{transaction_id}','limit':'1'})
    if not tx or u not in {str(tx[0]['customer_id']),str(tx[0]['professional_id'])}: raise HTTPException(404,'Business conversation not found')
    return tx[0]

@router.get('/buizhub/transactions/{transaction_id}/broadcasts')
async def buizhub_transaction_broadcasts(transaction_id:UUID,ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    tx=await rows(t,'business_transactions',{'select':'id,customer_id,professional_id','id':f'eq.{transaction_id}','limit':'1'})
    if not tx or u not in {str(tx[0]['customer_id']),str(tx[0]['professional_id'])}: raise HTTPException(404,'Business conversation not found')
    return await rows(t,'business_broadcast_deliveries',{'select':'id,chat_id,transaction_id,delivered_at,business_broadcasts(title,body,professional_id,created_at)','transaction_id':f'eq.{transaction_id}','order':'delivered_at.asc','limit':'500'})

@router.patch('/buizhub/transactions/{transaction_id}')
async def buizhub_update_transaction(transaction_id:UUID,data:BusinessTransactionUpdate,ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    from datetime import datetime,timezone
    t,u=ctx
    tx=await rows(t,'business_transactions',{'select':'*','id':f'eq.{transaction_id}','limit':'1'})
    if not tx: raise HTTPException(404,'Business enquiry not found')
    row=tx[0]; seller=str(row['professional_id'])==u; buyer=str(row['customer_id'])==u
    if not seller and not buyer: raise HTTPException(403,'Transaction participant required')
    status=data.status
    if status in {'accepted','discussion','delivered','declined'} and not seller: raise HTTPException(403,'Only the professional can update this stage')
    if status in {'received','reviewed'} and not buyer: raise HTTPException(403,'Only the customer can update this stage')
    allowed={
      'accepted':{'requested'},'discussion':{'accepted','discussion'},'delivered':{'discussion','accepted'},
      'received':{'delivered'},'reviewed':{'received'},'declined':{'requested','accepted'},'cancelled':{'requested','accepted','discussion'}
    }
    if row['status'] not in allowed.get(status,set()): raise HTTPException(409,f'Cannot move this enquiry from {row["status"]} to {status}')
    payload={'status':status}
    if status=='delivered':
      if data.agreed_amount is None or not data.delivery_date: raise HTTPException(422,'Enter the agreed price and delivery date before marking delivered')
      payload.update({'agreed_amount':data.agreed_amount,'delivery_date':data.delivery_date,'delivery_note':data.delivery_note or '','delivered_at':datetime.now(timezone.utc).isoformat()})
    result=await patch(t,'business_transactions',{'id':f'eq.{transaction_id}'},payload)
    return result[0] if isinstance(result,list) and result else result

@router.post('/buizhub/transactions/{transaction_id}/review')
async def buizhub_review(transaction_id:UUID,data:BusinessReviewCreate,ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    tx=await rows(t,'business_transactions',{'select':'id,customer_id,professional_id,status','id':f'eq.{transaction_id}','limit':'1'})
    if not tx or str(tx[0]['customer_id'])!=u: raise HTTPException(404,'Completed customer transaction not found')
    if tx[0]['status'] not in {'received','reviewed','completed'}: raise HTTPException(409,'Mark the order received before reviewing')
    result=await insert(t,'business_reviews',{'transaction_id':str(transaction_id),'reviewer_id':u,'reviewee_id':tx[0]['professional_id'],'rating':data.rating,'body':data.body})
    await patch(t,'business_transactions',{'id':f'eq.{transaction_id}'},{'status':'reviewed'})
    return result[0] if isinstance(result,list) and result else result

@router.get('/buizhub/reviews')
async def buizhub_reviews(ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    return await rows(t,'business_reviews',{'select':'*','reviewee_id':f'eq.{u}','order':'created_at.desc','limit':'300'})

@router.get('/buizhub/stats')
async def buizhub_stats(ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    from datetime import datetime,timezone,timedelta
    t,u=ctx
    txs=await rows(t,'business_transactions',{'select':'id,status,agreed_amount,created_at','professional_id':f'eq.{u}','limit':'5000'})
    reviews=await rows(t,'business_reviews',{'select':'rating','reviewee_id':f'eq.{u}','limit':'5000'})
    now=datetime.now(timezone.utc)
    def total_since(days:int):
        since=now-timedelta(days=days)
        return sum(float(x.get('agreed_amount') or 0) for x in txs if x.get('status') in {'received','reviewed','completed'} and datetime.fromisoformat(x['created_at'].replace('Z','+00:00'))>=since)
    successful=[x for x in txs if x.get('status') in {'received','reviewed','completed'}]
    failed=[x for x in txs if x.get('status') in {'declined','cancelled','issue_reported'}]
    return {'total_transactions':len(txs),'successful_deals':len(successful),'failed_deals':len(failed),'revenue':{'weekly':total_since(7),'monthly':total_since(30),'yearly':total_since(365)},'average_rating':round(sum(x['rating'] for x in reviews)/len(reviews),2) if reviews else None,'review_count':len(reviews)}

@router.post('/buizhub/posts')
async def buizhub_create_post(data:dict,ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    prof=await rows(t,'business_profiles',{'select':'id,business_name','user_id':f'eq.{u}','limit':'1'})
    if not prof: raise HTTPException(403,'Create your professional profile first')
    body=str(data.get('body') or '').strip()
    if not body or len(body)>10000: raise HTTPException(422,'Post text must contain 1–10000 characters')
    post_type=data.get('post_type','normal')
    if post_type not in {'normal','countdown'}: raise HTTPException(422,'Invalid business post type')
    expires_at=data.get('expires_at') if post_type=='countdown' else None
    payload={'author_id':u,'author_kind':'user','channel_id':None,'business_profile_id':prof[0]['id'],'body':body,'visibility':'global','excluded_ids':[],'post_type':post_type,'expires_at':expires_at}
    result=await insert(t,'posts',payload)
    return result[0] if isinstance(result,list) and result else result

async def enrich_business_posts(t, user_id: str, posts: list[dict]):
    ids=[str(p['id']) for p in posts if p.get('id')]
    if not ids:return posts
    likes=await rows(t,'post_engagement',{'select':'post_id,user_id','post_id':f'in.({",".join(ids)})','kind':'eq.like','limit':'10000'})
    comments=await rows(t,'comments',{'select':'post_id','post_id':f'in.({",".join(ids)})','deleted_at':'is.null','limit':'20000'})
    like_counts={};liked=set();comment_counts={}
    for item in likes:
        key=item['post_id'];like_counts[key]=like_counts.get(key,0)+1
        if str(item.get('user_id'))==user_id:liked.add(key)
    for item in comments:
        key=item['post_id'];comment_counts[key]=comment_counts.get(key,0)+1
    for post in posts:
        post['like_count']=like_counts.get(post['id'],0);post['liked_by_me']=post['id'] in liked;post['comment_count']=comment_counts.get(post['id'],0)
    return posts

@router.get('/buizhub/my-feed')
async def buizhub_my_feed(ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    prof=await rows(t,'business_profiles',{'select':'id,business_name,category','user_id':f'eq.{u}','limit':'1'})
    if not prof:return []
    posts=await rows(t,'posts',{'select':'*','business_profile_id':f'eq.{prof[0]["id"]}','deleted_at':'is.null','order':'created_at.desc','limit':'100'})
    for post in posts: post['business_profile']=prof[0]
    return await enrich_business_posts(t,u,posts)

@router.get('/buizhub/feed-subscriptions')
async def buizhub_feed_subscriptions(ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    return await rows(t,'business_feed_subscriptions',{'select':'professional_id,created_at','user_id':f'eq.{u}','order':'created_at.desc','limit':'5000'})

@router.post('/buizhub/feed-subscriptions/{professional_id}')
async def buizhub_add_feed_subscription(professional_id:UUID,ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    profile=await rows(t,'business_profiles',{'select':'user_id,include_in_feed','user_id':f'eq.{professional_id}','limit':'1'})
    if not profile or not profile[0].get('include_in_feed'): raise HTTPException(404,'This professional profile is not currently included in BuisSpace feeds')
    if str(professional_id)==u: raise HTTPException(400,'You cannot add your own professional profile to your customer feed')
    result=await insert(t,'business_feed_subscriptions',{'user_id':u,'professional_id':str(professional_id)})
    return result[0] if isinstance(result,list) and result else result

@router.delete('/buizhub/feed-subscriptions/{professional_id}')
async def buizhub_remove_feed_subscription(professional_id:UUID,ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    await gateway.request('DELETE','business_feed_subscriptions',t,params={'user_id':f'eq.{u}','professional_id':f'eq.{professional_id}'})
    return {'status':'removed'}

@router.get('/buizhub/feed')
async def buizhub_feed(ctx=Depends(auth)):
    raise HTTPException(status_code=410,detail='Legacy Business Space workflow retired. Use Professional Identity, Business Space enquiries and Tech Market contextual chats.')
    t,u=ctx
    subscriptions=await rows(t,'business_feed_subscriptions',{'select':'professional_id','user_id':f'eq.{u}','limit':'5000'})
    professionals=[x['professional_id'] for x in subscriptions]
    if not professionals:return []
    profs=await rows(t,'business_profiles',{'select':'id,user_id,business_name,category','user_id':f'in.({",".join(professionals)})','include_in_feed':'eq.true','limit':'5000'})
    ids=[x['id'] for x in profs]
    if not ids:return []
    posts=await rows(t,'posts',{'select':'*','business_profile_id':f'in.({",".join(ids)})','deleted_at':'is.null','order':'created_at.desc','limit':'200'})
    by_id={x['id']:x for x in profs}
    for post in posts: post['business_profile']=by_id.get(post.get('business_profile_id'),{})
    return await enrich_business_posts(t,u,posts)

# -----------------------------------------------------------------------------
# Professional identity, Tech Market, Public Figure and Channel verification.
# -----------------------------------------------------------------------------
import hashlib, secrets, re, json
from urllib.parse import urlparse
import httpx
from .config import settings

class ProfessionalProfileCreate(BaseModel):
    display_name: str | None = Field(default=None,max_length=120)
    headline: str | None = Field(default=None,max_length=180)
    biography: str = Field(default='',max_length=4000)
    location: str | None = Field(default=None,max_length=160)
    services_enabled: bool = False
    goods_enabled: bool = False
    visibility: str = Field(default='public',pattern='^(public|private)$')
class ServiceOfferingCreate(BaseModel):
    tag: str = Field(min_length=2,max_length=60)
    title: str = Field(min_length=2,max_length=120)
    description: str = Field(min_length=20,max_length=5000)
    deliverables: list[str] = Field(default_factory=list,max_length=30)
    skills: list[str] = Field(default_factory=list,max_length=30)
    portfolio_urls: list[str] = Field(default_factory=list,max_length=20)
    service_mode: str = Field(default='remote',pattern='^(remote|onsite|both)$')
    pricing_model: str = Field(default='quote',pattern='^(fixed|hourly|starting_at|quote|negotiable)$')
    price_amount: float | None = Field(default=None,ge=0)
    currency: str = Field(default='NGN',min_length=3,max_length=3)
    availability: str | None = Field(default=None,max_length=300)
class ShopCreate(BaseModel):
    name: str = Field(min_length=2,max_length=100)
    handle: str = Field(min_length=3,max_length=40,pattern=r'^[A-Za-z0-9_.-]+$')
    category: str = Field(min_length=2,max_length=80)
    description: str = Field(min_length=20,max_length=3000)
    location: str | None = Field(default=None,max_length=160)
    delivery_information: str | None = Field(default=None,max_length=1000)
    collection_information: str | None = Field(default=None,max_length=1000)
class ProductCreate(BaseModel):
    name: str = Field(min_length=2,max_length=160)
    category: str = Field(min_length=2,max_length=80)
    subcategory: str | None = Field(default=None,max_length=80)
    description: str = Field(min_length=20,max_length=5000)
    price_amount: float | None = Field(default=None,ge=0)
    currency: str = Field(default='NGN',min_length=3,max_length=3)
    price_negotiable: bool = False
    quantity_available: int | None = Field(default=None,ge=0)
    stock_status: str = Field(default='available',pattern='^(available|limited|out_of_stock|made_to_order|preorder)$')
    condition: str | None = Field(default=None,pattern='^(new|used|refurbished|not_applicable)$')
    specifications: dict[str,Any] = Field(default_factory=dict)
    variants: list[dict[str,Any]] = Field(default_factory=list,max_length=100)
    assets_metadata: list[dict[str,Any]] = Field(default_factory=list,max_length=20)
    warranty_information: str | None = Field(default=None,max_length=1000)
    delivery_information: str | None = Field(default=None,max_length=1000)
class TechListingCreate(BaseModel):
    title: str = Field(min_length=3,max_length=160)
    listing_type: str = Field(pattern='^(application|website|api_tool|prototype|concept|technical_opportunity)$')
    category: str = Field(min_length=2,max_length=80)
    summary: str = Field(min_length=20,max_length=500)
    description: str = Field(min_length=40,max_length=10000)
    target_users: str | None = Field(default=None,max_length=1000)
    problem_statement: str | None = Field(default=None,max_length=3000)
    solution_description: str | None = Field(default=None,max_length=3000)
    features: list[str] = Field(default_factory=list,max_length=50)
    technical_details: dict[str,Any] = Field(default_factory=dict)
    status: str = Field(default='concept',pattern='^(concept|design_prototype|in_development|working_demo|released|established)$')
    demo_url: str | None = Field(default=None,max_length=1000)
    documentation_url: str | None = Field(default=None,max_length=1000)
    commercial_intent: list[str] = Field(default_factory=list,max_length=10)
    asking_price: float | None = Field(default=None,ge=0)
    currency: str = Field(default='NGN',min_length=3,max_length=3)
    pricing_note: str | None = Field(default=None,max_length=1000)
    rights_declaration: str = Field(min_length=20,max_length=2000)
    support_information: str | None = Field(default=None,max_length=2000)
class TechEnquiryCreate(BaseModel):
    enquiry_kind: str = Field(pattern='^(product_question|demo_request|licensing|acquisition|collaboration|custom_development|other)$')
    message: str = Field(min_length=10,max_length=4000)
class PublicFigureStart(BaseModel):
    full_name: str = Field(min_length=3,max_length=160)
    social_links: list[str] = Field(min_length=2,max_length=10)
    selected_entity: dict[str,Any] = Field(default_factory=dict)
class PublicFigureAnswers(BaseModel):
    answers: list[str] = Field(min_length=3,max_length=10)
    liveness_provider_reference: str | None = Field(default=None,max_length=500)
class ChannelStart(BaseModel):
    business_name: str = Field(min_length=2,max_length=160)
    category: str = Field(min_length=2,max_length=100)
    official_domain: str = Field(min_length=4,max_length=253)

async def _owner_professional(token:str, user_id:str):
    found=await rows(token,'professional_profiles',{'select':'*','user_id':f'eq.{user_id}','limit':'1'})
    return found[0] if found else None

@router.get('/professional/me')
async def professional_me(ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'professional_profiles',{'select':'*','user_id':f'eq.{u}','limit':'1'})

@router.post('/professional/me')
async def professional_create(data:ProfessionalProfileCreate,ctx=Depends(auth)):
    t,u=ctx
    if not (data.services_enabled or data.goods_enabled): raise HTTPException(422,'Enable Services, Goods or both.')
    current=await rows(t,'professional_profiles',{'select':'id','user_id':f'eq.{u}','limit':'1'})
    if current: raise HTTPException(409,'A Professional Identity already exists for this account.')
    return await insert(t,'professional_profiles',{'user_id':u,**data.model_dump()})

@router.patch('/professional/me')
async def professional_update(data:ProfessionalProfileCreate,ctx=Depends(auth)):
    t,u=ctx
    if not (data.services_enabled or data.goods_enabled): raise HTTPException(422,'At least one professional capability must remain enabled.')
    return await patch(t,'professional_profiles',{'user_id':f'eq.{u}'},data.model_dump())

@router.get('/professional/services')
async def professional_services(professional_id:str|None=None,ctx=Depends(auth)):
    t,u=ctx
    params={'select':'*','order':'created_at.desc'}
    if professional_id: params['professional_id']=f'eq.{professional_id}'
    else:
        p=await _owner_professional(t,u)
        params['professional_id']=f"eq.{p['id']}" if p else 'eq.00000000-0000-0000-0000-000000000000'
    return await rows(t,'professional_services',params)

@router.post('/professional/services')
async def professional_service_create(data:ServiceOfferingCreate,ctx=Depends(auth)):
    t,u=ctx; p=await _owner_professional(t,u)
    if not p or not p.get('services_enabled'): raise HTTPException(409,'Enable Services on your Professional Identity first.')
    count=await rows(t,'professional_services',{'select':'id','professional_id':f"eq.{p['id']}"})
    if len(count)>=5: raise HTTPException(409,'A Professional Identity can contain up to five service offerings.')
    return await insert(t,'professional_services',{'professional_id':p['id'],**data.model_dump()})

@router.get('/professional/shops')
async def professional_shops(professional_id:str|None=None,ctx=Depends(auth)):
    t,u=ctx; params={'select':'*','order':'created_at.desc'}
    if professional_id: params['professional_id']=f'eq.{professional_id}'
    else: params['professional_id']=f'in.({(await _owner_professional(t,u) or {}).get("id", "00000000-0000-0000-0000-000000000000")})'
    return await rows(t,'professional_shops',params)

@router.post('/professional/shops')
async def professional_shop_create(data:ShopCreate,ctx=Depends(auth)):
    t,u=ctx; p=await _owner_professional(t,u)
    if not p or not p.get('goods_enabled'): raise HTTPException(409,'Enable Goods on your Professional Identity first.')
    count=await rows(t,'professional_shops',{'select':'id','professional_id':f"eq.{p['id']}"})
    if len(count)>=5: raise HTTPException(409,'A Goods identity can contain up to five shops.')
    return await insert(t,'professional_shops',{'professional_id':p['id'],**data.model_dump()})

@router.get('/professional/shops/{shop_id}/products')
async def professional_products(shop_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'professional_products',{'select':'*','shop_id':f'eq.{shop_id}','order':'created_at.desc'})

@router.post('/professional/shops/{shop_id}/products')
async def professional_product_create(shop_id:UUID,data:ProductCreate,ctx=Depends(auth)):
    t,u=ctx
    shop=await rows(t,'professional_shops',{'select':'id,professional_id','id':f'eq.{shop_id}','limit':'1'})
    if not shop: raise HTTPException(404,'Shop not found')
    p=await rows(t,'professional_profiles',{'select':'user_id','id':f"eq.{shop[0]['professional_id']}",'limit':'1'})
    if not p or p[0]['user_id']!=u: raise HTTPException(403,'Only the shop owner can manage products.')
    return await insert(t,'professional_products',{'shop_id':str(shop_id),**data.model_dump()})

@router.get('/tech-market/listings')
async def tech_market_listings(q:str|None=None,listing_type:str|None=None,category:str|None=None,ctx=Depends(auth)):
    t,u=ctx; params={'select':'*','moderation_status':'eq.approved','order':'created_at.desc','limit':'100'}
    if listing_type: params['listing_type']=f'eq.{listing_type}'
    if category: params['category']=f'eq.{category}'
    if q:
        safe_q=re.sub(r'[^A-Za-z0-9 _.-]',' ',q[:80]).strip()
        if safe_q: params['or']=f'(title.ilike.*{safe_q}*,summary.ilike.*{safe_q}*,description.ilike.*{safe_q}*)'
    return await rows(t,'tech_market_listings',params)

@router.get('/tech-market/mine')
async def tech_market_mine(ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'tech_market_listings',{'select':'*','owner_user_id':f'eq.{u}','order':'created_at.desc'})

@router.post('/tech-market/listings')
async def tech_market_create(data:TechListingCreate,ctx=Depends(auth)):
    t,u=ctx
    for url in (data.demo_url,data.documentation_url):
        if url and urlparse(url).scheme not in {'https','http'}: raise HTTPException(422,'Demo and documentation links must use HTTP or HTTPS.')
    return await insert(t,'tech_market_listings',{'owner_user_id':u,**data.model_dump(),'moderation_status':'pending'})

@router.post('/tech-market/listings/{listing_id}/enquiries')
async def tech_market_enquiry(listing_id:UUID,data:TechEnquiryCreate,ctx=Depends(auth)):
    t,u=ctx
    listing=await rows(t,'tech_market_listings',{'select':'id,owner_user_id,moderation_status','id':f'eq.{listing_id}','limit':'1'})
    if not listing or listing[0]['moderation_status']!='approved': raise HTTPException(404,'Listing is unavailable.')
    if listing[0]['owner_user_id']==u: raise HTTPException(400,'You cannot enquire about your own listing.')
    chat=await gateway.rpc('create_chat_with_members',t,{'p_kind':'direct','p_member_ids':[u,listing[0]['owner_user_id']]})
    chat_row=chat[0] if isinstance(chat,list) and chat else chat
    chat_id=chat_row.get('chat_id') if isinstance(chat_row,dict) else None
    return await insert(t,'tech_market_enquiries',{'listing_id':str(listing_id),'sender_user_id':u,'recipient_user_id':listing[0]['owner_user_id'],'chat_id':chat_id,**data.model_dump()})

# Public Figure pre-account verification: Google entity research + Gemini-generated challenge.
def _application_token_hash(token:str)->str: return hashlib.sha256(token.encode()).hexdigest()
async def _public_figure_application(application_id:str,token:str):
    digest=_application_token_hash(token)
    found=await gateway.service_request('GET','public_figure_verification_applications',params={'select':'*','id':f'eq.{application_id}','application_token_hash':f'eq.{digest}','limit':'1'})
    if not found: raise HTTPException(404,'Verification application not found or expired.')
    if found[0]['expires_at'] and found[0]['expires_at'] < __import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(): raise HTTPException(410,'Verification application expired.')
    return found[0]

@router.post('/verification/public-figure/start')
async def public_figure_verification_start(data:PublicFigureStart):
    links=[]
    for raw in data.social_links:
        u=urlparse(raw)
        if u.scheme not in {'https','http'} or not u.netloc: raise HTTPException(422,'Enter valid public social profile links.')
        links.append(raw)
    if len(set(links))<2: raise HTTPException(422,'At least two different social links are required.')
    token=secrets.token_urlsafe(32)
    result=await gateway.service_request('POST','public_figure_verification_applications',body={'application_token_hash':_application_token_hash(token),'full_name':data.full_name,'social_links':links,'selected_entity':data.selected_entity})
    row=result[0] if isinstance(result,list) else result
    return {'application_id':row['id'],'application_token':token,'status':row['status'],'expires_at':row['expires_at']}

@router.post('/verification/public-figure/{application_id}/research')
async def public_figure_verification_research(application_id:UUID,application_token:str=Header(...,alias='X-Verification-Token')):
    app=await _public_figure_application(str(application_id),application_token)
    if not settings.public_figure_search_api_key or not settings.public_figure_search_engine_id or not settings.public_figure_ai_api_key:
        raise HTTPException(503,'Public Figure AI verification is not configured yet. Add the Google Search and Gemini keys to backend environment variables.')
    async with httpx.AsyncClient(timeout=20) as client:
        search=await client.get('https://www.googleapis.com/customsearch/v1',params={'key':settings.public_figure_search_api_key,'cx':settings.public_figure_search_engine_id,'q':app['full_name']+' public profile biography'})
        if search.status_code>=400: raise HTTPException(502,'Public identity research provider failed.')
        items=search.json().get('items',[])[:8]
        facts=[{'title':x.get('title',''),'snippet':x.get('snippet',''),'link':x.get('link','')} for x in items]
        prompt=('You are assisting identity verification. Use only supplied public search snippets. Do not infer private facts. '
                'Create 5 factual multiple-choice-free questions with concise expected answers, each answer must be grounded in the snippets. '
                'If facts are insufficient, return fewer questions and flag insufficient_evidence. JSON only: {questions:[{question,expected_answer,evidence}],insufficient_evidence:boolean}.\n'
                +json.dumps({'name':app['full_name'],'facts':facts},ensure_ascii=False))
        ai=await client.post(f'https://generativelanguage.googleapis.com/v1beta/models/{settings.public_figure_ai_model}:generateContent',params={'key':settings.public_figure_ai_api_key},json={'contents':[{'parts':[{'text':prompt}]}],'generationConfig':{'responseMimeType':'application/json','temperature':0.1}})
        if ai.status_code>=400: raise HTTPException(502,'AI identity-question generation failed.')
        try: payload=json.loads(ai.json()['candidates'][0]['content']['parts'][0]['text'])
        except Exception: raise HTTPException(502,'AI verification returned an unreadable question set.')
    questions=payload.get('questions',[])
    if payload.get('insufficient_evidence') or len(questions)<3: raise HTTPException(422,'There is not enough reliable public information to generate a safe verification challenge.')
    await gateway.service_request('PATCH','public_figure_verification_applications',params={'id':f'eq.{application_id}'},body={'research_facts':facts,'ai_questions':questions,'status':'questions_ready'})
    return {'questions':[{'question':q['question']} for q in questions],'evidence_sources':[{'title':x['title'],'url':x['link']} for x in facts if x['link']]}

@router.post('/verification/public-figure/{application_id}/answers')
async def public_figure_verification_answers(application_id:UUID,data:PublicFigureAnswers,application_token:str=Header(...,alias='X-Verification-Token')):
    app=await _public_figure_application(str(application_id),application_token)
    questions=app.get('ai_questions') or []
    if not questions or len(data.answers)!=len(questions): raise HTTPException(422,'Answer every verification question.')
    if not settings.public_figure_ai_api_key: raise HTTPException(503,'Gemini API key is not configured on the backend yet.')
    prompt=('Score answers against expected answers using only the provided verification material. Be tolerant of paraphrases, do not reward guesses. '
            'Return JSON {score:0-100, per_answer:[{correct:boolean}], concerns:[...]}.\n'+json.dumps({'questions':questions,'answers':data.answers},ensure_ascii=False))
    async with httpx.AsyncClient(timeout=20) as client:
        ai=await client.post(f'https://generativelanguage.googleapis.com/v1beta/models/{settings.public_figure_ai_model}:generateContent',params={'key':settings.public_figure_ai_api_key},json={'contents':[{'parts':[{'text':prompt}]}],'generationConfig':{'responseMimeType':'application/json','temperature':0}})
    if ai.status_code>=400: raise HTTPException(502,'AI answer validation failed.')
    try: score_data=json.loads(ai.json()['candidates'][0]['content']['parts'][0]['text'])
    except Exception: raise HTTPException(502,'AI answer validation returned an unreadable result.')
    score=max(0,min(100,float(score_data.get('score',0))))
    # AI scoring is evidence for human review, not automatic identity approval.
    status='pending_review' if score>=80 else 'answers_submitted'
    liveness='manual_review' if data.liveness_provider_reference else 'not_started'
    await gateway.service_request('PATCH','public_figure_verification_applications',params={'id':f'eq.{application_id}'},body={'ai_answers':data.answers,'ai_score':score,'liveness_status':liveness,'face_match_status':'manual_review','status':status})
    return {'status':status,'ai_score':score,'message':'Your answers have been recorded. Liveness and face-to-identity checks still require a supported verification provider or reviewer.'}

@router.get('/verification/public-figure/{application_id}')
async def public_figure_verification_status(application_id:UUID,application_token:str=Header(...,alias='X-Verification-Token')):
    app=await _public_figure_application(str(application_id),application_token)
    return {'application_id':str(application_id),'status':app['status'],'ai_score':app.get('ai_score'),'liveness_status':app.get('liveness_status'),'face_match_status':app.get('face_match_status'),'expires_at':app['expires_at']}

@router.post('/verification/channel/start')
async def channel_verification_start(data:ChannelStart,ctx=Depends(auth)):
    t,u=ctx
    domain=data.official_domain.strip().lower().removeprefix('https://').removeprefix('http://').split('/')[0]
    if not re.fullmatch(r'(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}',domain): raise HTTPException(422,'Enter a valid organisation domain.')
    challenge=secrets.token_urlsafe(24)
    channel=await insert(t,'channels',{'business_name':data.business_name,'category':data.category,'official_domain':domain,'creator_user_id':u,'verification_status':'pending'})
    row=channel[0] if isinstance(channel,list) else channel
    app=await insert(t,'channel_verification_applications',{'channel_id':row['id'],'applicant_user_id':u,'business_name':data.business_name,'category':data.category,'official_domain':domain,'challenge_token':challenge})
    return {'channel':row,'application':app[0] if isinstance(app,list) else app,'dns_record':{'type':'TXT','name':f'_frexpress-verification.{domain}','value':challenge},'next_step':'Publish the TXT record, then ask Frexpress to check it. No AI verification is used for Channels.'}

@router.post('/verification/channel/{application_id}/check-domain')
async def channel_verification_check_domain(application_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    apps=await rows(t,'channel_verification_applications',{'select':'*','id':f'eq.{application_id}','applicant_user_id':f'eq.{u}','limit':'1'})
    if not apps: raise HTTPException(404,'Channel verification application not found.')
    app=apps[0]
    # DNS-over-HTTPS TXT lookup; no AI or biometric processing for Channel verification.
    host=f"_frexpress-verification.{app['official_domain']}"
    async with httpx.AsyncClient(timeout=12) as client:
        r=await client.get('https://dns.google/resolve',params={'name':host,'type':'TXT'},headers={'accept':'application/dns-json'})
    if r.status_code>=400: raise HTTPException(502,'DNS verification provider is unavailable.')
    records=[str(x.get('data','')).strip('"') for x in r.json().get('Answer',[]) if x.get('type')==16]
    if app['challenge_token'] not in records: return {'status':'pending','message':'The verification TXT record was not found yet.'}
    await gateway.service_request('PATCH','channel_verification_applications',params={'id':f'eq.{application_id}'},body={'domain_verified_at':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),'status':'pending_review'})
    await gateway.service_request('PATCH','channels',params={'id':f"eq.{app['channel_id']}"},body={'verification_status':'pending'})
    return {'status':'pending_review','message':'Domain control confirmed. The organisation identity is awaiting a review of its public information.'}

@router.get('/tech-market/enquiries/mine')
async def tech_market_my_enquiries(ctx=Depends(auth)):
    t,u=ctx
    sent=await rows(t,'tech_market_enquiries',{'select':'*','sender_user_id':f'eq.{u}','order':'created_at.desc','limit':'100'})
    received=await rows(t,'tech_market_enquiries',{'select':'*','recipient_user_id':f'eq.{u}','order':'created_at.desc','limit':'100'})
    return {'sent':sent,'received':received}

@router.get('/professional/discover')
async def professional_discover(q:str|None=None,kind:str|None=None,ctx=Depends(auth)):
    t,u=ctx
    profiles=await rows(t,'professional_profiles',{'select':'*','visibility':'eq.public','order':'created_at.desc','limit':'100'})
    result=[]
    for p in profiles:
        services=await rows(t,'professional_services',{'select':'id,tag,title,description,deliverables,skills,service_mode,pricing_model,price_amount,currency,availability','professional_id':f"eq.{p['id']}",'status':'eq.active'}) if p.get('services_enabled') else []
        shops=await rows(t,'professional_shops',{'select':'id,name,handle,category,description,location,delivery_information,collection_information','professional_id':f"eq.{p['id']}",'status':'eq.active'}) if p.get('goods_enabled') else []
        for shop in shops:
            shop['products']=await rows(t,'professional_products',{'select':'id,name,category,subcategory,description,price_amount,price_negotiable,currency,stock_status,quantity_available,condition,specifications,variants,warranty_information,delivery_information,assets_metadata','shop_id':f"eq.{shop['id']}",'status':'eq.active'})
        if q:
            term=q[:80].lower()
            services=[x for x in services if term in x.get('tag','').lower() or term in x.get('title','').lower() or term in x.get('description','').lower()]
            filtered_shops=[]
            for shop in shops:
                shop['products']=[x for x in shop.get('products',[]) if term in x.get('name','').lower() or term in x.get('category','').lower() or term in x.get('description','').lower()]
                if term in shop.get('name','').lower() or term in shop.get('category','').lower() or term in shop.get('description','').lower() or shop['products']:
                    filtered_shops.append(shop)
            shops=filtered_shops
            if not services and not shops and term not in str(p.get('display_name') or '').lower() and term not in str(p.get('headline') or '').lower() and term not in str(p.get('biography') or '').lower(): continue
        if kind=='services': shops=[]
        if kind=='goods': services=[]
        result.append({'profile':p,'services':services,'shops':shops})
    return result

@router.post('/verification/public-figure/{application_id}/review')
async def public_figure_verification_review(application_id:UUID,decision:str=Query(...,pattern='^(verified|rejected)$'),liveness_passed:bool=False,face_match_passed:bool=False,reviewer_note:str='',review_key:str=Header(...,alias='X-Verification-Review-Key')):
    if not settings.verification_review_token or not secrets.compare_digest(review_key,settings.verification_review_token):
        raise HTTPException(403,'Verification review is not authorised.')
    app=await gateway.service_request('GET','public_figure_verification_applications',params={'select':'*','id':f'eq.{application_id}','limit':'1'})
    if not app: raise HTTPException(404,'Application not found.')
    if decision=='verified' and (float(app[0].get('ai_score') or 0)<80 or not liveness_passed or not face_match_passed):
        raise HTTPException(409,'AI knowledge check, live liveness check and face-to-identity match must all pass before approval.')
    await gateway.service_request('PATCH','public_figure_verification_applications',params={'id':f'eq.{application_id}'},body={'status':decision,'liveness_status':'provider_passed' if liveness_passed else app[0].get('liveness_status','not_started'),'face_match_status':'provider_passed' if face_match_passed else app[0].get('face_match_status','not_started'),'reviewer_note':reviewer_note[:2000]})
    return {'status':decision}

@router.get('/verification/professional/{user_id}')
async def professional_verification_status(user_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    profiles=await rows(t,'professional_profiles',{'select':'id,user_id','user_id':f'eq.{user_id}','limit':'1'})
    if not profiles:
        return {'verified':False,'review_count':0,'average_rating':None}
    summary=await gateway.rpc('professional_rating_summary',t,{'p_user_id':str(user_id)})
    row=(summary or [{}])[0] if isinstance(summary,list) else (summary or {})
    count=int(row.get('review_count') or 0)
    average=float(row['average_rating']) if row.get('average_rating') is not None else None
    return {'verified':bool(count>=10 and average is not None and average>=4.0),'review_count':count,'average_rating':average}

class ProfessionalEnquiryCreate(BaseModel):
    professional_profile_id: UUID
    service_id: UUID | None = None
    shop_id: UUID | None = None
    product_id: UUID | None = None
    message: str = Field(min_length=10,max_length=4000)

@router.post('/professional/enquiries')
async def professional_enquiry_create(data:ProfessionalEnquiryCreate,ctx=Depends(auth)):
    t,u=ctx
    if sum(x is not None for x in [data.service_id,data.shop_id,data.product_id])>1: raise HTTPException(422,'Choose one service, shop or product context.')
    owner=await rows(t,'professional_profiles',{'select':'user_id','id':f'eq.{data.professional_profile_id}','limit':'1'})
    if not owner: raise HTTPException(404,'Professional identity not found.')
    if owner[0]['user_id']==u: raise HTTPException(400,'You cannot enquire about your own professional identity.')
    chat=await gateway.rpc('create_chat_with_members',t,{'p_kind':'direct','p_member_ids':[u,owner[0]['user_id']]})
    chat_id=chat.get('chat_id') if isinstance(chat,dict) else None
    return await insert(t,'professional_enquiries',{'professional_profile_id':str(data.professional_profile_id),'sender_user_id':u,'recipient_user_id':owner[0]['user_id'],'service_id':str(data.service_id) if data.service_id else None,'shop_id':str(data.shop_id) if data.shop_id else None,'product_id':str(data.product_id) if data.product_id else None,'message':data.message,'chat_id':chat_id})

@router.get('/professional/enquiries/mine')
async def professional_enquiries_mine(ctx=Depends(auth)):
    t,u=ctx
    sent=await rows(t,'professional_enquiries',{'select':'*','sender_user_id':f'eq.{u}','order':'created_at.desc','limit':'100'})
    received=await rows(t,'professional_enquiries',{'select':'*','recipient_user_id':f'eq.{u}','order':'created_at.desc','limit':'100'})
    return {'sent':sent,'received':received}

@router.post('/verification/channel/{application_id}/review')
async def channel_verification_review(application_id:UUID,decision:str=Query(...,pattern='^(verified|rejected)$'),reviewer_note:str='',review_key:str=Header(...,alias='X-Verification-Review-Key')):
    if not settings.verification_review_token or not secrets.compare_digest(review_key,settings.verification_review_token): raise HTTPException(403,'Verification review is not authorised.')
    app=await gateway.service_request('GET','channel_verification_applications',params={'select':'*','id':f'eq.{application_id}','limit':'1'})
    if not app: raise HTTPException(404,'Application not found.')
    if decision=='verified' and not app[0].get('domain_verified_at'): raise HTTPException(409,'Domain control must be confirmed before approval.')
    await gateway.service_request('PATCH','channel_verification_applications',params={'id':f'eq.{application_id}'},body={'status':decision,'reviewer_note':reviewer_note[:2000]})
    await gateway.service_request('PATCH','channels',params={'id':f"eq.{app[0]['channel_id']}"},body={'verification_status':decision,'badge':'hold_tick' if decision=='verified' else None,'verified_at':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat() if decision=='verified' else None})
    return {'status':decision,'channel_id':app[0]['channel_id']}

class ChannelSubaccountCreate(BaseModel):
    business_name: str = Field(min_length=2,max_length=160)
    category: str = Field(min_length=2,max_length=100)
    official_domain: str | None = Field(default=None,max_length=253)
class ChannelStaffCreate(BaseModel):
    user_id: UUID
    role: str = Field(pattern='^(branch_admin|social_media_manager|customer_service_manager|analyst)$')
    permissions: dict[str,bool] = Field(default_factory=dict)
class ChannelExecutiveCreate(BaseModel):
    username: str = Field(min_length=3,max_length=32,pattern=r'^[A-Za-z0-9_.]+$')
    role: str = Field(pattern='^(ceo|admin|manager)$')
    title: str | None = Field(default=None,max_length=100)
class ChannelStaffUsernameCreate(BaseModel):
    username: str = Field(min_length=3,max_length=32,pattern=r'^[A-Za-z0-9_.]+$')
    role: str = Field(pattern='^(customer_service_manager|analyst)$')

@router.post('/channels/{channel_id}/subaccounts')
async def create_channel_subaccount(channel_id:UUID,data:ChannelSubaccountCreate,ctx=Depends(auth)):
    t,u=ctx
    parent=await rows(t,'channels',{'select':'id,creator_user_id,verification_status','id':f'eq.{channel_id}','limit':'1'})
    if not parent or parent[0]['creator_user_id']!=u: raise HTTPException(403,'Only the main Channel owner can create branches.')
    if parent[0]['verification_status']!='verified': raise HTTPException(409,'The parent Channel must be verified first.')
    return await gateway.service_request('POST','channels',body={'business_name':data.business_name,'category':data.category,'official_domain':data.official_domain,'creator_user_id':u,'parent_channel_id':str(channel_id),'verification_status':'verified','badge':'hold_tick','verified_at':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()})

@router.post('/channels/{channel_id}/staff')
async def assign_channel_staff(channel_id:UUID,data:ChannelStaffCreate,ctx=Depends(auth)):
    t,u=ctx
    owner=await rows(t,'channels',{'select':'id,creator_user_id','id':f'eq.{channel_id}','limit':'1'})
    if not owner or owner[0]['creator_user_id']!=u: raise HTTPException(403,'Only the main Channel owner can assign staff.')
    return await gateway.request('POST','channel_subaccount_staff',t,params={'on_conflict':'channel_id,user_id'},body={'channel_id':str(channel_id),'user_id':str(data.user_id),'role':data.role,'permissions':data.permissions,'appointed_by':u},headers={'Prefer':'resolution=merge-duplicates,return=representation'})

@router.delete('/channels/{channel_id}/staff/{user_id}')
async def revoke_channel_staff(channel_id:UUID,user_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    owner=await rows(t,'channels',{'select':'creator_user_id','id':f'eq.{channel_id}','limit':'1'})
    if not owner or owner[0]['creator_user_id']!=u: raise HTTPException(403,'Only the main Channel owner can revoke staff.')
    return await delete(t,'channel_subaccount_staff',{'channel_id':f'eq.{channel_id}','user_id':f'eq.{user_id}'})

class ChannelCSRequest(BaseModel): message: str = Field(min_length=5,max_length=4000)
@router.post('/channels/{channel_id}/customer-service')
async def channel_customer_service_request(channel_id:UUID,data:ChannelCSRequest,ctx=Depends(auth)):
    t,u=ctx
    channel=await rows(t,'channels',{'select':'id,verification_status','id':f'eq.{channel_id}','limit':'1'})
    if not channel or channel[0]['verification_status']!='verified': raise HTTPException(404,'Channel not found.')
    return await insert(t,'channel_cs_requests',{'channel_id':str(channel_id),'sender_user_id':u,'message':data.message})

@router.get('/channels/{channel_id}/customer-service')
async def channel_customer_service_inbox(channel_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    channel=await rows(t,'channels',{'select':'creator_user_id','id':f'eq.{channel_id}','limit':'1'})
    staff=await rows(t,'channel_subaccount_staff',{'select':'user_id,role,permissions','channel_id':f'eq.{channel_id}','user_id':f'eq.{u}','limit':'1'})
    admins=await rows(t,'channel_admins',{'select':'user_id','channel_id':f'eq.{channel_id}','user_id':f'eq.{u}','limit':'1'})
    if not channel or (channel[0]['creator_user_id']!=u and not staff and not admins): raise HTTPException(403,'Channel staff access required.')
    return await rows(t,'channel_cs_requests',{'select':'*','channel_id':f'eq.{channel_id}','order':'created_at.desc','limit':'100'})

# Safe, metadata-only URL previews for chat and feed links. No page scripts are executed.
import socket, ipaddress, time
from html.parser import HTMLParser
from urllib.parse import urljoin
_LINK_PREVIEW_CACHE:dict[str,tuple[float,dict[str,Any]]]={}
class _PreviewParser(HTMLParser):
    def __init__(self): super().__init__(); self.meta={}; self.title=''; self._title=False
    def handle_starttag(self,tag,attrs):
        a={k.lower():v for k,v in attrs if k}
        if tag.lower()=='meta':
            key=(a.get('property') or a.get('name') or '').lower(); val=a.get('content') or ''
            if key and val: self.meta[key]=val
        if tag.lower()=='title': self._title=True
    def handle_endtag(self,tag):
        if tag.lower()=='title': self._title=False
    def handle_data(self,data):
        if self._title: self.title+=data

def _safe_preview_url(raw:str)->str:
    parsed=urlparse(raw)
    if parsed.scheme not in {'http','https'} or not parsed.hostname or parsed.username or parsed.password: raise HTTPException(422,'Only public HTTP or HTTPS website links can be previewed.')
    host=parsed.hostname.lower().rstrip('.')
    if host in {'localhost','localhost.localdomain'} or host.endswith(('.local','.internal','.test','.invalid')): raise HTTPException(422,'This website address cannot be previewed.')
    try:
        addresses={x[4][0] for x in socket.getaddrinfo(host,parsed.port or (443 if parsed.scheme=='https' else 80),type=socket.SOCK_STREAM)}
        if not addresses or any(not ipaddress.ip_address(x).is_global for x in addresses): raise ValueError()
    except Exception: raise HTTPException(422,'This website address cannot be previewed.')
    return raw

@router.get('/link-preview')
async def link_preview(url:str=Query(...,min_length=8,max_length=2048)):
    safe=_safe_preview_url(url)
    cached=_LINK_PREVIEW_CACHE.get(safe)
    if cached and cached[0]>time.time(): return cached[1]
    parsed=urlparse(safe); fallback={'url':safe,'domain':parsed.netloc,'title':parsed.netloc,'description':'','image':None,'favicon':f'{parsed.scheme}://{parsed.netloc}/favicon.ico','site_name':parsed.netloc}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(8.0),follow_redirects=False,trust_env=False,headers={'User-Agent':'FrexpressLinkPreview/1.0','Accept':'text/html,application/xhtml+xml'}) as client:
            async with client.stream('GET',safe) as response:
                if response.status_code>=300 or 'text/html' not in response.headers.get('content-type','').lower():
                    _LINK_PREVIEW_CACHE[safe]=(time.time()+900,fallback); return fallback
                chunks=[]; size=0
                async for chunk in response.aiter_bytes():
                    size+=len(chunk)
                    if size>1_000_000: break
                    chunks.append(chunk)
                html=b''.join(chunks).decode(response.encoding or 'utf-8',errors='replace')
        parser=_PreviewParser(); parser.feed(html)
        meta=parser.meta
        title=(meta.get('og:title') or meta.get('twitter:title') or parser.title or fallback['title']).strip()[:240]
        description=(meta.get('og:description') or meta.get('description') or meta.get('twitter:description') or '').strip()[:500]
        image_url=meta.get('og:image') or meta.get('twitter:image')
        favicon_match=re.search(r'<link[^>]+rel=["\'](?:shortcut )?icon["\'][^>]+href=["\']([^"\']+)',html,re.I)
        favicon=urljoin(safe,favicon_match.group(1)) if favicon_match else fallback['favicon']
        safe_image=None
        if image_url:
            try: safe_image=_safe_preview_url(urljoin(safe,image_url))
            except HTTPException: safe_image=None
        try: favicon=_safe_preview_url(favicon)
        except HTTPException: favicon=None
        result={'url':safe,'domain':parsed.netloc,'title':title,'description':description,'image':safe_image,'favicon':favicon,'site_name':(meta.get('og:site_name') or parsed.netloc)[:120]}
        _LINK_PREVIEW_CACHE[safe]=(time.time()+21600,result)
        return result
    except HTTPException: raise
    except Exception:
        _LINK_PREVIEW_CACHE[safe]=(time.time()+900,fallback); return fallback

class FanClubCreate(BaseModel):
    name:str=Field(min_length=2,max_length=100)
    description:str=Field(default='',max_length=1000)
class FanClubPostCreate(BaseModel):
    body:str=Field(min_length=1,max_length=10000)
class PublicFigureConnectionCreate(BaseModel):
    public_figure_id:UUID
    introduction:str=Field(min_length=20,max_length=2000)

@router.get('/public-figure/me')
async def public_figure_me(ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'public_figure_profiles',{'select':'*','user_id':f'eq.{u}','limit':'1'})

@router.get('/public-figure/sub-profiles')
async def public_figure_sub_profiles(ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'public_figure_sub_profiles',{'select':'*','public_figure_id':f'eq.{u}','order':'created_at.asc'})

@router.post('/public-figure/sub-profiles')
async def public_figure_create_sub_profile(kind:str=Query(...,pattern='^(personal_hidden|pr_account)$'),handle:str=Query(...,min_length=3,max_length=40,pattern=r'^[A-Za-z0-9_.-]+$'),ctx=Depends(auth)):
    t,u=ctx
    badge=await rows(t,'public_figure_profiles',{'select':'user_id','user_id':f'eq.{u}','limit':'1'})
    if not badge: raise HTTPException(403,'A verified Public Figure account is required.')
    return await insert(t,'public_figure_sub_profiles',{'public_figure_id':u,'kind':kind,'handle':handle,'searchable':kind=='pr_account'})

@router.get('/public-figure/discover-personal')
async def public_figure_discover_personal(q:str=Query(...,min_length=2,max_length=80),ctx=Depends(auth)):
    t,u=ctx
    badge=await rows(t,'public_figure_profiles',{'select':'user_id','user_id':f'eq.{u}','limit':'1'})
    if not badge: raise HTTPException(403,'Only verified Public Figures can discover hidden personal accounts.')
    safe_q=re.sub(r'[^A-Za-z0-9_. -]',' ',q[:80]).strip()
    return await rows(t,'public_figure_sub_profiles',{'select':'id,public_figure_id,handle,kind','kind':'eq.personal_hidden','handle':f'ilike.*{safe_q}*','limit':'30'})

@router.post('/public-figure/fan-clubs')
async def public_figure_create_fan_club(data:FanClubCreate,ctx=Depends(auth)):
    t,u=ctx
    badge=await rows(t,'public_figure_profiles',{'select':'user_id','user_id':f'eq.{u}','limit':'1'})
    if not badge: raise HTTPException(403,'A verified Public Figure account is required.')
    return await insert(t,'fan_clubs',{'public_figure_id':u,**data.model_dump()})

@router.get('/public-figure/fan-clubs')
async def public_figure_fan_clubs(public_figure_id:UUID|None=None,ctx=Depends(auth)):
    t,u=ctx; params={'select':'*','deleted_at':'is.null','order':'created_at.desc'}
    if public_figure_id: params['public_figure_id']=f'eq.{public_figure_id}'
    else: params['public_figure_id']=f'eq.{u}'
    return await rows(t,'fan_clubs',params)

@router.post('/fan-clubs/{club_id}/join')
async def join_fan_club(club_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    return await gateway.request('POST','fan_club_members',t,params={'on_conflict':'fan_club_id,user_id'},body={'fan_club_id':str(club_id),'user_id':u},headers={'Prefer':'resolution=ignore-duplicates,return=representation'})

@router.delete('/fan-clubs/{club_id}/leave')
async def leave_fan_club(club_id:UUID,ctx=Depends(auth)):
    t,u=ctx; return await delete(t,'fan_club_members',{'fan_club_id':f'eq.{club_id}','user_id':f'eq.{u}'})

@router.get('/fan-clubs/{club_id}/posts')
async def fan_club_posts(club_id:UUID,ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'fan_club_posts',{'select':'*','fan_club_id':f'eq.{club_id}','order':'created_at.desc','limit':'100'})

@router.post('/fan-clubs/{club_id}/posts')
async def create_fan_club_post(club_id:UUID,data:FanClubPostCreate,ctx=Depends(auth)):
    t,u=ctx; return await insert(t,'fan_club_posts',{'fan_club_id':str(club_id),'author_id':u,'body':data.body})

@router.post('/public-figure/connection-requests')
async def create_public_figure_connection_request(data:PublicFigureConnectionCreate,ctx=Depends(auth)):
    t,u=ctx
    target=await rows(t,'public_figure_profiles',{'select':'user_id','user_id':f'eq.{data.public_figure_id}','limit':'1'})
    if not target: raise HTTPException(404,'Public Figure account not found.')
    if str(data.public_figure_id)==u: raise HTTPException(400,'You cannot request a connection with yourself.')
    return await insert(t,'public_figure_connection_requests',{'public_figure_id':str(data.public_figure_id),'requester_id':u,'introduction':data.introduction})

@router.get('/public-figure/connection-requests')
async def public_figure_connection_requests(ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'public_figure_connection_requests',{'select':'*','public_figure_id':f'eq.{u}','order':'created_at.desc','limit':'100'})

@router.post('/public-figure/connection-requests/{request_id}/respond')
async def respond_public_figure_connection_request(request_id:UUID,accept:bool=Query(...),ctx=Depends(auth)):
    t,u=ctx
    req=await rows(t,'public_figure_connection_requests',{'select':'*','id':f'eq.{request_id}','public_figure_id':f'eq.{u}','status':'eq.pending','limit':'1'})
    if not req: raise HTTPException(404,'Pending connection request not found.')
    if not accept: return await patch(t,'public_figure_connection_requests',{'id':f'eq.{request_id}'},{'status':'rejected','responded_at':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()})
    chat=await gateway.rpc('create_chat_with_members',t,{'p_kind':'direct','p_member_ids':[u,req[0]['requester_id']]})
    chat_id=chat.get('chat_id') if isinstance(chat,dict) else None
    await patch(t,'public_figure_connection_requests',{'id':f'eq.{request_id}'},{'status':'accepted','chat_id':chat_id,'responded_at':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()})
    return {'status':'accepted','chat_id':chat_id}

class ProfessionalUpdateCreate(BaseModel):
    body:str=Field(min_length=1,max_length=10000)
    product_id:UUID|None=None
    service_id:UUID|None=None

@router.get('/professional/updates')
async def professional_updates_feed(ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'professional_updates',{'select':'*','order':'created_at.desc','limit':'100'})

@router.post('/professional/updates')
async def professional_update_create(data:ProfessionalUpdateCreate,ctx=Depends(auth)):
    t,u=ctx
    if data.product_id and data.service_id: raise HTTPException(422,'An update can reference a product or a service, not both.')
    p=await _owner_professional(t,u)
    if not p: raise HTTPException(409,'Create a Professional Identity first.')
    if data.product_id:
        item=await rows(t,'professional_products',{'select':'id,shop_id','id':f'eq.{data.product_id}','limit':'1'})
        if not item: raise HTTPException(404,'Product not found.')
        shop=await rows(t,'professional_shops',{'select':'professional_id','id':f"eq.{item[0]['shop_id']}",'limit':'1'})
        if not shop or shop[0]['professional_id']!=p['id']: raise HTTPException(403,'This product does not belong to your Professional Identity.')
    if data.service_id:
        service=await rows(t,'professional_services',{'select':'id,professional_id','id':f'eq.{data.service_id}','limit':'1'})
        if not service or service[0]['professional_id']!=p['id']: raise HTTPException(403,'This service does not belong to your Professional Identity.')
    return await insert(t,'professional_updates',{'professional_profile_id':p['id'],'author_id':u,**data.model_dump()})

@router.get('/profiles/{user_id}/public-figure-badge')
async def public_figure_badge(user_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'public_figure_profiles',{'select':'user_id,full_name,verified_at,badge','user_id':f'eq.{user_id}','limit':'1'})

@router.get('/fan-clubs/mine')
async def my_fan_clubs(ctx=Depends(auth)):
    t,u=ctx
    memberships=await rows(t,'fan_club_members',{'select':'fan_club_id,joined_at','user_id':f'eq.{u}'})
    result=[]
    for membership in memberships:
        club=await rows(t,'fan_clubs',{'select':'*','id':f"eq.{membership['fan_club_id']}",'deleted_at':'is.null','limit':'1'})
        if club: result.append({**club[0],'joined_at':membership['joined_at']})
    return result

@router.delete('/fan-clubs/{club_id}')
async def delete_fan_club(club_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    club=await rows(t,'fan_clubs',{'select':'id,public_figure_id','id':f'eq.{club_id}','limit':'1'})
    if not club or club[0]['public_figure_id']!=u: raise HTTPException(403,'Only the Public Figure who created this Fan Club can delete it.')
    return await patch(t,'fan_clubs',{'id':f'eq.{club_id}'},{'deleted_at':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()})

@router.get('/me/channels')
async def channels_mine(ctx=Depends(auth)):
    t,u=ctx
    owned=await rows(t,'channels',{'select':'*','creator_user_id':f'eq.{u}','order':'created_at.desc','limit':'100'})
    staff=await rows(t,'channel_subaccount_staff',{'select':'channel_id,role,permissions','user_id':f'eq.{u}'})
    ids=[x['channel_id'] for x in staff if x.get('channel_id')]
    extra=[]
    if ids:
        extra=await rows(t,'channels',{'select':'*','id':f"in.({','.join(ids)})"})
    merged={x['id']:x for x in [*owned,*extra]}
    return list(merged.values())

@router.get('/channels/{channel_id}/subaccounts')
async def channel_subaccounts(channel_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    owner=await rows(t,'channels',{'select':'creator_user_id','id':f'eq.{channel_id}','limit':'1'})
    if not owner or owner[0]['creator_user_id']!=u: raise HTTPException(403,'Only the main Channel owner can view its branches.')
    return await rows(t,'channels',{'select':'*','parent_channel_id':f'eq.{channel_id}','order':'created_at.desc'})

@router.get('/channels/{channel_id}/staff')
async def channel_staff_list(channel_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    owner=await rows(t,'channels',{'select':'creator_user_id','id':f'eq.{channel_id}','limit':'1'})
    if not owner or owner[0]['creator_user_id']!=u: raise HTTPException(403,'Only the main Channel owner can manage staff.')
    staff=await rows(t,'channel_subaccount_staff',{'select':'*','channel_id':f'eq.{channel_id}','order':'created_at.desc'})
    ids=list(dict.fromkeys(x['user_id'] for x in staff if x.get('user_id')))
    profiles=await gateway.service_request('GET','users',params={'select':'id,username,display_name','id':f"in.({','.join(ids)})"}) if ids else []
    by_id={x['id']:x for x in profiles}
    return [{**item,'profile':by_id.get(item['user_id'])} for item in staff]

@router.post('/channels/{channel_id}/staff/by-username')
async def appoint_channel_staff_by_username(channel_id:UUID,data:ChannelStaffUsernameCreate,ctx=Depends(auth)):
    t,u=ctx
    owner=await rows(t,'channels',{'select':'creator_user_id','id':f'eq.{channel_id}','limit':'1'})
    if not owner or owner[0]['creator_user_id']!=u: raise HTTPException(403,'Only the main Channel owner can appoint staff.')
    username=data.username.strip().lstrip('@')
    people=await gateway.service_request('GET','users',params={'select':'id,username','username':f'ilike.{username}','deleted_at':'is.null','limit':'2'})
    if len(people)!=1: raise HTTPException(404,'That Frexpress username could not be found.')
    target_id=str(people[0]['id'])
    await delete(t,'channel_subaccount_staff',{'channel_id':f'eq.{channel_id}','user_id':f'eq.{target_id}'})
    permissions={'can_manage_customer_service':data.role=='customer_service_manager'}
    result=await insert(t,'channel_subaccount_staff',{'channel_id':str(channel_id),'user_id':target_id,'role':data.role,'permissions':permissions,'appointed_by':u})
    return {'status':'appointed','user_id':target_id,'username':people[0].get('username'),'role':data.role,'assignment':result}

class ChannelCSResponse(BaseModel):
    response_message:str|None=Field(default=None,max_length=2000)

@router.post('/channels/{channel_id}/customer-service/{request_id}/respond')
async def respond_channel_cs(channel_id:UUID,request_id:UUID,state:str=Query(...,pattern='^(accepted|declined|closed)$'),data:ChannelCSResponse=ChannelCSResponse(),ctx=Depends(auth)):
    t,u=ctx
    channel=await rows(t,'channels',{'select':'creator_user_id','id':f'eq.{channel_id}','limit':'1'})
    staff=await rows(t,'channel_subaccount_staff',{'select':'role,permissions','channel_id':f'eq.{channel_id}','user_id':f'eq.{u}','limit':'1'})
    admins=await rows(t,'channel_admins',{'select':'user_id','channel_id':f'eq.{channel_id}','user_id':f'eq.{u}','limit':'1'})
    if not channel or (channel[0]['creator_user_id']!=u and not admins and not (staff and (staff[0].get('role')=='customer_service_manager' or staff[0].get('permissions',{}).get('can_manage_customer_service')))):
        raise HTTPException(403,'Customer-service permission required.')
    requests=await rows(t,'channel_cs_requests',{'select':'*','id':f'eq.{request_id}','channel_id':f'eq.{channel_id}','limit':'1'})
    if not requests: raise HTTPException(404,'Customer-service request not found.')
    chat_id=None
    if state=='accepted':
        chat=await gateway.rpc('create_chat_with_members',t,{'p_kind':'direct','p_member_ids':[u,requests[0]['sender_user_id']]})
        chat_row=chat[0] if isinstance(chat,list) and chat else chat
        chat_id=chat_row.get('chat_id') if isinstance(chat_row,dict) else None
    updated=await patch(t,'channel_cs_requests',{'id':f'eq.{request_id}','channel_id':f'eq.{channel_id}'},{'state':state,'response_message':data.response_message,'chat_id':chat_id,'responded_by':u,'responded_at':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),'updated_at':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()})
    return {'request':updated,'chat_id':chat_id}

class TechMarketReportCreate(BaseModel):
    reason:str=Field(pattern='^(impersonation|copied_work|misleading_claim|fraud_suspicion|other)$')
    details:str=Field(min_length=10,max_length=3000)
class BusinessAdCreate(BaseModel):
    shop_id:UUID
    headline:str=Field(min_length=2,max_length=180)
    body:str=Field(min_length=1,max_length=2000)
    destination_url:str|None=None
    country_code:str=Field(default='NG',min_length=2,max_length=2)
    start_date:date
    duration_days:int=Field(default=1,ge=1,le=90)
class AccessEntitlementGrant(BaseModel):
    user_id:UUID
    entitlement:str=Field(pattern='^(business_space|professional_identity|business_cam_room_plus)$')
    expires_at:datetime
    external_reference:str|None=None

@router.post('/tech-market/listings/{listing_id}/reports')
async def tech_market_report(listing_id:UUID,data:TechMarketReportCreate,ctx=Depends(auth)):
    t,u=ctx
    listing=await rows(t,'tech_market_listings',{'select':'id','id':f'eq.{listing_id}','limit':'1'})
    if not listing: raise HTTPException(404,'Listing not found.')
    return await insert(t,'tech_market_reports',{'listing_id':str(listing_id),'reporter_user_id':u,**data.model_dump()})

@router.post('/tech-market/listings/{listing_id}/moderate')
async def tech_market_moderate(listing_id:UUID,decision:str=Query(...,pattern='^(approved|limited|rejected)$'),review_note:str='',review_key:str=Header(...,alias='X-Verification-Review-Key')):
    if not settings.verification_review_token or not secrets.compare_digest(review_key,settings.verification_review_token): raise HTTPException(403,'Moderation is not authorised.')
    result=await gateway.service_request('PATCH','tech_market_listings',params={'id':f'eq.{listing_id}'},body={'moderation_status':decision,'updated_at':__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()})
    return {'moderation_status':decision,'listing':result}

@router.post('/ads/business-space/campaigns')
async def create_business_ad_campaign(data:BusinessAdCreate,ctx=Depends(auth)):
    t,u=ctx
    shop=await rows(t,'professional_shops',{'select':'id,professional_id,category','id':f'eq.{data.shop_id}','limit':'1'})
    if not shop: raise HTTPException(404,'Shop not found.')
    prof=await rows(t,'professional_profiles',{'select':'user_id','id':f"eq.{shop[0]['professional_id']}",'limit':'1'})
    if not prof or prof[0]['user_id']!=u: raise HTTPException(403,'Only the shop owner can advertise this shop.')
    country=data.country_code.upper()
    if data.start_date<__import__('datetime').date.today(): raise HTTPException(422,'Campaign start date cannot be in the past.')
    if country=='NG': currency='NGN'; price=500*data.duration_days
    else:
        if data.duration_days%2: raise HTTPException(422,'International Business Space campaigns are booked in two-day periods.')
        currency='USD'; price=data.duration_days//2
    end_date=data.start_date+__import__('datetime').timedelta(days=data.duration_days-1)
    campaign=await insert(t,'ad_campaigns',{'owner_user_id':u,'shop_id':str(data.shop_id),'placement':'business_space','category':shop[0]['category'],'headline':data.headline,'body':data.body,'destination_url':data.destination_url,'country_code':country,'currency':currency,'price_amount':price,'duration_days':data.duration_days,'billing_status':'externally_arranged','moderation_status':'pending','campaign_status':'draft','starts_on':data.start_date.isoformat(),'ends_on':end_date.isoformat()})
    row=campaign[0] if isinstance(campaign,list) else campaign
    try:
        await gateway.service_request('POST','rpc/reserve_business_ad_slots',body={'p_campaign_id':row['id'],'p_category':shop[0]['category'],'p_start_date':data.start_date.isoformat(),'p_days':data.duration_days,'p_subject_key':str(data.shop_id)})
    except Exception:
        await gateway.service_request('DELETE','ad_campaigns',params={'id':f"eq.{row['id']}"})
        raise
    return {'campaign':row,'price':{'amount':price,'currency':currency,'duration_days':data.duration_days},'payment':'Arrange payment independently; Frexpress does not collect it.','status':'pending_review'}

@router.get('/ads/active')
async def active_ads(placement:str=Query(...,pattern='^(feed|comment|status|business_space)$'),category:str|None=None,country_code:str|None=None,ctx=Depends(auth)):
    t,u=ctx; today=__import__('datetime').date.today().isoformat()
    params={'select':'*','placement':f'eq.{placement}','moderation_status':'eq.approved','campaign_status':'eq.active','starts_on':f'lte.{today}','ends_on':f'gte.{today}','order':'created_at.desc','limit':'50'}
    if category: params['category']=f'eq.{category}'
    if country_code: params['country_code']=f'eq.{country_code.upper()}'
    campaigns=await rows(t,'ad_campaigns',params)
    seen=await rows(t,'ad_impressions',{'select':'campaign_id','user_id':f'eq.{u}','placement':f'eq.{placement}','impression_date':f'eq.{today}'})
    seen_ids={x['campaign_id'] for x in seen}
    campaigns=[x for x in campaigns if x['id'] not in seen_ids]
    if placement!='business_space': return campaigns
    slots=await rows(t,'business_ad_slot_reservations',{'select':'campaign_id,slot_index,category','slot_date':f'eq.{today}','category':f'eq.{category}' if category else 'not.is.null','order':'slot_index.asc'})
    by_id={x['id']:x for x in campaigns}
    return [{'slot_index':s['slot_index'],'campaign':by_id[s['campaign_id']]} for s in slots if s['campaign_id'] in by_id]

@router.post('/ads/campaigns/{campaign_id}/moderate')
async def moderate_ad_campaign(campaign_id:UUID,decision:str=Query(...,pattern='^(approve|reject|pause|activate)$'),billing_confirmed:bool=False,review_key:str=Header(...,alias='X-Verification-Review-Key')):
    if not settings.verification_review_token or not secrets.compare_digest(review_key,settings.verification_review_token): raise HTTPException(403,'Advertising moderation is not authorised.')
    rows_found=await gateway.service_request('GET','ad_campaigns',params={'select':'*','id':f'eq.{campaign_id}','limit':'1'})
    if not rows_found: raise HTTPException(404,'Campaign not found.')
    row=rows_found[0]
    if decision=='activate' and row['placement']=='business_space' and not billing_confirmed: raise HTTPException(409,'Confirm the external advertising payment before activation.')
    body={}
    if decision=='approve': body={'moderation_status':'approved'}
    elif decision=='reject': body={'moderation_status':'rejected','campaign_status':'completed'}
    elif decision=='pause': body={'campaign_status':'paused'}
    elif decision=='activate': body={'moderation_status':'approved','campaign_status':'active','billing_status':'confirmed' if billing_confirmed else 'not_required'}
    updated=await gateway.service_request('PATCH','ad_campaigns',params={'id':f'eq.{campaign_id}'},body=body)
    return updated

@router.get('/access/entitlements/me')
async def my_access_entitlements(ctx=Depends(auth)):
    t,u=ctx; now=__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat()
    return await rows(t,'access_entitlements',{'select':'*','user_id':f'eq.{u}','status':'eq.active','expires_at':f'gt.{now}','order':'expires_at.desc'})

@router.post('/access/entitlements/grant')
async def grant_access_entitlement(data:AccessEntitlementGrant,review_key:str=Header(...,alias='X-Verification-Review-Key')):
    if not settings.verification_review_token or not secrets.compare_digest(review_key,settings.verification_review_token): raise HTTPException(403,'Entitlement management is not authorised.')
    return await gateway.service_request('POST','access_entitlements',body={'user_id':str(data.user_id),'entitlement':data.entitlement,'expires_at':data.expires_at.isoformat(),'source':'external','external_reference':data.external_reference,'status':'active'})

@router.post('/ads/{campaign_id}/impression')
async def record_ad_impression(campaign_id:UUID,placement:str=Query(...,pattern='^(feed|comment|status|business_space)$'),ctx=Depends(auth)):
    t,u=ctx
    campaign=await rows(t,'ad_campaigns',{'select':'id,placement,moderation_status,campaign_status','id':f'eq.{campaign_id}','limit':'1'})
    if not campaign or campaign[0]['placement']!=placement or campaign[0]['moderation_status']!='approved' or campaign[0]['campaign_status']!='active': raise HTTPException(404,'Sponsored campaign is unavailable.')
    return await gateway.request('POST','ad_impressions',t,params={'on_conflict':'campaign_id,user_id,placement,impression_date'},body={'campaign_id':str(campaign_id),'user_id':u,'placement':placement,'impression_date':__import__('datetime').date.today().isoformat()},headers={'Prefer':'resolution=ignore-duplicates,return=representation'})

@router.get('/verification/channel/{application_id}')
async def channel_verification_status(application_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    apps=await rows(t,'channel_verification_applications',{'select':'id,channel_id,status,domain_verified_at,official_link_verified_at,reviewer_note','id':f'eq.{application_id}','applicant_user_id':f'eq.{u}','limit':'1'})
    if not apps: raise HTTPException(404,'Channel verification application not found.')
    channel=await rows(t,'channels',{'select':'verification_status,badge,verified_at','id':f"eq.{apps[0]['channel_id']}",'limit':'1'})
    return {'application':apps[0],'channel':channel[0] if channel else None}

@router.get('/channels/{channel_id}/posts')
async def channel_posts(channel_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    channel=await rows(t,'channels',{'select':'id,verification_status','id':f'eq.{channel_id}','limit':'1'})
    if not channel or channel[0]['verification_status']!='verified': raise HTTPException(404,'Verified Channel not found.')
    return await rows(t,'posts',{'select':'*','channel_id':f'eq.{channel_id}','deleted_at':'is.null','order':'created_at.desc','limit':'100'})

@router.delete('/fan-clubs/{club_id}/members/{member_user_id}')
async def remove_fan_club_member(club_id:UUID,member_user_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    club=await rows(t,'fan_clubs',{'select':'public_figure_id','id':f'eq.{club_id}','limit':'1'})
    if not club or club[0]['public_figure_id']!=u: raise HTTPException(403,'Only the Fan Club owner can remove members.')
    return await delete(t,'fan_club_members',{'fan_club_id':f'eq.{club_id}','user_id':f'eq.{member_user_id}'})

@router.get('/fan-clubs/{club_id}/members')
async def fan_club_members(club_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    club=await rows(t,'fan_clubs',{'select':'public_figure_id','id':f'eq.{club_id}','limit':'1'})
    if not club or club[0]['public_figure_id']!=u: raise HTTPException(403,'Only the Fan Club owner can view its member list.')
    return await rows(t,'fan_club_members',{'select':'fan_club_id,user_id,joined_at','fan_club_id':f'eq.{club_id}','order':'joined_at.desc','limit':'500'})

