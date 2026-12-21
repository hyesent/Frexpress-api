import json
import pytest
from app.relay import InMemoryRelay

class FakeSocket:
    def __init__(self): self.sent=[]
    async def send_json(self, value): self.sent.append(value)

@pytest.mark.asyncio
async def test_relay_forwards_opaque_packet_and_acknowledges():
    relay = InMemoryRelay()
    sender, recipient = FakeSocket(), FakeSocket()
    relay.rooms["chat-1"].update({sender, recipient})
    packet = json.dumps({"message_id":"m-1", "ciphertext":"opaque-ciphertext"})
    assert await relay.publish("chat-1", sender, packet)
    assert recipient.sent[0]["ciphertext"] == "opaque-ciphertext"
    assert sender.sent[0]["type"] == "ack"

@pytest.mark.asyncio
async def test_duplicate_packet_is_not_rebroadcast():
    relay = InMemoryRelay()
    sender, recipient = FakeSocket(), FakeSocket()
    relay.rooms["chat-1"].update({sender, recipient})
    packet = json.dumps({"message_id":"m-1", "ciphertext":"opaque-ciphertext"})
    await relay.publish("chat-1", sender, packet)
    assert not await relay.publish("chat-1", sender, packet)
    assert len(recipient.sent) == 1

@pytest.mark.asyncio
async def test_anonymous_message_never_contains_sender_identity():
    relay = InMemoryRelay()
    sender, recipient = FakeSocket(), FakeSocket()
    relay.rooms["group-1"].update({sender, recipient})
    packet = json.dumps({"message_id":"anon-1", "ciphertext":"opaque", "anonymous":True, "payload_kind":"text"})
    assert await relay.publish("group-1", sender, packet, sender_id="user-secret", allow_anonymous=True)
    delivered = recipient.sent[0]
    assert delivered["anonymous"] is True
    assert "sender_id" not in delivered

@pytest.mark.asyncio
async def test_anonymous_typing_is_suppressed_but_normal_typing_is_forwarded():
    relay = InMemoryRelay()
    sender, recipient = FakeSocket(), FakeSocket()
    relay.rooms["group-1"].update({sender, recipient})
    anonymous_typing = json.dumps({"type":"typing", "active":True, "anonymous":True, "payload_kind":"text"})
    assert not await relay.publish("group-1", sender, anonymous_typing, sender_id="user-secret", allow_anonymous=True)
    assert recipient.sent == []
    normal_typing = json.dumps({"type":"typing", "active":True, "anonymous":False})
    assert await relay.publish("group-1", sender, normal_typing, sender_id="user-secret", allow_anonymous=True)
    assert recipient.sent == [{"type":"typing", "sender_id":"user-secret", "active":True}]

@pytest.mark.asyncio
async def test_anonymous_message_rejected_when_group_setting_disabled():
    relay = InMemoryRelay()
    sender, recipient = FakeSocket(), FakeSocket()
    relay.rooms["group-1"].update({sender, recipient})
    packet = json.dumps({"message_id":"anon-2", "ciphertext":"opaque", "anonymous":True, "payload_kind":"text"})
    assert not await relay.publish("group-1", sender, packet, sender_id="user-secret", allow_anonymous=False)
    assert recipient.sent == []

@pytest.mark.asyncio
async def test_reactions_are_forwarded_ephemerally_to_chat_members():
    relay = InMemoryRelay()
    sender, recipient = FakeSocket(), FakeSocket()
    relay.rooms["chat-1"].update({sender, recipient})
    packet = json.dumps({"type":"reaction", "message_id":"m-9", "reaction":"❤️"})
    assert await relay.publish("chat-1", sender, packet, sender_id="reactor-1")
    assert recipient.sent == [{"type":"reaction", "message_id":"m-9", "reaction":"❤️", "action":"add", "sender_id":"reactor-1"}]
    assert sender.sent == [{"type":"reaction_ack", "message_id":"m-9", "reaction":"❤️", "action":"add"}]

@pytest.mark.asyncio
async def test_invalid_reaction_is_rejected():
    relay = InMemoryRelay()
    sender, recipient = FakeSocket(), FakeSocket()
    relay.rooms["chat-1"].update({sender, recipient})
    packet = json.dumps({"type":"reaction", "message_id":"m-9", "reaction":"<script>"})
    assert not await relay.publish("chat-1", sender, packet, sender_id="reactor-1")
    assert recipient.sent == []
    assert sender.sent[0]["code"] == "invalid_reaction"


@pytest.mark.asyncio
async def test_anonymous_e2ee_packet_forwards_ephemeral_key_without_sender_id():
    relay = InMemoryRelay()
    sender, recipient = FakeSocket(), FakeSocket()
    relay.rooms["group-1"].update({sender, recipient})
    packet = json.dumps({
        "message_id": "anon-e2ee-1",
        "ciphertexts": {"recipient-user": "opaque-ciphertext"},
        "epoch": 123,
        "sender_public_key": "ephemeral-public-key",
        "anonymous": True,
        "payload_kind": "text",
    })
    assert await relay.publish("group-1", sender, packet, sender_id="private-sender-id", allow_anonymous=True)
    delivered = recipient.sent[-1]
    assert delivered["sender_public_key"] == "ephemeral-public-key"
    assert "sender_id" not in delivered
