-- Admin-managed digital storefront inventory.
-- Run after digital_marketplace_migration.sql, sales_marketplace_categories_migration.sql,
-- and marketplace_card_transfer_migration.sql.
alter table public.digital_market_listings
  add column if not exists is_admin_product boolean not null default false,
  add column if not exists stock_quantity integer not null default 0,
  add column if not exists image_file_id text;

alter table public.digital_market_listings
  drop constraint if exists digital_market_listings_stock_quantity_check;
alter table public.digital_market_listings
  add constraint digital_market_listings_stock_quantity_check
  check (stock_quantity >= 0);

create index if not exists digital_market_admin_catalog_idx
  on public.digital_market_listings(status, category, created_at desc)
  where is_admin_product = true;

comment on column public.digital_market_listings.is_admin_product is
  'True for products managed directly by the primary bot administrator.';
comment on column public.digital_market_listings.stock_quantity is
  'Available units for admin-managed products. Zero means out of stock.';
