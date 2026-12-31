-- Align durable chat delivery ownership with Frexpress custom accounts.
-- Frexpress identities are stored in public.auth_accounts, not auth.users.
-- The queue contains ciphertext only; this changes identity references, not payload handling.

alter table public.chat_delivery_queue
  drop constraint if exists chat_delivery_queue_sender_id_fkey,
  drop constraint if exists chat_delivery_queue_recipient_id_fkey;
alter table public.chat_delivery_queue
  add constraint chat_delivery_queue_sender_id_fkey
    foreign key (sender_id) references public.auth_accounts(id) on delete cascade,
  add constraint chat_delivery_queue_recipient_id_fkey
    foreign key (recipient_id) references public.auth_accounts(id) on delete cascade;

alter table public.chat_message_delivery_receipts
  drop constraint if exists chat_message_delivery_receipts_sender_id_fkey,
  drop constraint if exists chat_message_delivery_receipts_recipient_id_fkey;
alter table public.chat_message_delivery_receipts
  add constraint chat_message_delivery_receipts_sender_id_fkey
    foreign key (sender_id) references public.auth_accounts(id) on delete cascade,
  add constraint chat_message_delivery_receipts_recipient_id_fkey
    foreign key (recipient_id) references public.auth_accounts(id) on delete cascade;
