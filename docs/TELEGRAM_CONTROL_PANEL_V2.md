# Telegram Control Panel & Membership V2

Status: implementation in a review branch. Not deployed to the live Worker.

## Implemented in this branch
1. Persian reply keyboard for members and a separate administrator keyboard; inline buttons handle approvals, tariff edits and broadcast confirmation. Text commands remain as fallback.
2. Monitoring status shows the last scan, age/freshness, number of symbols, current WATCH count and expected next one-minute check. It explicitly distinguishes scheduled polling from continuous real-time streaming.
3. Three seeded plans (BASIC, PRO, VIP), administrator approval/rejection of membership requests, expiry tracking, plan feature entitlements and administrator tariff/duration/currency editing. The administrator can browse the 20 most recently updated users, inspect each member's current plan and expiry, and assign a different active plan after an explicit confirmation; the assignment snapshots the current plan price and duration and notifies the member.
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
- `/start` and the first Telegram Start-button interaction show a role-specific Persian welcome. The member introduction explains the actual KuCoin market scope, 4h/1h/15m structure checks, one-minute polling, WATCH-only output, data-delay limitations, futures risk, no guaranteed profit, no order execution and manual administrator approval. The administrator receives a separate control-panel introduction. Telegram itself renders its native Start button for users who have not started the bot; the bot cannot force that platform button to appear before the user opens the chat.
- A non-admin user may browse plans and submit a membership request after starting. The user remains without subscription entitlements until an authorized administrator approves the request; approval activates the selected plan and sends an activation notice.
- Member menu: 📡 وضعیت رصد، 🎯 فهرست پایش، 🕘 تاریخچه، 👤 اشتراک من، 💎 طرح‌ها، 🆘 راهنما. PRO/VIP also show 🔎 اسکن اکنون.
- Administrator menu: status, manual scan, watchlist, history, user directory and per-member plan management, membership requests, plan tariffs, broadcasts and help.
- Scheduled scanner cadence remains every minute. It is not a continuous market-data stream.
- Broadcast delivery is sequential with pacing; failed recipients are recorded. Automatic retry and mid-send cancellation are not implemented in this iteration.

## Database
See \`cloudflare/migrations/0003_telegram_memberships_and_admin_panel.sql\`.


## Broad-market universe and signal review panel

The Worker selects the 100 highest-turnover active KuCoin Classic Futures USDT-M contracts by default (configurable with `SCAN_UNIVERSE_LIMIT`, bounded from 61 to 300). The candidate universe is refreshed from KuCoin's active-contract endpoint on every scan; it is not a hard-coded coin list. `SCAN_CONCURRENCY` controls bounded concurrent candle requests (default and maximum 4). Status reports distinguish the full eligible contract count from the number selected and actually scanned.

The administrator menu includes **📊 بررسی سیگنال‌ها**. PRO and VIP memberships receive the same panel entitlement. It reports MONITORING, PENDING, STARTED and FINISHED lifecycle counts; SUCCESS and FAILED outcomes; all issued records; realized net R; and Profit Factor (gross positive R divided by absolute gross negative R). WATCH states are not counted as issued trading signals. The panel lists the latest 8 records per page, with pagination.

Signal records are stored in `signal_events` by migration 0004. A reset is administrator-only, requires a second explicit confirmation, deletes only signal ledger records and records the deletion count in the audit log. It does not erase market scan history, the current watchlist, members or subscriptions.

**Signal engine status:** newly issued records begin directly in PENDING; MONITORING remains only for legacy records. Setups use a 0.1% trigger buffer, opposing 15m swing stop, a 2R target, a 0.15%-4% risk-distance filter, a leverage snapshot (default 3x, configurable from 1x to 20x with `SIGNAL_LEVERAGE`) and stop-first resolution when stop and target occur in one candle. These are engineering rules, not a proven profitable strategy; historical walk-forward and live forward tests remain required. Do not describe the dashboard's Profit Factor as predictive or validated performance.


## Staging deployment

D1 migrations through 0008 are applied to the staging database. Worker version 26 was uploaded from PR #3 commit `683fce77c0e705b83905a2777b8f17f073b52989` and deployed to `adnani-kucoin-staging` at 100% traffic on 2026-12-12 21:22 UTC. It also makes the STARTED lifecycle transition idempotent: the entry alert is emitted only when PENDING first becomes STARTED, and subsequent scans refresh the monitoring timestamp without repeating the entry notification. The upload preserved the existing D1 binding, Telegram token and webhook secrets, administrator ID and public URL. The Worker Cron is `*/1 * * * *`; the latest scan and active signal ledger remain in D1. The legacy Worker was not changed. This is a staging-only release; external health verification now confirms the deployed service, D1, current KuCoin batch, Telegram Bot API identity and webhook configuration. A real administrator/member chat interaction is still the final manual acceptance check before this draft PR is promoted.

## Signal lifecycle engine and invalidation monitoring

When all 4h, 1h and 15m structures align, the Worker creates and issues a PENDING signal in the same scan. The Telegram card starts with a direction marker (🟢 ▲ LONG or 🔴 ▼ SHORT), followed by Enter, Stop, Take profit and Leverage. Leverage is an informational signal parameter, defaulting to 3x and bounded from 1x to 20x by `SIGNAL_LEVERAGE`; the bot never submits orders.

While PENDING, the symbol is prioritized in every rotating scan. If the entry is not touched and the same directional WATCH condition is lost, the record is finished as NEUTRAL with reason `invalidated_before_entry`, removed from the active lifecycle and an explicit "signal is no longer valid" alert is sent to the administrator and signal-entitled members. When the entry is touched, the signal becomes STARTED and the bot sends an entry-activated notification.

After STARTED, stop and target checks take precedence. If neither is touched and the complete opposite WATCH state appears, or both 1h and 15m structures confirm the opposite direction, the signal is finished as NEUTRAL with reason `market_reversal_after_entry`; the close/invalidating price is recorded and an invalidation alert is sent. A candle touching both stop and target is conservatively resolved as stop-first. Finished records retain a reason so the history panel can explain whether the signal ended at target, stop, or invalidation.

The lifecycle updater runs for each successfully analyzed symbol in each rotating batch. Up to four active signal symbols are prioritized in every batch, and no more than four active lifecycle records are allowed at once. A D1 lease row prevents concurrent scheduled/manual scan cycles. Only one active signal lifecycle record per symbol is allowed. Signal notifications are sent to active memberships with the `signals` entitlement; WATCH notifications remain governed by `watch_alerts`.

These rules are deterministic bookkeeping and invalidation criteria, not a validated profitable strategy. They have not yet passed historical walk-forward profitability validation or live forward-testing. Profit Factor is a factual ledger statistic, not a forecast. Monitoring frequency is limited by the deployed Cloudflare Cron schedule and data/API availability; it is not tick-by-tick monitoring.

## Rotating market scan after Worker subrequest-limit finding

A live staging scan confirmed that scanning 100 contracts × 3 timeframes in one invocation exceeded the Cloudflare Worker subrequest budget. The scanner now processes a bounded batch of up to 12 contracts every minute from the top-100 turnover-ranked KuCoin Classic Futures USDT-M universe. Up to four active signal symbols are inserted ahead of the rotating batch so pending and started signals are checked frequently. The cursor advances by the number of universe entries examined, including entries skipped because they are already prioritized. A complete pass over the selected 100 contracts is expected to take approximately 9-13 minutes, depending on the active-signal count.

Each successful symbol updates its own watchlist and signal lifecycle records. A data error for one symbol does not block the other symbols in the same batch. The watchlist is updated incrementally, not cleared by each partial batch. Migration 0007 stores the rotation cursor and batch metadata. Migrations 0004-0007 are applied to staging D1.

Latest staging rollout: Worker version 23 is deployed at 100% traffic with the existing Telegram secrets and D1 binding preserved. The Cron Trigger is configured as `*/1 * * * *`. The latest CI run passed all five jobs, including Telegram Bot API `getMe` and webhook verification. The live bot is `@CryptoSignalPersianBot`; the webhook points to this staging Worker and had zero pending updates at the CI check. Live staging batches 58-68 completed 12 symbols each without data errors, with 725 eligible active contracts reported and the 100-contract selected universe. Across those 11 batches, 132 scan rows represented 99 distinct symbols because active signals are deliberately repeated and the turnover-ranked universe refreshes each minute. The cursor wrapped and continued, but this rolling observation is not proof of exact 100/100 coverage for a fixed snapshot; strict coverage auditing would require freezing the 100-symbol list for each rotation. Two PENDING signal records are currently tracked and their price-check timestamps refresh each market cycle. No signal outcome has been recorded yet. This is a functional smoke test only, not a profitability claim. A real user `/start` and menu/callback interaction still need to be exercised from Telegram.


The staging Worker is now version 23 at 100% traffic. It exposes a read-only `/telegram-health` diagnostic that returns only public bot identity and webhook configuration status (never the token or webhook secret). CI checks `getMe` and `getWebhookInfo` through this endpoint to verify the configured bot identity and callback-query webhook.


The latest short-window rolling walk-forward research job returned `NOT_VALIDATED` with zero trades in its evaluated sample. This is explicitly treated as a non-release result: the sample is too short to cover multiple market regimes, and the current deterministic Worker lifecycle rules have not demonstrated profitability. Do not publish a win rate or Profit Factor as a performance claim until a sufficiently large, independently reproducible historical and forward sample exists.
