# Frexpress² V1 Backend

This is the V1 backend implementation package for the agreed text-first Frexpress² scope. It is a deployable FastAPI service backed by Supabase Auth/Postgres/PostgREST. It is not a mock server.

## V1 scope included

- Supabase bearer-token validation; every REST database operation uses the caller JWT, preserving RLS.
- Profile creation, self-profile editing, safe public-profile projection.
- Follow/unfollow, private follow-request acceptance, friendship creation/removal, soft/hard blocks.
- Device registration/listing/revocation metadata. Supabase Auth remains the credential/session authority.
- Chat creation with atomic member insertion, chat membership, add/remove members, announcements, per-contact overrides, inbound chat requests.
- WebSocket chat relay. It forwards opaque ciphertext and message IDs in process memory only; no message bodies, ciphertext, delivery receipts or chat history are written to Postgres.
- Text-only Stories, audiences, TTL, views, likes, comments and author analytics.
- Text-only Posts, feed scopes, edit/delete/restore lifecycle, engagement, comments, comment settings/allowlists and quote posts.
- Channel and community metadata, nested community groups and channel admin assignment.
- SQL workflows for atomic friendship, follow acceptance and chat setup; comment-settings creation trigger; maintenance jobs.

## Explicitly not implemented in V1

Story images/media, post media, cloud chat history/backup, connectivity mesh/voluntary relay, Communication API for third-party apps, HyeFVS, payment/billing and moderation console. These are not silently stubbed as working features.

## Requirements

- Supabase project with Auth enabled.
- Python 3.12+
- Supabase URL and anon/public key (never service-role key in this API).

## Apply database migrations

Apply `supabase/migrations/0001_...sql` through `0010_backend_workflows.sql` in numeric order using Supabase CLI or SQL editor. `0009` enables `pg_cron` and schedules the one-minute maintenance function. If your Supabase plan/project does not permit pg_cron, schedule `public.run_frexpress_maintenance()` using Supabase Scheduled Edge Functions/pg_net instead. Do not deploy without confirming that the scheduler is active.

The `0010` migration adds atomic RPCs and corrects two schema issues: friendship writes are restricted to RPC workflows, and community-wide admin rows can use a NULL group scope safely. It also ensures comment settings exist for every new post.

## Run locally

```bash
cd frexpress_backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Set SUPABASE_URL, SUPABASE_ANON_KEY and ALLOWED_ORIGINS
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Health: `GET /health`  
OpenAPI: `/docs`

All REST routes are under `/v1`. Send `Authorization: Bearer <Supabase access token>`.

## Endpoint map

| Area | Routes |
|---|---|
| Profiles | `POST /profile`, `GET /profile/me`, `PATCH /profile/me`, `GET /profiles/{user_id}` |
| Relationships | `POST /relationships/follow`, `DELETE /relationships/follow/{id}`, `POST /relationships/accept-follow/{follower_id}`, `POST/DELETE /relationships/friends/{id}`, `POST /relationships/block`, `DELETE /relationships/block/{id}`, `GET /relationships?kind=...` |
| Devices | `POST/GET /devices`, `POST /devices/{id}/revoke` |
| Chats | `POST/GET /chats`, `GET /chats/{id}/members`, `POST/DELETE /chats/{id}/members/{user_id}`, announcements, chat overrides, chat requests |
| Stories | `POST/GET /stories`, views, likes, comments, author analytics |
| Posts | `POST/GET /posts`, `GET /feed?scope=...`, edit/delete/restore, engagement, comments, comment settings, allowlist, quote |
| Spaces | `POST/GET /spaces`, join/state/invites, speaker request/grant/revoke, close; signaling and discrete-audio WebSockets (see Spaces section) |
| Channels | `GET/POST /channels`, detail, admin assignment |
| Communities | `GET/POST /communities`, groups list/create |

WebSocket: `/relay/chats/{chat_id}?token=<Supabase access token>`. For production, replace the query-string token with a short-lived one-time WebSocket ticket to avoid token exposure in proxy/access logs. Client packet format: `{"message_id":"uuid","ciphertext":"base64-or-opaque-encrypted-payload"}`. Relay response: `ready`, `message`, `ack`, or `error`.

## Important deployment boundary

The included chat and Spaces WebSocket relays are single-process/in-memory. It is correct for local development and a single relay instance, but not yet horizontally scalable or durable across restarts. For multi-instance deployment, add Redis Pub/Sub (or another ephemeral broker) for cross-instance fanout and a distributed short-lived deduplication key with TTL. This still must not persist message bodies or ciphertext. Configure sticky routing only as a temporary single-instance deployment measure.

The database's `relay_message_refs` table is a minimal optional delivery-coordination ledger, not message storage. Delivered rows are removed immediately; undelivered rows have a hard 10-minute TTL; insert-trigger pruning and a one-minute scheduled cleanup prevent accumulation. The current in-memory relay does not write to it.

## Security and production checklist

- Configure exact allowed origins; do not use wildcard CORS with credentials.
- Keep service-role credentials out of this service and all mobile clients.
- Use HTTPS/WSS; terminate TLS at trusted ingress.
- Replace WebSocket query token with one-time WS ticket.
- Add rate limits per user/IP for auth-sensitive and write endpoints, and packet rate/size limits at ingress.
- Add Redis-backed fanout/dedup before running more than one API/relay instance.
- Validate the supplied SQL against a disposable Supabase project and run RLS tests with separate accounts (public/private profiles, blocks, friends, story audiences, post audiences, chat membership/admins).
- Test scheduled expiry and cleanup on the target Supabase plan.
- Add monitoring, structured redacted logs, backups and alerting before production.

## Tests

```bash
pytest -q
```

The test suite validates chat relay packet handling, Spaces permissions/audio-unit validation, and API registration without requiring a live Supabase project. Integration tests against a real disposable Supabase project remain a deployment gate; no claim is made that these migrations have already been applied to your project.

## Spaces & discrete-audio relay (implemented)

Spaces now run as a separate FastAPI in-memory subsystem, matching Part 7 of the Master Technical Plan and the updated rough architecture sheet. There is deliberately **no Spaces table and no database write in the live path**.

### Room types and permissions

- `private`: invite-only; every admitted participant can use push-to-talk.
- `open`: anyone admitted can speak; PTT is shown to all participants.
- `public`: discoverable audience room; host speaks by default, audience can request to speak.
- `multi_speaker`: owner-designated speakers speak; audience can request temporary permission.
- The host/owner can grant a temporary speaker for 5–3,600 seconds (default 300), with a visible label (default `Temp speaker`), or revoke immediately. Expiry is enforced when session state is read or audio permission is checked.
- PTT is server-role-gated. One active talker holds the room PTT slot at a time; additional eligible talkers can queue. `ptt_start` / `ptt_stop` signaling updates and broadcasts `ptt_state`.

### HTTP endpoints

| Method | Route | Purpose |
|---|---|---|
| `POST` | `/v1/spaces` | Create a Space; accepts `room_type`, `title`, `is_public`, `invited_ids`, `designated_speakers`, optional ISO-8601 `host_start_at` |
| `GET` | `/v1/spaces` | Discover currently active public/open/public/multi-speaker rooms (only those marked public) |
| `POST` | `/v1/spaces/{id}/join` | Join; enforces private invitations |
| `GET` | `/v1/spaces/{id}` | Read live session state; participants only |
| `POST` | `/v1/spaces/{id}/invites` | Owner adds private-space invitees |
| `POST` | `/v1/spaces/{id}/speaker-request` | Audience requests speaking permission in Public/Multi-Speaker rooms |
| `POST` | `/v1/spaces/{id}/speaker-grant` | Owner approves with `user_id`, optional `ttl`, optional `label` |
| `POST` | `/v1/spaces/{id}/speaker-revoke/{user_id}` | Owner revokes permission |
| `DELETE` | `/v1/spaces/{id}` | Owner closes the room and disconnects participants |

### WebSockets

- Signaling: `/spaces/{id}/signaling?token=<Supabase access token>` — join/leave presence, state snapshots, PTT queue/state, speaker requests/grants/revokes, listener subscriptions and timer ping.
- Audio relay: `/spaces/{id}/relay?token=<Supabase access token>` — discrete encrypted audio units only. The sender must hold the active PTT slot and a speaking role.
- Audio packet fields: `unit_id` (UUID), `room_timer_position` (milliseconds from host anchor), `seq` (per-speaker monotonic sequence), `timestamp`, `duration_ms`, `codec`, and base64 `ciphertext`. Relay forwards ciphertext unchanged, using only clear routing metadata. Maximum encrypted unit size is 256 KiB; duration is limited to 120 seconds per unit.
- A retry is a new contribution: the client must assign a new `unit_id`, sequence and current timer position rather than reusing the earlier position.
- Each listener should maintain a bounded rolling `unit_id` deduplication cache, place units by `room_timer_position`, then play in either Live mode (overlap preserved) or Structured mode (sequential, overlap flattened). These playback and dedup operations belong on each client, not in this relay.
- Per-speaker volume, mute and personal mix are listener-local client controls. The relay supports selective speaker subscriptions via `subscribe_speakers` so a listener can request only selected speakers' audio units.
- Live rolling captions and the accumulating timestamped transcript are device-side only. Use on-device ASR; this backend has no transcript endpoint and does not receive or store transcript text.
- A Call is represented by a Private Space with two participants; both can speak using PTT.

### Spaces boundaries to understand before deployment

The implementation is intentionally process-memory-only: active Spaces, membership, grants, PTT state and WebSocket routing disappear when the process restarts. Run one API/relay instance for this first deployment; multi-instance support needs shared ephemeral signaling/fanout (for example Redis), while still keeping audio and transcripts out of persistent storage. The WebSocket token is currently passed as a query parameter, like the existing chat relay; replace it with short-lived one-time WS tickets before production. The backend forwards encrypted units but does not implement client microphone capture, codec encoding/decoding, speaker-side encryption/key exchange, local playback scheduling, ASR, or UI controls—those are client responsibilities.

## Spec-gap closure update (0011)

Migration `0011_spec_gap_closure.sql` adds the following contract/security fixes:

- Server-derived age class at profile creation and database trigger protection for DOB, age class, verification tier, account identity and immutable timestamps.
- Explicit editable `country` profile field for the Country feed (separate from free-form `location`).
- A server-side `get_feed` RPC that applies the four feed scopes with relationship visibility checks and actual country filtering.
- Private per-user post view history (`post_view_history`) with one row per user/post and `last_viewed_at` refreshed on revisits; the profile endpoint returns at most 100.
- Comment likes and quotes, post interested/not-interested feedback, and recipient-private notifications metadata.
- Story comments/likes settings exposed to the API.
- Group-only anonymous-message setting controlled through an admin-checked RPC; it does not store message bodies.
- Authenticated chat-request creation RPC and request listing for both sender and recipient.

New/updated API routes include `PATCH /profile/me` with `country`, `POST /chat-requests`, `PATCH /chats/{id}/anonymous-mode`, `GET /profile/me/views`, `POST/DELETE /comments/{id}/likes`, `POST /comments/{id}/quotes`, `POST /posts/{id}/feedback`, `PATCH /stories/{id}/settings`, and notifications list/read routes.

Anonymous relay packet contract:

- Normal message: `{"message_id":"...","ciphertext":"...","anonymous":false}`.
- Anonymous group message: `{"message_id":"...","ciphertext":"...","anonymous":true}`. Recipients receive no `sender_id` field.
- Normal typing: `{"type":"typing","active":true,"anonymous":false}`.
- Anonymous typing is dropped by the relay and is never broadcast.

The group setting is loaded from the `chats` row after membership authentication. The API/RPC validates group kind and admin role. The client must still show only the message text on its anonymous background: no sender avatar, sender name, anonymous badge, label, or other identity marker. The sender remains authenticated internally for membership and abuse controls.

Apply migrations `0001` through `0011` in order. The tests now include anonymous identity suppression and typing suppression. `pytest -q` currently reports 12 passing unit tests. These are not a substitute for applying migrations to a disposable Supabase project and testing RLS with multiple real accounts.


## Chat relay payloads
The relay forwards opaque per-recipient E2EE ciphertext envelopes and optional ephemeral public keys for anonymous group text. It does not persist chat bodies or attachments. `MAX_MESSAGE_BYTES` defaults to 125,000,000 bytes to support encrypted chat attachments; set a lower value if your deployment needs a smaller memory ceiling.
