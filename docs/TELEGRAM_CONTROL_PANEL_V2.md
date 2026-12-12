# Telegram Control Panel & Membership V2

Status: implementation branch scaffold. This document and migration are not a claim that the feature is deployed.

## Product scope
1. Persian Telegram reply keyboard for every common action; inline keyboards for approval, rejection, plan editing and confirmation. Commands remain as a fallback.
2. Honest market-monitoring heartbeat: last completed scan, next scheduled scan, scanned symbols, WATCH count, scan gaps and explicit stale/error state. The UI must never imply continuous tick-by-tick monitoring; current Cloudflare Cron is every five minutes.
3. Approval-based memberships: new users are recorded as PENDING, request a plan, and receive access only after an administrator approves. Multiple plans have configurable duration, price/currency and feature flags.
4. Admin-only broadcast composer: select all active users, one plan cohort or one user; preview and explicit confirm; chunked sending with per-recipient delivery records, retry-safe idempotency, rate limiting and cancellation.
5. Admin plan editor: change title, description, price, currency, duration, feature flags and active status. Existing subscriptions retain the price and currency snapshot taken at approval; plan edits affect new approvals only unless the admin explicitly renews/reassigns a user.

## Security and integrity
- Admin authorization uses numeric Telegram user IDs from the existing allowlist plus registered DB admins. Never authorize by username.
- Callback payloads are re-authorized on every action; non-admin users cannot invoke admin callbacks.
- A user cannot self-approve, set their own plan, or broadcast.
- Store only Telegram identifiers and profile metadata required to operate the bot. Never store bot tokens or exchange credentials in D1.
- Broadcast messages are sent only by admin-authorized flows and are previewed before sending.
- All membership decisions and plan edits write an audit record.
- No payments are collected in this phase. Price is informational and approval is manual until a separately reviewed payment provider is selected.
- No exchange order execution is added.

## Telegram UX
- Main menu: 📡 وضعیت رصد، 🔎 اسکن اکنون، 🎯 فهرست پایش، 🕘 تاریخچه، 👤 اشتراک من، 💎 طرح‌ها، 🆘 راهنما.
- Admin menu: 🛂 درخواست‌های عضویت، 👥 کاربران، 💎 مدیریت تعرفه‌ها، 📣 ارسال پیام، 📊 گزارش ارسال‌ها، ⚙️ تنظیمات رصد.
- The scanner is a scheduled five-minute process, not an always-open streaming connection. The status panel must show actual timestamps and stale/error conditions.

## Database
See `migrations/0003_telegram_memberships_and_admin_panel.sql`.
