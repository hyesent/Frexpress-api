"""Ephemeral chat relay. Message payloads are forwarded, never written to disk or Supabase."""
import asyncio
import json
import time
from collections import defaultdict
from fastapi import WebSocket
from .config import settings

class InMemoryRelay:
    def __init__(self) -> None:
        self.rooms: dict[str, set[WebSocket]] = defaultdict(set)
        self.seen: dict[str, float] = {}
        self.lock = asyncio.Lock()

    async def connect(self, chat_id: str, socket: WebSocket) -> None:
        await socket.accept()
        async with self.lock:
            self.rooms[chat_id].add(socket)

    async def disconnect(self, chat_id: str, socket: WebSocket) -> None:
        async with self.lock:
            self.rooms[chat_id].discard(socket)
            if not self.rooms[chat_id]:
                self.rooms.pop(chat_id, None)

    async def publish(self, chat_id: str, sender_socket: WebSocket, raw: str, sender_id: str | None = None, allow_anonymous: bool = False) -> bool:
        if len(raw.encode("utf-8")) > settings.max_message_bytes:
            await sender_socket.send_json({"type": "error", "code": "message_too_large"})
            return False
        try:
            packet = json.loads(raw)
        except json.JSONDecodeError:
            await sender_socket.send_json({"type": "error", "code": "invalid_packet"})
            return False
        packet_type = packet.get("type", "message")
        # Typing is ephemeral transport metadata. It is never emitted while anonymous mode is active.
        if packet_type == "typing":
            anonymous_typing = packet.get("anonymous", False)
            if not isinstance(anonymous_typing, bool):
                await sender_socket.send_json({"type": "error", "code": "invalid_typing_event"})
                return False
            if anonymous_typing:
                if not allow_anonymous:
                    await sender_socket.send_json({"type": "error", "code": "anonymous_mode_disabled"})
                return False
            if not isinstance(packet.get("active"), bool):
                await sender_socket.send_json({"type": "error", "code": "invalid_typing_event"})
                return False
            outbound_typing = {"type": "typing", "sender_id": sender_id, "active": packet["active"]}
            async with self.lock:
                recipients = list(self.rooms.get(chat_id, set()))
            for recipient in recipients:
                if recipient is not sender_socket:
                    try: await recipient.send_json(outbound_typing)
                    except Exception: await self.disconnect(chat_id, recipient)
            return True
        if packet_type == "reaction":
            message_id = packet.get("message_id")
            reaction = packet.get("reaction")
            action = packet.get("action", "add")
            allowed_reactions = {"❤️", "👍", "😂", "😮", "😢", "🔥", "👏", "🙏"}
            if not isinstance(message_id, str) or not message_id or len(message_id) > 128 or reaction not in allowed_reactions or action not in {"add", "remove"}:
                await sender_socket.send_json({"type": "error", "code": "invalid_reaction"})
                return False
            outbound_reaction = {"type": "reaction", "message_id": message_id, "reaction": reaction, "action": action, "sender_id": sender_id}
            async with self.lock:
                recipients = list(self.rooms.get(chat_id, set()))
            for recipient in recipients:
                if recipient is sender_socket:
                    continue
                try:
                    await recipient.send_json(outbound_reaction)
                except Exception:
                    await self.disconnect(chat_id, recipient)
            await sender_socket.send_json({"type": "reaction_ack", "message_id": message_id, "reaction": reaction, "action": action})
            return True
        if packet_type != "message":
            await sender_socket.send_json({"type": "error", "code": "unsupported_packet_type"})
            return False
        anonymous = packet.get("anonymous", False)
        if not isinstance(anonymous, bool) or (anonymous and not allow_anonymous):
            await sender_socket.send_json({"type": "error", "code": "anonymous_mode_disabled"})
            return False
        msg_id = packet.get("message_id")
        ciphertext = packet.get("ciphertext")
        ciphertexts = packet.get("ciphertexts")
        epoch = packet.get("epoch", 0)
        if anonymous and packet.get("payload_kind") != "text":
            await sender_socket.send_json({"type": "error", "code": "anonymous_text_only"})
            return False
        valid_cipher = (isinstance(ciphertext, str) and bool(ciphertext)) or (isinstance(ciphertexts, dict) and bool(ciphertexts) and all(isinstance(k,str) and isinstance(v,str) for k,v in ciphertexts.items()))
        if not isinstance(msg_id, str) or not valid_cipher or not isinstance(epoch, int):
            await sender_socket.send_json({"type": "error", "code": "invalid_envelope"})
            return False
        now = time.monotonic()
        self.seen = {key: expiry for key, expiry in self.seen.items() if expiry > now}
        dedupe_key = f"{chat_id}:{msg_id}"
        if dedupe_key in self.seen:
            await sender_socket.send_json({"type": "ack", "message_id": msg_id, "duplicate": True})
            return False
        self.seen[dedupe_key] = now + settings.dedupe_ttl_seconds
        outbound = {"type": "message", "message_id": msg_id, "ciphertext": ciphertext, "ciphertexts": ciphertexts, "epoch": epoch, "payload_kind": packet.get("payload_kind","text"), "anonymous": anonymous}
        if anonymous and isinstance(ciphertexts, dict):
            sender_public_key = packet.get("sender_public_key")
            if not isinstance(sender_public_key, str) or len(sender_public_key) > 256:
                await sender_socket.send_json({"type": "error", "code": "invalid_anonymous_key"})
                return False
            outbound["sender_public_key"] = sender_public_key
        if not anonymous:
            outbound["sender_id"] = sender_id
        async with self.lock:
            recipients = list(self.rooms.get(chat_id, set()))
        failed = []
        for recipient in recipients:
            if recipient is sender_socket:
                continue
            try:
                await recipient.send_json(outbound)
            except Exception:
                failed.append(recipient)
        for recipient in failed:
            await self.disconnect(chat_id, recipient)
        await sender_socket.send_json({"type": "ack", "message_id": msg_id, "duplicate": False})
        return True

relay = InMemoryRelay()
