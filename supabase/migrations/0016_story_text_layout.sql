-- Phase 6.2: expanded story typography and touch-positioned text layout.
alter table public.stories drop constraint if exists stories_background_id_check;
alter table public.stories add constraint stories_background_id_check check (background_id between 1 and 12);
alter table public.stories drop constraint if exists stories_font_style_check;
alter table public.stories add constraint stories_font_style_check check (font_style in ('clean','editorial','rounded','mono','bold','handwritten'));
alter table public.stories add column if not exists text_size smallint not null default 28 check (text_size between 14 and 64);
alter table public.stories add column if not exists text_x numeric(5,2) not null default 50 check (text_x between 12 and 88);
alter table public.stories add column if not exists text_y numeric(5,2) not null default 50 check (text_y between 12 and 88);
