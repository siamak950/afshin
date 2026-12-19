# Afshin VPN Manager Pro roadmap

This branch adds the additive database foundation for the requested Pro features.

## Included in this change
- Multiple VPN servers and health/usage history tables.
- Subscription fields for server assignment, reseller attribution, device/connection limits, external panel client IDs and auto-renew preference.
- Reseller accounts and a financial ledger.
- Coupon definitions and redemption records.
- Referral codes and referral lifecycle.
- Customer support tickets and message history.
- Admin roles, audit log and scheduled notification queue.
- Indexes and Row Level Security enabled on new tables.

## Required before using the new features
1. Apply `supabase/pro_features_migration.sql` in the Supabase SQL Editor.
2. Keep `SUPABASE_SERVICE_ROLE_KEY` only in the bot hosting environment. Rotate it if it was ever committed or shared.
3. Add at least one VPN server through a future server-management screen and configure its panel adapter credentials as host secrets. Do not store raw passwords/API tokens in database text fields.
4. Connect the bot handlers and scheduled worker to these tables. The migration is a schema foundation, not a claim that the Telegram UI workflows are already active.

## Implementation order
1. Server adapter and real usage synchronization (requires a reachable VPN panel/API).
2. Per-purchase provisioning, expiry and device enforcement.
3. Admin dashboard, roles, audit trail and server health.
4. Reseller sales/ledger and isolated reseller views.
5. Coupons, referrals and reward rules.
6. Customer support and notification worker.
7. Integration tests and production deployment.

## Important limits
- A database cannot infer real traffic consumption from a static VLESS/VMess URI. Accurate quota enforcement requires a supported server panel/API and a periodic usage sync worker.
- Failover is not automatic merely because multiple server records exist. It requires compatible server-side provisioning and a tested migration strategy.
- Coupons, referrals and reseller commissions must be applied atomically with purchases before enabling real payments.

## Digital account and subscription marketplace (initial foundation)
- Added separate marketplace tables for licensed/transferable digital subscriptions and software entitlements.
- Categories include AI, design, video, education, gaming, software and other.
- Listings have seller ownership, moderation status, token price and duration metadata. Only approved listings are browseable.
- Marketplace tables use RLS with no public policies; operations must remain server-side.
- The Telegram bot has a separate marketplace entry and category browsing screen.
- Seller submission and safe checkout/escrow are not enabled yet. Do not collect seller passwords or deduct wallet funds until atomic escrow, delivery verification, cancellation and refund flows are implemented.
- Only list products/accounts whose transfer is permitted by the provider. Personal accounts and credentials must not be resold.
- Apply `supabase/digital_marketplace_migration.sql` in Supabase before opening the marketplace.

## Live auction price chart foundation
- Added auction, bid-history and watcher tables, plus an atomic row-locked bid RPC.
- Added a Telegram auction list entry, bid input, follow action and price-history chart image.
- Chart images are refreshed on demand and sent to watchers when a new bid is accepted. Telegram messages cannot host a continuously animated chart; the bot sends updated chart images instead.
- The chart image is rendered by QuickChart from timestamped bid history. Keep bid history public-facing to watchers only through the bot; do not expose service-role credentials.
- Apply `supabase/auction_chart_migration.sql` before using auction browsing or bids.
- Bid placement is not payment: wallet escrow, winner settlement, cancellation/refunds and seller onboarding must be implemented before real-money/token settlement.
- Create auction rows as approved active listings only after seller and item checks. This initial UI does not yet include auction creation/moderation screens.


## Auction management (initial admin-controlled release)

- Primary-admin-only auction creation wizard: title, description, starting price, minimum bid increment, duration (1-720 hours), and optional Telegram photo.
- Active auction listings show the current price, end time, description, and optional photo.
- Admin controls to end or cancel an active auction.
- Expired auctions are closed during bot polling; the highest bidder and seller are notified. Ties at the same amount are resolved by the earliest recorded bid.
- Per-auction bid history and chart, plus watcher notifications after successful bids.
- Bids are commitments only. Wallet debit, escrow, refunds, and automatic seller payout are not implemented; settlement must be coordinated outside the bot until a secure escrow workflow is added.
- Apply supabase/auction_chart_migration.sql first, then supabase/auction_management_migration.sql.


## Free-play chance game
- A 60-second cryptographically seeded random index path with five final-price movement bands.
- Users receive 100 non-purchasable, non-transferable, non-cashable game points every 24 hours and may stake 1-1,000 game points per round.
- Correct band prediction returns 4x the stake in game points; incorrect predictions lose the staked game points.
- Round settlement and point accounting are handled by service-role-only Supabase RPCs; the random path is not shown ahead of time.
- This is a free-play game only: it does not use wallet tokens, cash, deposits, withdrawals, transfers, or prizes with monetary value.
- Run `supabase/chance_game_migration.sql` in Supabase SQL Editor before testing. Telegram chart refreshes when the user opens or refreshes the game; it is not a continuous per-second push stream.
- The bot's GitHub Actions runner is not a permanent always-on process, so round creation/settlement is driven when the bot runs and users interact. A continuously running host is needed for uninterrupted operation.
