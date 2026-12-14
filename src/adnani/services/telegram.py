import asyncio
from datetime import datetime, timezone
import re

import httpx
from fastapi import HTTPException

from adnani.config import settings
from adnani.database import Database
from adnani.routes.backtest import run_symbol_backtest
from adnani.services.scanner import MarketScanner


class TelegramControlPlane:
    """Admin and subscriber commands. No exchange trading execution."""

    ADMIN_ACTIONS = {
        "users", "adduser", "removeuser", "subscribe",
        "unsubscribe", "scan", "history", "backtest", "backtests", "verify",
        "setscaninterval", "setscanlimit", "settings", "filter",
    }

    FILTER_LABELS = {
        "trend_4h": "روند ۴ ساعته",
        "trend_1h": "روند ۱ ساعته",
        "trend_15m": "روند ۱۵ دقیقه",
        "bos": "شکست ساختار (BOS)",
        "liquidity_sweep": "جمع‌آوری نقدینگی (Sweep)",
    }

    def __init__(
        self,
        token: str | None = None,
        admin_ids: set[int] | None = None,
        database: Database | None = None,
        scanner: MarketScanner | None = None,
    ):
        self.token = settings.telegram_bot_token if token is None else token
        self.admin_ids = settings.admin_ids if admin_ids is None else admin_ids
        self.database = database or Database()
        self.scanner = scanner or MarketScanner()
        self.base_url = f"https://api.telegram.org/bot{self.token}"

    async def _call(self, method: str, payload: dict) -> dict:
        if not self.token:
            raise RuntimeError("Telegram bot token is not configured")
        timeout = httpx.Timeout(12.0, connect=5.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(f"{self.base_url}/{method}", json=payload)
            response.raise_for_status()
            result = response.json()
        if not isinstance(result, dict) or result.get("ok") is not True:
            raise ValueError("Telegram API returned an unsuccessful response")
        return result.get("result", {})

    async def send_message(self, chat_id: int, text: str, reply_markup: dict | None = None):
        payload = {"chat_id": chat_id, "text": text}
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        return await self._call("sendMessage", payload)

    async def answer_callback(self, callback_id: str, text: str = ""):
        return await self._call(
            "answerCallbackQuery",
            {"callback_query_id": callback_id, "text": text[:180]},
        )

    @staticmethod
    def admin_keyboard() -> dict:
        return {
            "inline_keyboard": [
                [
                    {"text": "📡 اسکن بازار", "callback_data": "scan"},
                    {"text": "📊 وضعیت سامانه", "callback_data": "status"},
                ],
                [
                    {"text": "📈 سیگنال‌ها", "callback_data": "signals"},
                    {"text": "👥 کاربران", "callback_data": "users"},
                ],
                [
                    {"text": "📚 تاریخچه اسکن", "callback_data": "history"},
                    {"text": "⚙️ تنظیمات", "callback_data": "settings"},
                ],
                [
                    {"text": "🧪 اجرای بک‌تست", "callback_data": "backtest"},
                    {"text": "📜 تاریخچه بک‌تست", "callback_data": "backtests"},
                ],
                [{"text": "🔌 آزمون اتصال KuCoin", "callback_data": "verify"}],
                [{"text": "راهنما", "callback_data": "help"}],
            ]
        }

    def settings_keyboard(self) -> dict:
        states = self.database.get_filter_settings()
        rows = []
        for key, label in self.FILTER_LABELS.items():
            state = "روشن" if states[key] else "خاموش"
            rows.append([{
                "text": f"{'🟢' if states[key] else '⚪'} {label}: {state}",
                "callback_data": f"filter:{key}",
            }])
        rows.append([{"text": "↩️ بازگشت", "callback_data": "menu"}])
        return {"inline_keyboard": rows}

    def settings_text(self) -> str:
        scan_limit = self.database.get_runtime_setting(
            "scan_max_symbols", settings.scan_max_symbols
        )
        scan_interval = self.database.get_runtime_setting(
            "scan_interval_seconds", settings.scan_interval_seconds
        )
        states = self.database.get_filter_settings()
        filter_lines = [
            f"{'🟢' if states[key] else '⚪'} {label}: "
            f"{'روشن' if states[key] else 'خاموش'}"
            for key, label in self.FILTER_LABELS.items()
        ]
        return (
            "⚙️ تنظیمات ADNANI FUTURES AI\n"
            f"حداکثر ریسک برنامه‌ریزی‌شده بک‌تست: {settings.risk_per_trade_percent:g}%\n"
            f"سقف اهرم بک‌تست: {settings.max_backtest_leverage:g}x\n"
            f"حداکثر نماد در هر اسکن: {scan_limit}\n"
            f"فاصله اسکن خودکار: {scan_interval} ثانیه\n\n"
            "فیلترهای فعال موتور اسکن:\n"
            + "\n".join(filter_lines)
            + "\n\nبرای تغییر زمان: /setscaninterval 300"
            + "\nبرای تغییر تعداد نماد: /setscanlimit 15"
            + "\nبرای تغییر با فرمان: /filter trend_4h off"
            + "\nحداقل یک فیلتر روند باید روشن بماند."
            + "\nاگر BOS و Sweep هر دو روشن باشند، هر دو شرط لازم‌اند."
            + "\nتایم‌فریم خاموش از ارزیابی و دریافت داده حذف می‌شود."
            + "\nاجرای سفارش و تغییر لوریج وجود ندارد."
        )

    @staticmethod
    def user_keyboard() -> dict:
        return {
            "inline_keyboard": [
                [{"text": "📈 مشاهده سیگنال‌ها", "callback_data": "signals"}],
                [{"text": "📊 وضعیت سامانه", "callback_data": "status"}],
            ]
        }

    @staticmethod
    def _menu_text() -> str:
        return (
            "🤖 پنل مدیریت ADNANI FUTURES AI\n"
            "صرافی: KuCoin Classic Futures (USDT-M)\n"
            "حالت: فقط تحلیل و سیگنال، بدون اجرای سفارش\n\n"
            "از دکمه‌های زیر برای مدیریت سامانه استفاده کنید."
        )

    @staticmethod
    def _parse_target(parts: list[str]) -> int | None:
        if len(parts) != 2 or not parts[1].isdigit():
            return None
        target = int(parts[1])
        return target if target > 0 else None

    @staticmethod
    def _parse_subscription(parts: list[str]) -> tuple[int, int] | None:
        if len(parts) not in (2, 3) or not parts[1].isdigit():
            return None
        target = int(parts[1])
        days = 30
        if len(parts) == 3:
            if not parts[2].isdigit():
                return None
            days = int(parts[2])
        if target <= 0 or not 1 <= days <= 3650:
            return None
        return target, days

    async def handle_update(self, update: dict) -> None:
        if not isinstance(update, dict):
            return
        callback = update.get("callback_query")
        if isinstance(callback, dict):
            sender = callback.get("from") or {}
            user_id = sender.get("id")
            callback_id = callback.get("id")
            chat = (callback.get("message") or {}).get("chat") or {}
            chat_id = chat.get("id")
            if not isinstance(user_id, int):
                return
            self.database.register_seen_user(
                user_id, sender.get("username", ""), sender.get("first_name", "")
            )
            is_admin = user_id in self.admin_ids
            is_subscriber = self.database.is_active_subscriber(user_id)
            action = str(callback.get("data", ""))
            if not is_admin and not is_subscriber:
                if callback_id:
                    await self.answer_callback(str(callback_id), "دسترسی غیرمجاز")
                if isinstance(chat_id, int):
                    await self.send_message(chat_id, "⛔ اشتراک فعال ندارید.")
                return
            is_filter_callback = action.startswith("filter:")
            if (action in self.ADMIN_ACTIONS or is_filter_callback) and not is_admin:
                if callback_id:
                    await self.answer_callback(str(callback_id), "این بخش مخصوص مدیر است")
                if isinstance(chat_id, int):
                    await self.send_message(chat_id, "⛔ این بخش مخصوص مدیر سامانه است.")
                return
            if callback_id:
                await self.answer_callback(str(callback_id))
            await self._dispatch(chat_id, action, user_id, "")
            return

        message = update.get("message")
        if not isinstance(message, dict):
            return
        sender = message.get("from") or {}
        chat = message.get("chat") or {}
        user_id, chat_id = sender.get("id"), chat.get("id")
        if not isinstance(user_id, int) or not isinstance(chat_id, int):
            return
        self.database.register_seen_user(
            user_id, sender.get("username", ""), sender.get("first_name", "")
        )
        raw_text = message.get("text", "")
        parts = raw_text.strip().split() if isinstance(raw_text, str) else []
        command = parts[0].split("@")[0].lower() if parts else "/start"
        is_admin = user_id in self.admin_ids
        is_subscriber = self.database.is_active_subscriber(user_id)
        if not is_admin and not is_subscriber:
            await self.send_message(
                chat_id,
                "⛔ دسترسی شما هنوز فعال نیست. شناسه تلگرام شما برای مدیر ثبت شد.",
            )
            return
        aliases = {
            "/start": "menu", "/help": "help", "/scan": "scan",
            "/status": "status", "/signals": "signals", "/settings": "settings",
            "/users": "users", "/adduser": "adduser", "/removeuser": "removeuser",
            "/subscribe": "subscribe", "/unsubscribe": "unsubscribe",
            "/mysub": "mysub", "/history": "history",
            "/backtest": "backtest", "/backtests": "backtests", "/verify": "verify",
            "/setscaninterval": "setscaninterval", "/setscanlimit": "setscanlimit",
            "/filter": "filter",
        }
        action = aliases.get(command, "menu")
        if action in self.ADMIN_ACTIONS and not is_admin:
            await self.send_message(chat_id, "⛔ این فرمان مخصوص مدیر سامانه است.")
            return
        await self._dispatch(chat_id, action, user_id, raw_text)

    async def _dispatch(self, chat_id: int | None, action: str, actor_id: int, raw_text: str):
        if not isinstance(chat_id, int):
            return
        is_admin = actor_id in self.admin_ids
        markup = self.admin_keyboard() if is_admin else self.user_keyboard()
        if action == "menu":
            menu_text = (
                self._menu_text()
                if is_admin
                else (
                    "🤖 پنل کاربری ADNANI FUTURES AI\n"
                    "صرافی: KuCoin Classic Futures (USDT-M)\n"
                    "دسترسی: مشاهده وضعیت و سیگنال‌های تأییدشده\n"
                    "اجرای سفارش: غیرفعال"
                )
            )
            await self.send_message(chat_id, menu_text, markup)
        elif action == "help":
            if is_admin:
                help_text = (
                    self._menu_text()
                    + "\n\nفرمان‌های مدیر:\n"
                    "/scan | /history\n"
                    "/users | /adduser ID | /removeuser ID\n"
                    "/subscribe ID DAYS | /unsubscribe ID\n"
                    "/backtest XBTUSDTM | /backtests | /verify XBTUSDTM\n"
                    "/setscaninterval 300 | /setscanlimit 15\n"
                    "/filter trend_4h off | /filter bos on\n"
                    "/status | /settings"
                )
            else:
                help_text = (
                    "راهنمای کاربر:\n"
                    "/signals مشاهده وضعیت انتشار سیگنال\n"
                    "/mysub بررسی اشتراک\n"
                    "/status وضعیت سامانه"
                )
            await self.send_message(chat_id, help_text, markup)
        elif action == "status":
            latest = self.database.get_latest_scan()
            last_scan = (
                f"آخرین اسکن: #{latest['id']} در {latest['created_at'][:16]} UTC"
                if latest else "هنوز اسکن ذخیره‌شده‌ای وجود ندارد."
            )
            await self.send_message(
                chat_id,
                "📊 وضعیت سامانه\n"
                "Exchange: KuCoin Classic Futures USDT-M\n"
                "داده: عمومی و فقط‌خواندنی\n"
                "اجرای سفارش: غیرفعال\n"
                f"{last_scan}\n"
                "اسکن: فهرست مراقبت چندتایم‌فریمی، بدون صدور سیگنال.",
                markup,
            )
        elif action == "scan":
            await self.send_message(
                chat_id,
                "⏳ اسکن بازار شروع شد؛ فقط نمادهای دارای گردش مالی معتبر بررسی می‌شوند.",
                self.admin_keyboard(),
            )
            try:
                scan_limit = self.database.get_runtime_setting(
                    "scan_max_symbols", settings.scan_max_symbols
                )
                self.scanner.set_filters(self.database.get_filter_settings())
                result = await self.scanner.scan(scan_limit)
            except Exception as exc:
                await self.send_message(
                    chat_id,
                    f"⛔ اسکن ناموفق بود: {type(exc).__name__}",
                    self.admin_keyboard(),
                )
                return
            scan_id = self.database.save_scan_run(result)
            rows = [
                "📡 نتیجه اسکن KuCoin",
                f"شناسه اجرا: #{scan_id}",
                f"قراردادهای بررسی‌شده: {result['scanned']}",
            ]
            for item in result["watchlist"][:12]:
                trends = item.get("trend", {})
                rows.append(
                    f"{item['symbol']} | {item['status']} | "
                    f"4H:{trends.get('4h', '-')} 1H:{trends.get('1h', '-')} "
                    f"15m:{trends.get('15m', '-')}"
                )
            if result["unavailable"]:
                rows.append(f"داده ناقص/ناموجود: {len(result['unavailable'])} نماد")
            if not result["watchlist"]:
                rows.append("مورد واجد شرایطی در فهرست مراقبت پیدا نشد.")
            rows.append("این خروجی سیگنال ورود نیست و Entry/TP/SL صادر نمی‌کند.")
            await self.send_message(chat_id, "\n".join(rows), self.admin_keyboard())
        elif action == "verify":
            parts = raw_text.split()
            if len(parts) != 2 or not re.fullmatch(r"[A-Z0-9]+USDTM", parts[1]):
                await self.send_message(
                    chat_id,
                    "نمونه اجرا: /verify XBTUSDTM",
                    self.admin_keyboard(),
                )
                return
            symbol = parts[1]
            await self.send_message(
                chat_id,
                f"⏳ آزمون اتصال عمومی KuCoin برای {symbol} آغاز شد.",
                self.admin_keyboard(),
            )
            provider = self.scanner.provider
            try:
                contracts = await provider.active_contracts()
                if not any(item.get("symbol") == symbol for item in contracts):
                    await self.send_message(
                        chat_id,
                        f"⛔ قرارداد {symbol} در فهرست قراردادهای فعال USDT-M پیدا نشد.",
                        self.admin_keyboard(),
                    )
                    return
            except Exception as exc:
                await self.send_message(
                    chat_id,
                    f"⛔ دریافت فهرست قراردادها ناموفق بود: {type(exc).__name__}",
                    self.admin_keyboard(),
                )
                return

            now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
            checks = (
                ("کندل 15M", provider.candles(symbol, "15m", 60)),
                ("قیمت مارک", provider.mark_price(symbol)),
                ("فاندینگ جاری", provider.funding_rate(symbol)),
                (
                    "سوابق فاندینگ 24h",
                    provider.funding_history(
                        symbol, now_ms - 24 * 60 * 60 * 1000, now_ms
                    ),
                ),
                ("دفتر سفارش", provider.order_book(symbol, 20)),
                ("معاملات اخیر", provider.recent_trades(symbol)),
            )
            results = await asyncio.gather(
                *(item[1] for item in checks),
                return_exceptions=True,
            )
            lines = [f"🔌 گزارش اتصال KuCoin | {symbol}", "منبع: API عمومی، فقط‌خواندنی"]
            for (label, _), value in zip(checks, results):
                if isinstance(value, Exception):
                    lines.append(f"❌ {label}: {type(value).__name__}")
                elif label == "کندل 15M":
                    lines.append(f"✅ {label}: {len(value)} کندل کامل")
                elif label == "قیمت مارک":
                    lines.append(f"✅ {label}: {value['mark_price']}")
                elif label == "فاندینگ جاری":
                    lines.append(f"✅ {label}: {value['funding_rate']}")
                elif label == "سوابق فاندینگ 24h":
                    lines.append(f"✅ {label}: {len(value)} رکورد")
                elif label == "دفتر سفارش":
                    lines.append(
                        f"✅ {label}: spread={value['spread']} | "
                        f"imbalance={value['imbalance']:.3f}"
                    )
                else:
                    lines.append(
                        f"✅ {label}: {value['trade_count']} معامله | "
                        f"sample delta={value['sample_delta_contracts']}"
                    )
            lines.append("این آزمون هیچ سفارشی ثبت نمی‌کند.")
            await self.send_message(chat_id, "\n".join(lines), self.admin_keyboard())
        elif action == "backtest":
            parts = raw_text.split()
            if len(parts) != 2 or not re.fullmatch(r"[A-Z0-9]+USDTM", parts[1]):
                await self.send_message(
                    chat_id,
                    "نمونه اجرا: /backtest XBTUSDTM",
                    self.admin_keyboard(),
                )
                return
            symbol = parts[1]
            await self.send_message(
                chat_id,
                f"⏳ بک‌تست پژوهشی {symbol} شروع شد. داده 15M با فیلترهای 1H و 4H بررسی می‌شود.",
                self.admin_keyboard(),
            )
            try:
                result = await run_symbol_backtest(
                    symbol=symbol,
                    limit=500,
                    slippage_bps=2.0,
                )
            except HTTPException as exc:
                await self.send_message(
                    chat_id,
                    f"⛔ بک‌تست انجام نشد: {exc.detail}",
                    self.admin_keyboard(),
                )
                return
            holdout = result["chronological_holdout"]["multi_timeframe_structure"]
            out_sample = holdout["out_of_sample"]
            run_id = self.database.save_backtest_run({
                "symbol": symbol,
                "status": result["status"],
                "trades": result["trades"],
                "net_return_pct": result["net_return_pct"],
                "multi_timeframe_holdout": holdout,
                "funding_data_points": result["funding_data_points"],
            })
            full_pf = (
                f"{result['profit_factor']:.2f}"
                if result["profit_factor"] is not None else "نامشخص"
            )
            oos_pf = (
                f"{out_sample['profit_factor']:.2f}"
                if out_sample["profit_factor"] is not None else "نامشخص"
            )
            full_win = (
                f"{result['win_rate_pct']:.1f}%"
                if result["win_rate_pct"] is not None else "نامشخص"
            )
            oos_win = (
                f"{out_sample['win_rate_pct']:.1f}%"
                if out_sample["win_rate_pct"] is not None else "نامشخص"
            )
            reply = (
                f"🧪 نتیجه بک‌تست #{run_id} | {symbol}\n"
                f"استراتژی: ساختار 15M + هم‌جهتی 1H/4H\n"
                f"کل نمونه: {result['trades']} معامله | برد: {full_win} | "
                f"PF: {full_pf} | بازده: {result['net_return_pct']:.2f}%\n"
                f"خارج از نمونه: {out_sample['trades']} معامله | برد: {oos_win} | "
                f"PF: {oos_pf} | بازده: {out_sample['net_return_pct']:.2f}%\n"
                f"افت سرمایه کل: {result['max_drawdown_pct']:.2f}%\n"
                f"وضعیت: {result['status']}\n"
                "این آزمون پژوهشی است، نه سیگنال زنده یا تضمین سود."
            )
            await self.send_message(chat_id, reply, self.admin_keyboard())
        elif action == "backtests":
            history = self.database.get_recent_backtests(10)
            if not history:
                reply = "📜 هنوز بک‌تستی ثبت نشده است."
            else:
                lines = ["📜 ده بک‌تست اخیر:"]
                for item in history:
                    value = (
                        f"{item['net_return_pct']:.2f}%"
                        if item["net_return_pct"] is not None else "نامشخص"
                    )
                    lines.append(
                        f"#{item['id']} | {item['symbol']} | {item['status']} | "
                        f"{item['trades']} معامله | بازده {value} | "
                        f"{item['created_at'][:16]} UTC"
                    )
                reply = "\n".join(lines)
            await self.send_message(chat_id, reply, self.admin_keyboard())
        elif action == "history":
            scans = self.database.get_recent_scans(10)
            if not scans:
                reply = "📚 هنوز تاریخچه اسکن ثبت نشده است."
            else:
                lines = ["📚 ده اسکن اخیر:"]
                for scan in scans:
                    lines.append(
                        f"#{scan['id']} | {scan['status']} | "
                        f"بررسی: {scan['scanned']} | مراقبت: {scan['watch_count']} | "
                        f"داده ناموجود: {scan['unavailable_count']} | "
                        f"{scan['created_at'][:16]} UTC"
                    )
                reply = "\n".join(lines)
            await self.send_message(chat_id, reply, self.admin_keyboard())
        elif action == "mysub":
            user = self.database.get_user(actor_id)
            if not user or not self.database.is_active_subscriber(actor_id):
                reply = "⛔ اشتراک فعال ندارید."
            else:
                expiry = user["subscription_expires_at"]
                expiry_text = (
                    datetime.fromisoformat(expiry).astimezone(timezone.utc).strftime("%Y-%m-%d")
                    if expiry else "بدون تاریخ انقضا"
                )
                reply = f"✅ اشتراک شما فعال است. تاریخ پایان: {expiry_text}"
            await self.send_message(chat_id, reply, self.user_keyboard())
        elif action == "signals":
            await self.send_message(
                chat_id,
                "📈 هنوز سیگنال زنده معتبر منتشر نمی‌شود. موتور فعلی آزمایشی است.",
                markup,
            )
        elif action.startswith("filter:"):
            key = action.split(":", 1)[1]
            if key not in self.FILTER_LABELS:
                await self.send_message(chat_id, "⛔ فیلتر ناشناخته است.", self.admin_keyboard())
                return
            try:
                current = self.database.get_filter_settings()
                self.database.set_filter_setting(key, not current[key])
                self.scanner.set_filters(self.database.get_filter_settings())
            except ValueError as exc:
                await self.send_message(chat_id, f"⛔ تغییر انجام نشد: {exc}", self.settings_keyboard())
                return
            await self.send_message(
                chat_id, self.settings_text(), self.settings_keyboard()
            )
        elif action == "filter":
            parts = raw_text.split()
            aliases = {"4h": "trend_4h", "1h": "trend_1h", "15m": "trend_15m", "sweep": "liquidity_sweep"}
            if len(parts) != 3:
                await self.send_message(
                    chat_id,
                    "نمونه: /filter trend_4h off | /filter bos on",
                    self.settings_keyboard(),
                )
                return
            key = aliases.get(parts[1].lower(), parts[1].lower())
            state = parts[2].lower()
            if key not in self.FILTER_LABELS or state not in ("on", "off", "روشن", "خاموش"):
                await self.send_message(
                    chat_id,
                    "فیلتر یا وضعیت نامعتبر است. وضعیت مجاز: on/off",
                    self.settings_keyboard(),
                )
                return
            try:
                self.database.set_filter_setting(key, state in ("on", "روشن"))
                self.scanner.set_filters(self.database.get_filter_settings())
            except ValueError as exc:
                await self.send_message(
                    chat_id, f"⛔ تغییر انجام نشد: {exc}", self.settings_keyboard()
                )
                return
            await self.send_message(
                chat_id, self.settings_text(), self.settings_keyboard()
            )
        elif action in ("setscaninterval", "setscanlimit"):
            parts = raw_text.split()
            if len(parts) != 2:
                usage = (
                    "/setscaninterval 300"
                    if action == "setscaninterval"
                    else "/setscanlimit 15"
                )
                await self.send_message(chat_id, f"نمونه اجرا: {usage}", markup)
                return
            key = (
                "scan_interval_seconds"
                if action == "setscaninterval"
                else "scan_max_symbols"
            )
            try:
                self.database.set_runtime_setting(key, int(parts[1]))
            except ValueError as exc:
                await self.send_message(chat_id, f"⛔ مقدار نامعتبر: {exc}", markup)
                return
            await self.send_message(
                chat_id,
                "✅ تنظیم ذخیره شد. اسکن‌گر در چرخه بعدی مقدار جدید را اعمال می‌کند.",
                markup,
            )
        elif action == "settings":
            await self.send_message(
                chat_id, self.settings_text(), self.settings_keyboard()
            )
        elif action == "users":
            users = self.database.list_users()
            lines = ["👥 کاربران ثبت‌شده (حداکثر ۵۰ مورد):"]
            for user in users:
                state = "فعال" if user["active"] else "غیرفعال"
                expiry = user["subscription_expires_at"]
                if not user["subscribed"]:
                    subscription = "بدون اشتراک"
                elif expiry and datetime.fromisoformat(expiry) <= datetime.now(timezone.utc):
                    subscription = "منقضی"
                else:
                    subscription = "اشتراک‌دار"
                expiry_text = expiry[:10] if expiry else "بدون انقضا"
                label = f"@{user['username']}" if user["username"] else user["first_name"]
                lines.append(
                    f"{user['telegram_id']} | {label or 'بدون نام'} | {state} | "
                    f"{subscription} | {expiry_text}"
                )
            await self.send_message(chat_id, "\n".join(lines), self.admin_keyboard())
        elif action in {"adduser", "removeuser", "subscribe", "unsubscribe"}:
            parts = raw_text.split()
            if action == "subscribe":
                subscription = self._parse_subscription(parts)
                if subscription is None:
                    await self.send_message(
                        chat_id,
                        "نمونه: /subscribe 123456789 30 (مدت بین ۱ تا ۳۶۵۰ روز)",
                        self.admin_keyboard(),
                    )
                    return
                target, days = subscription
            else:
                target = self._parse_target(parts)
                days = None
                if target is None:
                    await self.send_message(
                        chat_id,
                        "شناسه نامعتبر است. نمونه: /adduser 123456789",
                        self.admin_keyboard(),
                    )
                    return
            if action == "adduser":
                self.database.set_user_access(actor_id, target, active=True)
                reply = (
                    f"✅ کاربر {target} فعال شد. برای اشتراک ۳۰ روزه "
                    f"/subscribe {target} را اجرا کنید."
                )
            elif action == "removeuser":
                self.database.set_user_access(actor_id, target, active=False)
                reply = f"کاربر {target} غیرفعال شد و اشتراک او نیز لغو شد."
            elif action == "subscribe":
                current = self.database.get_user(target)
                if not current or not current["active"]:
                    reply = "ابتدا کاربر را با /adduser فعال کنید."
                else:
                    self.database.set_user_access(
                        actor_id, target, subscribed=True, subscription_days=days
                    )
                    expiry = self.database.get_user(target)["subscription_expires_at"]
                    reply = f"✅ اشتراک {target} تا {expiry[:10]} فعال شد."
            else:
                self.database.set_user_access(actor_id, target, subscribed=False)
                reply = f"اشتراک کاربر {target} لغو شد."
            await self.send_message(chat_id, reply, self.admin_keyboard())
        else:
            await self.send_message(
                chat_id,
                "فرمان‌ها: /start /help /status /signals /scan /users /adduser ID "
                "/removeuser ID /subscribe ID DAYS /unsubscribe ID /mysub /history "
                "/backtest SYMBOL /backtests /verify SYMBOL "
                "/setscaninterval SECONDS /setscanlimit COUNT /settings /filter KEY on|off",
                markup,
            )
