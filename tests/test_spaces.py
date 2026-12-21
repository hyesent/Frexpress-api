import base64, uuid, pytest
from app.spaces import SpacesHub

@pytest.mark.asyncio
async def test_private_space_invite_and_role_gating():
    h=SpacesHub(); s0=await h.create('owner','private','Private',False,['friend'],[],None); s=h.get(s0['space_id'])
    with pytest.raises(PermissionError): await h.join(s,'stranger')
    joined=await h.join(s,'friend'); assert joined['can_speak'] is True

@pytest.mark.asyncio
async def test_public_temp_speaker_grant_and_revoke():
    h=SpacesHub(); x=await h.create('host','public','Town hall',True,[],[],None); s=h.get(x['space_id'])
    await h.join(s,'audience')
    assert s.participants['audience'].role=='audience'
    grant=await h.grant(s,'host','audience',30,'Guest speaker')
    assert grant['label']=='Guest speaker' and h.can_speak(s,'audience')
    await h.revoke(s,'host','audience'); assert not h.can_speak(s,'audience')

@pytest.mark.asyncio
async def test_audio_unit_requires_ptt_and_forwards_opaque_ciphertext():
    h=SpacesHub(); x=await h.create('host','open','Open',True,[],[],None); s=h.get(x['space_id'])
    await h.join(s,'listener')
    with pytest.raises(PermissionError):
        await h.audio_unit(s,'host',{})
    s.ptt_state['active_speaker']='host'
    packet={'unit_id':str(uuid.uuid4()),'room_timer_position':10,'seq':1,'timestamp':'2026-12-20T00:00:00Z','duration_ms':500,'codec':'opus','ciphertext':base64.b64encode(b'encrypted').decode()}
    result=await h.audio_unit(s,'host',packet)
    assert result['type']=='audio_ack' and result['forwarded_to']==0

@pytest.mark.asyncio
async def test_multi_speaker_designated_role():
    h=SpacesHub(); x=await h.create('owner','multi_speaker','Panel',True,[],['speaker'],None); s=h.get(x['space_id'])
    await h.join(s,'speaker'); await h.join(s,'audience')
    assert h.can_speak(s,'speaker') and not h.can_speak(s,'audience')

@pytest.mark.asyncio
async def test_public_space_is_discoverable_by_default():
    h=SpacesHub(); x=await h.create('host','public','Public room',False,[],[],None)
    assert x['is_public'] is True
