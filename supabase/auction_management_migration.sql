-- Auction management extension: Telegram photo reference for each listing.
-- Run after auction_chart_migration.sql in Supabase SQL Editor.
alter table public.auctions
  add column if not exists photo_file_id text;

create index if not exists auctions_seller_created_idx
  on public.auctions(seller_telegram_id, created_at desc);

-- The bot uses the Supabase service role from its private server environment.
-- RLS remains enabled and no public policies are added.
