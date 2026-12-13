import asyncio
from datetime import datetime, timezone
import re

import httpx
from fastapi import HTTPException

from adnani.config import settings
from adnani.database import Database
from adnani.engine.smart_money import DEFAULTS
from adnani.routes.backtest import run_symbol_backtest
from adnani.services.scanner import MarketScanner


class TelegramControlPlane:
    """Admin and subscriber commands. No exchange trading execution."""

    ADMIN_ACTIONS = {
        "users", "adduser", "removeuser", "subscribe",
        "unsubscribe", "scan", "history", "backtest", "backtests", "verify",
        "setscaninterval", "setscanlimit", "settings",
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
                    {"text": "📊 عملکرد فرضی", "callback_data": "performance"},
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

    @staticmethod
    def user_keyboard() -> dict:
        return {
            "inline_keyboard": [
                [{"text": "📈 مشاهده سیگنال‌ها", "callback_data": "signals"}],
                [{"text": "📊 عملکرد معاملات فرضی", "callback_data": "performance"}],
                [{"text": "📊 وضعیت سامانه", "callback_data": "status"}],
            ]
        }

    @staticmethod
    def _menu_text() -> str:
        return (
            "🧠 به ADNANI FUTURES AI خوش آمدید\n"
            "سامانه تحلیل هوشمند بازار با مدیریت گروه تخصصی مهندس عدنانی\n\n"
            "🤖 موتور تحلیل هوشمند، داده‌های عمومی KuCoin Classic Futures (USDT-M) را "
            "با الگوریتم‌های ساختار قیمت بررسی می‌کند.\n"
            "📊 تحلیل چندتایم‌فریمی: 4H، 1H و 15M\n"
            "🔎 بررسی روند، شکست ساختار بازار (BOS) و نشانه‌های احتمالی جمع‌آوری نقدینگی\n"
            "🎯 رتبه‌بندی قراردادها و ثبت نامزدهای تحقیقاتی برای ارزیابی\n\n"
            "⚠️ خروجی‌ها تحلیلی و پژوهشی‌اند، نه پیش‌بینی قطعی یا تضمین سود. "
            "این ربات سفارش واقعی ثبت نمی‌کند و دارایی شما را جابه‌جا نمی‌کند.\n\n"
            "برای شروع، از دکمه‌های زیر استفاده کنید."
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
            if action in self.ADMIN_ACTIONS and not is_admin:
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
            "/performance": "performance",
            "/backtest": "backtest", "/backtests": "backtests", "/verify": "verify",
            "/setscaninterval": "setscaninterval", "/setscanlimit": "setscanlimit",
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
                    "🧠 به ADNANI FUTURES AI خوش آمدید\n"
                    "سامانه تحلیل هوشمند بازار با مدیریت گروه تخصصی مهندس عدنانی\n\n"
                    "🤖 موتور تحلیل هوشمند با الگوریتم‌های ساختار قیمت، بازار "
                    "KuCoin Classic Futures (USDT-M) را بررسی می‌کند.\n"
                    "📊 تحلیل چندتایم‌فریمی: 4H، 1H و 15M\n"
                    "🔎 بررسی روند، شکست ساختار بازار (BOS) و نشانه‌های احتمالی جمع‌آوری نقدینگی\n"
                    "🎯 شناسایی و ثبت نامزدهای تحقیقاتی برای ارزیابی عملکرد\n\n"
                    "⚠️ خروجی‌ها آزمایشی و تحلیلی‌اند و تضمین سود یا پیش‌بینی قطعی نیستند. "
                    "هیچ سفارش واقعی ثبت نمی‌شود.\n"
                    "از دکمه‌های زیر برای مشاهده سیگنال‌ها و گزارش‌ها استفاده کنید."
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
                    "/status | /settings | /performance"
                )
            else:
                help_text = (
                    "راهنمای کاربر:\n"
                    "/signals مشاهده نامزدهای تحقیقاتی آزمایشی\n"
                    "/mysub بررسی اشتراک\n"
                    "/status وضعیت سامانه\n"
                    "/performance گزارش معاملات فرضی بر اساس R"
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
                structure = item.get("structure", {})
                choch_labels = []
                for timeframe in ("4h", "1h", "15m"):
                    detail = structure.get(timeframe, {})
                    if detail.get("bullish_choch"):
                        choch_labels.append(f"{timeframe}: bullish CHoCH")
                    if detail.get("bearish_choch"):
                        choch_labels.append(f"{timeframe}: bearish CHoCH")
                if choch_labels:
                    rows.append("  CHoCH تأییدشده: " + " | ".join(choch_labels))
                smart = item.get("smart_money", {})
                if smart:
                    summaries = []
                    for timeframe in ("4h", "1h", "15m"):
                        detail = smart.get(timeframe, {})
                        confluence = detail.get("confluence", {})
                        direction = confluence.get("direction", "UNAVAILABLE")
                        votes = (
                            confluence.get("bullish_votes", 0)
                            if direction == "BULLISH"
                            else confluence.get("bearish_votes", 0)
                        )
                        summaries.append(f"{timeframe}:{direction}({votes}/3)")
                    rows.append("  Smart Money | " + " | ".join(summaries))
                    rows.append(
                        f"  هم‌جهتی Smart Money: "
                        f"{item.get('smart_money_aligned_timeframes', 0)}/3"
                    )
                    detail_15m = smart.get("15m", {})
                    divergence = detail_15m.get("divergence", {})
                    if divergence.get("bullish"):
                        rows.append("  واگرایی WaveTrend: صعودی (پیوت تأییدشده)")
                    if divergence.get("bearish"):
                        rows.append("  واگرایی WaveTrend: نزولی (پیوت تأییدشده)")
                    exit_reference = detail_15m.get("trailing_stop_reference", {})
                    if exit_reference.get("price") is not None:
                        rows.append(
                            "  مرجع حدضرر متحرک آزمایشی: "
                            f"{exit_reference['price']} (صرفاً تشخیصی)"
                        )
                candidate = item.get("research_candidate")
                if candidate:
                    arrow = "🟢 ▲ LONG" if candidate["side"] == "LONG" else "🔴 ▼ SHORT"
                    rows.extend([
                        f"  {arrow} | نامزد تحقیقاتی 15m",
                        f"  Enter: {candidate['entry']}",
                        f"  Stop: {candidate['stop_loss']}",
                        f"  TP1 (1R): {candidate.get('take_profit_1', '-')}",
                        f"  TP2 (2R): {candidate.get('take_profit_2', '-')}",
                        f"  TP3 (3R): {candidate.get('take_profit_3', '-')}",
                        f"  هدف اصلی 1.8R: {candidate['take_profit']}",
                        "  وضعیت: آزمایشی، تأییدنشده و بدون اجرای سفارش",
                    ])
            if result["unavailable"]:
                rows.append(f"داده ناقص/ناموجود: {len(result['unavailable'])} نماد")
            if not result["watchlist"]:
                rows.append("مورد واجد شرایطی در فهرست مراقبت پیدا نشد.")
            rows.append(
                f"نامزدهای تحقیقاتی: {result.get('research_candidate_count', 0)}"
            )
            rows.append(
                "این نامزدها سیگنال معاملاتی تأییدشده نیستند؛ کیفیت/احتمال برد ادعا نمی‌شود."
            )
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
            candidates = self.database.get_recent_signal_candidates(10)
            if not candidates:
                latest = self.database.get_latest_scan()
                if not latest:
                    reply = (
                        "📈 هنوز اسکن ذخیره‌شده‌ای وجود ندارد. "
                        "ابتدا مدیر باید /scan را اجرا کند."
                    )
                else:
                    reply = (
                        f"📈 در آخرین اسکن #{latest['id']} نامزد تحقیقاتی واجد شرایطی پیدا نشد.\n"
                        "فیلترها برای افزایش تعداد، تضعیف نمی‌شوند."
                    )
            else:
                rows = [
                    "📈 دفتر ثبت نامزدهای تحقیقاتی",
                    "⚠️ آزمایشی و تأییدنشده؛ هیچ سفارش یا معامله واقعی اجرا نمی‌شود.",
                    "قیمت‌های Enter/Stop/Take پس از ثبت قابل تغییر نیستند.",
                ]
                status_labels = {
                    "CANDIDATE_NOT_LIVE": "در انتظار ورود",
                    "PAPER_ENTRY_TOUCHED": "معامله فرضی فعال",
                    "PAPER_TP_HIT": "هدف فرضی ثبت شد",
                    "PAPER_SL_HIT": "حدضرر فرضی ثبت شد",
                    "PAPER_AMBIGUOUS": "نتیجه مبهم، بدون امتیازدهی",
                }
                for candidate in candidates:
                    arrow = "🟢 ▲ LONG" if candidate["side"] == "LONG" else "🔴 ▼ SHORT"
                    status_text = status_labels.get(candidate["status"], candidate["status"])
                    rows.extend([
                        "",
                        f"#{candidate['id']} | {arrow} | {candidate['symbol']} | "
                        f"{candidate['timeframe']}",
                        f"Enter: {candidate['entry']}",
                        f"Stop: {candidate['stop_loss']}",
                        f"Take: {candidate['take_profit']}",
                        f"نسبت سود به ریسک هدف: {candidate['risk_reward']:.2f}",
                        f"وضعیت: {status_text} | رویدادها: {candidate['event_count']}",
                        f"محرک: {candidate['trigger']}",
                    ])
                reply = "\n".join(rows)
            await self.send_message(chat_id, reply, markup)
        elif action == "performance":
            report = self.database.get_paper_performance()
            win_rate = (
                f"{report['win_rate_pct']:.1f}%"
                if report["win_rate_pct"] is not None else "هنوز داده کافی نیست"
            )
            profit_factor = (
                f"{report['profit_factor']:.2f}"
                if report["profit_factor"] is not None
                else ("بدون زیان ثبت‌شده" if report["resolved"] else "هنوز داده کافی نیست")
            )
            average_r = (
                f"{report['average_r']:+.2f}R"
                if report["average_r"] is not None else "-"
            )
            lines = [
                "📊 عملکرد معاملات فرضی ADNANI",
                f"معاملات تعیین‌تکلیف‌شده: {report['resolved']}",
                f"برد: {report['wins']} | باخت: {report['losses']}",
                f"Win rate: {win_rate}",
                f"Profit Factor: {profit_factor}",
                f"خالص: {report['net_r']:+.2f}R | میانگین: {average_r}",
                f"بیشترین افت سرمایه: {report['max_drawdown_r']:.2f}R",
                f"نتایج مبهم و خارج از نرخ برد: {report['ambiguous']}",
                f"در انتظار ورود: {report['pending_entry']} | فعال فرضی: {report['paper_open']}",
                "",
                "تفکیک نمادها:",
            ]
            if report["by_symbol"]:
                for symbol, metrics in sorted(
                    report["by_symbol"].items(),
                    key=lambda item: item[1]["net_r"],
                    reverse=True,
                )[:8]:
                    lines.append(
                        f"{symbol}: {metrics['wins']}W/{metrics['losses']}L | "
                        f"{metrics['net_r']:+.2f}R"
                    )
            else:
                lines.append("هنوز معامله فرضی بسته‌شده‌ای ثبت نشده است.")
            lines.extend([
                "",
                "⚠️ محاسبه بر پایه R و قبل از کارمزد، فاندینگ و لغزش قیمت است؛ سود دلاری نیست.",
                "این آمار بک‌تست یا تضمین سودآوری محسوب نمی‌شود.",
            ])
            await self.send_message(chat_id, "\n".join(lines), markup)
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
            scan_limit = self.database.get_runtime_setting(
                "scan_max_symbols", settings.scan_max_symbols
            )
            scan_interval = self.database.get_runtime_setting(
                "scan_interval_seconds", settings.scan_interval_seconds
            )
            await self.send_message(
                chat_id,
                f"⚙️ حداکثر ریسک برنامه‌ریزی‌شده بک‌تست: "
                f"{settings.risk_per_trade_percent:g}%\n"
                f"سقف اهرم بک‌تست: {settings.max_backtest_leverage:g}x\n"
                f"حداکثر نماد در هر اسکن: {scan_limit}\n"
                f"فاصله اسکن خودکار: {scan_interval} ثانیه\n"
                f"Supertrend: ATR({DEFAULTS['supertrend_atr_period']}) "
                f"× {DEFAULTS['supertrend_multiplier']:g}\n"
                f"MA Cloud: {DEFAULTS['cloud_fast_period']}/{DEFAULTS['cloud_slow_period']} | "
                f"RSI: {DEFAULTS['rsi_period']}\n"
                f"WaveTrend: {DEFAULTS['wavetrend_channel']}/{DEFAULTS['wavetrend_average']} "
                f"| سیگنال SMA({DEFAULTS['wavetrend_signal_smoothing']})\n"
                f"تأیید حجم: {DEFAULTS['volume_multiplier']:g}× میانه ۱۰ کندل قبلی\n"
                f"هم‌جهتی: {DEFAULTS['required_votes']}/3 مؤلفه (تشخیصی)\n"
                "تایم‌فریم‌ها: 4H / 1H / 15M\n"
                "تغییر اسکن: /setscaninterval 300 یا /setscanlimit 15\n"
                "اجرای سفارش و تغییر لوریج وجود ندارد.",
                markup,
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
                "/setscaninterval SECONDS /setscanlimit COUNT /settings",
                markup,
            )
