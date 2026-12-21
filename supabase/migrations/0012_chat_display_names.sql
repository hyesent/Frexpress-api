-- Optional user-controlled display names for group conversations.
-- Message content remains ephemeral and is never added to the database.
ALTER TABLE public.chats
  ADD COLUMN IF NOT EXISTS name text;

COMMENT ON COLUMN public.chats.name IS
  'Optional group conversation display name; never contains message content.';
