"""Ephemeral chat relay. Message payloads are forwarded, never written to disk or Supabase."""
import asyncio
import json
import time
import logging
from collections import defaultdict
from fastapi import WebSocket
from .config import settings

logger = logging.getLogger(__name__)

class InMemoryRelay:
    def __init__(self) -> None:
        self.rooms: dict[str, set[WebSocket]] = defaultdict(set)
        self.socket_users: dict[WebSocket, str] = {}
        self.seen: dict[str, float] = {}
        self.message_origins: dict[str, tuple[str, float, float]] = {}
        self.lock = asyncio.Lock()

    def remember_origin(self, chat_id: str, message_id: str, sender_id: str) -> None:
        now=time.monotonic()
        self.message_origins[f"{chat_id}:{message_id}"]=(sender_id,now+30*24*60*60,now+settings.dedupe_ttl_seconds)

    async def connect(self, chat_id: str, socket: WebSocket, user_id: str | None = None) -> None:
        await socket.accept()
        async with self.lock:
            self.rooms[chat_id].add(socket)
            if user_id: self.socket_users[socket]=user_id

    async def notify_user(self, chat_id: str, user_id: str, event: dict):
        async with self.lock:
            recipients=[ws for ws in self.rooms.get(chat_id,set()) if self.socket_users.get(ws)==user_id]
        failed=[]
        for recipient in recipients:
            try: await recipient.send_json(event)
            except Exception: failed.append(recipient)
        for recipient in failed: await self.disconnect(chat_id,recipient)
        return len(recipients)-len(failed)

    async def disconnect(self, chat_id: str, socket: WebSocket) -> None:
        async with self.lock:
            self.rooms[chat_id].discard(socket)
            self.socket_users.pop(socket,None)
            if not self.rooms[chat_id]:
                self.rooms.pop(chat_id, None)

    async def publish(self, chat_id: str, sender_socket: WebSocket, raw: str, sender_id: str | None = None, allow_anonymous: bool = False, blocked_user_ids: set[str] | None = None, allow_edit: bool = True, persist_message=None) -> bool:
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
                recipients = [ws for ws in self.rooms.get(chat_id, set()) if self.socket_users.get(ws) not in (blocked_user_ids or set())]
            for recipient in recipients:
                if recipient is not sender_socket:
                    try: await recipient.send_json(outbound_typing)
                    except Exception: await self.disconnect(chat_id, recipient)
            return True
        if packet_type in {"edit", "delete"}:
            message_id = packet.get("message_id")
            if not isinstance(message_id, str) or not message_id or len(message_id) > 128 or not sender_id:
                await sender_socket.send_json({"type": "error", "code": "invalid_message_mutation"})
                return False
            origin = self.message_origins.get(f"{chat_id}:{message_id}")
            if not origin or origin[0] != sender_id:
                await sender_socket.send_json({"type": "error", "code": "message_author_required"})
                return False
            if packet_type == "edit":
                if not allow_edit:
                    await sender_socket.send_json({"type": "error", "code": "business_messages_are_delete_only"})
                    return False
                ciphertexts = packet.get("ciphertexts")
                epoch = packet.get("epoch", 0)
                if not isinstance(ciphertexts, dict) or not ciphertexts or not all(isinstance(k, str) and isinstance(v, str) for k, v in ciphertexts.items()) or not isinstance(epoch, int):
                    await sender_socket.send_json({"type": "error", "code": "invalid_edit_envelope"})
                    return False
                outbound = {"type": "edit", "message_id": message_id, "ciphertexts": ciphertexts, "epoch": epoch, "key_scheme": packet.get("key_scheme", "shared-v1"), "sender_id": sender_id}
            else:
                outbound = {"type": "deleted", "message_id": message_id, "sender_id": sender_id}
            async with self.lock:
                recipients = [ws for ws in self.rooms.get(chat_id, set()) if self.socket_users.get(ws) not in (blocked_user_ids or set())]
            for recipient in recipients:
                try:
                    await recipient.send_json(outbound)
                except Exception:
                    await self.disconnect(chat_id, recipient)
            await sender_socket.send_json({"type": f"{packet_type}_ack", "message_id": message_id})
            return True
        if packet_type in {"delivered", "read", "expired"}:
            message_id = packet.get("message_id")
            if not isinstance(message_id, str) or not message_id or len(message_id) > 128:
                await sender_socket.send_json({"type": "error", "code": "invalid_receipt"})
                return False
            origin = self.message_origins.get(f"{chat_id}:{message_id}")
            if not origin or origin[2] <= time.monotonic() or not sender_id:
                return False
            origin_user = origin[0]
            if sender_id == origin_user:
                return False
            async with self.lock:
                recipients = [ws for ws in self.rooms.get(chat_id, set()) if self.socket_users.get(ws) == origin_user]
            event = {"type": packet_type, "message_id": message_id, "reader_id": sender_id}
            if packet_type == "read" and isinstance(packet.get("view_count"), int) and 1 <= packet["view_count"] <= 3:
                event["view_count"] = packet["view_count"]
            if packet_type == "delivered" and packet.get("anonymous") is True:
                return True  # clear durable queue without exposing the reader identity to the anonymous sender
            for recipient in recipients:
                try:
                    await recipient.send_json(event)
                except Exception:
                    await self.disconnect(chat_id, recipient)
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
                recipients = [ws for ws in self.rooms.get(chat_id, set()) if self.socket_users.get(ws) not in (blocked_user_ids or set())]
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
        media_transfer_ids=packet.get("media_transfer_ids",[])
        if not isinstance(media_transfer_ids,list) or len(media_transfer_ids)>32:
            await sender_socket.send_json({"type":"error","code":"invalid_media_manifest"});return False
        try:
            import uuid
            for transfer_id in media_transfer_ids: uuid.UUID(str(transfer_id))
        except (ValueError,TypeError,AttributeError):
            await sender_socket.send_json({"type":"error","code":"invalid_media_manifest"});return False
        try:
            import uuid
            uuid.UUID(msg_id)
        except (ValueError, TypeError, AttributeError):
            await sender_socket.send_json({"type": "error", "code": "message_id_must_be_uuid"})
            return False
        now = time.monotonic()
        self.seen = {key: expiry for key, expiry in self.seen.items() if expiry > now}
        self.message_origins = {key: value for key, value in self.message_origins.items() if value[1] > now}
        dedupe_key = f"{chat_id}:{msg_id}"
        if dedupe_key in self.seen:
            await sender_socket.send_json({"type": "ack", "message_id": msg_id, "duplicate": True})
            return False
        key_scheme = packet.get("key_scheme", "legacy-anonymous" if anonymous else ("legacy-v1" if epoch > 1000 else "shared-v1"))
        if key_scheme not in {"shared-v1", "legacy-v1", "legacy-anonymous"}:
            await sender_socket.send_json({"type":"error","code":"invalid_key_scheme"});return False
        outbound = {"type": "message", "message_id": msg_id, "ciphertext": ciphertext, "ciphertexts": ciphertexts, "epoch": epoch, "key_scheme":key_scheme, "payload_kind": packet.get("payload_kind","text"), "anonymous": anonymous}
        if anonymous and isinstance(ciphertexts, dict):
            sender_public_key = packet.get("sender_public_key")
            if not isinstance(sender_public_key, str) or len(sender_public_key) > 256:
                await sender_socket.send_json({"type": "error", "code": "invalid_anonymous_key"})
                return False
            outbound["sender_public_key"] = sender_public_key
        if not anonymous:
            outbound["sender_id"] = sender_id
        if persist_message is not None:
            try:
                await persist_message({"message_id":msg_id,"ciphertexts":ciphertexts if isinstance(ciphertexts,dict) else {"legacy":ciphertext},"epoch":epoch,"payload_kind":packet.get("payload_kind","text"),"key_scheme":key_scheme,"anonymous":anonymous,"sender_public_key":outbound.get("sender_public_key"),"media_transfer_ids":media_transfer_ids})
            except Exception:
                # Do not log the packet, ciphertext, token, or media contents.
                logger.exception("Durable chat queue enqueue failed (chat_id=%s message_id=%s)", chat_id, msg_id)
                await sender_socket.send_json({"type":"error","code":"durable_queue_unavailable"})
                return False
        self.seen[dedupe_key] = now + settings.dedupe_ttl_seconds
        if sender_id:
            self.remember_origin(chat_id,msg_id,sender_id)
        async with self.lock:
            recipients = [ws for ws in self.rooms.get(chat_id, set()) if self.socket_users.get(ws) not in (blocked_user_ids or set())]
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
