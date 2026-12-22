"""V1 REST API. Supabase RLS remains the authorization boundary for persistent data."""
from typing import Any
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field
from .supabase_gateway import gateway

router=APIRouter(prefix="/v1")
async def auth(authorization: str=Header(...)):
    if not authorization.lower().startswith('bearer '): raise HTTPException(401,"Bearer token required")
    token=authorization.split(' ',1)[1]
    return token, await gateway.user_id(token)

class ProfileCreate(BaseModel): username:str=Field(min_length=3,max_length=30,pattern=r'^[A-Za-z0-9_.]+$'); display_name:str|None=None; dob:str; age_class:str|None=None; is_private:bool=True; bio:str|None=None; web_link:str|None=None; location:str|None=None; country:str|None=None; gender:str|None=None; job:str|None=None
class ProfilePatch(BaseModel): display_name:str|None=None; bio:str|None=None; web_link:str|None=None; location:str|None=None; country:str|None=None; gender:str|None=None; job:str|None=None; is_private:bool|None=None; liked_posts_public:bool|None=None; bookmarks_public:bool|None=None; comments_public:bool|None=None
class FollowAction(BaseModel): target_id:str
class BlockAction(BaseModel): target_id:str; kind:str=Field(pattern='^(soft|hard)$')
class ChatCreate(BaseModel): kind:str=Field(pattern='^(direct|group)$'); member_ids:list[str]=Field(min_length=1,max_length=100)
class ChatAnnouncement(BaseModel): body:str=Field(min_length=1,max_length=2000)
class ChatRename(BaseModel): name:str=Field(min_length=1,max_length=80)
class StoryCreate(BaseModel): body:str=Field(min_length=1,max_length=10000); audience_type:str=Field(pattern='^(public|private)$'); audience:dict[str,Any]=Field(default_factory=dict); ttl_seconds:int=Field(ge=1800); comments_enabled:bool=True; likes_enabled:bool=True
class PostCreate(BaseModel): body:str=Field(min_length=1,max_length=10000); visibility:str=Field(pattern='^(friends|followers|global|custom)$'); excluded_ids:list[str]=[]; location:str|None=None; hashtags:list[str]=[]; category_pills:list[str]=[]; community_id:str|None=None; origin_group_id:str|None=None
class BodyCreate(BaseModel): body:str=Field(min_length=1,max_length=5000)
class CommentSettings(BaseModel): comments_enabled:bool=True; allowlist_enabled:bool=False
class StorySettings(BaseModel): comments_enabled:bool=True; likes_enabled:bool=True
class AnonymousMode(BaseModel): enabled:bool
class FeedbackCreate(BaseModel): kind:str=Field(pattern='^(interested|not_interested)$')
class QuoteCreate(BaseModel): added_text:str=Field(default='',max_length=5000)

async def rows(token, table, params=None): return await gateway.request('GET',table,token,params=params or {'select':'*'})
async def insert(token,table,body): return await gateway.request('POST',table,token,body=body)
async def patch(token,table,params,body): return await gateway.request('PATCH',table,token,params=params,body=body)
async def delete(token,table,params): return await gateway.request('DELETE',table,token,params=params)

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

@router.post('/relationships/follow')
async def follow(data:FollowAction,ctx=Depends(auth)):
    t,u=ctx
    if u==data.target_id: raise HTTPException(400,'Cannot follow yourself')
    target=await rows(t,'users',{'select':'is_private','id':f'eq.{data.target_id}','limit':'1'})
    if not target: raise HTTPException(404,'User not found')
    state='pending' if target[0]['is_private'] else 'accepted'
    return await insert(t,'follows',{'follower_id':u,'target_id':data.target_id,'state':state})
@router.post('/relationships/accept-follow/{follower_id}')
async def accept_follow(follower_id:str,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('accept_follow_request',t,{'p_follower_id':follower_id})
@router.delete('/relationships/follow/{target_id}')
async def unfollow(target_id:str,ctx=Depends(auth)):
    t,u=ctx; return await delete(t,'follows',{'follower_id':f'eq.{u}','target_id':f'eq.{target_id}'})
@router.post('/relationships/friends/{other_id}')
async def add_friend(other_id:str,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('create_friendship',t,{'p_other_id':other_id})
@router.delete('/relationships/friends/{other_id}')
async def remove_friend(other_id:str,ctx=Depends(auth)):
    t,u=ctx; a,b=sorted([u,other_id]); return await delete(t,'friends',{'user_a':f'eq.{a}','user_b':f'eq.{b}'})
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
    t,u=ctx; member=await rows(t,'chat_members',{'select':'role','chat_id':f'eq.{chat_id}','user_id':f'eq.{u}','limit':'1'})
    if not member or member[0].get('role') not in {'owner','admin'}: raise HTTPException(403,'Only group admins can rename this chat')
    return await patch(t,'chats',{'id':f'eq.{chat_id}'},{'name':data.name.strip()})

@router.patch('/chats/{chat_id}/anonymous-mode')
async def set_anonymous_mode(chat_id:str,data:AnonymousMode,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('set_group_anonymous_messages',t,{'p_chat_id':chat_id,'p_enabled':data.enabled})

@router.get('/chats/{chat_id}/members')
async def chat_members(chat_id:str,ctx=Depends(auth)):
    t,u=ctx
    if not await gateway.is_chat_member(t,chat_id,u): raise HTTPException(403,'Not a chat member')
    return await rows(t,'chat_members',{'select':'chat_id,user_id,role,joined_at','chat_id':f'eq.{chat_id}'})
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
@router.get('/stories/{story_id}/analytics')
async def story_analytics(story_id:str,ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'story_analytics',{'select':'*','story_id':f'eq.{story_id}'})

@router.post('/posts')
async def create_post(data:PostCreate,ctx=Depends(auth)):
    t,u=ctx; post=await insert(t,'posts',{'author_id':u,**data.model_dump()}); return post
@router.get('/feed')
async def feed(scope:str=Query('following',pattern='^(country|world|following|friends)$'),limit:int=Query(30,ge=1,le=100),ctx=Depends(auth)):
    t,u=ctx
    return await gateway.rpc('get_feed',t,{'p_scope':scope,'p_limit':limit,'p_offset':0})
@router.get('/posts/{post_id}')
async def get_post(post_id:str,ctx=Depends(auth)):
    t,u=ctx; result=await rows(t,'posts',{'select':'*','id':f'eq.{post_id}','deleted_at':'is.null','limit':'1'});
    if result: await gateway.rpc('record_post_view',t,{'p_post_id':post_id})
    return result
@router.patch('/posts/{post_id}')
async def edit_post(post_id:str,data:BodyCreate,ctx=Depends(auth)):
    t,u=ctx; return await patch(t,'posts',{'id':f'eq.{post_id}','author_id':f'eq.{u}','deleted_at':'is.null'},{'body':data.body})
@router.delete('/posts/{post_id}')
async def delete_post(post_id:str,ctx=Depends(auth)):
    t,u=ctx; from datetime import datetime,timezone,timedelta
    now=datetime.now(timezone.utc); return await patch(t,'posts',{'id':f'eq.{post_id}','author_id':f'eq.{u}'},{'deleted_at':now.isoformat(),'deleted_restorable_until':(now+timedelta(hours=24)).isoformat()})
@router.post('/posts/{post_id}/restore')
async def restore_post(post_id:str,ctx=Depends(auth)):
    t,u=ctx; from datetime import datetime,timezone
    return await patch(t,'posts',{'id':f'eq.{post_id}','author_id':f'eq.{u}','deleted_restorable_until':f'gt.{datetime.now(timezone.utc).isoformat()}'},{'deleted_at':None,'deleted_restorable_until':None})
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
    t,u=ctx; return await rows(t,'post_view_history',{'select':'post_id,first_viewed_at,last_viewed_at,posts(*)','user_id':f'eq.{u}','order':'last_viewed_at.desc','limit':str(limit)})

@router.post('/posts/{post_id}/feedback')
async def post_feedback(post_id:str,data:FeedbackCreate,ctx=Depends(auth)):
    t,u=ctx; return await gateway.request('POST','post_feedback',t,params={'on_conflict':'post_id,user_id'},body={'post_id':post_id,'user_id':u,'kind':data.kind},headers={'Prefer':'resolution=merge-duplicates,return=representation'})

@router.post('/posts/{post_id}/comments')
async def comment_post(post_id:str,data:BodyCreate,ctx=Depends(auth)):
    t,u=ctx; return await insert(t,'comments',{'post_id':post_id,'author_id':u,'body':data.body})
@router.get('/posts/{post_id}/comments')
async def get_comments(post_id:str,ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'comments',{'select':'*','post_id':f'eq.{post_id}','deleted_at':'is.null','order':'created_at.asc'})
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
    return await gateway.request('POST','devices',t,params={'on_conflict':'user_id,device_id'},body={'user_id':u,'device_id':data['device_id'],'label':data.get('label'),'last_seen_at':datetime.now(timezone.utc).isoformat()},headers={'Prefer':'resolution=merge-duplicates,return=representation'})
@router.get('/devices')
async def list_devices(ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'devices',{'select':'id,device_id,label,last_seen_at,revoked_at,created_at','user_id':f'eq.{u}'})
@router.post('/devices/{device_pk}/revoke')
async def revoke_device(device_pk:str,ctx=Depends(auth)):
    t,u=ctx
    from datetime import datetime,timezone
    return await patch(t,'devices',{'id':f'eq.{device_pk}','user_id':f'eq.{u}'},{'revoked_at':datetime.now(timezone.utc).isoformat()})
@router.post('/chat-requests')
async def create_chat_request(data:FollowAction,ctx=Depends(auth)):
    t,u=ctx; return await gateway.rpc('create_chat_request',t,{'p_recipient_id':data.target_id})

@router.get('/chat-requests')
async def list_chat_requests(ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'chat_requests',{'select':'*','or':f'(recipient_id.eq.{u},sender_id.eq.{u})','order':'created_at.desc'})
@router.post('/chat-requests/{request_id}/resolve')
async def resolve_chat_request(request_id:str,accept:bool,ctx=Depends(auth)):
    t,u=ctx
    pending=await rows(t,'chat_requests',{'select':'*','id':f'eq.{request_id}','recipient_id':f'eq.{u}','status':'eq.pending','limit':'1'})
    if not pending: raise HTTPException(404,'Pending chat request not found')
    row=pending[0]
    from datetime import datetime,timezone
    updated=await patch(t,'chat_requests',{'id':f'eq.{request_id}','recipient_id':f'eq.{u}','status':'eq.pending'},{'status':'accepted' if accept else 'declined','resolved_at':datetime.now(timezone.utc).isoformat()})
    if accept and updated:
        chat_id=row.get('chat_id')
        if not chat_id:
            created=await gateway.rpc('create_chat_with_members',t,{'p_kind':'direct','p_member_ids':[row['sender_id'],u]})
            chat_id=created.get('chat_id') if isinstance(created,dict) else None
            if chat_id: await patch(t,'chat_requests',{'id':f'eq.{request_id}','recipient_id':f'eq.{u}'},{'chat_id':chat_id})
        elif chat_id:
            await gateway.rpc('add_chat_member',t,{'p_chat_id':chat_id,'p_user_id':u})
    return updated
@router.get('/notifications')
async def get_notifications(limit:int=Query(50,ge=1,le=100),ctx=Depends(auth)):
    t,u=ctx; return await rows(t,'notifications',{'select':'*','recipient_id':f'eq.{u}','order':'created_at.desc','limit':str(limit)})
@router.patch('/notifications/{notification_id}/read')
async def read_notification(notification_id:str,ctx=Depends(auth)):
    t,u=ctx; from datetime import datetime,timezone; return await patch(t,'notifications',{'id':f'eq.{notification_id}','recipient_id':f'eq.{u}'},{'read_at':datetime.now(timezone.utc).isoformat()})

@router.post('/communities')
async def create_community(data:dict[str,Any],ctx=Depends(auth)):
    t,u=ctx
    if not data.get('name'): raise HTTPException(400,'name required')
    return await insert(t,'communities',{'name':data['name'],'created_by':u})
@router.post('/communities/{community_id}/groups')
async def create_community_group(community_id:str,data:dict[str,Any],ctx=Depends(auth)):
    t,u=ctx
    if not data.get('name'): raise HTTPException(400,'name required')
    result=await insert(t,'community_groups',{'community_id':community_id,'name':data['name'].strip(),'parent_group_id':data.get('parent_group_id')}); return result[0] if isinstance(result,list) and result else result
@router.post('/channels')
async def create_channel(data:dict[str,Any],ctx=Depends(auth)):
    t,u=ctx
    if not data.get('business_name'): raise HTTPException(400,'business_name required')
    return await insert(t,'channels',{'business_name':data['business_name'],'creator_user_id':u,'login_phone_e164':data.get('login_phone_e164')})
@router.post('/channels/{channel_id}/admins')
async def add_channel_admin(channel_id:str,data:FollowAction,ctx=Depends(auth)):
    t,u=ctx; return await insert(t,'channel_admins',{'channel_id':channel_id,'user_id':data.target_id,'role':'admin'})
@router.post('/posts/{post_id}/comment-allowlist')
async def add_comment_allowlist(post_id:str,data:FollowAction,ctx=Depends(auth)):
    t,u=ctx; return await insert(t,'comment_allowlist',{'post_id':post_id,'user_id':data.target_id})
@router.delete('/posts/{post_id}/comment-allowlist/{user_id}')
async def remove_comment_allowlist(post_id:str,user_id:str,ctx=Depends(auth)):
    t,u=ctx; return await delete(t,'comment_allowlist',{'post_id':f'eq.{post_id}','user_id':f'eq.{user_id}'})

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
