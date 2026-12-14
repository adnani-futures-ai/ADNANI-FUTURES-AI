import asyncio

import httpx

from adnani.config import settings


async def main() -> int:
    token = settings.telegram_bot_token
    admins = settings.admin_ids
    if not token:
        print("FAIL: TELEGRAM_BOT_TOKEN is not configured in the local .env.")
        return 1
    if not admins:
        print("FAIL: ADMIN_TELEGRAM_IDS must contain at least one numeric Telegram ID.")
        return 1

    admin_id = min(admins)
    base = f"https://api.telegram.org/bot{token}"
    timeout = httpx.Timeout(15.0, connect=5.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            me_response = await client.get(f"{base}/getMe")
            me_response.raise_for_status()
            me = me_response.json()
            if not isinstance(me, dict) or me.get("ok") is not True:
                print("FAIL: Telegram rejected the bot token.")
                return 1
            bot_user = me.get("result") or {}
            if not bot_user.get("is_bot"):
                print("FAIL: Telegram getMe did not identify a bot account.")
                return 1
            webhook_response = await client.get(f"{base}/getWebhookInfo")
            webhook_response.raise_for_status()
            webhook = webhook_response.json()
            if not isinstance(webhook, dict) or webhook.get("ok") is not True:
                print("FAIL: Could not read Telegram webhook status.")
                return 1
            message_response = await client.post(
                f"{base}/sendMessage",
                json={
                    "chat_id": admin_id,
                    "text": "ADNANI FUTURES AI: اتصال تلگرام با موفقیت آزمایش شد.",
                },
            )
            message_response.raise_for_status()
            message = message_response.json()
            if not isinstance(message, dict) or message.get("ok") is not True:
                print("FAIL: Telegram could not deliver the test message to the configured admin.")
                print("Open the bot in Telegram and send /start, then run this test again.")
                return 1
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            print(f"FAIL: Telegram connectivity check: {type(exc).__name__}")
            print("The bot token is never printed. Verify network access and the local .env.")
            return 1

    webhook_url = (webhook.get("result") or {}).get("url", "")
    print(f"PASS: Telegram bot authenticated as @{bot_user.get('username', 'unknown')}.")
    print(f"PASS: Test message delivered to configured admin ID ending in {str(admin_id)[-4:]}.")
    print("Webhook configured: " + ("yes" if webhook_url else "no"))
    print("Polling mode requires webhook configured: no.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
