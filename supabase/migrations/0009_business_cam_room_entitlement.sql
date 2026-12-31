-- Explicit premium entitlement for business Cam-Room sessions.
-- Free users are limited by the backend WebSocket lifecycle to 600 seconds.
alter table public.access_entitlements drop constraint if exists access_entitlements_entitlement_check;
alter table public.access_entitlements add constraint access_entitlements_entitlement_check
  check (entitlement in ('business_space','professional_identity','business_cam_room_plus'));
