-- Marketplace card-transfer payment workflow. Run after digital_marketplace_migration.sql.
alter table public.digital_market_listings add column if not exists price_toman bigint;
alter table public.digital_market_orders add column if not exists price_toman bigint;
alter table public.digital_market_orders add column if not exists receipt_text text;
alter table public.digital_market_orders drop constraint if exists digital_market_orders_status_check;
alter table public.digital_market_orders add constraint digital_market_orders_status_check
  check (status in ('pending_review','awaiting_admin','paid','delivering','completed','rejected','cancelled','refunded','disputed'));
create index if not exists digital_market_orders_review_idx on public.digital_market_orders(status, created_at) where status in ('awaiting_admin','paid','delivering');
comment on column public.digital_market_listings.price_toman is 'Customer-facing cash price in Iranian toman; legacy token listings remain unset.';
comment on column public.digital_market_orders.receipt_text is 'Customer-submitted transfer receipt details; admin must verify against bank statement.';