# Frexpress² V1 Supabase migrations

Apply `migrations/0001` through `migrations/0009` in numeric order. See the project README for setup and the relay metadata cleanup behavior.

The `relay_message_refs` table is not a chat-history table. It stores only an optional, temporary delivery marker. Delivered rows are removed immediately; unconfirmed rows expire after 10 minutes and are swept once per minute. The FastAPI starter currently does not write to this table.
