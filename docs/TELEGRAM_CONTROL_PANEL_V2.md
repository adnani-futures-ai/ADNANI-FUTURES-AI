# Telegram Control Panel & Membership V2

Status: implementation in a review branch. Not deployed to the live Worker.

## Implemented in this branch
1. Persian reply keyboard for members and a separate administrator keyboard; inline buttons handle approvals, tariff edits and broadcast confirmation. Text commands remain as fallback.
2. Monitoring status shows the last scan, age/freshness, number of symbols, current WATCH count and expected next five-minute check. It explicitly distinguishes scheduled polling from continuous real-time streaming.
3. Three seeded plans (BASIC, PRO, VIP), administrator approval/rejection of membership requests, expiry tracking, plan feature entitlements and administrator tariff/duration/currency editing.
4. Admin-only broadcasts to all active members, a selected plan cohort, or one selected member. The panel previews the message, requires confirmation, records each delivery result and writes an audit entry.
5. PRO/VIP plan members with the watch_alerts entitlement receive notifications when a new WATCH state appears. BASIC includes status, watchlist and history; PRO/VIP additionally include manual scan and WATCH alerts.

## Security and integrity
- Admin authorization uses numeric Telegram user IDs from the existing allowlist plus registered DB admins. Never authorize by username.
- Callback payloads are re-authorized on every admin action; non-admin users cannot approve memberships, edit plans or broadcast.
- A user cannot self-approve, set their own plan, or broadcast.
- Bot tokens and exchange credentials are not stored in D1.
- Broadcasts require explicit administrator confirmation and are limited to active subscriptions.
- Membership decisions, tariff edits, plan activation changes and broadcasts write audit records.
- Plan price/currency are snapshotted at approval. Changing a plan tariff affects future approvals; existing subscriptions retain their recorded purchase price/currency.
- Membership approval is manual. No payment collection is implemented.
- No exchange order execution is added.

## Telegram UX
- Member menu: 📡 وضعیت رصد، 🎯 فهرست پایش، 🕘 تاریخچه، 👤 اشتراک من، 💎 طرح‌ها، 🆘 راهنما. PRO/VIP also show 🔎 اسکن اکنون.
- Administrator menu: status, manual scan, watchlist, history, users, membership requests, plan tariffs, broadcasts and help.
- Scheduled scanner cadence remains every five minutes. It is not a continuous market-data stream.
- Broadcast delivery is sequential with pacing; failed recipients are recorded. Automatic retry and mid-send cancellation are not implemented in this iteration.

## Database
See \`cloudflare/migrations/0003_telegram_memberships_and_admin_panel.sql\`.
