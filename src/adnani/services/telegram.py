import httpx

from adnani.config import settings


class TelegramControlPlane:
    """Minimal webhook-based Telegram admin control plane. No trading execution."""

    def __init__(self, token: str | None = None, admin_ids: set[int] | None = None):
        self.token = settings.telegram_bot_token if token is None else token
        self.admin_ids = settings.admin_ids if admin_ids is None else admin_ids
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
                    {"text": "⚙️ تنظیمات", "callback_data": "settings"},
                ],
                [{"text": "راهنما", "callback_data": "help"}],
            ]
        }

    @staticmethod
    def _menu_text() -> str:
        return (
            "🤖 پنل مدیریت ADNANI FUTURES AI\n"
            "صرافی: KuCoin Classic Futures (USDT-M)\n"
            "حالت: فقط تحلیل و سیگنال، بدون اجرای سفارش\n\n"
            "از دکمه‌های زیر برای مشاهده وضعیت بخش‌ها استفاده کنید."
        )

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
            if not isinstance(user_id, int) or user_id not in self.admin_ids:
                if callback_id:
                    await self.answer_callback(str(callback_id), "دسترسی غیرمجاز")
                if isinstance(chat_id, int):
                    await self.send_message(chat_id, "⛔ دسترسی شما به پنل مدیریت مجاز نیست.")
                return
            action = callback.get("data", "")
            if callback_id:
                await self.answer_callback(str(callback_id))
            await self._dispatch(chat_id, str(action))
            return

        message = update.get("message")
        if not isinstance(message, dict):
            return
        sender = message.get("from") or {}
        chat = message.get("chat") or {}
        user_id, chat_id = sender.get("id"), chat.get("id")
        if not isinstance(user_id, int) or not isinstance(chat_id, int):
            return
        if user_id not in self.admin_ids:
            await self.send_message(chat_id, "⛔ دسترسی شما به پنل مدیریت مجاز نیست.")
            return
        text = message.get("text", "")
        command = text.strip().split()[0].split("@")[0].lower() if text.strip() else ""
        aliases = {"/start": "menu", "/help": "help", "/scan": "scan",
                   "/status": "status", "/signals": "signals", "/settings": "settings"}
        await self._dispatch(chat_id, aliases.get(command, "menu"))

    async def _dispatch(self, chat_id: int | None, action: str) -> None:
        if not isinstance(chat_id, int):
            return
        if action in ("menu", "help"):
            await self.send_message(chat_id, self._menu_text(), self.admin_keyboard())
        elif action == "status":
            await self.send_message(
                chat_id,
                "📊 وضعیت سامانه\n"
                "API: فعال در صورت پاسخ‌گویی سرویس\n"
                "Exchange: KuCoin Classic Futures USDT-M\n"
                "دسترسی: فقط داده عمومی\n"
                "اجرای سفارش: غیرفعال\n"
                "اسکن خودکار: هنوز راه‌اندازی نشده است.",
                self.admin_keyboard(),
            )
        elif action == "scan":
            await self.send_message(
                chat_id,
                "⏳ موتور اسکن بازار هنوز به مرحله اجرای معتبر نرسیده است. "
                "تا تکمیل آزمون زنده KuCoin و اعتبارسنجی استراتژی، سیگنال ساختگی تولید نمی‌شود.",
                self.admin_keyboard(),
            )
        elif action == "signals":
            await self.send_message(
                chat_id,
                "📈 انتشار سیگنال زنده غیرفعال است. موتور فعلی آزمایشی و اعتبارسنجی‌نشده است.",
                self.admin_keyboard(),
            )
        elif action == "settings":
            await self.send_message(
                chat_id,
                f"⚙️ تنظیمات ایمنی\nحداکثر ریسک برنامه‌ریزی‌شده: {settings.risk_per_trade_percent:g}%\n"
                "تغییر تنظیمات از تلگرام هنوز فعال نشده است.",
                self.admin_keyboard(),
            )
        else:
            await self.send_message(chat_id, "فرمان شناخته نشد. /help را بفرستید.", self.admin_keyboard())
