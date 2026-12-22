"""V1 REST API. Supabase RLS remains the authorization boundary for persistent data."""
from typing import Any
from uuid import UUID
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from .supabase_gateway import gateway

router=APIRouter(prefix="/v1")
async def auth(authorization: str=Header(...)):
    if not authorization.lower().startswith('bearer '): raise HTTPException(401,"Bearer token required")
    token=authorization.split(' ',1)[1]
    return token, await gateway.user_id(token)

class ProfileCreate(BaseModel): username:str=Field(min_length=3,max_length=30,pattern=r'^[A-Za-z0-9_.]+$'); display_name:str|None=None; dob:str; age_class:str|None=None; is_private:bool=True; bio:str|None=None; web_link:str|None=None; location:str|None=None; country:str|None=None; gender:str|None=None; job:str|None=None
class ProfilePatch(BaseModel): display_name:str|None=None; bio:str|None=None; web_link:str|None=None; location:str|None=None; country:str|None=None; gender:str|None=None; job:str|None=None; is_private:bool|None=None; liked_posts_public:bool|None=None; bookmarks_public:bool|None=None; comments_public:bool|None=None; profile_visits_enabled:bool|None=None
class FollowAction(BaseModel): target_id:str
class BlockAction(BaseModel): target_id:str; kind:str=Field(pattern='^(soft|hard)$')
class ChatCreate(BaseModel): kind:str=Field(pattern='^(direct|group)$'); member_ids:list[str]=Field(min_length=1,max_length=100)
class ChatAnnouncement(BaseModel): body:str=Field(min_length=1,max_length=2000)
class ChatMemberNickname(BaseModel): nickname:str=Field(min_length=1,max_length=40)
class ChatRename(BaseModel): name:str=Field(min_length=1,max_length=80)
class MessageReference(BaseModel): message_id:UUID
class StoryCreate(BaseModel): body:str=Field(min_length=1,max_length=10000); audience_type:str=Field(pattern='^(public|private)$'); audience:dict[str,Any]=Field(default_factory=dict); ttl_seconds:int=Field(ge=1800); comments_enabled:bool=True; likes_enabled:bool=True
class PostCreate(BaseModel): body:str=Field(min_length=1,max_length=10000); visibility:str=Field(pattern='^(friends|followers|global|custom)$'); excluded_ids:list[str]=[]; location:str|None=None; hashtags:list[str]=[]; category_pills:list[str]=[]; community_id:str|None=None; origin_group_id:str|None=None
class BodyCreate(BaseModel): body:str=Field(min_length=1,max_length=5000)
class CommentCreate(BaseModel): body:str=Field(min_length=1,max_length=5000); parent_comment_id:UUID|None=None
class CommentSettings(BaseModel): comments_enabled:bool=True; allowlist_enabled:bool=False
class StorySettings(BaseModel): comments_enabled:bool=True; likes_enabled:bool=True
class AnonymousMode(BaseModel): enabled:bool
class FeedbackCreate(BaseModel): kind:str=Field(pattern='^(interested|not_interested)$')
class QuoteCreate(BaseModel): added_text:str=Field(default='',max_length=5000)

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
    return bool(admins)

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
    t,u=ctx; return await insert(t,'users',{'id':u,**data.model_dump()})
@router.get('/profile/me')
async def my_profile(ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'users',{'select':'*','id':f'eq.{u}','limit':'1'})
@router.patch('/profile/me')
async def update_profile(data:ProfilePatch,ctx=Depends(auth)):
    t,u=ctx; return await patch(t,'users',{'id':f'eq.{u}'},data.model_dump(exclude_unset=True))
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
    from datetime import datetime,timezone,timedelta
    created=datetime.fromisoformat(own[0]['created_at'].replace('Z','+00:00'))
    if datetime.now(timezone.utc)>created+timedelta(hours=1): raise HTTPException(403,'Comments can only be edited within one hour of creation')
    return await patch(t,'comments',{'id':f'eq.{comment_id}','author_id':f'eq.{u}','deleted_at':'is.null'},{'body':data.body,'updated_at':datetime.now(timezone.utc).isoformat()})

@router.delete('/comments/{comment_id}')
async def delete_comment(comment_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    own=await rows(t,'comments',{'select':'id,created_at','id':f'eq.{comment_id}','author_id':f'eq.{u}','deleted_at':'is.null','limit':'1'})
    if not own: raise HTTPException(404,'Comment not found')
    from datetime import datetime,timezone,timedelta
    created=datetime.fromisoformat(own[0]['created_at'].replace('Z','+00:00'))
    if datetime.now(timezone.utc)>created+timedelta(hours=1): raise HTTPException(403,'Comments can only be deleted within one hour of creation')
    return await patch(t,'comments',{'id':f'eq.{comment_id}','author_id':f'eq.{u}'},{'deleted_at':datetime.now(timezone.utc).isoformat()})

@router.post('/comments/{comment_id}/likes')
async def like_comment(comment_id:str,ctx=Depends(auth)):
    t,u=ctx; return await insert(t,'comment_likes',{'comment_id':comment_id,'user_id':u})
@router.delete('/comments/{comment_id}/likes')
async def unlike_comment(comment_id:str,ctx=Depends(auth)):
    t,u=ctx; return await delete(t,'comment_likes',{'comment_id':f'eq.{comment_id}','user_id':f'eq.{u}'})
@router.post('/comments/{comment_id}/quotes')
async def quote_comment(comment_id:str,data:QuoteCreate,ctx=Depends(auth)):
    t,u=ctx; return await insert(t,'comment_quotes',{'comment_id':comment_id,'user_id':u,'added_text':data.added_text})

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
    payload=data.model_dump(exclude={'community_id','origin_group_id'})
    return await insert(t,'posts',{'author_id':channel[0]['creator_user_id'],'author_kind':'channel','channel_id':str(channel_id),**payload})

@router.delete('/channels/{channel_id}/admins/{user_id}')
async def remove_channel_admin(channel_id:UUID,user_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    owner=await rows(t,'channels',{'select':'creator_user_id','id':f'eq.{channel_id}','limit':'1'})
    if not owner or owner[0]['creator_user_id']!=u: raise HTTPException(403,'Only the channel owner can remove admins')
    return await delete(t,'channel_admins',{'channel_id':f'eq.{channel_id}','user_id':f'eq.{user_id}'})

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
    t,u=ctx
    data=await rows(t,'business_profiles',{'select':'*','user_id':f'eq.{u}','limit':'1'})
    return data[0] if data else None

@router.put('/buizhub/me')
async def buizhub_upsert_profile(data:BuizProfileUpsert,ctx=Depends(auth)):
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
    t,u=ctx
    params={'select':'*,business_profiles!inner(user_id,bio,business_name,category,location,include_in_feed)','status':'eq.active','order':'created_at.desc','limit':'60'}
    data=await rows(t,'business_listings',params)
    if q:
        term=q.casefold()
        data=[x for x in data if term in (x.get('title','')+' '+x.get('description','')).casefold()]
    return data

@router.post('/buizhub/gigs')
async def buizhub_create_listing(data:BuizListingCreate,ctx=Depends(auth)):
    t,u=ctx
    profile=await rows(t,'business_profiles',{'select':'user_id','user_id':f'eq.{u}','limit':'1'})
    if not profile: raise HTTPException(403,'Create your professional profile before publishing a BuizHub listing')
    result=await insert(t,'business_listings',{'user_id':u,'title':data.title,'description':data.description,'kind':data.kind,'price_amount':data.price_amount})
    return result[0] if isinstance(result,list) and result else result

@router.get('/buizhub/transactions')
async def buizhub_transactions(ctx=Depends(auth)):
    t,u=ctx
    rows_data=await rows(t,'business_transaction_members',{'select':'transaction_id,business_transactions(*)','user_id':f'eq.{u}','order':'created_at.desc','limit':'300'})
    counts={}
    for item in reversed(rows_data):
        tx=item.get('business_transactions') or {}; key=tx.get('professional_id'); counts[key]=counts.get(key,0)+1; tx['repeat_number']=counts[key]
    return rows_data

@router.post('/buizhub/transactions')
async def buizhub_create_transaction(data:BusinessTransactionCreate,ctx=Depends(auth)):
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
    t,u=ctx
    rows_data=await rows(t,'business_transaction_members',{'select':'transaction_id,business_transactions(id,customer_id,professional_id,status,request_text,request_kind,agreed_amount,delivery_date,delivery_note,chat_id,listing_id,created_at,delivered_at)','user_id':f'eq.{u}','order':'created_at.desc','limit':'300'})
    counts={}
    for item in reversed(rows_data):
        tx=item.get('business_transactions') or {}; key=tx.get('customer_id'); counts[key]=counts.get(key,0)+1; tx['repeat_number']=counts[key]
    return rows_data

@router.get('/buizhub/customers')
async def buizhub_customers(ctx=Depends(auth)):
    t,u=ctx
    contacts=await rows(t,'business_customer_contacts',{'select':'customer_id,first_contact_at','professional_id':f'eq.{u}','order':'first_contact_at.desc','limit':'5000'})
    ids=[x['customer_id'] for x in contacts]
    profiles=await rows(t,'public_profiles',{'select':'id,username,display_name','id':f'in.({",".join(ids)})','limit':'5000'}) if ids else []
    by_id={x['id']:x for x in profiles}
    return [{**x,'profile':by_id.get(x['customer_id'],{})} for x in contacts]

@router.get('/buizhub/broadcasts')
async def buizhub_broadcasts(ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'business_broadcasts',{'select':'*','professional_id':f'eq.{u}','order':'created_at.desc','limit':'300'})

@router.get('/buizhub/broadcast-messages')
async def buizhub_broadcast_messages(ctx=Depends(auth)):
    t,u=ctx
    deliveries=await rows(t,'business_broadcast_deliveries',{'select':'id,chat_id,transaction_id,delivered_at,business_broadcasts(title,body,professional_id,created_at)','customer_id':f'eq.{u}','order':'delivered_at.desc','limit':'500'})
    return deliveries

@router.post('/buizhub/broadcasts')
async def buizhub_broadcast(data:BusinessBroadcastCreate,ctx=Depends(auth)):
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
    t,u=ctx
    tx=await rows(t,'business_transactions',{'select':'id,customer_id,professional_id,request_text,request_kind,budget_amount,agreed_amount,status,created_at,delivery_date,delivery_note,chat_id','id':f'eq.{transaction_id}','limit':'1'})
    if not tx or u not in {str(tx[0]['customer_id']),str(tx[0]['professional_id'])}: raise HTTPException(404,'Business conversation not found')
    return tx[0]

@router.get('/buizhub/transactions/{transaction_id}/broadcasts')
async def buizhub_transaction_broadcasts(transaction_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    tx=await rows(t,'business_transactions',{'select':'id,customer_id,professional_id','id':f'eq.{transaction_id}','limit':'1'})
    if not tx or u not in {str(tx[0]['customer_id']),str(tx[0]['professional_id'])}: raise HTTPException(404,'Business conversation not found')
    return await rows(t,'business_broadcast_deliveries',{'select':'id,chat_id,transaction_id,delivered_at,business_broadcasts(title,body,professional_id,created_at)','transaction_id':f'eq.{transaction_id}','order':'delivered_at.asc','limit':'500'})

@router.patch('/buizhub/transactions/{transaction_id}')
async def buizhub_update_transaction(transaction_id:UUID,data:BusinessTransactionUpdate,ctx=Depends(auth)):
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
    t,u=ctx
    tx=await rows(t,'business_transactions',{'select':'id,customer_id,professional_id,status','id':f'eq.{transaction_id}','limit':'1'})
    if not tx or str(tx[0]['customer_id'])!=u: raise HTTPException(404,'Completed customer transaction not found')
    if tx[0]['status'] not in {'received','reviewed','completed'}: raise HTTPException(409,'Mark the order received before reviewing')
    result=await insert(t,'business_reviews',{'transaction_id':str(transaction_id),'reviewer_id':u,'reviewee_id':tx[0]['professional_id'],'rating':data.rating,'body':data.body})
    await patch(t,'business_transactions',{'id':f'eq.{transaction_id}'},{'status':'reviewed'})
    return result[0] if isinstance(result,list) and result else result

@router.get('/buizhub/reviews')
async def buizhub_reviews(ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'business_reviews',{'select':'*','reviewee_id':f'eq.{u}','order':'created_at.desc','limit':'300'})

@router.get('/buizhub/stats')
async def buizhub_stats(ctx=Depends(auth)):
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
    t,u=ctx
    prof=await rows(t,'business_profiles',{'select':'id,business_name,category','user_id':f'eq.{u}','limit':'1'})
    if not prof:return []
    posts=await rows(t,'posts',{'select':'*','business_profile_id':f'eq.{prof[0]["id"]}','deleted_at':'is.null','order':'created_at.desc','limit':'100'})
    for post in posts: post['business_profile']=prof[0]
    return await enrich_business_posts(t,u,posts)

@router.get('/buizhub/feed-subscriptions')
async def buizhub_feed_subscriptions(ctx=Depends(auth)):
    t,u=ctx
    return await rows(t,'business_feed_subscriptions',{'select':'professional_id,created_at','user_id':f'eq.{u}','order':'created_at.desc','limit':'5000'})

@router.post('/buizhub/feed-subscriptions/{professional_id}')
async def buizhub_add_feed_subscription(professional_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    profile=await rows(t,'business_profiles',{'select':'user_id,include_in_feed','user_id':f'eq.{professional_id}','limit':'1'})
    if not profile or not profile[0].get('include_in_feed'): raise HTTPException(404,'This professional profile is not currently included in BuisSpace feeds')
    if str(professional_id)==u: raise HTTPException(400,'You cannot add your own professional profile to your customer feed')
    result=await insert(t,'business_feed_subscriptions',{'user_id':u,'professional_id':str(professional_id)})
    return result[0] if isinstance(result,list) and result else result

@router.delete('/buizhub/feed-subscriptions/{professional_id}')
async def buizhub_remove_feed_subscription(professional_id:UUID,ctx=Depends(auth)):
    t,u=ctx
    await gateway.request('DELETE','business_feed_subscriptions',t,params={'user_id':f'eq.{u}','professional_id':f'eq.{professional_id}'})
    return {'status':'removed'}

@router.get('/buizhub/feed')
async def buizhub_feed(ctx=Depends(auth)):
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
