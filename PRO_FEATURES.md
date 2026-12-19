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
