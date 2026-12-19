-- Expand the digital marketplace with the two requested sales categories.
-- Existing listings and orders are preserved.
alter table public.digital_market_listings
  drop constraint if exists digital_market_listings_category_check;

alter table public.digital_market_listings
  add constraint digital_market_listings_category_check
  check (category in ('ai','ai_premium','virtual_numbers','design','video','education','gaming','software','other'));
